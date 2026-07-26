# -*- coding: utf-8 -*-
"""Cálculo del avance médico del paciente (lenguaje de acción, sin riesgo)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from mob.models import Caso, Cita, Paciente, Visita

#: Pasos del recorrido que ve el paciente en su perfil.
PASOS_AVANCE = (
    {
        "id": "registro",
        "titulo": "Perfil creado",
        "descripcion": "Ya tenés tu cuenta en Mob.",
    },
    {
        "id": "cuestionario",
        "titulo": "Cuestionario",
        "descripcion": "Contanos cómo es tu dolor de cabeza.",
    },
    {
        "id": "hospitales",
        "titulo": "Elegir hospital",
        "descripcion": "Opciones con neurocirugía en tu zona.",
    },
    {
        "id": "cita",
        "titulo": "Cita agendada",
        "descripcion": "Vos y el hospital confirman el horario.",
    },
    {
        "id": "visita",
        "titulo": "Asistencia",
        "descripcion": "Confirmá que fuiste y con qué doctor.",
    },
    {
        "id": "evaluacion",
        "titulo": "Evaluación",
        "descripcion": "El equipo médico revisa tu caso.",
    },
)


def _caso_activo(sesion: Session, paciente_id: int) -> Optional[Caso]:
    return sesion.execute(
        select(Caso)
        .where(Caso.paciente_id == paciente_id)
        .order_by(Caso.fecha.desc(), Caso.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def _ultima_visita(sesion: Session, paciente_id: int) -> Optional[Visita]:
    return sesion.execute(
        select(Visita)
        .where(Visita.paciente_id == paciente_id)
        .order_by(Visita.creado_en.desc(), Visita.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def cita_activa(sesion: Session, paciente_id: int) -> Optional[Cita]:
    """Última cita no cancelada del paciente."""
    return sesion.execute(
        select(Cita)
        .where(Cita.paciente_id == paciente_id, Cita.estado != "cancelada")
        .order_by(Cita.creado_en.desc(), Cita.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def serializar_cita(
    cita: Optional[Cita], incluir_codigo: bool = False
) -> Optional[Dict[str, Any]]:
    """Serializa la cita.

    `incluir_codigo` sólo debe activarse en respuestas al médico: si el
    paciente pudiera leer el código de asistencia desde su perfil, podría
    confirmar la visita sin haber ido, que es justo lo que el código evita.
    """
    if cita is None:
        return None
    datos: Dict[str, Any] = {
        "id": cita.id,
        "hospital_nombre": cita.hospital_nombre,
        "doctor_codigo": cita.doctor_codigo,
        "doctor_nombre": cita.doctor_nombre,
        "fecha_hora": cita.fecha_hora.isoformat(),
        "fecha_legible": cita.fecha_hora.strftime("%d/%m/%Y"),
        "hora_legible": cita.fecha_hora.strftime("%H:%M"),
        "precio": float(cita.precio) if cita.precio is not None else None,
        "moneda": cita.moneda,
        "confirmada_paciente": bool(cita.confirmada_paciente),
        "confirmada_medico": bool(cita.confirmada_medico),
        "estado": cita.estado,
    }
    if incluir_codigo:
        datos["codigo_asistencia"] = cita.codigo_asistencia
    return datos


def construir_avance(sesion: Session, paciente: Paciente) -> Dict[str, Any]:
    """Arma el estado del perfil: paso actual, timeline y CTA."""
    caso = _caso_activo(sesion, paciente.id)
    visita = _ultima_visita(sesion, paciente.id)
    cita = cita_activa(sesion, paciente.id)

    triage_cerrado = bool(
        caso and caso.nivel_riesgo is not None and caso.estado != "parcial"
    )
    visita_ok = bool(visita and visita.resultado == "validada")
    visita_rechazada = bool(visita and visita.resultado == "rechazada")
    cita_confirmada = bool(cita and cita.estado == "confirmada")

    if visita_ok:
        paso_actual = "evaluacion"
    elif cita_confirmada:
        paso_actual = "visita"
    elif cita is not None:
        paso_actual = "cita"
    elif triage_cerrado:
        paso_actual = "hospitales"
    else:
        paso_actual = "cuestionario"

    orden = [p["id"] for p in PASOS_AVANCE]
    idx = orden.index(paso_actual)

    timeline: List[Dict[str, Any]] = []
    for i, paso in enumerate(PASOS_AVANCE):
        estado = "hecho" if i < idx else ("actual" if i == idx else "pendiente")
        timeline.append({**paso, "estado": estado})

    ctas = {
        "registro": {
            "accion": "continuar_cuestionario",
            "etiqueta": "Empezar cuestionario",
            "ruta": "/paciente/cuestionario",
        },
        "cuestionario": {
            "accion": "continuar_cuestionario",
            "etiqueta": "Continuar cuestionario",
            "ruta": "/paciente/cuestionario",
        },
        "hospitales": {
            "accion": "elegir_hospital",
            "etiqueta": "Elegir hospital",
            "ruta": "/paciente/hospitales",
        },
        "cita": {
            "accion": "ver_cita",
            "etiqueta": "Ver mi cita",
            "ruta": "/paciente/cita",
        },
        "visita": {
            "accion": "confirmar_visita",
            "etiqueta": "Confirmar asistencia",
            "ruta": "/paciente/visita",
        },
        "evaluacion": {
            "accion": "esperar",
            "etiqueta": "Tu caso está en evaluación",
            "ruta": "/paciente/avance",
        },
    }

    if paso_actual == "cita" and cita is not None:
        if not cita.confirmada_paciente:
            mensaje_cita = (
                "El hospital recibió el aviso. Confirmá el horario propuesto "
                "para dejar la cita en firme."
            )
        elif not cita.confirmada_medico:
            mensaje_cita = (
                "Confirmaste tu asistencia. Falta que el hospital confirme el "
                "horario; te avisamos apenas responda."
            )
        else:
            mensaje_cita = "Tu cita está confirmada."
    else:
        mensaje_cita = ""

    mensajes = {
        "registro": "Tu perfil está listo.",
        "cuestionario": (
            "Seguí con el cuestionario para que podamos orientarte."
            if caso
            else "Empezá el cuestionario cuando quieras."
        ),
        "hospitales": (
            "Tu orientación está lista. Elegí en qué hospital con neurocirugía "
            "querés atenderte."
        ),
        "cita": mensaje_cita,
        "visita": (
            "No pudimos verificar la visita. Revisá el código del doctor e "
            "intentá de nuevo."
            if visita_rechazada
            else "Cita confirmada. Cuando te atiendan, confirmá la asistencia."
        ),
        "evaluacion": (
            "Asistencia verificada. Un médico del equipo está revisando tu "
            "caso. Te avisaremos cuando haya novedades."
        ),
    }

    return {
        "paso_actual": paso_actual,
        "mensaje": mensajes.get(paso_actual, ""),
        "cta": ctas.get(paso_actual),
        "timeline": timeline,
        "caso_id": caso.id if caso else None,
        "caso_estado": caso.estado if caso else None,
        "triage_cerrado": triage_cerrado,
        "cita": serializar_cita(cita),
        "visita": (
            {
                "id": visita.id,
                "hospital_nombre": visita.hospital_nombre,
                "doctor_codigo": visita.doctor_codigo,
                "doctor_nombre": visita.doctor_nombre,
                "resultado": visita.resultado,
                "detalle": visita.detalle,
            }
            if visita
            else None
        ),
        # Nunca incluir nivel_riesgo ni banderas acá.
    }
