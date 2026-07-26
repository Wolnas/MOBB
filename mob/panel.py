# -*- coding: utf-8 -*-
"""Rutas de auth, perfil paciente, hospitales neuro, visitas y portal médico."""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from mob.auth import (
    ErrorAuth,
    bearer_de_cabecera,
    decodificar_token,
    emitir_token,
    hashear_clave,
    verificar_clave,
)
from mob.avance import cita_activa, construir_avance, serializar_cita
from mob.db import obtener_sesion
from mob.db_medicos import obtener_sesion_medicos
from mob.ia_tumores import (
    ETIQUETA_LEGIBLE,
    ModeloNoDisponible,
    analizar,
    estado_modelo,
    leer_dimensiones,
)
from mob.models import (
    INDICACIONES_ESTUDIO,
    MODALIDADES_ESTUDIO,
    VEREDICTOS_MEDICO,
    CapacidadHospitalaria,
    Cita,
    Estudio,
    Evaluacion,
    LecturaIA,
    LecturaMedico,
    Paciente,
    Visita,
)
from mob.models_medicos import Asignacion, Medico
from mob.notificaciones import notificar_cita_confirmada
from mob.plantel import (
    buscar_por_codigo,
    elegir_profesional,
    generar_codigo,
    plantel,
)
from mob.schemas import RegistroEntrada
from mob.validaciones import CarnetInvalido, TelefonoInvalido, normalizar_telefono

logger = logging.getLogger(__name__)

router = APIRouter(tags=["panel"])


# -----------------------------------------------------------------------------
# Schemas locales
# -----------------------------------------------------------------------------

class RegistroPacienteAuth(RegistroEntrada):
    clave: str = Field(..., min_length=6, max_length=128)


class LoginPacienteEntrada(BaseModel):
    identificador: str = Field(
        ...,
        description="Teléfono (+591…) o carnet.",
        min_length=4,
        max_length=40,
    )
    clave: str = Field(..., min_length=6, max_length=128)


#: Mob deriva sólo cefaleas hacia neurocirugía: el portal médico es exclusivo
#: de esa especialidad, así que no se pregunta, se fija.
ESPECIALIDAD_PORTAL = "Neurocirugía"


class RegistroMedicoEntrada(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=150)
    apellido: str = Field(..., min_length=2, max_length=150)
    email: str = Field(..., min_length=5, max_length=180)
    #: Obligatorio y elegido de la lista: es lo que ata al médico con las citas
    #: de su hospital. Si fuera texto libre, un typo lo dejaría sin ver ninguna.
    hospital: str = Field(..., min_length=2, max_length=160)
    clave: str = Field(..., min_length=6, max_length=128)

    @field_validator("email")
    @classmethod
    def _email_minusculas(cls, valor: str) -> str:
        return valor.strip().lower()


class LoginMedicoEntrada(BaseModel):
    email: str = Field(..., min_length=5, max_length=180)
    clave: str = Field(..., min_length=6, max_length=128)

    @field_validator("email")
    @classmethod
    def _email_minusculas(cls, valor: str) -> str:
        return valor.strip().lower()


class ElegirHospitalEntrada(BaseModel):
    hospital_nombre: str = Field(..., min_length=2, max_length=160)
    caso_id: Optional[int] = Field(None, gt=0)


class ConfirmarVisitaEntrada(BaseModel):
    """Confirmación de asistencia.

    `codigo` es el que el médico le entrega al paciente en la consulta. Se
    acepta también el código público del doctor (`NEU-SJD-01`) por
    compatibilidad con las citas viejas y con el flujo del bot.
    """

    codigo: str = Field(..., min_length=3, max_length=32)
    caso_id: Optional[int] = Field(None, gt=0)
    #: Sólo hace falta en el camino de compatibilidad; con código de cita se
    #: deduce del propio registro.
    hospital_nombre: Optional[str] = Field(None, max_length=160)

    @field_validator("codigo")
    @classmethod
    def _codigo_mayus(cls, valor: str) -> str:
        return valor.strip().upper()


class TokenSalida(BaseModel):
    token: str
    rol: str
    perfil: Dict[str, Any]


# -----------------------------------------------------------------------------
# Dependencias de auth
# -----------------------------------------------------------------------------

def _payload(authorization: Optional[str] = Header(None)) -> Dict[str, Any]:
    try:
        return decodificar_token(bearer_de_cabecera(authorization))
    except ErrorAuth as error:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=str(error))


def paciente_actual(
    payload: Dict[str, Any] = Depends(_payload),
    sesion: Session = Depends(obtener_sesion),
) -> Paciente:
    if payload.get("rol") != "paciente":
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Se requiere sesión de paciente.")
    paciente = sesion.get(Paciente, int(payload["sub"]))
    if paciente is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Paciente no encontrado.")
    return paciente


def medico_actual(
    payload: Dict[str, Any] = Depends(_payload),
    sesion: Session = Depends(obtener_sesion_medicos),
) -> Medico:
    if payload.get("rol") != "medico":
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Se requiere sesión de médico.")
    medico = sesion.get(Medico, int(payload["sub"]))
    if medico is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Médico no encontrado.")
    return medico


def _perfil_paciente(p: Paciente) -> Dict[str, Any]:
    return {
        "id": p.id,
        "nombre": p.nombre,
        "apellido": p.apellido,
        "carnet": p.carnet,
        "edad": p.edad,
        "telefono": p.telefono,
        "departamento": p.departamento,
        "tiene_clave": bool(p.clave_hash),
    }


def _perfil_medico(m: Medico) -> Dict[str, Any]:
    return {
        "id": m.id,
        "nombre": m.nombre,
        "apellido": m.apellido,
        "email": m.email,
        "codigo": m.codigo,
        "especialidad": m.especialidad,
        "hospital": m.hospital,
    }


# -----------------------------------------------------------------------------
# Paciente: registro / login / avance
# -----------------------------------------------------------------------------

