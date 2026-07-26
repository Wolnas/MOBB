# -*- coding: utf-8 -*-
"""Cliente HTTP de la API de Zavu (Telegram / SMS).

⚠️  CONTRATO DE API NO VERIFICADO
    No se dispuso de la documentación de Zavu al escribir este módulo. La forma
    del payload (`telefono`, `mensaje`, `canal`) y la autenticación por
    `Authorization: Bearer` son SUPUESTOS RAZONABLES, no hechos comprobados.
    Antes de apuntar a producción hay que confirmar contra la documentación
    real y ajustar `ClienteZavu.enviar()`. Es el único punto a tocar: el resto
    de `mob` sólo depende del método `.enviar(telefono, mensaje)`.

Sin `ZAVU_API_KEY` configurada, `obtener_cliente()` devuelve un cliente de
demostración que escribe el mensaje al log en vez de enviarlo. Eso permite
correr la demo completa sin credenciales.
"""

from __future__ import annotations

import logging
from typing import Any, Optional, Protocol, runtime_checkable

from mob.config import obtener_config

logger = logging.getLogger(__name__)


class ErrorZavu(RuntimeError):
    """Fallo al entregar un mensaje a través de Zavu."""


@runtime_checkable
class ClienteMensajeria(Protocol):
    """Interfaz mínima de un transporte de mensajería."""

    def enviar(
        self, telefono: str, mensaje: str, canal: Optional[str] = None
    ) -> None:
        """Entrega `mensaje` a `telefono`, o lanza `ErrorZavu`.

        `telefono` es el destino: un número para SMS/WhatsApp, o un `chat_id`
        cuando se responde a un chat de Telegram.
        """
        ...


class ClienteZavu:
    """Cliente HTTP real de Zavu."""

    #: Este cliente sí entrega el mensaje a un destinatario real.
    entrega_real = True

    def __init__(
        self,
        api_url: str,
        api_key: str,
        canal: str = "telegram",
        timeout: float = 10.0,
    ) -> None:
        self.api_url = api_url
        self._api_key = api_key
        self.canal = canal
        self.timeout = timeout

    def __repr__(self) -> str:
        """Repr sin API key: evita filtrar el secreto en logs."""
        return f"<ClienteZavu url={self.api_url!r} canal={self.canal!r}>"

    def enviar(
        self, telefono: str, mensaje: str, canal: Optional[str] = None
    ) -> None:
        """Envía el mensaje por la API de Zavu.

        Args:
            telefono: Destino. Un número "+591XXXXXXXX" para SMS/WhatsApp, o el
                `chat_id` cuando se responde a un chat de Telegram.
            mensaje: Texto ya compuesto por `mob.notificaciones`.
            canal: Canal a usar. Por defecto, el configurado en el cliente.

        Raises:
            ErrorZavu: Ante fallo de red, timeout o respuesta HTTP no exitosa.
                `mob.notificaciones.notificar_paciente` la captura: un fallo de
                mensajería nunca hace perder el caso.
        """
        try:
            import requests
        except ImportError as error:  # pragma: no cover
            raise ErrorZavu(f"Falta la dependencia 'requests': {error}") from error

        # ⚠️  Forma supuesta del payload. Confirmar con la documentación real.
        cuerpo = {
            "telefono": telefono,
            "mensaje": mensaje,
            "canal": canal or self.canal,
        }
        cabeceras = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        try:
            respuesta = requests.post(
                self.api_url, json=cuerpo, headers=cabeceras, timeout=self.timeout
            )
        except Exception as error:  # noqa: BLE001
            raise ErrorZavu(f"Error de red al contactar Zavu: {error}") from error

        if respuesta.status_code >= 400:
            raise ErrorZavu(
                f"Zavu respondió {respuesta.status_code}: {respuesta.text[:200]}"
            )


class ClienteDemo:
    """Cliente de demostración: escribe al log en lugar de enviar.

    Se activa solo cuando no hay `ZAVU_API_KEY`. Permite correr la demo de
    punta a punta sin credenciales y sin molestar a ningún destinatario real.

    ⚠️  `entrega_real = False` NO es un detalle técnico: hace que
    `notificar_paciente` reporte `enviado=False` y deje el caso en 'recibido'.
    Sin eso, el sistema informaría una entrega que nunca ocurrió, y la interfaz
    le diría al paciente "también te lo enviamos por mensaje" cuando no se
    envió nada. Prometer un aviso inexistente es peor que no prometer ninguno:
    alguien podría quedarse esperando un mensaje que no va a llegar.
    """

    #: Este cliente NO entrega nada: sólo escribe al log.
    entrega_real = False

    def __init__(self) -> None:
        self.enviados: list[tuple[str, str]] = []

    def enviar(
        self, telefono: str, mensaje: str, canal: Optional[str] = None
    ) -> None:
        """Registra el mensaje en el log y en `self.enviados`."""
        self.enviados.append((telefono, mensaje))
        logger.warning(
            "[ZAVU MODO DEMO — mensaje NO enviado]\nPara: %s\n%s\n%s",
            telefono, "-" * 60, mensaje,
        )


_cliente: Optional[Any] = None


def obtener_cliente(forzar_nuevo: bool = False) -> ClienteMensajeria:
    """Devuelve el cliente de mensajería según la configuración.

    Args:
        forzar_nuevo: Si True, reconstruye el cliente en vez de reutilizarlo
            (útil en tests que cambian variables de entorno).

    Returns:
        `ClienteZavu` si hay API key configurada; `ClienteDemo` si no.
    """
    global _cliente
    if _cliente is not None and not forzar_nuevo:
        return _cliente

    config = obtener_config()

    # Telegram Bot API primero: es el contrato que sí conocemos y el que usa
    # Mobb29_bot. Zavu queda como respaldo si alguien lo tiene bien cableado.
    if config.telegram.habilitado:
        from mob.telegram_client import ClienteTelegram

        _cliente = ClienteTelegram(
            bot_token=config.telegram.bot_token,
            timeout=config.telegram.timeout,
        )
        logger.info("Cliente Telegram configurado: %r", _cliente)
        return _cliente

    if config.zavu.habilitado:
        _cliente = ClienteZavu(
            api_url=config.zavu.api_url,
            api_key=config.zavu.api_key,
            canal=config.zavu.canal,
            timeout=config.zavu.timeout,
        )
        logger.info("Cliente Zavu configurado: %r", _cliente)
        return _cliente

    _cliente = ClienteDemo()
    logger.warning(
        "Sin TELEGRAM_BOT_TOKEN ni ZAVU_API_KEY: los mensajes se escriben al "
        "log y NO se envían. Los casos quedarán en estado 'recibido'."
    )
    return _cliente
