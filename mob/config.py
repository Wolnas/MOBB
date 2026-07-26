# -*- coding: utf-8 -*-
"""Configuración de Mob leída desde variables de entorno.

Regla del proyecto: NINGUNA credencial se escribe en el código. Todo sale del
entorno, y `mob_mysql/.env` (ignorado por git) es sólo una comodidad de
desarrollo local. Ver `mob_mysql/.env.example` para la plantilla.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional
from urllib.parse import quote_plus

logger = logging.getLogger(__name__)

#: Raíz del repositorio (…/mob/config.py -> …/).
RAIZ_REPO = Path(__file__).resolve().parent.parent

#: Ubicaciones donde se busca el .env, en orden de prioridad.
_RUTAS_ENV = (
    RAIZ_REPO / ".env",
    RAIZ_REPO / "mob_mysql" / ".env",
)


def cargar_dotenv() -> Optional[Path]:
    """Carga el primer `.env` encontrado en `_RUTAS_ENV`, si existe.

    Usa `python-dotenv` cuando está disponible; si no lo está, hace un parseo
    mínimo (KEY=VALOR) para no convertir la dependencia en obligatoria.
    Las variables ya presentes en el entorno tienen prioridad y NO se pisan.

    Returns:
        Ruta del archivo cargado, o None si no se encontró ninguno.
    """
    for ruta in _RUTAS_ENV:
        if not ruta.is_file():
            continue
        try:
            from dotenv import load_dotenv  # type: ignore

            load_dotenv(ruta, override=False)
        except ImportError:  # pragma: no cover - camino de respaldo
            for linea in ruta.read_text(encoding="utf-8").splitlines():
                linea = linea.strip()
                if not linea or linea.startswith("#") or "=" not in linea:
                    continue
                clave, _, valor = linea.partition("=")
                os.environ.setdefault(clave.strip(), valor.strip().strip("\"'"))
        return ruta
    return None


@dataclass(frozen=True)
class ConfigBD:
    """Parámetros de conexión a MySQL."""

    host: str
    port: int
    user: str
    password: str
    name: str

    @property
    def url(self) -> str:
        """URL SQLAlchemy con driver pymysql.

        Usuario y contraseña se escapan con `quote_plus` para que caracteres
        como '@' o ':' en la contraseña no rompan el parseo de la URL.
        """
        usuario = quote_plus(self.user)
        clave = quote_plus(self.password)
        return (
            f"mysql+pymysql://{usuario}:{clave}"
            f"@{self.host}:{self.port}/{self.name}?charset=utf8mb4"
        )

    def __repr__(self) -> str:
        """Repr sin contraseña: evita filtrar credenciales en logs y tracebacks."""
        return (
            f"ConfigBD(host={self.host!r}, port={self.port}, "
            f"user={self.user!r}, name={self.name!r}, password=***)"
        )


@dataclass(frozen=True)
class ConfigZavu:
    """Parámetros de la API de Zavu (notificaciones Telegram / SMS).

    ⚠️  La URL por defecto es un MARCADOR DE POSICIÓN: no se dispuso de la
    documentación real de Zavu al escribir este módulo. Ver el aviso de
    `mob/zavu_client.py` antes de apuntar a producción.
    """

    api_url: str
    api_key: str
    canal: str
    timeout: float
    #: Secreto con el que Zavu firma los webhooks entrantes. Sin él, el
    #: endpoint `/webhook/zavu` rechaza todo con 503: es preferible no recibir
    #: mensajes a aceptar peticiones sin verificar desde una URL pública.
    webhook_secret: str = ""

    @property
    def habilitado(self) -> bool:
        """True si hay API key configurada.

        Sin key, `mob` entra en MODO DEMO: compone el mensaje y lo escribe al
        log, pero no lo envía. El triage no se interrumpe.
        """
        return bool(self.api_key.strip())

    def __repr__(self) -> str:
        estado = "configurada" if self.habilitado else "AUSENTE (modo demo)"
        secreto = "configurado" if self.webhook_secret else "AUSENTE"
        return (
            f"ConfigZavu(api_url={self.api_url!r}, canal={self.canal!r}, "
            f"timeout={self.timeout}, api_key={estado}, "
            f"webhook_secret={secreto})"
        )


@dataclass(frozen=True)
class ConfigTelegram:
    """Bot API oficial. Preferida sobre Zavu para Mobb29_bot."""

    bot_token: str = ""
    #: Cabecera X-Telegram-Bot-Api-Secret-Token al registrar el webhook.
    webhook_secret: str = ""
    timeout: float = 10.0

    @property
    def habilitado(self) -> bool:
        return bool(self.bot_token.strip())

    def __repr__(self) -> str:
        tok = "configurado" if self.habilitado else "AUSENTE"
        sec = "configurado" if self.webhook_secret else "AUSENTE"
        return f"ConfigTelegram(bot_token={tok}, webhook_secret={sec})"


@dataclass(frozen=True)
class Config:
    """Configuración completa de la aplicación."""

    bd: ConfigBD
    zavu: ConfigZavu
    telegram: ConfigTelegram
    #: Nombre de la base del portal médico (misma instancia MySQL).
    db_name_medicos: str
    entorno: str
    log_level: str


def _entero(nombre: str, defecto: int) -> int:
    """Lee una variable de entorno entera, con defecto ante valor inválido."""
    bruto = os.getenv(nombre, "").strip()
    if not bruto:
        return defecto
    try:
        return int(bruto)
    except ValueError:
        logger.warning("%s=%r no es un entero; se usa %d", nombre, bruto, defecto)
        return defecto


@lru_cache(maxsize=1)
def obtener_config() -> Config:
    """Construye la configuración desde el entorno (cacheada por proceso).

    Raises:
        RuntimeError: Si falta alguna variable obligatoria de base de datos.
            Se falla al arrancar y no en la primera consulta, para que el
            error sea evidente en el despliegue.
    """
    ruta = cargar_dotenv()
    if ruta:
        logger.info("Variables de entorno cargadas desde %s", ruta)

    faltantes = [v for v in ("DB_HOST", "DB_USER", "DB_NAME") if not os.getenv(v)]
    if faltantes:
        raise RuntimeError(
            "Faltan variables de entorno obligatorias: "
            + ", ".join(faltantes)
            + ". Copiá mob_mysql/.env.example a mob_mysql/.env y completalo."
        )

    bd = ConfigBD(
        host=os.environ["DB_HOST"],
        port=_entero("DB_PORT", 3306),
        user=os.environ["DB_USER"],
        # DB_PASSWORD puede ser vacía (p. ej. MySQL local sin clave), por eso
        # no está en la lista de obligatorias.
        password=os.getenv("DB_PASSWORD", ""),
        name=os.environ["DB_NAME"],
    )
    zavu = ConfigZavu(
        api_url=os.getenv("ZAVU_API_URL", "https://api.zavu.io/v1/mensajes"),
        api_key=os.getenv("ZAVU_API_KEY", ""),
        canal=os.getenv("ZAVU_CANAL", "telegram"),
        timeout=float(_entero("ZAVU_TIMEOUT_SEGUNDOS", 10)),
        webhook_secret=os.getenv("ZAVU_WEBHOOK_SECRET", ""),
    )
    telegram = ConfigTelegram(
        bot_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
        webhook_secret=os.getenv("TELEGRAM_WEBHOOK_SECRET", ""),
        timeout=float(_entero("TELEGRAM_TIMEOUT_SEGUNDOS", 10)),
    )
    return Config(
        bd=bd,
        zavu=zavu,
        telegram=telegram,
        db_name_medicos=os.getenv("DB_NAME_MEDICOS", "mob_medicos"),
        entorno=os.getenv("MOB_ENTORNO", "desarrollo"),
        log_level=os.getenv("MOB_LOG_LEVEL", "INFO").upper(),
    )