@router.post("/paciente/registro", response_model=TokenSalida, status_code=201)
def registrar_paciente_con_clave(
    datos: RegistroPacienteAuth,
    sesion: Session = Depends(obtener_sesion),
) -> TokenSalida:
    """Registro web con clave → perfil + token de sesión."""
    paciente = Paciente(
        nombre=datos.nombre,
        apellido=datos.apellido,
        carnet=datos.carnet,
        edad=datos.edad,
        telefono=datos.telefono,
        departamento=datos.departamento,
        clave_hash=hashear_clave(datos.clave),
    )
    sesion.add(paciente)
    try:
        sesion.commit()
    except IntegrityError:
        sesion.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Ya existe un paciente con ese carnet o teléfono.",
        )
    except SQLAlchemyError:
        sesion.rollback()
        logger.exception("Error al registrar paciente con clave")
        raise HTTPException(500, detail="No se pudo registrar.")
    sesion.refresh(paciente)
    token = emitir_token(paciente.id, "paciente")
    return TokenSalida(token=token, rol="paciente", perfil=_perfil_paciente(paciente))


@router.post("/paciente/login", response_model=TokenSalida)
def login_paciente(
    datos: LoginPacienteEntrada,
    sesion: Session = Depends(obtener_sesion),
) -> TokenSalida:
    ident = datos.identificador.strip()
    paciente: Optional[Paciente] = None
    try:
        telefono = normalizar_telefono(ident)
        paciente = sesion.execute(
            select(Paciente).where(Paciente.telefono == telefono)
        ).scalar_one_or_none()
    except TelefonoInvalido:
        paciente = sesion.execute(
            select(Paciente).where(Paciente.carnet == ident.upper())
        ).scalar_one_or_none()
        if paciente is None:
            # Intento con normalización de carnet laxa.
            from mob.validaciones import normalizar_carnet

            try:
                carnet = normalizar_carnet(ident)
                paciente = sesion.execute(
                    select(Paciente).where(Paciente.carnet == carnet)
                ).scalar_one_or_none()
            except CarnetInvalido:
                paciente = None

    if paciente is None or not paciente.clave_hash:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales incorrectas o perfil sin clave web.",
        )
    if not verificar_clave(datos.clave, paciente.clave_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Credenciales incorrectas.")

    return TokenSalida(
        token=emitir_token(paciente.id, "paciente"),
        rol="paciente",
        perfil=_perfil_paciente(paciente),
    )


@router.get("/paciente/avance")
def avance_paciente(
    paciente: Paciente = Depends(paciente_actual),
    sesion: Session = Depends(obtener_sesion),
) -> Dict[str, Any]:
    return {
        "paciente": _perfil_paciente(paciente),
        "avance": construir_avance(sesion, paciente),
    }


@router.get("/paciente/hospitales-neuro")
def hospitales_neuro(
    paciente: Paciente = Depends(paciente_actual),
    sesion: Session = Depends(obtener_sesion),
    sesion_med: Session = Depends(obtener_sesion_medicos),
) -> Dict[str, Any]:
    departamento = paciente.departamento or "Santa Cruz"
    filas = list(
        sesion.execute(
            select(CapacidadHospitalaria)
            .where(
                CapacidadHospitalaria.departamento == departamento,
                CapacidadHospitalaria.neurocirugia.is_(True),
            )
            .order_by(
                # Primero los que la fuente confirma; después el resto.
                CapacidadHospitalaria.neurocirugia_verificada.desc(),
                CapacidadHospitalaria.nombre_hospital.asc(),
            )
            .limit(20)
        ).scalars()
    )
    # El plantel se arma por hospital: los médicos registrados en el portal
    # aparecen solos, sin cargar nada a mano.
    equipos = {
        h.nombre_hospital: plantel(sesion, sesion_med, h.nombre_hospital)
        for h in filas
    }

    profesionales = [
        {
            "codigo": p.codigo,
            "nombre": p.nombre,
            "hospital_nombre": nombre_hospital,
            "agenda_libre": p.carga == 0,
        }
        for nombre_hospital, equipo in equipos.items()
        for p in equipo
    ]

    return {
        "departamento": departamento,
        "hospitales": [
            {
                "id": h.id,
                "nombre_hospital": h.nombre_hospital,
                "ciudad": h.ciudad,
                "tipo_gestion": h.tipo_gestion,
                "especialidad": h.especialidad,
                "direccion": h.direccion,
                "telefono": h.telefono,
                "sitio_web": h.sitio_web,
                "horario_atencion": h.horario_atencion,
                "tiempo_espera_estimado": h.tiempo_espera_estimado,
                "fuente": h.fuente,
                "neurocirugia": bool(h.neurocirugia),
                "neurocirugia_verificada": bool(h.neurocirugia_verificada),
                "profesionales": [
                    {"codigo": p.codigo, "nombre": p.nombre}
                    for p in equipos.get(h.nombre_hospital, [])
                ],
            }
            for h in filas
        ],
        # Nombre viejo del campo: lo consumen el bot y pantallas anteriores.
        "medicos_demo": profesionales,
        "profesionales": profesionales,
    }


#: Franja de atención por defecto, cuando la fuente no publica horarios.
_HORA_APERTURA = 8
_HORA_CIERRE = 17


def _franja_atencion(horario: Optional[str]) -> tuple[int, int]:
    """Lee "08:00-12:00, 14:00-18:00" y devuelve (apertura, cierre) en horas.

    El ETL guarda los rangos tal como los publica el hospital. Si no hay dato
    utilizable se cae a la franja por defecto.
    """
    horas = [int(h) for h in re.findall(r"(\d{1,2}):\d{2}", horario or "")]
    if len(horas) < 2:
        return (_HORA_APERTURA, _HORA_CIERRE)
    apertura, cierre = min(horas), max(horas)
    if cierre - apertura < 1:
        return (_HORA_APERTURA, _HORA_CIERRE)
    return (apertura, cierre)


def _proximo_turno(sesion: Session, hospital: str) -> datetime:
    """Elige el próximo hueco libre del hospital, en bloques de 30 minutos.

    Arranca mañana, respeta el horario de atención publicado por el hospital
    y saltea los horarios que ya tiene ocupados.
    """
    ocupados = {
        fila.fecha_hora.replace(second=0, microsecond=0)
        for fila in sesion.execute(
            select(Cita).where(
                Cita.hospital_nombre == hospital,
                Cita.estado != "cancelada",
            )
        ).scalars()
    }

    ficha = sesion.execute(
        select(CapacidadHospitalaria).where(
            CapacidadHospitalaria.nombre_hospital == hospital
        )
    ).scalars().first()
    apertura, cierre = _franja_atencion(ficha.horario_atencion if ficha else None)

    inicio = (datetime.now() + timedelta(days=1)).replace(
        hour=apertura, minute=0, second=0, microsecond=0
    )
    candidato = inicio
    # 14 días de margen: suficiente para la demo, y evita un bucle infinito.
    for _ in range(14 * (cierre - apertura) * 2):
        if candidato.hour >= cierre:
            candidato = (candidato + timedelta(days=1)).replace(
                hour=apertura, minute=0
            )
            continue
        if candidato not in ocupados:
            return candidato
        candidato += timedelta(minutes=30)
    return inicio


@router.post("/paciente/cita")
def elegir_hospital(
    datos: ElegirHospitalEntrada,
    paciente: Paciente = Depends(paciente_actual),
    sesion: Session = Depends(obtener_sesion),
    sesion_med: Session = Depends(obtener_sesion_medicos),
) -> Dict[str, Any]:
    """El paciente elige hospital: se avisa al hospital y se propone horario."""
    hospital = " ".join(datos.hospital_nombre.split())

    existe = sesion.execute(
        select(CapacidadHospitalaria).where(
            CapacidadHospitalaria.nombre_hospital == hospital,
            CapacidadHospitalaria.neurocirugia.is_(True),
        )
    ).scalar_one_or_none()
    if existe is None:
        raise HTTPException(
            404, detail="Ese hospital no está disponible para neurocirugía."
        )

    # El menos cargado del plantel: a medida que el hospital suma médicos, los
    # turnos se reparten solos.
    profesional = elegir_profesional(sesion, sesion_med, hospital)
    if profesional is None:
        raise HTTPException(
            409,
            detail="Ese hospital todavía no tiene agenda médica disponible.",
        )

    # Una cita activa por vez: elegir otro hospital reemplaza la anterior.
    anterior = cita_activa(sesion, paciente.id)
    if anterior is not None:
        anterior.estado = "cancelada"

    cita = Cita(
        paciente_id=paciente.id,
        caso_id=datos.caso_id,
        hospital_nombre=hospital,
        doctor_codigo=profesional.codigo,
        doctor_nombre=profesional.nombre,
        medico_id=profesional.medico_id,
        fecha_hora=_proximo_turno(sesion, hospital),
        confirmada_paciente=False,
        confirmada_medico=False,
        estado="propuesta",
    )
    sesion.add(cita)
    sesion.commit()
    sesion.refresh(cita)

    serializada = serializar_cita(cita)
    return {
        "ok": True,
        "aviso": (
            f"Listo. Avisamos a {hospital} y te reservamos un horario con "
            f"{profesional.nombre} el {serializada['fecha_legible']} a las "
            f"{serializada['hora_legible']}."
        ),
        "siguiente_paso": (
            "Confirmá el horario. La cita queda en firme cuando vos y el "
            "hospital la confirmen."
        ),
        "cita": serializada,
    }


@router.get("/paciente/cita")
def ver_cita(
    paciente: Paciente = Depends(paciente_actual),
    sesion: Session = Depends(obtener_sesion),
) -> Dict[str, Any]:
    cita = cita_activa(sesion, paciente.id)
    return {"cita": serializar_cita(cita)}


@router.post("/paciente/cita/{cita_id}/confirmar")
def confirmar_cita_paciente(
    cita_id: int,
    paciente: Paciente = Depends(paciente_actual),
    sesion: Session = Depends(obtener_sesion),
) -> Dict[str, Any]:
    cita = sesion.get(Cita, cita_id)
    if cita is None or cita.paciente_id != paciente.id:
        raise HTTPException(404, detail="Cita no encontrada.")
    if cita.estado == "cancelada":
        raise HTTPException(409, detail="Esa cita fue cancelada.")

    cita.confirmada_paciente = True
    if cita.confirmada_medico:
        cita.estado = "confirmada"
    sesion.commit()
    sesion.refresh(cita)

    return {
        "ok": True,
        "cita": serializar_cita(cita),
        "avance": construir_avance(sesion, paciente),
    }


@router.post("/paciente/visita")
def confirmar_visita(
    datos: ConfirmarVisitaEntrada,
    paciente: Paciente = Depends(paciente_actual),
    sesion: Session = Depends(obtener_sesion),
    sesion_med: Session = Depends(obtener_sesion_medicos),
) -> Dict[str, Any]:
    """Orquestador: valida el código que el médico entregó en la consulta."""
    cita = cita_activa(sesion, paciente.id)

    # Camino principal: el código de la cita. Sólo lo tiene quien fue.
    if (
        cita is not None
        and cita.codigo_asistencia
        and cita.codigo_asistencia == datos.codigo
    ):
        resultado = "validada"
        detalle = f"Asistencia verificada con {cita.doctor_nombre}."
        hospital = cita.hospital_nombre
        doctor_codigo = cita.doctor_codigo
        doctor_nombre = cita.doctor_nombre
    else:
        # Compatibilidad: código público del profesional contra el hospital.
        hospital = " ".join(
            (datos.hospital_nombre or (cita.hospital_nombre if cita else "")).split()
        )
        profesional = buscar_por_codigo(sesion, sesion_med, datos.codigo)
        coincide = (
            profesional is not None
            and hospital != ""
            and profesional.hospital.casefold() == hospital.casefold()
        )
        doctor_codigo = datos.codigo
        doctor_nombre = profesional.nombre if profesional else None
        if coincide:
            resultado = "validada"
            detalle = f"Asistencia verificada con {profesional.nombre}."
        else:
            resultado = "rechazada"
            detalle = (
                "Ese código no coincide con tu cita. Es el que te da el equipo "
                "del hospital al terminar la consulta."
            )

    visita = Visita(
        paciente_id=paciente.id,
        caso_id=datos.caso_id or (cita.caso_id if cita else None),
        hospital_nombre=hospital or "—",
        doctor_codigo=doctor_codigo,
        doctor_nombre=doctor_nombre,
        resultado=resultado,
        detalle=detalle,
    )
    sesion.add(visita)
    sesion.commit()
    sesion.refresh(visita)

    return {
        "ok": resultado == "validada",
        "resultado": resultado,
        "detalle": detalle,
        "visita_id": visita.id,
        "avance": construir_avance(sesion, paciente),
    }


# -----------------------------------------------------------------------------
# Médico: registro / login / panel
# -----------------------------------------------------------------------------

@router.get("/hospitales/neurocirugia")
def hospitales_para_registro(
    sesion: Session = Depends(obtener_sesion),
) -> Dict[str, Any]:
    """Catálogo para el alta de médicos. Público: se usa antes de tener sesión."""
    filas = sesion.execute(
        select(CapacidadHospitalaria)
        .where(CapacidadHospitalaria.neurocirugia.is_(True))
        .order_by(
            CapacidadHospitalaria.departamento.asc(),
            CapacidadHospitalaria.nombre_hospital.asc(),
        )
    ).scalars()
    return {
        "hospitales": [
            {
                "nombre_hospital": h.nombre_hospital,
                "departamento": h.departamento,
                "ciudad": h.ciudad,
            }
            for h in filas
        ]
    }


@router.post("/medico/registro", response_model=TokenSalida, status_code=201)
def registrar_medico(
    datos: RegistroMedicoEntrada,
    sesion: Session = Depends(obtener_sesion_medicos),
    sesion_mob: Session = Depends(obtener_sesion),
) -> TokenSalida:
    hospital = " ".join(datos.hospital.split())
    # Se valida contra el catálogo real: el nombre tiene que coincidir exacto
    # con el que llevan las citas, si no la asociación no cierra.
    existe = sesion_mob.execute(
        select(CapacidadHospitalaria).where(
            CapacidadHospitalaria.nombre_hospital == hospital,
            CapacidadHospitalaria.neurocirugia.is_(True),
        )
    ).scalars().first()
    if existe is None:
        raise HTTPException(
            422,
            detail=(
                "Elegí un hospital de la lista. El portal es para hospitales "
                "con neurocirugía que ya están en el sistema."
            ),
        )

    medico = Medico(
        nombre=datos.nombre.strip(),
        apellido=datos.apellido.strip(),
        email=datos.email,
        # Con el código entra al plantel del hospital y empieza a recibir
        # citas; sin él quedaría invisible para el paciente.
        codigo=generar_codigo(sesion, sesion_mob, hospital),
        especialidad=ESPECIALIDAD_PORTAL,
        hospital=hospital,
        clave_hash=hashear_clave(datos.clave),
    )
    sesion.add(medico)
    try:
        sesion.commit()
    except IntegrityError:
        sesion.rollback()
        raise HTTPException(409, detail="Ya existe un médico con ese email.")
    except SQLAlchemyError:
        sesion.rollback()
        logger.exception("Error al registrar médico")
        raise HTTPException(500, detail="No se pudo registrar el médico.")
    sesion.refresh(medico)
    return TokenSalida(
        token=emitir_token(medico.id, "medico"),
        rol="medico",
        perfil=_perfil_medico(medico),
    )


@router.post("/medico/login", response_model=TokenSalida)
def login_medico(
    datos: LoginMedicoEntrada,
    sesion: Session = Depends(obtener_sesion_medicos),
) -> TokenSalida:
    medico = sesion.execute(
        select(Medico).where(Medico.email == datos.email)
    ).scalar_one_or_none()
    if medico is None or not verificar_clave(datos.clave, medico.clave_hash):
        raise HTTPException(401, detail="Credenciales incorrectas.")
    return TokenSalida(
        token=emitir_token(medico.id, "medico"),
        rol="medico",
        perfil=_perfil_medico(medico),
    )


@router.get("/medico/panel")
def panel_medico(
    medico: Medico = Depends(medico_actual),
    sesion_m: Session = Depends(obtener_sesion_medicos),
    sesion: Session = Depends(obtener_sesion),
) -> Dict[str, Any]:
    """Panel: cómo funciona Mob + casos en espera de evaluación."""
    from mob.models import Caso, Paciente as PacienteMob

    # Casos con visita validada, sólo los de este hospital: un médico no tiene
    # por qué ver los pacientes de otro centro.
    visitas_ok = list(
        sesion.execute(
            select(Visita)
            .where(
                Visita.resultado == "validada",
                Visita.hospital_nombre == medico.hospital,
            )
            .order_by(Visita.creado_en.desc())
        ).scalars()
    )

    casos_espera: List[Dict[str, Any]] = []
    for v in visitas_ok[:20]:
        paciente = sesion.get(PacienteMob, v.paciente_id)
        caso = sesion.get(Caso, v.caso_id) if v.caso_id else None
        if caso is None and paciente is not None:
            caso = sesion.execute(
                select(Caso)
                .where(Caso.paciente_id == paciente.id)
                .order_by(Caso.fecha.desc())
                .limit(1)
            ).scalar_one_or_none()
        if paciente is None:
            continue
        casos_espera.append(
            {
                "paciente_id": paciente.id,
                "paciente_nombre": f"{paciente.nombre} {paciente.apellido}".strip(),
                "edad": paciente.edad,
                "departamento": paciente.departamento,
                "caso_id": caso.id if caso else None,
                "nivel_riesgo": caso.nivel_riesgo if caso else None,
                "n_red_flags": caso.n_red_flags if caso else None,
                "estado_caso": caso.estado if caso else None,
                "hospital_visita": v.hospital_nombre,
                "doctor_visita": v.doctor_nombre or v.doctor_codigo,
                "visita_id": v.id,
            }
        )

    asignaciones = list(
        sesion_m.execute(
            select(Asignacion)
            .where(Asignacion.medico_id == medico.id)
            .order_by(Asignacion.creado_en.desc())
        ).scalars()
    )

    # Citas propuestas que esperan la confirmación del hospital. Siempre
    # acotadas al hospital del médico: nadie confirma citas ajenas.
    consulta_citas = select(Cita).where(
        Cita.estado == "propuesta",
        Cita.hospital_nombre == medico.hospital,
    )
    citas_pendientes = []
    for cita in sesion.execute(
        consulta_citas.order_by(Cita.fecha_hora.asc()).limit(20)
    ).scalars():
        paciente_cita = sesion.get(PacienteMob, cita.paciente_id)
        citas_pendientes.append(
            {
                **(serializar_cita(cita) or {}),
                "paciente_nombre": (
                    f"{paciente_cita.nombre} {paciente_cita.apellido}".strip()
                    if paciente_cita
                    else "—"
                ),
                "paciente_id": cita.paciente_id,
                "caso_id": cita.caso_id,
            }
        )

    # Agenda: citas ya en firme. Acá vive el código que hay que entregarle al
    # paciente, y por eso esta lista nunca sale del portal médico.
    agenda = []
    for cita in sesion.execute(
        select(Cita)
        .where(
            Cita.estado == "confirmada",
            Cita.hospital_nombre == medico.hospital,
        )
        .order_by(Cita.fecha_hora.asc())
        .limit(30)
    ).scalars():
        paciente_cita = sesion.get(PacienteMob, cita.paciente_id)
        ya_asistio = sesion.execute(
            select(Visita.id).where(
                Visita.paciente_id == cita.paciente_id,
                Visita.resultado == "validada",
            )
        ).first()
        agenda.append(
            {
                **(serializar_cita(cita, incluir_codigo=True) or {}),
                "paciente_nombre": (
                    f"{paciente_cita.nombre} {paciente_cita.apellido}".strip()
                    if paciente_cita
                    else "—"
                ),
                "paciente_id": cita.paciente_id,
                "caso_id": cita.caso_id,
                "asistencia_registrada": ya_asistio is not None,
            }
        )

    return {
        "medico": _perfil_medico(medico),
        "citas_pendientes": citas_pendientes,
        "agenda": agenda,
        "como_funciona": [
            {
                "paso": 1,
                "titulo": "El paciente se orienta",
                "texto": (
                    "Completa un cuestionario basado en banderas SNNOOP10. "
                    "Mob prioriza derivación; no emite diagnóstico."
                ),
            },
            {
                "paso": 2,
                "titulo": "Hospitales con neurocirugía",
                "texto": (
                    "Se le muestran opciones cercanas con neurocirugía. "
                    "Él elige dónde atenderse."
                ),
            },
            {
                "paso": 3,
                "titulo": "Confirmás la cita",
                "texto": (
                    "Al confirmar, el sistema emite un código para esa cita. "
                    "Se lo entregás al paciente cuando lo atendés."
                ),
            },
            {
                "paso": 4,
                "titulo": "El paciente registra la asistencia",
                "texto": (
                    "Carga el código en Mob. Recién ahí el caso entra a tu "
                    "cola, con el triage interno que él no ve."
                ),
            },
            {
                "paso": 5,
                "titulo": "Evaluás y derivás",
                "texto": (
                    "Dejás tu impresión y pedís el estudio. Subís la imagen y "
                    "la red te da una segunda mirada para ordenar la prioridad."
                ),
            },
            {
                "paso": 6,
                "titulo": "Cierre",
                "texto": (
                    "Firmás tu lectura del estudio y el paciente ve el avance "
                    "en su perfil, sin terminología de riesgo."
                ),
            },
        ],
        "casos_en_espera": casos_espera,
        "mis_asignaciones": [
            {
                "id": a.id,
                "caso_id": a.caso_id,
                "paciente_id": a.paciente_id,
                "estado": a.estado,
                "notas": a.notas,
            }
            for a in asignaciones
        ],
        "modelo_ia": estado_modelo(),
        "proximamente": [
            "Agente que resuma confianza, probabilidades y banderas del caso",
            "Informe de evaluación firmado y exportable",
            "Soporte de DICOM y series completas, no sólo el corte",
        ],
    }


#: Sin I, O, 0 ni 1: el código se dicta o se copia a mano en el consultorio.
_ALFABETO_CODIGO = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _generar_codigo_asistencia(sesion: Session) -> str:
    """Código corto e irrepetible para probar la asistencia a la consulta."""
    for _ in range(20):
        codigo = "MOB-" + "".join(secrets.choice(_ALFABETO_CODIGO) for _ in range(4))
        existe = sesion.execute(
            select(Cita.id).where(Cita.codigo_asistencia == codigo)
        ).first()
        if existe is None:
            return codigo
    # 32^4 combinaciones: llegar acá significa colisión sistemática, no azar.
    raise HTTPException(500, detail="No se pudo generar el código de la cita.")


@router.post("/medico/cita/{cita_id}/confirmar")
def confirmar_cita_medico(
    cita_id: int,
    medico: Medico = Depends(medico_actual),
    sesion: Session = Depends(obtener_sesion),
) -> Dict[str, Any]:
    """El hospital confirma el horario propuesto."""
    cita = sesion.get(Cita, cita_id)
    if cita is None:
        raise HTTPException(404, detail="Cita no encontrada.")
    if cita.estado == "cancelada":
        raise HTTPException(409, detail="Esa cita fue cancelada.")
    if cita.hospital_nombre != medico.hospital:
        raise HTTPException(
            403, detail="Esa cita pertenece a otro hospital."
        )

    cita.confirmada_medico = True
    # No se pisa al profesional asignado: cualquier médico del hospital puede
    # confirmar, pero la cita sigue siendo de quien la tiene agendada.
    if cita.medico_id is None:
        cita.medico_id = medico.id
    if cita.codigo_asistencia is None:
        cita.codigo_asistencia = _generar_codigo_asistencia(sesion)
    if cita.confirmada_paciente:
        cita.estado = "confirmada"
    sesion.commit()
    sesion.refresh(cita)

    aviso = None
    if cita.estado == "confirmada":
        paciente = sesion.get(Paciente, cita.paciente_id)
        if paciente is not None:
            resultado = notificar_cita_confirmada(paciente, cita)
            aviso = resultado.detalle if not resultado.enviado else None

    return {
        "ok": True,
        "cita": serializar_cita(cita, incluir_codigo=True),
        "instruccion": (
            f"Entregale este código al paciente cuando lo atiendas: "
            f"{cita.codigo_asistencia}. Con eso registra la asistencia y el "
            "caso te llega para evaluar."
        ),
        "aviso_notificacion": aviso,
    }


# -----------------------------------------------------------------------------
# Estudios de imagen y lectura asistida
# -----------------------------------------------------------------------------

#: Tope de subida. El original se guarda sin recomprimir, así que hay que
#: acotarlo; MySQL acepta hasta `max_allowed_packet` (64 MB acá).
MAX_BYTES_ESTUDIO = 20 * 1024 * 1024

TIPOS_IMAGEN_ACEPTADOS = {"image/jpeg", "image/png"}


def _verificar_paciente_del_hospital(
    sesion: Session, medico: Medico, paciente_id: int
) -> None:
    """Corta el acceso a pacientes que no pasaron por el hospital del médico.

    Basta con que exista una cita o una visita en ese hospital: es el vínculo
    asistencial que habilita ver el caso y sus imágenes.
    """
    vinculo = sesion.execute(
        select(Cita.id).where(
            Cita.paciente_id == paciente_id,
            Cita.hospital_nombre == medico.hospital,
            Cita.estado != "cancelada",
        )
    ).first()
    if vinculo is None:
        vinculo = sesion.execute(
            select(Visita.id).where(
                Visita.paciente_id == paciente_id,
                Visita.hospital_nombre == medico.hospital,
                Visita.resultado == "validada",
            )
        ).first()
    if vinculo is None:
        raise HTTPException(
            403,
            detail="Ese paciente no tiene atención registrada en tu hospital.",
        )


def _serializar_lectura_ia(lectura: Optional[LecturaIA]) -> Optional[Dict[str, Any]]:
    if lectura is None:
        return None
    return {
        "id": lectura.id,
        "modelo_nombre": lectura.modelo_nombre,
        "modelo_version": lectura.modelo_version,
        "clase_predicha": lectura.clase_predicha,
        "etiqueta": ETIQUETA_LEGIBLE.get(lectura.clase_predicha, lectura.clase_predicha),
        "confianza": float(lectura.confianza),
        "probabilidades": lectura.probabilidades,
        "prioridad": lectura.prioridad,
        "dentro_de_dominio": bool(lectura.dentro_de_dominio),
        "aviso": lectura.aviso,
        "latencia_ms": lectura.latencia_ms,
        "creado_en": lectura.creado_en.isoformat() if lectura.creado_en else None,
    }


def _serializar_evaluacion(evaluacion: Evaluacion) -> Dict[str, Any]:
    return {
        "id": evaluacion.id,
        "paciente_id": evaluacion.paciente_id,
        "caso_id": evaluacion.caso_id,
        "medico_id": evaluacion.medico_id,
        "diagnostico_presuntivo": evaluacion.diagnostico_presuntivo,
        "indicacion": evaluacion.indicacion,
        "notas": evaluacion.notas,
        "estado": evaluacion.estado,
        "creado_en": (
            evaluacion.creado_en.isoformat() if evaluacion.creado_en else None
        ),
    }


def _serializar_estudio(estudio: Estudio) -> Dict[str, Any]:
    """Metadatos del estudio. Nunca incluye los bytes: se piden aparte."""
    lectura_medico = estudio.lecturas_medico[0] if estudio.lecturas_medico else None
    return {
        "id": estudio.id,
        "paciente_id": estudio.paciente_id,
        "caso_id": estudio.caso_id,
        "evaluacion_id": estudio.evaluacion_id,
        "modalidad": estudio.modalidad,
        "region": estudio.region,
        "nombre_archivo": estudio.nombre_archivo,
        "tipo_mime": estudio.tipo_mime,
        "tamano_bytes": estudio.tamano_bytes,
        "ancho_px": estudio.ancho_px,
        "alto_px": estudio.alto_px,
        "estado": estudio.estado,
        "detalle_error": estudio.detalle_error,
        "subido_en": estudio.subido_en.isoformat() if estudio.subido_en else None,
        "lectura_ia": _serializar_lectura_ia(
            estudio.lecturas_ia[0] if estudio.lecturas_ia else None
        ),
        "lectura_medico": (
            {
                "veredicto": lectura_medico.veredicto,
                "hallazgo": lectura_medico.hallazgo,
                "notas": lectura_medico.notas,
                "medico_id": lectura_medico.medico_id,
            }
            if lectura_medico
            else None
        ),
    }


class EvaluacionEntrada(BaseModel):
    paciente_id: int = Field(..., gt=0)
    caso_id: Optional[int] = Field(None, gt=0)
    diagnostico_presuntivo: str = Field(..., min_length=3, max_length=200)
    indicacion: str = Field("ninguno")
    notas: Optional[str] = Field(None, max_length=2000)

    @field_validator("indicacion")
    @classmethod
    def _indicacion_valida(cls, valor: str) -> str:
        if valor not in INDICACIONES_ESTUDIO:
            raise ValueError(f"Opciones: {', '.join(INDICACIONES_ESTUDIO)}.")
        return valor


@router.post("/medico/evaluacion", status_code=status.HTTP_201_CREATED)
def registrar_evaluacion(
    datos: EvaluacionEntrada,
    medico: Medico = Depends(medico_actual),
    sesion: Session = Depends(obtener_sesion),
) -> Dict[str, Any]:
    """Impresión del médico y, si corresponde, pedido del estudio de imagen."""
    paciente = sesion.get(Paciente, datos.paciente_id)
    if paciente is None:
        raise HTTPException(404, detail="Paciente no encontrado.")
    _verificar_paciente_del_hospital(sesion, medico, datos.paciente_id)

    evaluacion = Evaluacion(
        paciente_id=datos.paciente_id,
        caso_id=datos.caso_id,
        medico_id=medico.id,
        hospital_nombre=medico.hospital,
        diagnostico_presuntivo=datos.diagnostico_presuntivo.strip(),
        indicacion=datos.indicacion,
        notas=datos.notas,
        estado="espera_estudio" if datos.indicacion != "ninguno" else "cerrada",
    )
    sesion.add(evaluacion)
    sesion.commit()
    sesion.refresh(evaluacion)

    return {
        "ok": True,
        "evaluacion": _serializar_evaluacion(evaluacion),
        "siguiente_paso": (
            f"Subí el estudio ({datos.indicacion}) para que la red lo lea."
            if datos.indicacion != "ninguno"
            else "Evaluación registrada sin pedido de imagen."
        ),
    }


@router.get("/medico/modelo")
def estado_red_tumores(
    medico: Medico = Depends(medico_actual),
) -> Dict[str, Any]:
    """Qué modelo hay cargado y si está operativo."""
    return estado_modelo()


@router.post("/medico/estudio", status_code=status.HTTP_201_CREATED)
def subir_estudio(
    archivo: UploadFile = File(...),
    paciente_id: int = Form(...),
    caso_id: Optional[int] = Form(None),
    evaluacion_id: Optional[int] = Form(None),
    modalidad: str = Form("resonancia"),
    region: str = Form("cerebro"),
    medico: Medico = Depends(medico_actual),
    sesion: Session = Depends(obtener_sesion),
) -> Dict[str, Any]:
    """Guarda el estudio en alta calidad y lo pasa por la red.

    El archivo se almacena tal como llegó, sin recomprimir. El escalado a
    224×224 que necesita el modelo ocurre en memoria durante la inferencia.
    """
    if modalidad not in MODALIDADES_ESTUDIO:
        raise HTTPException(
            422, detail=f"Modalidad inválida. Opciones: {', '.join(MODALIDADES_ESTUDIO)}."
        )

    paciente = sesion.get(Paciente, paciente_id)
    if paciente is None:
        raise HTTPException(404, detail="Paciente no encontrado.")
    _verificar_paciente_del_hospital(sesion, medico, paciente_id)

    tipo_mime = (archivo.content_type or "").lower()
    if tipo_mime not in TIPOS_IMAGEN_ACEPTADOS:
        raise HTTPException(
            415,
            detail=(
                "Formato no aceptado. La red lee JPG o PNG; si tenés DICOM, "
                "exportá el corte como imagen."
            ),
        )

    contenido = archivo.file.read()
    if not contenido:
        raise HTTPException(422, detail="El archivo llegó vacío.")
    if len(contenido) > MAX_BYTES_ESTUDIO:
        raise HTTPException(
            413,
            detail=f"El archivo supera el máximo de {MAX_BYTES_ESTUDIO // (1024 * 1024)} MB.",
        )

    huella = hashlib.sha256(contenido).hexdigest()
    repetido = sesion.execute(
        select(Estudio).where(
            Estudio.sha256 == huella, Estudio.paciente_id == paciente_id
        )
    ).scalars().first()
    if repetido is not None:
        return {
            "duplicado": True,
            "aviso": "Este mismo archivo ya estaba cargado para el paciente.",
            "estudio": _serializar_estudio(repetido),
        }

    ancho, alto = leer_dimensiones(contenido)
    estudio = Estudio(
        paciente_id=paciente_id,
        caso_id=caso_id,
        evaluacion_id=evaluacion_id,
        medico_id=medico.id,
        modalidad=modalidad,
        region=(region or "cerebro")[:60],
        nombre_archivo=(archivo.filename or "estudio")[:255],
        tipo_mime=tipo_mime[:80],
        tamano_bytes=len(contenido),
        ancho_px=ancho,
        alto_px=alto,
        sha256=huella,
        contenido=contenido,
        estado="procesando",
    )
    sesion.add(estudio)
    sesion.commit()
    sesion.refresh(estudio)

    # La inferencia no puede tumbar la subida: si falla, el estudio queda
    # guardado y el médico lo lee igual.
    try:
        salida = analizar(contenido, modalidad=modalidad)
    except ModeloNoDisponible as exc:
        estudio.estado = "error"
        estudio.detalle_error = str(exc)[:255]
        sesion.commit()
        logger.warning("Red de tumores no disponible: %s", exc)
        return {
            "duplicado": False,
            "aviso": "El estudio quedó guardado, pero la red no está disponible.",
            "estudio": _serializar_estudio(estudio),
        }
    except ValueError as exc:
        estudio.estado = "error"
        estudio.detalle_error = str(exc)[:255]
        sesion.commit()
        raise HTTPException(422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - cualquier fallo del modelo
        estudio.estado = "error"
        estudio.detalle_error = f"Fallo de inferencia: {exc}"[:255]
        sesion.commit()
        logger.exception("Fallo la inferencia sobre el estudio %s", estudio.id)
        return {
            "duplicado": False,
            "aviso": "El estudio quedó guardado, pero la lectura automática falló.",
            "estudio": _serializar_estudio(estudio),
        }

    sesion.add(
        LecturaIA(
            estudio_id=estudio.id,
            modelo_nombre=salida["modelo_nombre"],
            modelo_version=salida["modelo_version"],
            modelo_hash=salida["modelo_hash"],
            clase_predicha=salida["clase_predicha"],
            confianza=salida["confianza"],
            probabilidades=salida["probabilidades"],
            prioridad=salida["prioridad"],
            dentro_de_dominio=salida["dentro_de_dominio"],
            aviso=salida["aviso"],
            latencia_ms=salida["latencia_ms"],
        )
    )
    estudio.estado = "listo"
    sesion.commit()
    sesion.refresh(estudio)

    return {
        "duplicado": False,
        "aviso": None,
        "estudio": _serializar_estudio(estudio),
    }


@router.get("/medico/estudio/{estudio_id}")
def ver_estudio(
    estudio_id: int,
    medico: Medico = Depends(medico_actual),
    sesion: Session = Depends(obtener_sesion),
) -> Dict[str, Any]:
    estudio = sesion.get(Estudio, estudio_id)
    if estudio is None:
        raise HTTPException(404, detail="Estudio no encontrado.")
    _verificar_paciente_del_hospital(sesion, medico, estudio.paciente_id)
    return {"estudio": _serializar_estudio(estudio)}


@router.get("/medico/estudio/{estudio_id}/imagen")
def ver_imagen_estudio(
    estudio_id: int,
    medico: Medico = Depends(medico_actual),
    sesion: Session = Depends(obtener_sesion),
) -> Response:
    """Devuelve el archivo original. Requiere sesión médica: no es una URL pública."""
    estudio = sesion.get(Estudio, estudio_id)
    if estudio is None:
        raise HTTPException(404, detail="Estudio no encontrado.")
    _verificar_paciente_del_hospital(sesion, medico, estudio.paciente_id)
    return Response(
        content=estudio.contenido,
        media_type=estudio.tipo_mime,
        headers={
            "Content-Disposition": f'inline; filename="{estudio.nombre_archivo}"',
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/medico/paciente/{paciente_id}/estudios")
def estudios_del_paciente(
    paciente_id: int,
    medico: Medico = Depends(medico_actual),
    sesion: Session = Depends(obtener_sesion),
) -> Dict[str, Any]:
    _verificar_paciente_del_hospital(sesion, medico, paciente_id)
    estudios = sesion.execute(
        select(Estudio)
        .where(Estudio.paciente_id == paciente_id)
        .order_by(Estudio.subido_en.desc(), Estudio.id.desc())
        .limit(30)
    ).scalars()
    paciente = sesion.get(Paciente, paciente_id)
    evaluaciones = sesion.execute(
        select(Evaluacion)
        .where(Evaluacion.paciente_id == paciente_id)
        .order_by(Evaluacion.creado_en.desc(), Evaluacion.id.desc())
        .limit(10)
    ).scalars()
    return {
        "paciente": (
            {
                "id": paciente.id,
                "nombre": f"{paciente.nombre} {paciente.apellido}".strip(),
            }
            if paciente
            else None
        ),
        "evaluaciones": [_serializar_evaluacion(e) for e in evaluaciones],
        "estudios": [_serializar_estudio(e) for e in estudios],
    }


class LecturaMedicoEntrada(BaseModel):
    veredicto: str = Field(..., description="concuerda | no_concuerda | no_concluyente")
    hallazgo: Optional[str] = Field(None, max_length=120)
    notas: Optional[str] = Field(None, max_length=2000)

    @field_validator("veredicto")
    @classmethod
    def _veredicto_valido(cls, valor: str) -> str:
        if valor not in VEREDICTOS_MEDICO:
            raise ValueError(f"Opciones: {', '.join(VEREDICTOS_MEDICO)}.")
        return valor


@router.post("/medico/estudio/{estudio_id}/lectura")
def registrar_lectura_medico(
    estudio_id: int,
    datos: LecturaMedicoEntrada,
    medico: Medico = Depends(medico_actual),
    sesion: Session = Depends(obtener_sesion),
) -> Dict[str, Any]:
    """La lectura que vale: la del médico sobre lo que sugirió la red."""
    estudio = sesion.get(Estudio, estudio_id)
    if estudio is None:
        raise HTTPException(404, detail="Estudio no encontrado.")
    _verificar_paciente_del_hospital(sesion, medico, estudio.paciente_id)

    existente = sesion.execute(
        select(LecturaMedico).where(
            LecturaMedico.estudio_id == estudio_id,
            LecturaMedico.medico_id == medico.id,
        )
    ).scalar_one_or_none()

    if existente is None:
        sesion.add(
            LecturaMedico(
                estudio_id=estudio_id,
                medico_id=medico.id,
                veredicto=datos.veredicto,
                hallazgo=datos.hallazgo,
                notas=datos.notas,
            )
        )
    else:
        existente.veredicto = datos.veredicto
        existente.hallazgo = datos.hallazgo
        existente.notas = datos.notas

    sesion.commit()
    sesion.refresh(estudio)
    return {"ok": True, "estudio": _serializar_estudio(estudio)}


@router.post("/medico/asignar/{caso_id}")
def asignar_caso(
    caso_id: int,
    medico: Medico = Depends(medico_actual),
    sesion_m: Session = Depends(obtener_sesion_medicos),
    sesion: Session = Depends(obtener_sesion),
) -> Dict[str, Any]:
    from mob.models import Caso

    caso = sesion.get(Caso, caso_id)
    if caso is None:
        raise HTTPException(404, detail="Caso no encontrado.")

    existente = sesion_m.execute(
        select(Asignacion).where(Asignacion.caso_id == caso_id)
    ).scalar_one_or_none()
    if existente:
        raise HTTPException(409, detail="Ese caso ya está asignado.")

    asig = Asignacion(
        medico_id=medico.id,
        caso_id=caso.id,
        paciente_id=caso.paciente_id,
        estado="asignado",
    )
    sesion_m.add(asig)
    sesion_m.commit()
    sesion_m.refresh(asig)
    return {"ok": True, "asignacion_id": asig.id, "estado": asig.estado}
