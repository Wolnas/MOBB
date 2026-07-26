# -*- coding: utf-8 -*-
"""
Webhook de entrada de Zavu (`message.inbound`).

===============================================================================
  ⚠️  ESTE ENDPOINT QUEDA EXPUESTO A INTERNET
===============================================================================
  Para recibir mensajes de WhatsApp, Zavu necesita una URL pública HTTPS, que
  en desarrollo se consigue con un túnel (ngrok). Eso significa que cualquiera
  que descubra la URL puede enviarle peticiones.

  Por eso hay DOS defensas, y ninguna es opcional:

  1. **Verificación de firma** (este módulo): sin el secreto correcto, la
     petición se rechaza con 401. Sin `ZAVU_WEBHOOK_SECRET` configurado el
     endpoint devuelve 503 en vez de aceptar cualquier cosa — es preferible no
     recibir mensajes a recibir mensajes de cualquiera.

  2. **Restricción de rutas por Host** (`mob.main.limitar_rutas_publicas`): a
     través del túnel SÓLO se llega a este webhook y a `/salud`. El resto de la
     API —`/registro`, `/triage`, `/casos/{id}`— queda accesible únicamente
     desde localhost.

  La segunda importa tanto como la primera: `GET /casos/{paciente_id}` devuelve
  nombre, apellido, CARNET DE IDENTIDAD, teléfono y las banderas clínicas del
  paciente, sin ninguna autenticación. Publicar eso en una URL de internet
  sería una filtración de datos personales y de salud, aunque la URL sea
  temporal y difícil de adivinar.

-------------------------------------------------------------------------------
  ⚠️  CONTRATO DE FIRMA NO VERIFICADO
      No se dispuso de la documentación de Zavu. El esquema implementado —HMAC
      SHA-256 del cuerpo crudo, en una cabecera `X-Zavu-Signature`— es el más
      habitual, y hay un respaldo por secreto compartido en claro. Hay que
      confirmarlo contra la documentación real antes de confiar en él; si Zavu
      firma distinto, todas las peticiones legítimas darán 401 (falla cerrado,
      que es el lado correcto en el que fallar).
===============================================================================
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from mob.config import obtener_config
from mob.conversacion import procesar_mensaje_entrante
from mob.db import obtener_sesion
from mob.zavu_client import obtener_cliente

logger = logging.getLogger(__name__)

router = APIRouter(tags=["webhooks"])

#: Rutas de webhook. Se exponen en `mob.main.RUTAS_PUBLICAS`.
RUTA_WEBHOOK = "/webhook/zavu"
RUTA_WEBHOOK_TELEGRAM = "/webhook/telegram"

#: Canales que el sistema sabe manejar; el resto se marca como "otro".
CANALES_SOPORTADOS = ("telegram", "whatsapp")


def _enmascarar(valor: Optional[str]) -> str:
    """Enmascara un identificador para los logs: no se registra completo."""
    if not valor:
        return "?"
    return f"…{valor[-4:]}" if len(valor) > 4 else "…"


#: Cabeceras donde los proveedores suelen mandar la firma. Se prueban todas
#: porque no sabemos cuál usa Zavu.
_CABECERAS_FIRMA = (
    "x-zavu-signature",
    "x-signature",
    "x-hub-signature-256",
    "x-webhook-signature",
)


def _firma_valida(cuerpo: bytes, firma: str, secreto: str) -> bool:
    """Compara la firma recibida con el HMAC-SHA256 del cuerpo.

    Acepta tanto `<hex>` como `sha256=<hex>`, y como respaldo el secreto
    enviado en claro (algunos proveedores hacen eso).

    La comparación es de tiempo constante (`hmac.compare_digest`): comparar con
    `==` filtra información sobre el secreto a través del tiempo de respuesta.

    Args:
        cuerpo: Cuerpo crudo de la petición, sin re-serializar. Reserializar el
            JSON cambiaría los bytes y rompería la firma.
        firma: Valor de la cabecera de firma.
        secreto: `ZAVU_WEBHOOK_SECRET`.

    Returns:
        True si la firma es válida.
    """
    firma = firma.strip()
    if firma.lower().startswith("sha256="):
        firma = firma[7:]

    esperada = hmac.new(
        secreto.encode("utf-8"), cuerpo, hashlib.sha256
    ).hexdigest()
    if hmac.compare_digest(firma.lower(), esperada):
        return True

    # Respaldo: secreto compartido en claro.
    return hmac.compare_digest(firma, secreto)


def _extraer(datos: Any, *claves: str) -> Optional[str]:
    """Busca la primera clave presente en un dict anidado, en cualquier nivel.

    La forma del payload de Zavu no está documentada, así que se busca de forma
    tolerante en vez de asumir una estructura concreta.
    """
    if isinstance(datos, dict):
        for clave in claves:
            valor = datos.get(clave)
            if isinstance(valor, (str, int)) and str(valor).strip():
                return str(valor).strip()
        for valor in datos.values():
            encontrado = _extraer(valor, *claves)
            if encontrado:
                return encontrado
    elif isinstance(datos, list):
        for elemento in datos:
            encontrado = _extraer(elemento, *claves)
            if encontrado:
                return encontrado
    return None


@router.get(RUTA_WEBHOOK, summary="Verificación de la URL del webhook")
async def verificar_webhook(peticion: Request) -> Any:
    """Responde al GET de verificación que hacen los paneles al guardar la URL.

    ⚠️  POR QUÉ EXISTE
        Meta (WhatsApp) y la mayoría de los paneles validan la URL con un GET
        antes de aceptarla. Con sólo el POST definido, ese GET recibía 405 y el
        panel mostraba "The website you entered seems broken".

    Soporta además el handshake `hub.challenge` de Meta: si llegan los
    parámetros `hub.mode=subscribe` y `hub.verify_token`, se devuelve
    `hub.challenge` en texto plano, que es lo que Meta espera.

    El token esperado es `ZAVU_WEBHOOK_SECRET`. Si no está configurado, se
    responde 503 igual que en el POST: no se confirma una suscripción que
    después no se va a poder verificar.

    Returns:
        El `hub.challenge` si es un handshake de Meta; si no, un JSON de
        estado.

    Raises:
        HTTPException 403: Si el `hub.verify_token` no coincide.
        HTTPException 503: Si no hay secreto configurado.
    """
    config = obtener_config().zavu
    parametros = peticion.query_params

    desafio = parametros.get("hub.challenge")
    if desafio is not None:
        if not config.webhook_secret:
            logger.error(
                "Handshake de verificación recibido sin ZAVU_WEBHOOK_SECRET "
                "configurado; se rechaza."
            )
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Webhook no configurado en el servidor.",
            )
        token = parametros.get("hub.verify_token", "")
        if not hmac.compare_digest(token, config.webhook_secret):
            logger.warning("Handshake con verify_token incorrecto; rechazado.")
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, detail="Token de verificación inválido."
            )
        logger.info("Handshake de verificación superado; se devuelve el desafío.")
        # Meta espera el desafío crudo, sin comillas JSON.
        return PlainTextResponse(desafio)

    # GET simple: sirve para que un panel compruebe que la URL responde.
    return {
        "servicio": "mob",
        "webhook": "activo",
        "configurado": bool(config.webhook_secret),
    }


@router.post(RUTA_WEBHOOK, summary="Recibe mensajes entrantes de Zavu")
async def recibir_mensaje(
    peticion: Request,
    sesion: Session = Depends(obtener_sesion),
    x_zavu_signature: Optional[str] = Header(None),
) -> Dict[str, Any]:
    """Recibe un evento `message.inbound` de Zavu.

    Responde 200 rápido y sin procesar de más: los proveedores de mensajería
    reintentan y luego deshabilitan los webhooks que tardan o fallan.

    Returns:
        `{"recibido": True, ...}` con lo que se pudo identificar.

    Raises:
        HTTPException 503: Si no hay `ZAVU_WEBHOOK_SECRET` configurado. Se
            rechaza en vez de aceptar peticiones sin verificar.
        HTTPException 401: Si falta la firma o no es válida.
    """
    config = obtener_config().zavu

    if not config.webhook_secret:
        logger.error(
            "Llegó un webhook pero ZAVU_WEBHOOK_SECRET no está configurado; "
            "se rechaza sin procesar."
        )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Webhook no configurado en el servidor.",
        )

    cuerpo = await peticion.body()

    # La firma puede venir en cualquiera de las cabeceras habituales.
    firma = x_zavu_signature
    if not firma:
        for nombre in _CABECERAS_FIRMA:
            firma = peticion.headers.get(nombre)
            if firma:
                break

    if not firma:
        logger.warning("Webhook sin cabecera de firma; rechazado.")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Falta la firma.")

    if not _firma_valida(cuerpo, firma, config.webhook_secret):
        logger.warning("Webhook con firma inválida; rechazado.")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Firma inválida.")

    try:
        datos = await peticion.json()
    except Exception:
        logger.warning("Webhook con cuerpo que no es JSON válido.")
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Cuerpo JSON inválido."
        )

    evento = _extraer(datos, "event", "evento", "type", "tipo") or "desconocido"
    texto = _extraer(datos, "text", "body", "mensaje", "message", "content") or ""
    canal = (_extraer(datos, "channel", "canal") or "telegram").lower()
    if canal not in CANALES_SOPORTADOS:
        canal = "otro"

    # Identificador del CHAT al que hay que responder. En Telegram es el
    # `chat_id`; en WhatsApp suele venir el número. NO identifica a la persona
    # dentro de Mob: eso lo hace `pacientes.telefono` (ver mob/conversacion.py).
    canal_id = _extraer(
        datos, "chat_id", "chatId", "from", "sender", "conversation_id", "msisdn"
    )

    logger.info(
        "Webhook de Zavu | evento=%s | canal=%s | chat=%s | %d caracteres",
        evento, canal, _enmascarar(canal_id), len(texto),
    )

    if not canal_id:
        logger.warning("Webhook sin identificador de chat; no se puede responder.")
        return {"recibido": True, "procesado": False, "motivo": "sin canal_id"}

    # --- Conversación --------------------------------------------------------
    respuesta = procesar_mensaje_entrante(
        sesion=sesion, canal=canal, canal_id=canal_id, texto=texto
    )

    # --- Respuesta al chat ---------------------------------------------------
    # Un fallo enviando NO puede romper el webhook: el estado ya se guardó, y
    # devolver un error haría que Zavu reintente y acabe deshabilitando la URL.
    entregado = False
    if respuesta.texto:
        try:
            obtener_cliente().enviar(
                telefono=respuesta.canal_id, mensaje=respuesta.texto, canal=canal
            )
            entregado = True
        except Exception:  # noqa: BLE001
            logger.exception(
                "No se pudo responder al chat; el estado de la conversación "
                "quedó guardado igual."
            )

    return {
        "recibido": True,
        "evento": evento,
        "estado": respuesta.estado,
        "paciente_id": respuesta.paciente_id,
        "caso_id": respuesta.caso_id,
        "respondido": entregado,
        "procesado": True,
    }


@router.post(RUTA_WEBHOOK_TELEGRAM)
async def recibir_telegram(
    peticion: Request,
    sesion: Session = Depends(obtener_sesion),
    x_telegram_bot_api_secret_token: Optional[str] = Header(None),
) -> Dict[str, Any]:
    """Webhook de la Bot API de Telegram (`Update`).

    Contrato documentado: https://core.telegram.org/bots/api#update
    Si `TELEGRAM_WEBHOOK_SECRET` está seteado, Telegram lo manda en
    `X-Telegram-Bot-Api-Secret-Token` y lo exigimos.
    """
    config = obtener_config().telegram
    if not config.habilitado:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="TELEGRAM_BOT_TOKEN no configurado.",
        )

    if config.webhook_secret:
        if not x_telegram_bot_api_secret_token or not hmac.compare_digest(
            x_telegram_bot_api_secret_token, config.webhook_secret
        ):
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, detail="Secret token inválido."
            )

    try:
        datos = await peticion.json()
    except Exception:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Cuerpo JSON inválido."
        )

    mensaje = datos.get("message") or datos.get("edited_message") or {}
    chat = mensaje.get("chat") or {}
    canal_id = str(chat.get("id") or "")
    texto = (mensaje.get("text") or "").strip()

    logger.info(
        "Webhook Telegram | update=%s | chat=%s | %d caracteres",
        datos.get("update_id"),
        _enmascarar(canal_id),
        len(texto),
    )

    if not canal_id:
        return {"ok": True, "procesado": False, "motivo": "sin chat_id"}

    # Stickers / fotos sin caption: no avanzan la máquina de estados.
    if not texto:
        try:
            obtener_cliente().enviar(
                telefono=canal_id,
                mensaje=(
                    "Por ahora sólo leo texto. Escribí tu número de teléfono "
                    "o `nueva` para reiniciar."
                ),
                canal="telegram",
            )
        except Exception:  # noqa: BLE001
            logger.exception("No se pudo avisar que falta texto.")
        return {"ok": True, "procesado": False, "motivo": "sin texto"}

    respuesta = procesar_mensaje_entrante(
        sesion=sesion, canal="telegram", canal_id=canal_id, texto=texto
    )

    entregado = False
    if respuesta.texto:
        try:
            obtener_cliente().enviar(
                telefono=respuesta.canal_id,
                mensaje=respuesta.texto,
                canal="telegram",
            )
            entregado = True
        except Exception:  # noqa: BLE001
            logger.exception(
                "No se pudo responder por Telegram; el estado quedó guardado."
            )

    return {
        "ok": True,
        "estado": respuesta.estado,
        "paciente_id": respuesta.paciente_id,
        "caso_id": respuesta.caso_id,
        "respondido": entregado,
        "procesado": True,
    }
