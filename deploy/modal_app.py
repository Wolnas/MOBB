# -*- coding: utf-8 -*-
"""Despliegue de la API Mob en Modal.

Uso (una vez autenticado con `modal token new`):

    modal deploy deploy/modal_app.py
    python scripts/configurar_webhook_telegram.py https://<tu-url>.modal.run

Secretos (crear en el dashboard o con CLI):

    modal secret create mobb-env \\
      DB_HOST=... DB_PORT=3306 DB_USER=... DB_PASSWORD=... \\
      DB_NAME=mob DB_NAME_MEDICOS=mob_medicos \\
      TELEGRAM_BOT_TOKEN=... TELEGRAM_WEBHOOK_SECRET=... \\
      MOB_JWT_SECRET=... MOB_ENTORNO=produccion

MySQL NO corre en Modal: usá Railway / Aiven / un VPS y apuntá DB_HOST.
"""

from __future__ import annotations

from pathlib import Path

import modal

RAIZ = Path(__file__).resolve().parents[1]

imagen = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("gcc", "default-libmysqlclient-dev", "pkg-config")
    .pip_install_from_requirements(str(RAIZ / "requirements.txt"))
    .env({"PYTHONPATH": "/root", "MOB_ENTORNO": "produccion"})
    .add_local_dir(str(RAIZ / "mob"), remote_path="/root/mob")
    .add_local_dir(str(RAIZ / "mob_mysql"), remote_path="/root/mob_mysql")
)

app = modal.App("mobb-api")


@app.function(
    image=imagen,
    secrets=[modal.Secret.from_name("mobb-env")],
    # Mantiene una réplica tibia para que Telegram no espere el cold start.
    min_containers=1,
    timeout=60,
)
@modal.asgi_app()
def api():
    """ASGI público: /webhook/telegram, /webhook/zavu y /salud."""
    from mob.main import app as fastapi_app

    return fastapi_app
