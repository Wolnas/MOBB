# -*- coding: utf-8 -*-
"""Autenticación: claves con PBKDF2 y tokens firmados (HMAC).

Sin dependencias nativas: evita pelear con bcrypt/PyJWT en el entorno local.
Los tokens llevan `rol` (`paciente` | `medico`), `sub` (id) y `exp`.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any, Dict, Literal, Optional

Rol = Literal["paciente", "medico"]

_ITERACIONES = 120_000
_LARGO_SAL = 16
#: 7 días. Demo local: no hace falta refresh token todavía.
_TTL_SEGUNDOS = 60 * 60 * 24 * 7


class ErrorAuth(Exception):
    """Credenciales o token inválidos."""


def _secreto() -> bytes:
    """Secreto de firma. En producción debe venir de `MOB_JWT_SECRET`."""
    bruto = os.getenv("MOB_JWT_SECRET", "").strip()
    if not bruto:
        # Desarrollo: estable por proceso pero advertido. No usar en producción.
        bruto = os.getenv("MOB_JWT_DEV_FALLBACK", "mob-dev-secret-cambiar")
    return bruto.encode("utf-8")


def hashear_clave(clave: str) -> str:
    """Devuelve `salt_b64$hash_b64` para guardar en la base."""
    if len(clave) < 6:
        raise ValueError("La clave debe tener al menos 6 caracteres.")
    sal = secrets.token_bytes(_LARGO_SAL)
    digesto = hashlib.pbkdf2_hmac(
        "sha256", clave.encode("utf-8"), sal, _ITERACIONES
    )
    return (
        base64.urlsafe_b64encode(sal).decode("ascii")
        + "$"
        + base64.urlsafe_b64encode(digesto).decode("ascii")
    )


def verificar_clave(clave: str, guardado: str) -> bool:
    """Compara en tiempo constante. False si el formato es inválido."""
    try:
        sal_b64, hash_b64 = guardado.split("$", 1)
        sal = base64.urlsafe_b64decode(sal_b64.encode("ascii"))
        esperado = base64.urlsafe_b64decode(hash_b64.encode("ascii"))
    except (ValueError, TypeError):
        return False
    digesto = hashlib.pbkdf2_hmac(
        "sha256", clave.encode("utf-8"), sal, _ITERACIONES
    )
    return hmac.compare_digest(digesto, esperado)


def emitir_token(sujeto_id: int, rol: Rol) -> str:
    """Emite un token compacto firmado."""
    payload = {
        "sub": int(sujeto_id),
        "rol": rol,
        "exp": int(time.time()) + _TTL_SEGUNDOS,
    }
    cuerpo = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")
    firma = hmac.new(_secreto(), cuerpo.encode("ascii"), hashlib.sha256).digest()
    firma_b64 = base64.urlsafe_b64encode(firma).decode("ascii").rstrip("=")
    return f"{cuerpo}.{firma_b64}"


def decodificar_token(token: str) -> Dict[str, Any]:
    """Valida firma y expiración. Lanza `ErrorAuth` si falla."""
    try:
        cuerpo, firma_b64 = token.strip().split(".", 1)
    except ValueError as error:
        raise ErrorAuth("Token mal formado.") from error

    esperada = hmac.new(
        _secreto(), cuerpo.encode("ascii"), hashlib.sha256
    ).digest()
    # Relleno para b64url.
    pad = "=" * (-len(firma_b64) % 4)
    try:
        recibida = base64.urlsafe_b64decode((firma_b64 + pad).encode("ascii"))
    except (ValueError, TypeError) as error:
        raise ErrorAuth("Token inválido.") from error

    if not hmac.compare_digest(esperada, recibida):
        raise ErrorAuth("Token inválido.")

    pad_c = "=" * (-len(cuerpo) % 4)
    try:
        payload = json.loads(
            base64.urlsafe_b64decode((cuerpo + pad_c).encode("ascii"))
        )
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        raise ErrorAuth("Token inválido.") from error

    if int(payload.get("exp", 0)) < int(time.time()):
        raise ErrorAuth("La sesión expiró. Volvé a iniciar sesión.")
    if payload.get("rol") not in ("paciente", "medico"):
        raise ErrorAuth("Token con rol desconocido.")
    return payload


def bearer_de_cabecera(authorization: Optional[str]) -> str:
    """Extrae el token de `Authorization: Bearer …`."""
    if not authorization:
        raise ErrorAuth("Falta la cabecera Authorization.")
    partes = authorization.split(None, 1)
    if len(partes) != 2 or partes[0].lower() != "bearer":
        raise ErrorAuth("Se espera Authorization Bearer.")
    return partes[1].strip()
