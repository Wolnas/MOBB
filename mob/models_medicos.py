# -*- coding: utf-8 -*-
"""Modelos del portal médico (base `mob_medicos`)."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from mob.db_medicos import BaseMedicos

ESTADOS_ASIGNACION = ("asignado", "en_diagnostico", "tomografia", "cerrado")


class Medico(BaseMedicos):
    __tablename__ = "medicos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nombre: Mapped[str] = mapped_column(String(150), nullable=False)
    apellido: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str] = mapped_column(String(180), nullable=False, unique=True)
    #: Código público del profesional (NEU-SJD-01). Es lo que lo hace visible
    #: en la agenda del hospital; sin él no se le pueden asignar citas.
    codigo: Mapped[Optional[str]] = mapped_column(String(32), unique=True)
    especialidad: Mapped[str] = mapped_column(
        String(120), nullable=False, default="Neurocirugía"
    )
    #: Obligatorio: define qué citas ve y cuáles puede confirmar. Tiene que
    #: coincidir exacto con `capacidad_hospitalaria.nombre_hospital`.
    hospital: Mapped[str] = mapped_column(String(160), nullable=False)
    clave_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    fecha_registro: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    asignaciones: Mapped[List["Asignacion"]] = relationship(
        back_populates="medico", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Medico id={self.id}>"


class Asignacion(BaseMedicos):
    """Puente entre un médico y un caso del DB `mob` (ids sueltos)."""

    __tablename__ = "asignaciones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    medico_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("medicos.id", ondelete="CASCADE"), nullable=False
    )
    caso_id: Mapped[int] = mapped_column(Integer, nullable=False)
    paciente_id: Mapped[int] = mapped_column(Integer, nullable=False)
    estado: Mapped[str] = mapped_column(
        Enum(*ESTADOS_ASIGNACION, name="estado_asignacion_enum"),
        nullable=False,
        default="asignado",
    )
    notas: Mapped[Optional[str]] = mapped_column(Text)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    medico: Mapped[Medico] = relationship(back_populates="asignaciones")
