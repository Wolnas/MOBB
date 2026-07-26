# -*- coding: utf-8 -*-
"""Modelos SQLAlchemy de Mob, mapeados a la base `mob` real.

⚠️  LOS NOMBRES DE COLUMNA SON LOS DE LA BASE, NO AL REVÉS.
    Este módulo se alineó con el esquema que ya existía en MySQL (verificado
    con DESCRIBE el 2026-07-26), más la migración
    `mob_mysql/migracion_001_registro.sql`. Ojo con los nombres que NO son los
    obvios: `casos.texto_sintomas_original` (no `texto_sintomas`) y
    `casos.fecha` / `pacientes.fecha_registro` (no `creado_en`).

Contexto clínico
----------------
Las diez columnas booleanas de `casos` reproducen el mnemónico SNNOOP10:

    Do TP, Remmers A, Schytz HW, et al. "Red and orange flags for secondary
    headaches in clinical practice: SNNOOP10 list."
    Neurology. 2019;92(3):134-144. doi:10.1212/WNL.0000000000006697

Este sistema CLASIFICA RIESGO PARA PRIORIZAR DERIVACIÓN. NUNCA DIAGNOSTICA.
`nivel_riesgo` es un campo INTERNO: lo consumen el equipo médico y el
dashboard. El paciente jamás recibe esta terminología (ver mob/notificaciones.py).
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    LargeBinary,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.mysql import LONGBLOB, TINYINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from mob.db import Base

# Las diez banderas son TINYINT(1) en MySQL (ver init.sql). `Boolean` compila
# exactamente a eso en MySQL, y además permite montar los modelos sobre SQLite
# en los tests, donde el tipo TINYINT del dialecto MySQL no se puede renderizar.
_BOOLEANO = Boolean().with_variant(TINYINT(1), "mysql")
_TINYINT = SmallInteger().with_variant(TINYINT, "mysql")
#: El estudio se guarda tal cual lo subió el médico, sin recomprimir. En MySQL
#: eso es LONGBLOB; en SQLite (tests) alcanza con BLOB.
_BINARIO_GRANDE = LargeBinary().with_variant(LONGBLOB, "mysql")

#: Estados del ciclo de vida de un caso. Coincide con el ENUM real de la base.
#: 'derivado' venía del esquema original del equipo y se conserva.
ESTADOS_CASO = (
    "parcial", "recibido", "notificado", "derivado", "error_notificacion",
)

#: Niveles de riesgo internos. Coincide con `dataset_a.NIVELES_RIESGO`.
NIVELES_RIESGO = ("bajo", "seguimiento", "urgente")


class Paciente(Base):
    """Persona registrada en Mob (tabla `pacientes`)."""

    __tablename__ = "pacientes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nombre: Mapped[str] = mapped_column(String(150), nullable=False)
    apellido: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    #: Carnet de identidad: identificador con el que se asocia al paciente.
    #: ⚠️  DATO PERSONAL SENSIBLE. No loguearlo ni exportarlo a datos de prueba.
    carnet: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    edad: Mapped[int] = mapped_column(Integer, nullable=False)
    #: OBLIGATORIO y ÚNICO. Normalizado a +591XXXXXXXX (mob/validaciones.py).
    #: Es la CLAVE DE ASOCIACIÓN ENTRE CANALES: identifica a la misma persona
    #: en el formulario web y en Telegram. El `chat_id` de Telegram no sirve
    #: para eso — es propio de un chat y de un dispositivo.
    telefono: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    #: Hash PBKDF2 para inicio de sesión web. NULL = solo canal bot / legado.
    clave_hash: Mapped[Optional[str]] = mapped_column(String(255))
    #: OPCIONAL. Sin él no se pueden filtrar hospitales de su zona.
    departamento: Mapped[Optional[str]] = mapped_column(String(50))
    fecha_registro: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    casos: Mapped[List["Caso"]] = relationship(
        back_populates="paciente",
        cascade="all, delete-orphan",
        order_by="Caso.fecha.desc()",
    )
    visitas: Mapped[List["Visita"]] = relationship(
        back_populates="paciente",
        cascade="all, delete-orphan",
        order_by="Visita.creado_en.desc()",
    )
    citas: Mapped[List["Cita"]] = relationship(
        back_populates="paciente",
        cascade="all, delete-orphan",
        order_by="Cita.creado_en.desc()",
    )

    def __repr__(self) -> str:
        """Repr sin nombre ni carnet: no filtra datos personales a los logs."""
        return f"<Paciente id={self.id}>"


class Caso(Base):
    """Episodio de cefalea evaluado con SNNOOP10 (tabla `casos`).

    Las diez banderas son `Optional[bool]` a propósito: mientras el caso está
    en estado 'parcial', NULL significa "todavía no se sabe", distinto de
    False ("se preguntó y no está presente"). `n_red_flags` y `nivel_riesgo`
    permanecen NULL hasta que el intake se cierra.
    """

    __tablename__ = "casos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paciente_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("pacientes.id", ondelete="CASCADE"), nullable=False
    )
    #: OJO: la columna real se llama `texto_sintomas_original`.
    texto_sintomas_original: Mapped[str] = mapped_column(Text, nullable=False)

    # --- Banderas rojas SNNOOP10 (Do et al., Neurology 2019) ----------------
    sintomas_sistemicos: Mapped[Optional[bool]] = mapped_column(_BOOLEANO)
    antecedente_neoplasia: Mapped[Optional[bool]] = mapped_column(_BOOLEANO)
    deficit_neurologico: Mapped[Optional[bool]] = mapped_column(_BOOLEANO)
    inicio_subito: Mapped[Optional[bool]] = mapped_column(_BOOLEANO)
    edad_inicio_atipica: Mapped[Optional[bool]] = mapped_column(_BOOLEANO)
    cambio_patron: Mapped[Optional[bool]] = mapped_column(_BOOLEANO)
    precipitado_valsalva: Mapped[Optional[bool]] = mapped_column(_BOOLEANO)
    dolor_posicional: Mapped[Optional[bool]] = mapped_column(_BOOLEANO)
    papiledema: Mapped[Optional[bool]] = mapped_column(_BOOLEANO)
    progresivo_atipico: Mapped[Optional[bool]] = mapped_column(_BOOLEANO)

    # --- Derivados del triage (NULL mientras el caso está 'parcial') --------
    n_red_flags: Mapped[Optional[int]] = mapped_column(Integer)
    #: INTERNO. Nunca se expone al paciente en el texto de la notificación.
    nivel_riesgo: Mapped[Optional[str]] = mapped_column(
        Enum(*NIVELES_RIESGO, name="nivel_riesgo_enum")
    )

    # --- Estado del flujo ---------------------------------------------------
    estado: Mapped[str] = mapped_column(
        Enum(*ESTADOS_CASO, name="estado_caso_enum"),
        nullable=False,
        default="parcial",
        server_default="parcial",
    )
    pregunta_pendiente: Mapped[Optional[str]] = mapped_column(Text)
    #: Banderas ya repreguntadas, separadas por comas. Persistirlo es necesario
    #: porque cada petición HTTP reconstruye el estado del intake desde cero;
    #: sin esto un caso parcial repreguntaría indefinidamente.
    banderas_preguntadas: Mapped[Optional[str]] = mapped_column(String(255))
    detalle_notificacion: Mapped[Optional[str]] = mapped_column(String(255))

    #: Marca del esquema original del equipo: la extracción no fue concluyente.
    #: Se activa cuando el triage se cierra con banderas sin información.
    confianza_baja: Mapped[bool] = mapped_column(
        _BOOLEANO, nullable=False, default=False, server_default="0"
    )

    #: OJO: la columna real se llama `fecha`, no `creado_en`.
    fecha: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    paciente: Mapped[Paciente] = relationship(back_populates="casos")

    def __repr__(self) -> str:
        return (
            f"<Caso id={self.id} paciente_id={self.paciente_id} "
            f"estado={self.estado!r} n_red_flags={self.n_red_flags}>"
        )


#: Estados por los que pasa una conversación de mensajería.
#: El teléfono se pide PRIMERO: si ya existe en `pacientes`, se asocia a esa
#: persona y se saltan nombre, apellido, carnet y edad.
ESTADOS_CONVERSACION = (
    "esperando_telefono",
    "esperando_nombre",
    "esperando_apellido",
    "esperando_carnet",
    "esperando_edad",
    "esperando_sintomas",
    "en_preguntas",
    "finalizada",
)

#: Canales de mensajería soportados.
CANALES = ("telegram", "whatsapp", "otro")


class Conversacion(Base):
    """Estado de un intercambio por un canal de mensajería (tabla `conversaciones`).

    ⚠️  `canal_id` NO IDENTIFICA A LA PERSONA. Es el identificador del chat
        (el `chat_id` de Telegram) y sirve sólo para saber a dónde responder.
        Quien identifica al paciente en todo el sistema es `pacientes.telefono`:
        una misma persona puede escribir desde otro Telegram, y seguiría siendo
        el mismo paciente si da el mismo número.

    `paciente_id` queda en NULL hasta que la conversación captura un teléfono y
    se resuelve a un paciente, sea uno existente o uno nuevo.
    """

    __tablename__ = "conversaciones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    canal: Mapped[str] = mapped_column(
        Enum(*CANALES, name="canal_enum"), nullable=False, default="telegram"
    )
    #: chat_id de Telegram. A dónde responder, no quién es.
    canal_id: Mapped[str] = mapped_column(String(64), nullable=False)
    paciente_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("pacientes.id", ondelete="SET NULL")
    )
    caso_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("casos.id", ondelete="SET NULL")
    )
    estado: Mapped[str] = mapped_column(
        Enum(*ESTADOS_CONVERSACION, name="estado_conversacion_enum"),
        nullable=False,
        default="esperando_telefono",
        server_default="esperando_telefono",
    )
    #: Datos de registro acumulados hasta poder crear el paciente.
    datos_parciales: Mapped[Optional[dict]] = mapped_column(JSON)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    __table_args__ = (
        UniqueConstraint("canal", "canal_id", name="uq_conversaciones_canal"),
    )

    def __repr__(self) -> str:
        """Repr sin canal_id ni datos parciales: no filtra identificadores."""
        return (
            f"<Conversacion id={self.id} canal={self.canal!r} "
            f"estado={self.estado!r} paciente_id={self.paciente_id}>"
        )


class CapacidadHospitalaria(Base):
    """Disponibilidad hospitalaria (tabla `capacidad_hospitalaria`)."""

    __tablename__ = "capacidad_hospitalaria"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nombre_hospital: Mapped[str] = mapped_column(String(160), nullable=False)
    departamento: Mapped[str] = mapped_column(String(60), nullable=False)
    ciudad: Mapped[Optional[str]] = mapped_column(String(80))
    tipo_gestion: Mapped[Optional[str]] = mapped_column(String(20))
    especialidad: Mapped[str] = mapped_column(String(120), nullable=False)
    direccion: Mapped[Optional[str]] = mapped_column(String(200))
    telefono: Mapped[Optional[str]] = mapped_column(String(60))
    sitio_web: Mapped[Optional[str]] = mapped_column(String(255))
    #: Rangos horarios publicados por la fuente ("08:00-12:00, 14:00-18:00").
    horario_atencion: Mapped[Optional[str]] = mapped_column(String(120))
    #: True si el establecimiento reporta neurocirugía (filtro de derivación).
    neurocirugia: Mapped[bool] = mapped_column(
        _BOOLEANO, nullable=False, default=False, server_default="0"
    )
    #: True sólo si la fuente lo dice explícitamente. False = marcado para la
    #: demo y pendiente de confirmación clínica.
    neurocirugia_verificada: Mapped[bool] = mapped_column(
        _BOOLEANO, nullable=False, default=False, server_default="0"
    )
    tiempo_espera_estimado: Mapped[str] = mapped_column(String(80), nullable=False)
    fuente: Mapped[str] = mapped_column(String(255), nullable=False)
    verificado_en: Mapped[Optional[datetime]] = mapped_column(DateTime)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    def __repr__(self) -> str:
        return (
            f"<CapacidadHospitalaria {self.nombre_hospital!r} "
            f"({self.departamento!r})>"
        )


class MedicoDemo(Base):
    """Médico de prueba para el orquestador de visitas (demo)."""

    __tablename__ = "medicos_demo"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    codigo: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    nombre: Mapped[str] = mapped_column(String(150), nullable=False)
    hospital_nombre: Mapped[str] = mapped_column(String(160), nullable=False)
    departamento: Mapped[str] = mapped_column(String(60), nullable=False)
    activo: Mapped[bool] = mapped_column(
        _BOOLEANO, nullable=False, default=True, server_default="1"
    )


RESULTADOS_VISITA = ("pendiente", "validada", "rechazada")


class Visita(Base):
    """Visita reportada por el paciente; el orquestador valida el código."""

    __tablename__ = "visitas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paciente_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("pacientes.id", ondelete="CASCADE"), nullable=False
    )
    caso_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("casos.id", ondelete="SET NULL")
    )
    hospital_nombre: Mapped[str] = mapped_column(String(160), nullable=False)
    doctor_codigo: Mapped[str] = mapped_column(String(32), nullable=False)
    doctor_nombre: Mapped[Optional[str]] = mapped_column(String(150))
    resultado: Mapped[str] = mapped_column(
        Enum(*RESULTADOS_VISITA, name="resultado_visita_enum"),
        nullable=False,
        default="pendiente",
    )
    detalle: Mapped[Optional[str]] = mapped_column(String(255))
    creado_en: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    paciente: Mapped[Paciente] = relationship(back_populates="visitas")


ESTADOS_CITA = ("propuesta", "confirmada", "cancelada")


class Cita(Base):
    """Cita agendada tras elegir hospital.

    Requiere DOS confirmaciones para quedar en firme: la del paciente y la del
    hospital (el médico, desde su panel). Mientras falte una, sigue en
    'propuesta' y el paciente ve que el hospital todavía no respondió.
    """

    __tablename__ = "citas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paciente_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("pacientes.id", ondelete="CASCADE"), nullable=False
    )
    caso_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("casos.id", ondelete="SET NULL")
    )
    hospital_nombre: Mapped[str] = mapped_column(String(160), nullable=False)
    doctor_codigo: Mapped[str] = mapped_column(String(32), nullable=False)
    doctor_nombre: Mapped[str] = mapped_column(String(150), nullable=False)
    #: Se emite cuando el hospital confirma. El médico se lo entrega al
    #: paciente en la consulta y es lo que después prueba la asistencia.
    codigo_asistencia: Mapped[Optional[str]] = mapped_column(String(12))
    #: Id en la base `mob_medicos`: el médico que confirmó. Sin ForeignKey
    #: porque vive en otra base.
    medico_id: Mapped[Optional[int]] = mapped_column(Integer)
    fecha_hora: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    #: Se define más adelante; None = todavía no informado por el hospital.
    precio: Mapped[Optional[float]] = mapped_column(Numeric(10, 2))
    moneda: Mapped[str] = mapped_column(String(8), nullable=False, default="BOB")
    confirmada_paciente: Mapped[bool] = mapped_column(
        _BOOLEANO, nullable=False, default=False, server_default="0"
    )
    confirmada_medico: Mapped[bool] = mapped_column(
        _BOOLEANO, nullable=False, default=False, server_default="0"
    )
    estado: Mapped[str] = mapped_column(
        Enum(*ESTADOS_CITA, name="estado_cita_enum"),
        nullable=False,
        default="propuesta",
    )
    creado_en: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    paciente: Mapped[Paciente] = relationship(back_populates="citas")


INDICACIONES_ESTUDIO = ("resonancia", "tomografia", "ninguno")
ESTADOS_EVALUACION = ("abierta", "espera_estudio", "cerrada")


class Evaluacion(Base):
    """Impresión del médico sobre el caso y, si corresponde, la derivación.

    Es el eslabón entre la consulta y la imagen: el médico deja acá qué
    sospecha y qué estudio pide, y el estudio que se sube después cuelga de
    esta fila. El paciente nunca ve este texto.
    """

    __tablename__ = "evaluaciones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paciente_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("pacientes.id", ondelete="CASCADE"), nullable=False
    )
    caso_id: Mapped[Optional[int]] = mapped_column(Integer)
    #: Id en la base `mob_medicos`; bases separadas, por eso sin ForeignKey.
    medico_id: Mapped[int] = mapped_column(Integer, nullable=False)
    hospital_nombre: Mapped[str] = mapped_column(String(160), nullable=False)
    diagnostico_presuntivo: Mapped[str] = mapped_column(String(200), nullable=False)
    indicacion: Mapped[str] = mapped_column(
        Enum(*INDICACIONES_ESTUDIO, name="indicacion_evaluacion_enum"),
        nullable=False,
        default="ninguno",
    )
    notas: Mapped[Optional[str]] = mapped_column(Text)
    estado: Mapped[str] = mapped_column(
        Enum(*ESTADOS_EVALUACION, name="estado_evaluacion_enum"),
        nullable=False,
        default="abierta",
    )
    creado_en: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


MODALIDADES_ESTUDIO = ("resonancia", "tomografia", "otro")
ESTADOS_ESTUDIO = ("pendiente", "procesando", "listo", "error")


class Estudio(Base):
    """Imagen que sube el médico, guardada sin recomprimir.

    El archivo va tal cual llegó: la red necesita el detalle original y una
    recompresión con pérdida cambiaría lo que ve el modelo (y lo que ve el
    médico). El escalado a 224×224 que exige la red ocurre en memoria, en el
    momento de inferir, nunca sobre lo almacenado.
    """

    __tablename__ = "estudios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paciente_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("pacientes.id", ondelete="CASCADE"), nullable=False
    )
    caso_id: Mapped[Optional[int]] = mapped_column(Integer)
    #: Evaluación que pidió este estudio, si vino de una derivación.
    evaluacion_id: Mapped[Optional[int]] = mapped_column(Integer)
    #: Id en la base `mob_medicos`; bases separadas, por eso sin ForeignKey.
    medico_id: Mapped[Optional[int]] = mapped_column(Integer)
    modalidad: Mapped[str] = mapped_column(
        Enum(*MODALIDADES_ESTUDIO, name="modalidad_estudio_enum"),
        nullable=False,
        default="otro",
    )
    region: Mapped[str] = mapped_column(String(60), nullable=False, default="cerebro")
    nombre_archivo: Mapped[str] = mapped_column(String(255), nullable=False)
    tipo_mime: Mapped[str] = mapped_column(String(80), nullable=False)
    tamano_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    ancho_px: Mapped[Optional[int]] = mapped_column(Integer)
    alto_px: Mapped[Optional[int]] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    contenido: Mapped[bytes] = mapped_column(_BINARIO_GRANDE, nullable=False)
    estado: Mapped[str] = mapped_column(
        Enum(*ESTADOS_ESTUDIO, name="estado_estudio_enum"),
        nullable=False,
        default="pendiente",
    )
    detalle_error: Mapped[Optional[str]] = mapped_column(String(255))
    subido_en: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    lecturas_ia: Mapped[List["LecturaIA"]] = relationship(
        back_populates="estudio",
        cascade="all, delete-orphan",
        order_by="LecturaIA.creado_en.desc()",
    )
    lecturas_medico: Mapped[List["LecturaMedico"]] = relationship(
        back_populates="estudio", cascade="all, delete-orphan"
    )


PRIORIDADES_LECTURA = ("sin_hallazgo", "revisar", "prioritario", "indeterminado")


class LecturaIA(Base):
    """Salida de una corrida del modelo sobre un estudio.

    Una fila por corrida, no una por estudio: al cambiar de versión el modelo se
    vuelve a leer el mismo estudio y hay que poder comparar, no pisar.
    """

    __tablename__ = "lecturas_ia"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    estudio_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("estudios.id", ondelete="CASCADE"), nullable=False
    )
    modelo_nombre: Mapped[str] = mapped_column(String(80), nullable=False)
    modelo_version: Mapped[str] = mapped_column(String(40), nullable=False)
    modelo_hash: Mapped[Optional[str]] = mapped_column(String(64))
    clase_predicha: Mapped[str] = mapped_column(String(40), nullable=False)
    confianza: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False)
    probabilidades: Mapped[dict] = mapped_column(JSON, nullable=False)
    #: Señal de prioridad para el médico. NO es un diagnóstico.
    prioridad: Mapped[str] = mapped_column(
        Enum(*PRIORIDADES_LECTURA, name="prioridad_lectura_enum"),
        nullable=False,
        default="indeterminado",
    )
    dentro_de_dominio: Mapped[bool] = mapped_column(
        _BOOLEANO, nullable=False, default=True, server_default="1"
    )
    aviso: Mapped[Optional[str]] = mapped_column(String(255))
    latencia_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    estudio: Mapped[Estudio] = relationship(back_populates="lecturas_ia")


VEREDICTOS_MEDICO = ("concuerda", "no_concuerda", "no_concluyente")


class LecturaMedico(Base):
    """Lo que dice el médico frente a la sugerencia de la red.

    Es la lectura que vale. Además deja el registro de aciertos y desaciertos
    del modelo, que es lo que después permite medirlo con datos propios.
    """

    __tablename__ = "lecturas_medico"
    __table_args__ = (UniqueConstraint("estudio_id", "medico_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    estudio_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("estudios.id", ondelete="CASCADE"), nullable=False
    )
    medico_id: Mapped[int] = mapped_column(Integer, nullable=False)
    veredicto: Mapped[str] = mapped_column(
        Enum(*VEREDICTOS_MEDICO, name="veredicto_medico_enum"),
        nullable=False,
        default="no_concluyente",
    )
    hallazgo: Mapped[Optional[str]] = mapped_column(String(120))
    notas: Mapped[Optional[str]] = mapped_column(Text)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    estudio: Mapped[Estudio] = relationship(back_populates="lecturas_medico")
