# -*- coding: utf-8 -*-
"""Aplica init + migraciones sobre el MySQL remoto (producción).

Lee las mismas variables que la app (`DB_*` en mob_mysql/.env o el entorno).

    PYTHONPATH=. python scripts/aplicar_migraciones_remotas.py
    PYTHONPATH=. python scripts/aplicar_migraciones_remotas.py --seed
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from mob.config import cargar_dotenv, obtener_config

RAIZ = Path(__file__).resolve().parents[1]
SQL = RAIZ / "mob_mysql"

SCRIPTS = (
    "init.sql",
    "init_medicos.sql",
    "migracion_001_registro.sql",
    "migracion_002_telefono_obligatorio.sql",
    "migracion_003_auth_avance.sql",
    "migracion_004_citas.sql",
    "migracion_005_hospitales_contacto.sql",
    "migracion_006_estudios_ia.sql",
    "migracion_007_hospital_obligatorio.sql",
    "migracion_008_codigo_y_evaluacion.sql",
    "migracion_009_codigo_medico.sql",
)


def correr_mysql(archivo: Path, host: str, port: int, user: str, password: str) -> None:
    cmd = [
        "mysql",
        "-h", host,
        "-P", str(port),
        "-u", user,
        f"--password={password}",
        "--default-character-set=utf8mb4",
    ]
    print(f"→ {archivo.name}")
    with archivo.open("rb") as fh:
        proc = subprocess.run(cmd, stdin=fh, capture_output=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr.decode("utf-8", errors="replace"))
        raise SystemExit(f"Falló {archivo.name} (exit {proc.returncode})")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--seed",
        action="store_true",
        help="Después de migrar, carga hospitales y médicos demo.",
    )
    args = parser.parse_args()

    cargar_dotenv()
    cfg = obtener_config()
    bd = cfg.bd

    for nombre in SCRIPTS:
        correr_mysql(SQL / nombre, bd.host, bd.port, bd.user, bd.password)

    print("Migraciones OK.")

    if args.seed:
        from mob_mysql import cargar_hospitales, cargar_medicos_demo, etl_oncology

        print("→ ETL oncology")
        etl_oncology.main([])
        print("→ cargar_hospitales")
        cargar_hospitales.main([])
        print("→ cargar_medicos_demo")
        cargar_medicos_demo.main([])
        print("Seed OK.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
