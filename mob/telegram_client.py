# -*- coding: utf-8 -*-
"""Cliente de la Bot API de Telegram (entrada/salida sin Zavu).

Zavu quedó como camino opcional: su URL por defecto no responde y el contrato
de firma nunca se verificó. Para el bot Mobb29 usamos la API oficial de
Telegram, que sí está documentada:

    https://core.telegram.org/bots/api

Envío:  POST /sendMessage
Entrada: webhook en /webhook/telegram (ver `mob/webhooks.py`)
"""

from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)


class ErrorTelegram(RuntimeError):
    """Fallo al hablar con la Bot API de Telegram."""


class ClienteTelegram:
    """Envía mensajes con sendMessage. `telefono` aquí es el chat_id."""

    entrega_real = True

    def __init__(self, bot_token: str, timeout: float = 10.0) -> None:
        if not bot_token.strip():
            raise ValueError("TELEGRAM_BOT_TOKEN vacío.")
        self._token = bot_token.strip()
        self.timeout = timeout
        self.api_base = f"https://api.telegram.org/bot{self._token}"

    def __repr__(self) -> str:
        return "<ClienteTelegram entrega_real=True>"

    def enviar(
        self, telefono: str, mensaje: str, canal: Optional[str] = None
    ) -> None:
        del canal  # el destino ya es un chat_id de Telegram
        try:
            import requests
        except ImportError as error:
            raise ErrorTelegram(
                f"Falta la dependencia 'requests': {error}"
            ) from error

        try:
            respuesta = requests.post(
                f"{self.api_base}/sendMessage",
                json={
                    "chat_id": telefono,
                    "text": mensaje,
                    # Sin Markdown: el texto clínico lleva paréntesis y
                    # guiones que romperían el parseo.
                },
                timeout=self.timeout,
            )
        except Exception as error:  # noqa: BLE001
            raise ErrorTelegram(
                f"Error de red al contactar Telegram: {error}"
            ) from error

        if respuesta.status_code >= 400:
            raise ErrorTelegram(
                f"Telegram respondió {respuesta.status_code}: "
                f"{respuesta.text[:200]}"
            )
        cuerpo = respuesta.json()
        if not cuerpo.get("ok"):
            raise ErrorTelegram(
                f"Telegram rechazó el envío: {cuerpo.get('description', cuerpo)}"
            )

    def fijar_webhook(self, url: str, secreto: str = "") -> dict[str, Any]:
        """Registra la URL pública del webhook en Telegram."""
        import requests

        payload: dict[str, Any] = {
            "url": url,
            "allowed_updates": ["message"],
            "drop_pending_updates": True,
        }
        if secreto:
            payload["secret_token"] = secreto
        respuesta = requests.post(
            f"{self.api_base}/setWebhook", json=payload, timeout=self.timeout
        )
        datos = respuesta.json()
        if not datos.get("ok"):
            raise ErrorTelegram(
                f"setWebhook falló: {datos.get('description', datos)}"
            )
        return datos

    def info_webhook(self) -> dict[str, Any]:
        import requests

        respuesta = requests.get(
            f"{self.api_base}/getWebhookInfo", timeout=self.timeout
        )
        return respuesta.json()
