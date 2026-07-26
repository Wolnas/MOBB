# -*- coding: utf-8 -*-
"""Orquestación del triage: intake → clasificación → persistencia → aviso.

Flujo de `POST /triage`:

    a) `intake_paciente.procesar_mensaje(texto, edad)` extrae los diez campos
       SNNOOP10 del texto libre.
    b) Si `intake_paciente.siguiente_pregunta()` devuelve una pregunta, el caso
       se guarda como 'parcial': NO se calcula `nivel_riesgo` todavía.
    c) Si no quedan preguntas, `intake_paciente.finalizar_triage()` cierra el
       caso usando `dataset_a.clasificar_riesgo()`.
    d) Si el nivel es "urgente" o "seguimiento", se dispara la notificación.

⚠️  ESTE SISTEMA NO DIAGNOSTICA. Clasifica riesgo para priorizar derivación.
    `nivel_riesgo` es interno; el paciente sólo recibe el texto de
    `mob.notificaciones`, que nunca nombra la clasificación.

Fuente clínica: Do TP, Remmers A, Schytz HW, et al. "Red and orange flags for
secondary headaches in clinical practice: SNNOOP10 list."
Neurology. 2019;92(3):134-144. doi:10.1212/WNL.0000000000006697
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

import dataset_a
import intake_paciente
from mob.models import Caso, Paciente
from mob.notificaciones import notificar_paciente
from mob.repositorio_hospitales import buscar_opciones

logger = logging.getLogger(__name__)

#: Niveles internos que disparan una notificación al paciente.
#: "bajo" no notifica por defecto (decisión de producto del punto 3.d), aunque
#: `mob.notificaciones` sabe redactar ese mensaje si se decide activarlo.
NIVELES_QUE_NOTIFICAN = ("urgente", "seguimiento")


class PacienteNoEncontrado(LookupError):
    """No existe un paciente con ese id."""


class CasoNoEncontrado(LookupError):
    """No existe un caso con ese id, o no pertenece al paciente indicado."""


@dataclass
class ResultadoTriageServicio:
    """Desenlace de una llamada a `ejecutar_triage`."""

    caso: Caso
    pregunta: Optional[str] = None
    completado: bool = False
    notificado: bool = False
    mensaje_enviado: Optional[str] = None
    campos_sin_informacion: List[str] = field(default_factory=list)
    campos_no_evaluados: Dict[str, str] = field(default_factory=dict)
    pregunta_numero: Optional[int] = None
    preguntas_totales: int = intake_paciente.TOTAL_PREGUNTAS


def obtener_paciente(sesion: Session, paciente_id: int) -> Paciente:
    """Recupera un paciente por id.

    Raises:
        PacienteNoEncontrado: Si no existe (el endpoint lo traduce a HTTP 404).
    """
    paciente = sesion.get(Paciente, paciente_id)
    if paciente is None:
        raise PacienteNoEncontrado(f"No existe el paciente con id {paciente_id}.")
    return paciente


def _reconstruir_estado(caso: Caso, edad: int) -> intake_paciente.EstadoIntake:
    """Rehidrata el estado de intake desde un caso 'parcial' guardado.

    Las columnas SNNOOP10 son NULL-ables justamente para esto: NULL vuelve a
    leerse como "todavía no se sabe" y la conversación continúa donde quedó,
    sin volver a preguntar lo ya respondido.

    Args:
        caso: Caso en estado 'parcial'.
        edad: Edad del paciente, para derivar `edad_inicio_atipica`.

    Returns:
        Estado de intake listo para recibir el siguiente mensaje.
    """
    estado = intake_paciente.EstadoIntake(edad=edad)
    for bandera in dataset_a.RED_FLAGS:
        valor = getattr(caso, bandera, None)
        if valor is not None:
            estado.campos[bandera] = bool(valor)

    # Se restauran las banderas ya repreguntadas. Sin esto el contador se
    # reiniciaría en cada petición y el caso nunca alcanzaría MAX_PREGUNTAS:
    # el paciente quedaría respondiendo preguntas para siempre.
    if caso.banderas_preguntadas:
        estado.preguntas_hechas = [
            b for b in caso.banderas_preguntadas.split(",") if b
        ]
    return estado


def _volcar_campos(caso: Caso, campos: Any) -> None:
    """Copia las diez banderas SNNOOP10 del estado de intake al modelo ORM."""
    for bandera in dataset_a.RED_FLAGS:
        valor = campos.get(bandera) if hasattr(campos, "get") else None
        setattr(caso, bandera, None if valor is None else bool(valor))


def ejecutar_triage(
    sesion: Session,
    paciente_id: int,
    texto_sintomas: str,
    caso_id: Optional[int] = None,
    cliente_zavu: Any = None,
) -> ResultadoTriageServicio:
    """Ejecuta un paso de triage sobre el relato de un paciente.

    Args:
        sesion: Sesión de SQLAlchemy.
        paciente_id: Id del paciente en `pacientes`.
        texto_sintomas: Relato en texto libre.
        caso_id: Caso 'parcial' que se continúa. None abre un caso nuevo.
        cliente_zavu: Cliente de mensajería a inyectar (para tests).

    Returns:
        `ResultadoTriageServicio` con el caso persistido y, según corresponda,
        la pregunta pendiente o el resultado de la notificación.

    Raises:
        PacienteNoEncontrado: Si el paciente no existe.
        CasoNoEncontrado: Si `caso_id` no existe o es de otro paciente.
        ValueError: Si el texto es inválido para el extractor.
    """
    paciente = obtener_paciente(sesion, paciente_id)

    # Bandera por la que se preguntó en el paso anterior, si la hubo. Es la
    # última de `banderas_preguntadas`, y sirve para ligar la respuesta del
    # paciente a la bandera correcta.
    bandera_pendiente: Optional[str] = None

    # --- Caso nuevo o continuación de uno parcial --------------------------
    if caso_id is not None:
        caso = sesion.get(Caso, caso_id)
        if caso is None or caso.paciente_id != paciente_id:
            raise CasoNoEncontrado(
                f"No existe el caso {caso_id} para el paciente {paciente_id}."
            )
        estado = _reconstruir_estado(caso, paciente.edad)
        if caso.pregunta_pendiente and estado.preguntas_hechas:
            bandera_pendiente = estado.preguntas_hechas[-1]
        caso.texto_sintomas_original = (
            f"{caso.texto_sintomas_original}\n{texto_sintomas}"
        )
    else:
        caso = Caso(
            paciente_id=paciente.id,
            texto_sintomas_original=texto_sintomas,
            estado="parcial",
        )
        estado = None

    # --- (a) Extracción SNNOOP10 del texto libre ---------------------------
    estado = intake_paciente.procesar_mensaje(
        texto_sintomas, paciente.edad, estado=estado
    )

    # Si el mensaje responde a una repregunta, se liga la respuesta a ESA
    # bandera. Sin este paso, un "sí" a "¿apareció de golpe?" no registraría
    # nada —`procesar_mensaje` extrae de relatos, no interpreta monosílabos— y
    # el caso se cerraría como si la bandera no estuviera presente.
    if bandera_pendiente:
        valor = intake_paciente.responder_pregunta(
            estado, bandera_pendiente, texto_sintomas
        )
        logger.info(
            "Respuesta a %r registrada como %r.", bandera_pendiente, valor
        )

    _volcar_campos(caso, estado.campos)

    # --- (b) ¿Falta información? El caso queda parcial ----------------------
    pregunta = intake_paciente.siguiente_pregunta(estado)
    if pregunta:
        caso.estado = "parcial"
        caso.pregunta_pendiente = pregunta
        # Se persiste el avance del cuestionario para que la próxima petición
        # continúe donde quedó en vez de reiniciar el contador.
        caso.banderas_preguntadas = ",".join(estado.preguntas_hechas)[:255]
        caso.n_red_flags = None      # no se clasifica con datos incompletos
        caso.nivel_riesgo = None
        sesion.add(caso)
        sesion.commit()
        sesion.refresh(caso)
        logger.info(
            "Caso %s: pregunta %d de %d.",
            caso.id, len(estado.preguntas_hechas), intake_paciente.TOTAL_PREGUNTAS,
        )
        return ResultadoTriageServicio(
            caso=caso,
            pregunta=pregunta,
            pregunta_numero=len(estado.preguntas_hechas),
            campos_no_evaluados=dict(intake_paciente.CAMPOS_NO_INTERROGABLES),
        )

    # --- (c) Cierre del triage con dataset_a.clasificar_riesgo -------------
    resultado = intake_paciente.finalizar_triage(
        estado, clasificador=dataset_a.clasificar_riesgo
    )
    _volcar_campos(caso, resultado.campos)
    caso.n_red_flags = resultado.n_red_flags
    caso.nivel_riesgo = resultado.nivel_riesgo   # INTERNO: nunca va al paciente
    caso.pregunta_pendiente = None
    caso.banderas_preguntadas = ",".join(estado.preguntas_hechas)[:255]
    # Marca del esquema original: quedaron banderas interrogables sin reportar
    # (el paciente respondió "no sé" o no llegó a contestarlas). No incluye
    # `papiledema`, que por diseño nunca se interroga.
    caso.confianza_baja = bool(resultado.campos_sin_reportar)
    caso.estado = "recibido"
    sesion.add(caso)
    sesion.commit()
    sesion.refresh(caso)

    if resultado.campos_sin_reportar:
        logger.warning(
            "Caso %s cerrado con %d bandera(s) sin reportar, guardadas como "
            "NULL: %s. El nivel puede subestimar el riesgo.",
            caso.id,
            len(resultado.campos_sin_reportar),
            ", ".join(resultado.campos_sin_reportar),
        )

    salida = ResultadoTriageServicio(
        caso=caso,
        completado=True,
        campos_sin_informacion=list(resultado.campos_sin_reportar),
        campos_no_evaluados=dict(resultado.campos_no_evaluados),
    )

    # --- (d) Notificación por Zavu ------------------------------------------
    if caso.nivel_riesgo not in NIVELES_QUE_NOTIFICAN:
        return salida

    # Mientras el dataset hospitalario esté vacío esto devuelve [], y el
    # mensaje lo dice con honestidad. Cuando Firecrawl termine, empieza a
    # devolver filas y no hay que cambiar nada más.
    # Sin departamento no se puede filtrar por zona; se notifica igual, con el
    # aviso honesto de que la información de disponibilidad todavía no está.
    opciones = (
        buscar_opciones(
            sesion,
            departamento=paciente.departamento,
            solo_neurocirugia=True,
        )
        if paciente.departamento
        else []
    )

    aviso = notificar_paciente(
        paciente=paciente,
        caso=caso,
        opciones_hospital=opciones,
        cliente=cliente_zavu,
    )
    caso.estado = aviso.estado_sugerido
    caso.detalle_notificacion = aviso.detalle
    sesion.add(caso)
    sesion.commit()
    sesion.refresh(caso)

    salida.notificado = aviso.enviado
    salida.mensaje_enviado = aviso.mensaje
    return salida
