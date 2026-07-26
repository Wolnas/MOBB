# -*- coding: utf-8 -*-
"""Consulta de capacidad hospitalaria.

Los datos se cargan desde `datasets/oncology/hospital_capacity.csv` con::

    python -m mob_mysql.cargar_hospitales

Hasta que esa carga corra (o si el departamento del paciente no tiene filas),
`buscar_opciones()` devuelve lista vacía y `mob.notificaciones` avisa con
honestidad ("estamos completando la información...").

NO existe ningún camino en este módulo que fabrique hospitales de ejemplo.
Una lista vacía es la respuesta correcta cuando no hay datos; inventar un
hospital que no existe podría enviar a alguien a un lugar equivocado.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from mob.models import CapacidadHospitalaria

logger = logging.getLogger(__name__)

#: Tope de opciones incluidas en un mensaje. Una lista larga en Telegram o SMS
#: es inutilizable; el objetivo es que el paciente pueda leerla y decidir.
MAX_OPCIONES = 5


def buscar_opciones(
    sesion: Session,
    departamento: str,
    especialidad: Optional[str] = None,
    limite: int = MAX_OPCIONES,
    solo_neurocirugia: bool = False,
) -> List[CapacidadHospitalaria]:
    """Busca opciones de atención en el departamento del paciente.

    Args:
        solo_neurocirugia: Si True, sólo hospitales con neurocirugía.
    """
    consulta = select(CapacidadHospitalaria).where(
        CapacidadHospitalaria.departamento == departamento
    )
    if solo_neurocirugia:
        consulta = consulta.where(CapacidadHospitalaria.neurocirugia.is_(True))
    if especialidad:
        consulta = consulta.where(
            CapacidadHospitalaria.especialidad.ilike(f"%{especialidad}%")
        )

    try:
        filas = list(sesion.execute(consulta.limit(limite)).scalars())
    except Exception:
        logger.exception(
            "Fallo la consulta de capacidad hospitalaria; se continúa sin "
            "opciones."
        )
        return []

    if not filas:
        logger.info(
            "Sin datos de capacidad hospitalaria para %r (neuro=%s).",
            departamento,
            solo_neurocirugia,
        )
    return filas
