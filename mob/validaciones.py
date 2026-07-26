# -*- coding: utf-8 -*-
"""Validaciones de entrada de Mob (teléfono boliviano, texto libre)."""

from __future__ import annotations

import re

#: Prefijo internacional de Bolivia.
PREFIJO_BOLIVIA = "+591"

#: Longitud del número nacional boliviano (sin prefijo).
LONGITUD_NACIONAL = 8

#: Formatos aceptados: "+591XXXXXXXX", "591XXXXXXXX" o "XXXXXXXX".
#: Se toleran espacios, guiones y paréntesis, que se eliminan antes de validar.
_PATRON_TELEFONO = re.compile(r"^(?:\+?591)?(\d{8})$")

#: Dígitos iniciales de líneas móviles en Bolivia (6 y 7). Las fijas empiezan
#: por 2/3/4. No se rechazan las fijas —la especificación pide sólo 8 dígitos—
#: pero `es_movil()` permite avisar de que un SMS/Telegram no llegará a un fijo.
_INICIALES_MOVIL = ("6", "7")

#: Longitud mínima de texto de síntomas para intentar una extracción útil.
LONGITUD_MINIMA_SINTOMAS = 3

#: Carnet de identidad boliviano. Deliberadamente PERMISIVO: se aceptan de 4 a
#: 15 caracteres alfanuméricos, con guiones o espacios opcionales, porque el CI
#: boliviano admite formas muy distintas (dígitos solos, con complemento
#: alfanumérico "1K", con sigla de expedición "SC", "LP"...). Una validación
#: estricta rechazaría carnets legítimos y dejaría gente fuera del sistema.
_PATRON_CARNET = re.compile(r"^[A-Z0-9][A-Z0-9\-\s]{2,14}$")


class TelefonoInvalido(ValueError):
    """El teléfono no cumple el formato boliviano esperado."""


class CarnetInvalido(ValueError):
    """El carnet de identidad no tiene una forma aceptable."""


def normalizar_carnet(carnet: str) -> str:
    """Valida y normaliza un carnet de identidad boliviano.

    Normaliza a mayúsculas y colapsa espacios internos, para que "1234567 sc" y
    "1234567  SC" no se registren como dos personas distintas — la columna
    `pacientes.carnet` es UNIQUE y es la clave con la que se asocia al paciente
    con sus casos.

    NO se valida el dígito verificador ni la sigla de expedición: el CI
    boliviano tiene demasiadas variantes válidas y rechazar una legítima
    dejaría a alguien sin poder registrarse.

    ⚠️  DATO PERSONAL SENSIBLE: identifica directamente a una persona real. No
    debe loguearse, ni exportarse a datos de prueba, ni viajar en una respuesta
    destinada a un canal de paciente.

    Args:
        carnet: Carnet tal como lo escribió el usuario.

    Returns:
        Carnet normalizado, p. ej. "1234567 SC".

    Raises:
        CarnetInvalido: Si está vacío o no tiene entre 4 y 15 caracteres
            alfanuméricos.

    Examples:
        >>> normalizar_carnet(" 1234567 sc ")
        '1234567 SC'
        >>> normalizar_carnet("12")
        Traceback (most recent call last):
        ...
        mob.validaciones.CarnetInvalido: ...
    """
    if not isinstance(carnet, str):
        raise CarnetInvalido("El carnet debe ser una cadena de texto.")

    limpio = re.sub(r"\s+", " ", carnet.strip().upper())
    if not limpio:
        raise CarnetInvalido("El carnet no puede estar vacío.")
    if not _PATRON_CARNET.match(limpio):
        raise CarnetInvalido(
            f"Carnet inválido: {carnet!r}. Se esperan entre 4 y 15 caracteres "
            "alfanuméricos (se admiten guiones y espacios)."
        )
    return limpio


def normalizar_telefono(telefono: str) -> str:
    """Valida y normaliza un teléfono boliviano a formato E.164.

    Acepta "+59171234567", "59171234567", "71234567" y variantes con espacios,
    guiones o paréntesis. Devuelve siempre "+591XXXXXXXX", de modo que la
    columna `pacientes.telefono` (UNIQUE) no acumule duplicados por formato.

    Args:
        telefono: Número tal como lo escribió el usuario.

    Returns:
        Número normalizado, p. ej. "+59171234567".

    Raises:
        TelefonoInvalido: Si no son 8 dígitos nacionales, con o sin prefijo 591.

    Examples:
        >>> normalizar_telefono("71234567")
        '+59171234567'
        >>> normalizar_telefono("+591 7 123 4567")
        '+59171234567'
        >>> normalizar_telefono("123")
        Traceback (most recent call last):
        ...
        mob.validaciones.TelefonoInvalido: ...
    """
    if not isinstance(telefono, str):
        raise TelefonoInvalido("El teléfono debe ser una cadena de texto.")

    limpio = re.sub(r"[\s\-().]", "", telefono.strip())
    if not limpio:
        raise TelefonoInvalido("El teléfono no puede estar vacío.")

    coincidencia = _PATRON_TELEFONO.match(limpio)
    if not coincidencia:
        raise TelefonoInvalido(
            f"Formato de teléfono boliviano inválido: {telefono!r}. "
            f"Se espera +591 seguido de {LONGITUD_NACIONAL} dígitos, "
            f"o {LONGITUD_NACIONAL} dígitos solos."
        )
    return f"{PREFIJO_BOLIVIA}{coincidencia.group(1)}"


def es_movil(telefono_normalizado: str) -> bool:
    """Indica si un número normalizado parece una línea móvil boliviana.

    Se usa sólo para advertir: un mensaje de Zavu por SMS o Telegram no llega
    a una línea fija. No bloquea el registro.

    Args:
        telefono_normalizado: Número en formato "+591XXXXXXXX".

    Returns:
        True si el primer dígito nacional es 6 o 7.
    """
    nacional = telefono_normalizado.removeprefix(PREFIJO_BOLIVIA)
    return nacional[:1] in _INICIALES_MOVIL


def validar_texto_sintomas(texto: str) -> str:
    """Valida y limpia el texto libre de síntomas.

    Args:
        texto: Relato del paciente.

    Returns:
        Texto sin espacios sobrantes en los extremos.

    Raises:
        ValueError: Si el texto está vacío o es demasiado corto para extraer
            algo útil. El endpoint lo traduce a HTTP 422.
    """
    if not isinstance(texto, str):
        raise ValueError("El texto de síntomas debe ser una cadena.")
    limpio = texto.strip()
    if not limpio:
        raise ValueError("El texto de síntomas no puede estar vacío.")
    if len(limpio) < LONGITUD_MINIMA_SINTOMAS:
        raise ValueError(
            f"El texto de síntomas es demasiado corto "
            f"(mínimo {LONGITUD_MINIMA_SINTOMAS} caracteres)."
        )
    return limpio
