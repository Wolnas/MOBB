# -*- coding: utf-8 -*-
"""
Genera médicos de demostración para cada hospital con neurocirugía.

Crea dos cosas, ambas idempotentes:

1. `mob.medicos_demo`: el código que el paciente declara al confirmar la visita
   y que el orquestador compara. También es la agenda que usa el sistema de
   citas para asignar profesional.
2. `mob_medicos.medicos`: cuentas reales del portal, para poder entrar y
   confirmar la cita del lado del hospital.

Los nombres son ficticios y sirven sólo para la demo. Se asignan de forma
determinística (por nombre de hospital), así que volver a correr el script no
duplica ni reordena nada.

Uso::

    python -m mob_mysql.cargar_medicos_demo
    python -m mob_mysql.cargar_medicos_demo --dry-run
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

#: Clave única para todas las cuentas demo del portal médico.
CLAVE_DEMO = "demo1234"

#: Nombres ficticios. Dos por hospital, elegidos por posición estable.
_NOMBRES_DEMO = (
    ("Mariana", "Soliz"),
    ("Ricardo", "Añez"),
    ("Valeria", "Justiniano"),
    ("Gonzalo", "Terceros"),
    ("Andrea", "Chávez"),
    ("Fernando", "Melgar"),
    ("Lucía", "Vaca"),
    ("Marcelo", "Peredo"),
    ("Rocío", "Áñez"),
    ("Diego", "Suárez"),
    ("Paola", "Roca"),
    ("Javier", "Montaño"),
    ("Carla", "Ibáñez"),
    ("Nicolás", "Ortiz"),
    ("Silvia", "Durán"),
    ("Hugo", "Balcázar"),
    ("Tatiana", "Quiroga"),
    ("Sergio", "Landívar"),
    ("Elena", "Arteaga"),
    ("Pablo", "Céspedes"),
    ("Daniela", "Zabala"),
    ("Iván", "Rojas"),
    ("Noelia", "Guzmán"),
    ("Álvaro", "Mendoza"),
    ("Gabriela", "Salvatierra"),
    ("Rodrigo", "Bejarano"),
    ("Ximena", "Paz"),
    ("Óscar", "Cuéllar"),
)

#: Médicos por hospital en la demo.
MEDICOS_POR_HOSPITAL = 2

logger = logging.getLogger(__name__)


# La sigla vive en `mob.plantel` porque el registro de médicos genera códigos
# con la misma regla: si divergen, dos profesionales del mismo hospital pueden
# terminar con prefijos distintos.
from mob.plantel import sigla_hospital, sin_tildes as _sin_tildes  # noqa: E402


def _indice_estable(nombre_hospital: str) -> int:
    """Posición determinística en la lista de nombres (sin random ni hash())."""
    total = sum(ord(c) for c in _sin_tildes(nombre_hospital).casefold())
    return total % len(_NOMBRES_DEMO)


def _email_demo(nombre: str, apellido: str, sigla: str, orden: int) -> str:
    usuario = _sin_tildes(f"{nombre[0]}{apellido}").casefold()
    usuario = re.sub(r"[^a-z0-9]", "", usuario)
    return f"{usuario}.{sigla.casefold()}{orden}@mob.demo"


def planificar_medicos(hospitales: List[Any]) -> List[Dict[str, Any]]:
    """Arma la lista de médicos demo a crear, uno por (hospital, orden)."""
    plan: List[Dict[str, Any]] = []
    siglas_usadas: Dict[str, int] = {}
    nombres_tomados: set[int] = set()

    for hospital in sorted(hospitales, key=lambda h: h.nombre_hospital):
        sigla = sigla_hospital(hospital.nombre_hospital)
        # Dos hospitales pueden compartir sigla; se desempata con un sufijo.
        repetidas = siglas_usadas.get(sigla, 0)
        siglas_usadas[sigla] = repetidas + 1
        if repetidas:
            sigla = f"{sigla}{repetidas + 1}"

        base = _indice_estable(hospital.nombre_hospital)
        for orden in range(1, MEDICOS_POR_HOSPITAL + 1):
            # Dos hospitales pueden caer en el mismo punto de la lista; se
            # avanza hasta un nombre libre para que nadie se repita.
            indice = (base + orden - 1) % len(_NOMBRES_DEMO)
            if len(nombres_tomados) < len(_NOMBRES_DEMO):
                while indice in nombres_tomados:
                    indice = (indice + 1) % len(_NOMBRES_DEMO)
                nombres_tomados.add(indice)
            nombre, apellido = _NOMBRES_DEMO[indice]
            plan.append(
                {
                    "codigo": f"NEU-{sigla}-{orden:02d}",
                    "nombre": nombre,
                    "apellido": apellido,
                    "nombre_visible": f"Dr/a. {nombre} {apellido}",
                    "hospital_nombre": hospital.nombre_hospital,
                    "departamento": hospital.departamento,
                    "email": _email_demo(nombre, apellido, sigla, orden),
                }
            )
    return plan


def cargar(dry_run: bool = False) -> Tuple[int, int]:
    """Escribe los médicos demo. Devuelve (códigos, cuentas del portal)."""
    from sqlalchemy import select

    from mob.auth import hashear_clave
    from mob.db import obtener_sessionmaker
    from mob.db_medicos import obtener_sessionmaker_medicos
    from mob.models import CapacidadHospitalaria, MedicoDemo
    from mob.models_medicos import Medico

    sesion = obtener_sessionmaker()()
    sesion_medicos = obtener_sessionmaker_medicos()()
    try:
        hospitales = list(
            sesion.execute(
                select(CapacidadHospitalaria).where(
                    CapacidadHospitalaria.neurocirugia.is_(True)
                )
            ).scalars()
        )
        if not hospitales:
            logger.error(
                "No hay hospitales con neurocirugía. Corré primero "
                "`python -m mob_mysql.cargar_hospitales`."
            )
            return (0, 0)

        plan = planificar_medicos(hospitales)
        logger.info(
            "%d hospitales con neurocirugía → %d médicos demo",
            len(hospitales),
            len(plan),
        )
        for item in plan:
            logger.info(
                "  · %s | %s | %s | %s",
                item["codigo"],
                item["nombre_visible"],
                item["hospital_nombre"],
                item["email"],
            )

        if dry_run:
            logger.info("Dry-run: no se escribió nada.")
            return (0, 0)

        clave = hashear_clave(CLAVE_DEMO)
        codigos = 0
        cuentas = 0

        for item in plan:
            existente = sesion.execute(
                select(MedicoDemo).where(MedicoDemo.codigo == item["codigo"])
            ).scalar_one_or_none()
            if existente is None:
                sesion.add(
                    MedicoDemo(
                        codigo=item["codigo"],
                        nombre=item["nombre_visible"],
                        hospital_nombre=item["hospital_nombre"],
                        departamento=item["departamento"],
                        activo=True,
                    )
                )
            else:
                existente.nombre = item["nombre_visible"]
                existente.hospital_nombre = item["hospital_nombre"]
                existente.departamento = item["departamento"]
                existente.activo = True
            codigos += 1

            cuenta = sesion_medicos.execute(
                select(Medico).where(Medico.email == item["email"])
            ).scalar_one_or_none()
            if cuenta is None:
                sesion_medicos.add(
                    Medico(
                        nombre=item["nombre"],
                        apellido=item["apellido"],
                        email=item["email"],
                        codigo=item["codigo"],
                        especialidad="Neurocirugía",
                        hospital=item["hospital_nombre"],
                        clave_hash=clave,
                    )
                )
            else:
                cuenta.hospital = item["hospital_nombre"]
                cuenta.codigo = item["codigo"]
                cuenta.clave_hash = clave
            cuentas += 1

        # En los hospitales que este script cubre, cualquier código previo
        # (seeds viejos de las migraciones) se desactiva para que la agenda no
        # tenga dos profesionales distintos compitiendo por el mismo turno.
        codigos_vigentes = {item["codigo"] for item in plan}
        hospitales_cubiertos = {item["hospital_nombre"] for item in plan}
        for previo in sesion.execute(
            select(MedicoDemo).where(
                MedicoDemo.hospital_nombre.in_(hospitales_cubiertos),
                MedicoDemo.activo.is_(True),
            )
        ).scalars():
            if previo.codigo not in codigos_vigentes:
                logger.info("  · código previo desactivado: %s", previo.codigo)
                previo.activo = False

        # Si el dataset cambió, quedan cuentas demo viejas apuntando a
        # hospitales o nombres que ya no existen: se limpian.
        emails_vigentes = {item["email"] for item in plan}
        for vieja in sesion_medicos.execute(
            select(Medico).where(Medico.email.like("%@mob.demo"))
        ).scalars():
            if vieja.email not in emails_vigentes:
                logger.info("  · cuenta demo obsoleta eliminada: %s", vieja.email)
                sesion_medicos.delete(vieja)

        sesion.commit()
        sesion_medicos.commit()
        return (codigos, cuentas)
    finally:
        sesion.close()
        sesion_medicos.close()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Crea médicos demo para los hospitales con neurocirugía."
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    codigos, cuentas = cargar(dry_run=args.dry_run)
    if args.dry_run:
        return 0
    if not codigos:
        return 1

    logger.info(
        "Listo: %d códigos en medicos_demo y %d cuentas del portal "
        "(clave para todas: %s).",
        codigos,
        cuentas,
        CLAVE_DEMO,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
