# -*- coding: utf-8 -*-
"""Plantel de profesionales por hospital.

POR QUÉ EXISTE ESTE MÓDULO
    La agenda se armaba con `medicos_demo` y tomaba siempre el primero. Un
    médico que se registraba en el portal quedaba invisible para el paciente:
    su hospital seguía ofreciendo al mismo profesional de siempre, y las citas
    se acumulaban todas sobre él.

    Acá el plantel es uno solo —las cuentas de `mob_medicos.medicos`— y cada
    cuenta lleva su propio código. `medicos_demo` queda como tabla de
    compatibilidad para los códigos viejos, no como fuente de la agenda.

CÓMO ESCALA
    Cuando un hospital suma médicos reales, aparecen solos en el plantel y los
    turnos se reparten entre todos por carga: `elegir_profesional()` devuelve
    el que menos citas activas tiene. No hay nada que reconfigurar.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from mob.models import Cita, MedicoDemo
from mob.models_medicos import Medico

#: Palabras que no aportan a la sigla de un hospital.
_IGNORAR_EN_SIGLA = {
    "hospital",
    "clinica",
    "de",
    "del",
    "la",
    "las",
    "los",
    "y",
    "el",
}


def sin_tildes(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFD", texto or "")
    return "".join(c for c in descompuesto if unicodedata.category(c) != "Mn")


def sigla_hospital(nombre: str) -> str:
    """Sigla estable a partir del nombre: 'Hospital San Juan de Dios' → 'SJD'."""
    palabras = re.findall(r"[A-Za-zÁÉÍÓÚÑáéíóúñ0-9]+", sin_tildes(nombre))
    utiles = [p for p in palabras if p.casefold() not in _IGNORAR_EN_SIGLA]
    if not utiles:
        utiles = palabras
    return "".join(p[0] for p in utiles[:3]).upper() or "HOS"


def nombre_visible(medico: Medico) -> str:
    """Cómo ve el paciente al profesional."""
    completo = f"{medico.nombre} {medico.apellido}".strip()
    return completo if completo.startswith("Dr") else f"Dr/a. {completo}"


def generar_codigo(
    sesion_medicos: Session, sesion: Session, hospital: str
) -> str:
    """Siguiente código libre del hospital: NEU-SJD-01, NEU-SJD-02, …

    Se chequea contra las dos tablas porque los códigos de `medicos_demo`
    siguen circulando en citas viejas y no pueden repetirse.
    """
    sigla = sigla_hospital(hospital)
    tomados = {
        c
        for (c,) in sesion_medicos.execute(
            select(Medico.codigo).where(Medico.codigo.is_not(None))
        ).all()
    }
    tomados |= {
        c for (c,) in sesion.execute(select(MedicoDemo.codigo)).all() if c
    }

    for orden in range(1, 100):
        candidato = f"NEU-{sigla}-{orden:02d}"
        if candidato not in tomados:
            return candidato
    # 99 profesionales en un mismo hospital: el sufijo de dos dígitos se quedó
    # corto y hay que ampliarlo antes de seguir.
    raise RuntimeError(f"Sin códigos libres para {hospital!r}.")


@dataclass(frozen=True)
class Profesional:
    """Un profesional disponible para agendar."""

    codigo: str
    nombre: str
    hospital: str
    medico_id: Optional[int]
    #: Cuántas citas activas tiene: es lo que reparte los turnos.
    carga: int


def _carga_por_codigo(sesion: Session, hospital: str) -> Dict[str, int]:
    filas = sesion.execute(
        select(Cita.doctor_codigo, func.count(Cita.id))
        .where(Cita.hospital_nombre == hospital, Cita.estado != "cancelada")
        .group_by(Cita.doctor_codigo)
    ).all()
    return {codigo: total for codigo, total in filas}


def plantel(
    sesion: Session, sesion_medicos: Session, hospital: str
) -> List[Profesional]:
    """Profesionales del hospital, del menos cargado al más cargado.

    Sólo entran los que tienen código: sin él no se puede agendar ni validar
    la asistencia.
    """
    carga = _carga_por_codigo(sesion, hospital)

    cuentas = sesion_medicos.execute(
        select(Medico).where(
            Medico.hospital == hospital, Medico.codigo.is_not(None)
        )
    ).scalars()

    equipo = [
        Profesional(
            codigo=m.codigo,
            nombre=nombre_visible(m),
            hospital=hospital,
            medico_id=m.id,
            carga=carga.get(m.codigo, 0),
        )
        for m in cuentas
    ]

    if not equipo:
        # Hospitales del dataset que todavía no tienen cuentas en el portal.
        demo = sesion.execute(
            select(MedicoDemo).where(
                MedicoDemo.hospital_nombre == hospital,
                MedicoDemo.activo.is_(True),
            )
        ).scalars()
        equipo = [
            Profesional(
                codigo=d.codigo,
                nombre=d.nombre,
                hospital=hospital,
                medico_id=None,
                carga=carga.get(d.codigo, 0),
            )
            for d in demo
        ]

    return sorted(equipo, key=lambda p: (p.carga, p.codigo))


def elegir_profesional(
    sesion: Session, sesion_medicos: Session, hospital: str
) -> Optional[Profesional]:
    """El profesional con menos citas activas, o None si no hay ninguno."""
    equipo = plantel(sesion, sesion_medicos, hospital)
    return equipo[0] if equipo else None


def buscar_por_codigo(
    sesion: Session, sesion_medicos: Session, codigo: str
) -> Optional[Profesional]:
    """Resuelve un código contra el plantel real y, si no, contra los demo."""
    medico = sesion_medicos.execute(
        select(Medico).where(Medico.codigo == codigo)
    ).scalar_one_or_none()
    if medico is not None:
        return Profesional(
            codigo=codigo,
            nombre=nombre_visible(medico),
            hospital=medico.hospital,
            medico_id=medico.id,
            carga=0,
        )

    demo = sesion.execute(
        select(MedicoDemo).where(
            MedicoDemo.codigo == codigo, MedicoDemo.activo.is_(True)
        )
    ).scalar_one_or_none()
    if demo is not None:
        return Profesional(
            codigo=codigo,
            nombre=demo.nombre,
            hospital=demo.hospital_nombre,
            medico_id=None,
            carga=0,
        )
    return None
