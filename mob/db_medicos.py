# -*- coding: utf-8 -*-
"""Motor SQLAlchemy para la base `mob_medicos` (portal médico)."""

from __future__ import annotations

import logging
import os
from typing import Iterator, Optional
from urllib.parse import quote_plus

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from mob.config import cargar_dotenv

logger = logging.getLogger(__name__)


class BaseMedicos(DeclarativeBase):
    """Base declarativa del schema de médicos."""


_motor: Optional[Engine] = None
_Sesion: Optional[sessionmaker[Session]] = None


def _url_medicos() -> str:
    cargar_dotenv()
    host = os.getenv("DB_HOST", "127.0.0.1")
    port = os.getenv("DB_PORT", "3306")
    user = quote_plus(os.getenv("DB_USER", "root"))
    password = quote_plus(os.getenv("DB_PASSWORD", ""))
    name = os.getenv("DB_NAME_MEDICOS", "mob_medicos")
    return (
        f"mysql+pymysql://{user}:{password}@{host}:{port}/{name}?charset=utf8mb4"
    )


def obtener_motor_medicos() -> Engine:
    global _motor
    if _motor is None:
        _motor = create_engine(
            _url_medicos(), pool_pre_ping=True, pool_recycle=3600, future=True
        )
        logger.info("Motor mob_medicos listo.")
    return _motor


def obtener_sessionmaker_medicos() -> "sessionmaker[Session]":
    global _Sesion
    if _Sesion is None:
        _Sesion = sessionmaker(
            bind=obtener_motor_medicos(),
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
            future=True,
        )
    return _Sesion


def obtener_sesion_medicos() -> Iterator[Session]:
    sesion = obtener_sessionmaker_medicos()()
    try:
        yield sesion
    finally:
        sesion.close()
