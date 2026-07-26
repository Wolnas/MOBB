# -*- coding: utf-8 -*-
"""Esquemas Pydantic de entrada y salida de la API de Mob.

Los diez campos SNNOOP10 que aparecen en `CasoSalida` son INFORMACIÓN INTERNA,
igual que `nivel_riesgo`: los consumen el equipo médico y el dashboard a través
de `GET /casos/{paciente_id}`. El paciente sólo recibe el texto compuesto por
`mob.notificaciones`, que nunca incluye esta terminología.

Fuente clínica: Do TP, Remmers A, Schytz HW, et al. "Red and orange flags for
secondary headaches in clinical practice: SNNOOP10 list."
Neurology. 2019;92(3):134-144. doi:10.1212/WNL.0000000000006697
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from mob.validaciones import (
    CarnetInvalido,
    TelefonoInvalido,
    normalizar_carnet,
    normalizar_telefono,
)


class RegistroEntrada(BaseModel):
    """Cuerpo de `POST /registro`.

    Obligatorios: nombre, apellido, carnet y edad — los cuatro campos del
    formulario de registro.

    `telefono` es OBLIGATORIO: es la clave que asocia a la misma persona entre
    el formulario web y Telegram, y el destino al que se envía la
    recomendación. `departamento` sigue siendo opcional (sin él no se pueden
    filtrar hospitales de la zona).
    """

    nombre: str = Field(..., min_length=2, max_length=150)
    apellido: str = Field(..., min_length=2, max_length=150)
    carnet: str = Field(..., description="Carnet de identidad. DATO SENSIBLE.")
    edad: int = Field(..., ge=0, le=120, description="Edad en años cumplidos.")
    telefono: str = Field(
        ...,
        description=(
            "Obligatorio. Teléfono boliviano: +591 seguido de 8 dígitos, u 8 "
            "dígitos. Es la clave de asociación entre el formulario web y "
            "Telegram."
        ),
    )
    departamento: Optional[str] = Field(None, max_length=50)

    @field_validator("nombre", "apellido")
    @classmethod
    def _sin_espacios_sobrantes(cls, valor: str) -> str:
        limpio = " ".join(valor.split())
        if not limpio:
            raise ValueError("El campo no puede estar vacío.")
        return limpio

    @field_validator("departamento")
    @classmethod
    def _limpiar_departamento(cls, valor: Optional[str]) -> Optional[str]:
        if valor is None:
            return None
        limpio = " ".join(valor.split())
        return limpio or None

    @field_validator("carnet")
    @classmethod
    def _normalizar_carnet(cls, valor: str) -> str:
        """Normaliza el carnet; un formato inválido produce HTTP 422."""
        try:
            return normalizar_carnet(valor)
        except CarnetInvalido as error:
            raise ValueError(str(error)) from error

    @field_validator("telefono")
    @classmethod
    def _normalizar_telefono(cls, valor: str) -> str:
        """Normaliza a +591XXXXXXXX; un formato inválido produce HTTP 422."""
        try:
            return normalizar_telefono(valor)
        except TelefonoInvalido as error:
            raise ValueError(str(error)) from error


class PacienteSalida(BaseModel):
    """Paciente devuelto por la API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    nombre: str
    apellido: str
    carnet: str
    edad: int
    telefono: str
    departamento: Optional[str] = None
    fecha_registro: Optional[datetime] = None


