# -*- coding: utf-8 -*-
"""Motor SQLAlchemy y sesiones para Mob (MySQL vía pymysql)."""

from __future__ import annotations

import logging
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from mob.config import obtener_config

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Clase base declarativa de los modelos de Mob."""


_motor: Engine | None = None
_SesionLocal: sessionmaker[Session] | None = None


def obtener_motor() -> Engine:
    """Devuelve el `Engine` global, creándolo en el primer uso.

    `pool_pre_ping=True` evita el clásico "MySQL server has gone away" cuando
    el pool conserva conexiones que MySQL ya cerró por `wait_timeout`.
    """
    global _motor
    if _motor is None:
        config = obtener_config()
        logger.info("Conectando a MySQL: %r", config.bd)
        _motor = create_engine(
            config.bd.url,
            pool_pre_ping=True,
            pool_recycle=3600,
            future=True,
        )
    return _motor


def obtener_sessionmaker() -> "sessionmaker[Session]":
    """Devuelve la fábrica de sesiones, creándola en el primer uso."""
    global _SesionLocal
    if _SesionLocal is None:
        _SesionLocal = sessionmaker(
            bind=obtener_motor(),
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
            future=True,
        )
    return _SesionLocal


def obtener_sesion() -> Iterator[Session]:
    """Dependencia de FastAPI: entrega una sesión y la cierra al terminar.

    Yields:
        Sesión de SQLAlchemy ligada a la petición en curso.
    """
    sesion = obtener_sessionmaker()()
    try:
        yield sesion
    finally:
        sesion.close()


def verificar_conexion() -> bool:
    """Comprueba que la base responde. Usado por `GET /salud`.

    Returns:
        True si el SELECT de prueba se ejecutó; False ante cualquier fallo
        (el error se loguea, no se propaga, para que /salud siempre responda).
    """
    from sqlalchemy import text

    try:
        with obtener_motor().connect() as conexion:
            conexion.execute(text("SELECT 1"))
        return True
    except Exception:
        logger.exception("Fallo la verificación de conexión a MySQL")
        return False
