# -*- coding: utf-8 -*-
"""
Flujo de registro y triage por canales de mensajería (Telegram).

===============================================================================
  EL TELÉFONO ES LA CLAVE, NO EL CHAT
===============================================================================
  Telegram, a diferencia de WhatsApp, NO expone el número del remitente: sólo
  entrega un `chat_id`. Ese identificador sirve para responder al chat correcto
  y para nada más — es propio de una cuenta y un dispositivo, y la misma
  persona puede escribir desde otro.

  Por eso el teléfono se PIDE EXPLÍCITAMENTE y es lo que identifica al paciente
  en todo el sistema, en los dos canales.

  ORDEN DEL CUESTIONARIO DE REGISTRO
      El teléfono se pregunta PRIMERO, antes que nombre, apellido, carnet y
      edad. No es un capricho de orden: si el número ya existe en `pacientes`
      —porque la persona se registró por el formulario web— se asocia la
      conversación a ese paciente y se saltan los otros cuatro datos. Pidiendo
      el teléfono al final, esos datos ya se habrían pedido y no habría nada
      que saltar; además, habría que decidir qué hacer si contradicen a los ya
      guardados.

  Máquina de estados::

      esperando_telefono
         │ teléfono ya existe en `pacientes`  ─────────────┐
         │ teléfono nuevo                                  │
         ▼                                                 │
      esperando_nombre → esperando_apellido                │
         → esperando_carnet → esperando_edad               │
         → (se crea el paciente)                           │
         ▼                                                 ▼
      esperando_sintomas → en_preguntas → finalizada

  Cada estado valida su entrada y, si es inválida, REPREGUNTA SIN AVANZAR.

⚠️  Este sistema clasifica riesgo para PRIORIZAR DERIVACIÓN. NO diagnostica.
    El paciente nunca recibe terminología de clasificación: el texto final lo
    compone `mob.notificaciones`.

Fuente clínica de las preguntas: Do TP, Remmers A, Schytz HW, et al. "Red and
orange flags for secondary headaches in clinical practice: SNNOOP10 list."
Neurology. 2019;92(3):134-144. doi:10.1212/WNL.0000000000006697
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

import intake_paciente
from mob.models import Conversacion, Paciente
from mob.triage_service import ejecutar_triage
from mob.validaciones import (
    CarnetInvalido,
    TelefonoInvalido,
    normalizar_carnet,
    normalizar_telefono,
)

logger = logging.getLogger(__name__)

__all__ = ["RespuestaConversacion", "procesar_mensaje_entrante"]

#: Edad admitida, coherente con `pacientes.edad` y con `dataset_a`.
EDAD_MINIMA = 0
EDAD_MAXIMA = 120


# -----------------------------------------------------------------------------
# Textos. Tono profesional y calmo, igual que el resto del sistema.
# -----------------------------------------------------------------------------

_BIENVENIDA = (
    "Hola. Soy Mob, un asistente que te ayuda a decidir dónde y cuándo "
    "consultar por un dolor de cabeza. No doy diagnósticos.\n\n"
    "Para empezar, ¿cuál es tu número de teléfono? "
    "(por ejemplo 71234567 o +59171234567)"
)

_TELEFONO_INVALIDO = (
    "No pude leer ese número. Escribilo con 8 dígitos, o con el prefijo: "
    "71234567 o +59171234567."
)

_PREGUNTAS_REGISTRO = {
    "esperando_nombre": "Gracias. ¿Cuál es tu nombre?",
    "esperando_apellido": "¿Y tu apellido?",
    "esperando_carnet": "¿Cuál es tu número de carnet de identidad?",
    "esperando_edad": "¿Cuántos años tenés?",
}

_REINTENTOS = {
    "esperando_nombre": "Necesito tu nombre para continuar (al menos 2 letras).",
    "esperando_apellido": "Necesito tu apellido para continuar (al menos 2 letras).",
    "esperando_carnet": (
        "Ese carnet no parece válido. Escribilo con entre 4 y 15 caracteres, "
        "por ejemplo 1234567 o 1234567 SC."
    ),
    "esperando_edad": (
        f"Necesito tu edad en años, un número entre {EDAD_MINIMA} y {EDAD_MAXIMA}."
    ),
}

_PEDIR_SINTOMAS = (
    "Contame con tus palabras cómo es tu dolor de cabeza: cuándo empezó, cómo "
    "apareció, y si notaste algo más junto con el dolor."
)

_BIENVENIDA_CONOCIDO = (
    "Hola de nuevo, {nombre}. Ya te tengo registrado, así que vamos directo a "
    "las preguntas.\n\n" + _PEDIR_SINTOMAS
)

_INSTRUCCION_SI_NO = "Respondé Sí, No, o No sé."

_FINALIZADA = (
    "Ya completaste una evaluación. Si querés empezar otra, escribí *nueva*."
)


@dataclass
class RespuestaConversacion:
    """Lo que hay que responderle al chat.

    Attributes:
        texto: Mensaje a enviar. `None` si no corresponde responder.
        canal_id: Chat al que responder (el `chat_id` de Telegram).
        estado: Estado en el que quedó la conversación, para trazas.
        paciente_id: Paciente asociado, si ya se resolvió.
        caso_id: Caso de triage en curso, si ya se abrió.
    """

    texto: Optional[str]
    canal_id: str
    estado: str
    paciente_id: Optional[int] = None
    caso_id: Optional[int] = None


def _obtener_o_crear_conversacion(
    sesion: Session, canal: str, canal_id: str
) -> Conversacion:
    """Recupera la conversación de un chat, o abre una nueva."""
    conversacion = sesion.execute(
        select(Conversacion).where(
            Conversacion.canal == canal, Conversacion.canal_id == canal_id
        )
    ).scalar_one_or_none()

    if conversacion is None:
        conversacion = Conversacion(
            canal=canal,
            canal_id=canal_id,
            estado="esperando_telefono",
            datos_parciales={},
        )
        sesion.add(conversacion)
        sesion.commit()
        sesion.refresh(conversacion)
        logger.info("Conversación nueva abierta (canal=%s).", canal)
    return conversacion


def _guardar(sesion: Session, conversacion: Conversacion, **campos: Any) -> None:
    """Aplica cambios a la conversación y los persiste."""
    for clave, valor in campos.items():
        setattr(conversacion, clave, valor)
    sesion.add(conversacion)
    sesion.commit()
    sesion.refresh(conversacion)


def _datos(conversacion: Conversacion) -> Dict[str, Any]:
    """Devuelve los datos parciales como diccionario mutable."""
    return dict(conversacion.datos_parciales or {})


def _paso_telefono(
    sesion: Session, conversacion: Conversacion, texto: str
) -> RespuestaConversacion:
    """Valida el teléfono y resuelve a qué paciente corresponde.

    Es el paso que hace la ASOCIACIÓN ENTRE CANALES: si el número ya está en
    `pacientes`, la conversación se ata a esa persona y el registro se saltea
    entero. Si no, arranca el registro por Telegram.
    """
    try:
        telefono = normalizar_telefono(texto)
    except TelefonoInvalido:
        # Estado sin cambios: se repregunta lo mismo.
        return RespuestaConversacion(
            _TELEFONO_INVALIDO, conversacion.canal_id, conversacion.estado
        )

    existente = sesion.execute(
        select(Paciente).where(Paciente.telefono == telefono)
    ).scalar_one_or_none()

    if existente is not None:
        # Ya registrado (probablemente por el formulario web): no se pide de
        # nuevo nombre, apellido, carnet ni edad, y NO se crea un duplicado.
        _guardar(
            sesion,
            conversacion,
            paciente_id=existente.id,
            estado="esperando_sintomas",
            datos_parciales={"telefono": telefono, "saludado": True},
        )
        logger.info(
            "Teléfono ya registrado: la conversación se asocia al paciente "
            "id=%s sin volver a pedir sus datos.", existente.id
        )
        return RespuestaConversacion(
            _BIENVENIDA_CONOCIDO.format(nombre=existente.nombre),
            conversacion.canal_id,
            "esperando_sintomas",
            paciente_id=existente.id,
        )

    datos = _datos(conversacion)
    datos["telefono"] = telefono
    _guardar(
        sesion, conversacion, estado="esperando_nombre", datos_parciales=datos
    )
    return RespuestaConversacion(
        _PREGUNTAS_REGISTRO["esperando_nombre"],
        conversacion.canal_id,
        "esperando_nombre",
    )


def _paso_registro(
    sesion: Session, conversacion: Conversacion, texto: str
) -> RespuestaConversacion:
    """Captura nombre, apellido, carnet y edad, uno por mensaje.

    Ante una entrada inválida REPREGUNTA SIN AVANZAR de estado, para no guardar
    un dato que después identifica a una persona real.
    """
    estado = conversacion.estado
    datos = _datos(conversacion)
    limpio = " ".join(texto.split())

    if estado in ("esperando_nombre", "esperando_apellido"):
        if len(limpio) < 2:
            return RespuestaConversacion(
                _REINTENTOS[estado], conversacion.canal_id, estado
            )
        datos["nombre" if estado == "esperando_nombre" else "apellido"] = limpio
        siguiente = (
            "esperando_apellido"
            if estado == "esperando_nombre"
            else "esperando_carnet"
        )

    elif estado == "esperando_carnet":
        try:
            datos["carnet"] = normalizar_carnet(limpio)
        except CarnetInvalido:
            return RespuestaConversacion(
                _REINTENTOS[estado], conversacion.canal_id, estado
            )
        siguiente = "esperando_edad"

    elif estado == "esperando_edad":
        digitos = "".join(c for c in limpio if c.isdigit())
        if not digitos or not EDAD_MINIMA <= int(digitos) <= EDAD_MAXIMA:
            return RespuestaConversacion(
                _REINTENTOS[estado], conversacion.canal_id, estado
            )
        datos["edad"] = int(digitos)
        siguiente = "esperando_sintomas"

    else:  # pragma: no cover - estado no contemplado
        raise ValueError(f"Estado de registro desconocido: {estado!r}")

    # Con la edad se completa el registro: se crea el paciente.
    if siguiente == "esperando_sintomas":
        paciente = Paciente(
            nombre=datos["nombre"],
            apellido=datos["apellido"],
            carnet=datos["carnet"],
            edad=datos["edad"],
            telefono=datos["telefono"],
        )
        sesion.add(paciente)
        try:
            sesion.commit()
        except Exception:
            sesion.rollback()
            # Carrera o carnet ya usado por otra persona: se reintenta la
            # asociación por teléfono, que es la clave de identidad.
            paciente = sesion.execute(
                select(Paciente).where(Paciente.telefono == datos["telefono"])
            ).scalar_one_or_none()
            if paciente is None:
                logger.exception("No se pudo crear el paciente desde Telegram.")
                return RespuestaConversacion(
                    "Hubo un problema al guardar tus datos. ¿Podés escribir de "
                    "nuevo tu número de carnet?",
                    conversacion.canal_id,
                    "esperando_carnet",
                )
        sesion.refresh(paciente)
        _guardar(
            sesion,
            conversacion,
            paciente_id=paciente.id,
            estado="esperando_sintomas",
            datos_parciales=datos,
        )
        logger.info("Paciente creado desde Telegram (id=%s).", paciente.id)
        return RespuestaConversacion(
            _PEDIR_SINTOMAS,
            conversacion.canal_id,
            "esperando_sintomas",
            paciente_id=paciente.id,
        )

    _guardar(sesion, conversacion, estado=siguiente, datos_parciales=datos)
    return RespuestaConversacion(
        _PREGUNTAS_REGISTRO[siguiente], conversacion.canal_id, siguiente
    )


def _paso_triage(
    sesion: Session, conversacion: Conversacion, texto: str
) -> RespuestaConversacion:
    """Delega en `ejecutar_triage`: el mismo motor que usa el formulario web.

    No hay una segunda implementación del cuestionario para Telegram. Duplicar
    la lógica clínica sería la forma más rápida de que los dos canales
    empiecen a clasificar distinto.
    """
    resultado = ejecutar_triage(
        sesion=sesion,
        paciente_id=conversacion.paciente_id,
        texto_sintomas=texto,
        caso_id=conversacion.caso_id,
    )

    if resultado.pregunta:
        _guardar(
            sesion,
            conversacion,
            estado="en_preguntas",
            caso_id=resultado.caso.id,
        )
        numero = resultado.pregunta_numero or 0
        total = resultado.preguntas_totales
        texto_respuesta = (
            f"Pregunta {numero} de {total}\n\n"
            f"{resultado.pregunta}\n\n{_INSTRUCCION_SI_NO}"
        )
        return RespuestaConversacion(
            texto_respuesta,
            conversacion.canal_id,
            "en_preguntas",
            paciente_id=conversacion.paciente_id,
            caso_id=resultado.caso.id,
        )

    # Triage cerrado. El mensaje final lo compuso `mob.notificaciones` y ya no
    # contiene terminología de clasificación; si no hubo envío por Zavu, se
    # entrega igual por el chat.
    _guardar(
        sesion, conversacion, estado="finalizada", caso_id=resultado.caso.id
    )
    mensaje = resultado.mensaje_enviado or (
        "Registramos tus respuestas. Si el dolor persiste o cambia, te "
        "recomendamos consultar con un profesional de la salud."
    )
    return RespuestaConversacion(
        mensaje,
        conversacion.canal_id,
        "finalizada",
        paciente_id=conversacion.paciente_id,
        caso_id=resultado.caso.id,
    )


def procesar_mensaje_entrante(
    sesion: Session,
    canal: str,
    canal_id: str,
    texto: str,
) -> RespuestaConversacion:
    """Procesa un mensaje entrante y devuelve qué responderle al chat.

    Args:
        sesion: Sesión de SQLAlchemy.
        canal: "telegram", "whatsapp" u "otro".
        canal_id: Identificador del chat (`chat_id`). NO identifica a la
            persona; sólo dice a dónde responder.
        texto: Texto del mensaje.

    Returns:
        `RespuestaConversacion` con el texto a enviar y el estado resultante.
    """
    texto = (texto or "").strip()
    conversacion = _obtener_o_crear_conversacion(sesion, canal, canal_id)

    if not texto:
        return RespuestaConversacion(None, canal_id, conversacion.estado)

    # Reinicio explícito: permite empezar de cero sin intervención manual.
    if texto.lower().strip("/*_ ") in ("nueva", "reiniciar", "start", "empezar"):
        _guardar(
            sesion,
            conversacion,
            estado="esperando_telefono",
            paciente_id=None,
            caso_id=None,
            datos_parciales={},
        )
        return RespuestaConversacion(
            _BIENVENIDA, canal_id, "esperando_telefono"
        )

    estado = conversacion.estado

    if estado == "esperando_telefono":
        datos = _datos(conversacion)
        # Primer contacto: se saluda y se pide el teléfono, sin interpretar el
        # "hola" inicial como si fuera un intento de número.
        #
        # Se marca que ya se saludó en lugar de adivinar si el texto "parece un
        # teléfono": con la heurística, un intento fallido como "12345" volvía a
        # disparar la bienvenida y la persona no se enteraba de que su número
        # era inválido — quedaba en un bucle sin explicación.
        if not datos.get("saludado") and not _parece_telefono(texto):
            datos["saludado"] = True
            _guardar(sesion, conversacion, datos_parciales=datos)
            return RespuestaConversacion(_BIENVENIDA, canal_id, estado)
        if not datos.get("saludado"):
            datos["saludado"] = True
            _guardar(sesion, conversacion, datos_parciales=datos)
        return _paso_telefono(sesion, conversacion, texto)

    if estado in _PREGUNTAS_REGISTRO:
        return _paso_registro(sesion, conversacion, texto)

    if estado in ("esperando_sintomas", "en_preguntas"):
        return _paso_triage(sesion, conversacion, texto)

    if estado == "finalizada":
        return RespuestaConversacion(_FINALIZADA, canal_id, estado)

    # Estado inesperado: se reinicia en vez de dejar la conversación colgada.
    logger.warning("Estado de conversación desconocido: %r; se reinicia.", estado)
    _guardar(sesion, conversacion, estado="esperando_telefono", datos_parciales={})
    return RespuestaConversacion(_BIENVENIDA, canal_id, "esperando_telefono")


def _parece_telefono(texto: str) -> bool:
    """True si el texto podría ser un teléfono (tiene al menos 8 dígitos)."""
    return sum(c.isdigit() for c in texto) >= 8
