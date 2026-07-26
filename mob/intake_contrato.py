# -*- coding: utf-8 -*-
"""Contrato que `mob` espera del módulo `intake_paciente`.

⚠️  CONTRATO ASUMIDO, NO ACORDADO
    `intake_paciente` no existía en el repositorio al escribir este backend.
    Las firmas de abajo son las que `mob.triage_service` invoca. Si el módulo
    real del equipo tiene otras, hay DOS opciones y ninguna toca los endpoints:
      1. Ajustar el adaptador de `mob/triage_service.py` (una función).
      2. Envolver el módulo real en un objeto que cumpla `ProtocoloIntake`.

DESVIACIÓN RESPECTO DEL PEDIDO ORIGINAL
    La especificación describía `siguiente_pregunta()` y `finalizar_triage()`
    sin argumentos, lo que implicaría estado a nivel de módulo. En un servidor
    web eso es inseguro: dos pacientes atendidos en paralelo se pisarían el
    estado (FastAPI sirve peticiones concurrentes). Por eso ambas reciben
    explícitamente el `EstadoIntake` de la conversación. Es el mismo flujo, con
    el estado hecho explícito en lugar de global.

Fuente clínica de los diez campos extraídos:
    Do TP, Remmers A, Schytz HW, et al. "Red and orange flags for secondary
    headaches in clinical practice: SNNOOP10 list."
    Neurology. 2019;92(3):134-144. doi:10.1212/WNL.0000000000006697
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Protocol, runtime_checkable


@runtime_checkable
class EstadoIntakeLike(Protocol):
    """Estado de una conversación de intake en curso.

    Attributes:
        edad: Edad del paciente, necesaria para derivar `edad_inicio_atipica`.
        campos: Mapeo {bandera SNNOOP10: True | False | None}. `None` significa
            "todavía no se sabe", distinto de `False` ("se evaluó y no está").
    """

    edad: int
    campos: Dict[str, Optional[bool]]


@runtime_checkable
class ResultadoTriageLike(Protocol):
    """Resultado de cerrar un triage.

    Attributes:
        campos: Las diez banderas ya resueltas a booleano.
        n_red_flags: Suma de banderas presentes (0-10).
        nivel_riesgo: "bajo" | "seguimiento" | "urgente", calculado por
            `dataset_a.clasificar_riesgo`. Campo INTERNO: nunca llega al
            paciente como texto.
    """

    campos: Dict[str, bool]
    n_red_flags: int
    nivel_riesgo: str


@runtime_checkable
class ProtocoloIntake(Protocol):
    """Interfaz mínima que `mob` necesita de `intake_paciente`."""

    def procesar_mensaje(
        self,
        texto: str,
        edad: int,
        estado: Optional[EstadoIntakeLike] = None,
    ) -> EstadoIntakeLike:
        """Extrae campos SNNOOP10 del texto libre y actualiza el estado."""
        ...

    def siguiente_pregunta(self, estado: EstadoIntakeLike) -> Optional[str]:
        """Devuelve la próxima pregunta a hacer, o None si no faltan datos."""
        ...

    def finalizar_triage(
        self,
        estado: EstadoIntakeLike,
        clasificador: Any = None,
    ) -> ResultadoTriageLike:
        """Cierra el triage y calcula n_red_flags y nivel_riesgo."""
        ...


def estado_a_dict(estado: EstadoIntakeLike) -> Mapping[str, Optional[bool]]:
    """Extrae el mapeo de campos de un estado de intake, sea cual sea su tipo.

    Tolera tanto objetos con atributo `.campos` como diccionarios planos, para
    que un `intake_paciente` de terceros encaje sin adaptador.

    Args:
        estado: Estado devuelto por `procesar_mensaje`.

    Returns:
        Mapeo {bandera: True | False | None}.

    Raises:
        TypeError: Si el estado no expone sus campos de ninguna forma conocida.
    """
    if hasattr(estado, "campos"):
        return estado.campos
    if isinstance(estado, Mapping):
        return estado.get("campos", estado)  # type: ignore[return-value]
    raise TypeError(
        f"El estado de intake no expone 'campos': {type(estado).__name__}"
    )