class TriageEntrada(BaseModel):
    """Cuerpo de `POST /triage`.

    El largo mínimo del texto DEPENDE del paso:

    * **Relato inicial** (sin `caso_id`): al menos 3 caracteres. Menos que eso
      no da nada que extraer.
    * **Respuesta a una repregunta** (con `caso_id`): basta 1 carácter, porque
      las respuestas legítimas son "sí" y "no". Exigir 3 acá rompía el
      cuestionario, que es precisamente donde se responde con monosílabos.
    """

    paciente_id: int = Field(..., gt=0)
    texto_sintomas: str = Field(
        ...,
        min_length=1,
        description="Relato en texto libre, o respuesta a la pregunta previa.",
    )
    caso_id: Optional[int] = Field(
        None,
        gt=0,
        description=(
            "Caso 'parcial' que se continúa al responder una pregunta previa. "
            "Si se omite, se abre un caso nuevo."
        ),
    )

    @field_validator("texto_sintomas")
    @classmethod
    def _texto_no_vacio(cls, valor: str) -> str:
        limpio = valor.strip()
        if not limpio:
            raise ValueError("El texto de síntomas no puede estar vacío.")
        return limpio

    @model_validator(mode="after")
    def _largo_segun_el_paso(self) -> "TriageEntrada":
        if self.caso_id is None and len(self.texto_sintomas) < 3:
            raise ValueError(
                "Contanos un poco más: el relato inicial necesita al menos 3 "
                "caracteres."
            )
        return self


class CasoSalida(BaseModel):
    """Caso devuelto por la API — VISTA INTERNA (equipo médico / dashboard).

    ⚠️  Incluye `nivel_riesgo` y las banderas SNNOOP10. Este esquema NO debe
    exponerse a un canal de paciente: la comunicación al paciente se hace
    exclusivamente por `mob.notificaciones`.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    paciente_id: int
    texto_sintomas_original: str

    sintomas_sistemicos: Optional[bool] = None
    antecedente_neoplasia: Optional[bool] = None
    deficit_neurologico: Optional[bool] = None
    inicio_subito: Optional[bool] = None
    edad_inicio_atipica: Optional[bool] = None
    cambio_patron: Optional[bool] = None
    precipitado_valsalva: Optional[bool] = None
    dolor_posicional: Optional[bool] = None
    papiledema: Optional[bool] = None
    progresivo_atipico: Optional[bool] = None

    n_red_flags: Optional[int] = None
    nivel_riesgo: Optional[str] = None
    estado: str
    pregunta_pendiente: Optional[str] = None
    detalle_notificacion: Optional[str] = None
    confianza_baja: bool = False
    fecha: Optional[datetime] = None


class TriageSalida(BaseModel):
    """Respuesta de `POST /triage`.

    Attributes:
        caso: Estado interno completo del caso.
        pregunta: Pregunta de aclaración pendiente, si el intake no cerró.
        completado: True si el triage se cerró en esta llamada.
        notificado: True si Zavu confirmó la entrega del mensaje.
        mensaje_enviado: Copia EXACTA del texto que recibió el paciente. Se
            devuelve para auditoría y para la demo en vivo: permite verificar
            que no contiene terminología de clasificación.
        campos_sin_informacion: Banderas que quedaron en NULL ("no sé" o sin
            responder). NO se cuentan como ausentes. El equipo médico las
            necesita para saber qué falta antes de fiarse del nivel.
        campos_no_evaluados: Banderas que no se preguntan por diseño, con el
            motivo. Hoy `papiledema`: requiere fondo de ojo. Es una nota
            INTERNA — no se muestra al paciente.
        pregunta_numero: Número de la pregunta actual (1-based), o None si el
            cuestionario ya cerró.
        preguntas_totales: Total de preguntas del cuestionario. Lo calcula el
            backend desde la lista real, para que el frontend no lo hardcodee.
    """

    caso: CasoSalida
    pregunta: Optional[str] = None
    completado: bool = False
    notificado: bool = False
    mensaje_enviado: Optional[str] = None
    campos_sin_informacion: List[str] = Field(default_factory=list)
    campos_no_evaluados: Dict[str, str] = Field(default_factory=dict)
    pregunta_numero: Optional[int] = None
    preguntas_totales: int = 0


class HistorialSalida(BaseModel):
    """Respuesta de `GET /casos/{paciente_id}`."""

    paciente: PacienteSalida
    total: int
    casos: List[CasoSalida]


class ErrorSalida(BaseModel):
    """Cuerpo estándar de error."""

    detalle: str
