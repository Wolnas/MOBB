# -*- coding: utf-8 -*-
"""
Carga idempotente de hospitales desde ONCOLOGY-DATA a `capacidad_hospitalaria`.

Fuente: datasets/oncology/processed/hospital_capacity.csv, que genera
`python -m mob_mysql.etl_oncology` a partir de los scrapes crudos de Firecrawl.

El CSV trae servicios Sí/No y horarios publicados, no tiempos de espera. Por eso
`tiempo_espera_estimado` sale del horario de consulta externa cuando la fuente
lo publica, y queda como "No publicado por la fuente" cuando no: nunca se
inventan horas.

Uso (con MySQL local y mob_mysql/.env configurado)::

    python -m mob_mysql.etl_oncology        # regenera el CSV
    python -m mob_mysql.cargar_hospitales   # lo carga en MySQL

Opcional::

    python -m mob_mysql.cargar_hospitales --csv otra/ruta.csv
    python -m mob_mysql.cargar_hospitales --dry-run
"""

from __future__ import annotations

import argparse
import csv
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

#: Raíz del repo (…/mob_mysql/cargar_hospitales.py → …/).
RAIZ_REPO = Path(__file__).resolve().parent.parent

CSV_POR_DEFECTO = (
    RAIZ_REPO / "datasets" / "oncology" / "processed" / "hospital_capacity.csv"
)

#: Orden de preferencia para elegir UNA especialidad por hospital en el mensaje
#: de derivación (cefalea / vía oncológica). El sistema no rankea hospitales;
#: sí necesita un rótulo de servicio honesto.
_SERVICIOS_A_ESPECIALIDAD = (
    ("neurosurgery", "Neurocirugía"),
    ("neurology", "Neurología"),
    ("oncology", "Oncología"),
    ("emergency", "Emergencias"),
    ("icu", "Cuidados intermedios / UCI"),
)

ESPERA_NO_PUBLICADA = "No publicado por la fuente"

logger = logging.getLogger(__name__)


def _es_si(valor: str) -> bool:
    return (valor or "").strip().casefold() in {"sí", "si", "yes", "true", "1"}


def _limpiar_texto(valor: str) -> str:
    texto = (valor or "").replace("**", "").strip()
    return " ".join(texto.split())


def especialidad_desde_servicios(fila: Dict[str, str]) -> str:
    """Elige la especialidad más relevante según columnas Sí/No del CSV."""
    for columna, etiqueta in _SERVICIOS_A_ESPECIALIDAD:
        if _es_si(fila.get(columna, "")):
            return etiqueta
    return "Atención general"


def parsear_fecha(valor: str) -> Optional[datetime]:
    bruto = (valor or "").strip()
    if not bruto:
        return None
    try:
        # ISO 8601 (con o sin Z).
        return datetime.fromisoformat(bruto.replace("Z", "+00:00")).replace(
            tzinfo=None
        )
    except ValueError:
        return None


def fila_csv_a_capacidad(fila: Dict[str, str]) -> Optional[Dict[str, Any]]:
    """Mapea una fila del CSV de oncology al esquema de `capacidad_hospitalaria`.

    Returns:
        Dict listo para insertar, o None si falta el nombre del hospital.
    """
    nombre = _limpiar_texto(fila.get("hospital_name", ""))
    if not nombre:
        return None

    departamento = _limpiar_texto(fila.get("department", "")) or "Sin departamento"
    fuente = _limpiar_texto(fila.get("source", "")) or _limpiar_texto(
        fila.get("website", "")
    )
    if not fuente:
        fuente = "ONCOLOGY-DATA/hospital_capacity.csv"

    horario = _limpiar_texto(fila.get("opening_hours", ""))

    return {
        "nombre_hospital": nombre[:160],
        "departamento": departamento[:60],
        "ciudad": _limpiar_texto(fila.get("city", ""))[:80] or None,
        "tipo_gestion": _limpiar_texto(fila.get("ownership", ""))[:20] or None,
        "especialidad": especialidad_desde_servicios(fila)[:120],
        "direccion": _limpiar_texto(fila.get("address", ""))[:200] or None,
        "telefono": _limpiar_texto(fila.get("phone", ""))[:60] or None,
        "sitio_web": _limpiar_texto(fila.get("website", ""))[:255] or None,
        "horario_atencion": horario[:120] or None,
        "neurocirugia": _es_si(fila.get("neurosurgery", "")),
        "neurocirugia_verificada": _es_si(fila.get("neurosurgery_verified", "")),
        # La fuente publica horarios de consulta, no tiempos de espera.
        "tiempo_espera_estimado": (
            f"Consulta externa {horario}" if horario else ESPERA_NO_PUBLICADA
        )[:80],
        "fuente": fuente[:255],
        "verificado_en": parsear_fecha(fila.get("scrape_date", "")),
    }


