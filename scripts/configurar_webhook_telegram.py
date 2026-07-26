# -*- coding: utf-8 -*-
"""Registra la URL pública del webhook en Telegram.

    PYTHONPATH=. python scripts/configurar_webhook_telegram.py \\
        https://TU-APP.modal.run

Requiere TELEGRAM_BOT_TOKEN. Si hay TELEGRAM_WEBHOOK_SECRET, se manda a
Telegram como secret_token (recomendado en producción).
"""

from __future__ import annotations

import sys

from mob.config import obtener_config
from mob.telegram_client import ClienteTelegram, ErrorTelegram


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("Uso: python scripts/configurar_webhook_telegram.py <url-base>")
        print("Ej:  python scripts/configurar_webhook_telegram.py https://x.modal.run")
        return 2

    base = argv[1].rstrip("/")
    url = f"{base}/webhook/telegram"
    cfg = obtener_config().telegram
    if not cfg.habilitado:
        print("Falta TELEGRAM_BOT_TOKEN en el entorno / .env")
        return 1

    cliente = ClienteTelegram(cfg.bot_token, timeout=cfg.timeout)
    try:
        resultado = cliente.fijar_webhook(url, secreto=cfg.webhook_secret)
        info = cliente.info_webhook()
    except ErrorTelegram as error:
        print(f"ERROR: {error}")
        return 1

    print("setWebhook:", resultado)
    print("getWebhookInfo:", info)
    print(f"\nListo. Abrí t.me/Mobb29_bot y escribí /start")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