def leer_capacidad_desde_csv(ruta: Path) -> List[Dict[str, Any]]:
    """Lee el CSV y devuelve filas mapeadas (sin duplicar nombre+especialidad)."""
    if not ruta.is_file():
        raise FileNotFoundError(f"No existe el CSV: {ruta}")

    with ruta.open(encoding="utf-8", newline="") as archivo:
        lector = csv.DictReader(archivo)
        crudas = list(lector)

    mapeadas: List[Dict[str, Any]] = []
    vistos: set[tuple[str, str, str]] = set()
    for fila in crudas:
        item = fila_csv_a_capacidad(fila)
        if item is None:
            continue
        clave = (
            item["nombre_hospital"].casefold(),
            item["departamento"].casefold(),
            item["especialidad"].casefold(),
        )
        if clave in vistos:
            continue
        vistos.add(clave)
        mapeadas.append(item)
    return mapeadas


def cargar_en_sesion(sesion: Any, filas: Iterable[Dict[str, Any]]) -> int:
    """Inserta o actualiza filas en `capacidad_hospitalaria`.

    Idempotente por (nombre_hospital, departamento, especialidad).
    """
    from sqlalchemy import select

    from mob.models import CapacidadHospitalaria

    contador = 0
    for datos in filas:
        existente = sesion.execute(
            select(CapacidadHospitalaria).where(
                CapacidadHospitalaria.nombre_hospital == datos["nombre_hospital"],
                CapacidadHospitalaria.departamento == datos["departamento"],
                CapacidadHospitalaria.especialidad == datos["especialidad"],
            )
        ).scalar_one_or_none()

        if existente is None:
            sesion.add(CapacidadHospitalaria(**datos))
        else:
            for campo, valor in datos.items():
                setattr(existente, campo, valor)
        contador += 1

    sesion.commit()
    return contador


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Carga hospitales ONCOLOGY-DATA en capacidad_hospitalaria."
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=CSV_POR_DEFECTO,
        help=f"Ruta al CSV (default: {CSV_POR_DEFECTO})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Sólo muestra el mapeo; no escribe en MySQL.",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    filas = leer_capacidad_desde_csv(args.csv)
    if not filas:
        logger.error("El CSV no produjo ninguna fila usable: %s", args.csv)
        return 1

    logger.info("Filas a cargar: %d (desde %s)", len(filas), args.csv)
    for fila in filas:
        logger.info(
            "  · %s | %s | %s | espera=%s | fuente=%s",
            fila["nombre_hospital"],
            fila["departamento"],
            fila["especialidad"],
            fila["tiempo_espera_estimado"],
            fila["fuente"],
        )

    if args.dry_run:
        logger.info("Dry-run: no se escribió en la base.")
        return 0

    # Import tardío: exige DB_* en el entorno.
    from mob.db import obtener_sessionmaker

    sesion = obtener_sessionmaker()()
    try:
        n = cargar_en_sesion(sesion, filas)
    finally:
        sesion.close()

    logger.info("Listo: %d hospitales en capacidad_hospitalaria.", n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
