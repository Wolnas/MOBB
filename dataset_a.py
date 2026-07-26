#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dataset_a — Generador y validador de datos SINTÉTICOS para triage de cefaleas.

===============================================================================
  ⚠️  ADVERTENCIA: DATOS SINTÉTICOS — NO SON PACIENTES REALES  ⚠️
===============================================================================

  TODOS los registros producidos por este módulo son GENERADOS
  ARTIFICIALMENTE mediante un muestreo pseudoaleatorio (`random.Random`).

  * NO provienen de ninguna historia clínica.
  * NO provienen de ningún registro hospitalario, EHR, ni biobanco.
  * NO contienen datos personales de ninguna persona real, viva o fallecida.
  * NO han sido validados clínicamente contra ninguna cohorte.

  Cada fila es ruido estructurado: los "hallazgos" de un caso se muestrean
  de forma INDEPENDIENTE entre sí, cosa que NO ocurre en pacientes reales
  (p. ej. papiledema y déficit neurológico co-ocurren fuertemente en la
  clínica; aquí no).  Por tanto este dataset:

  * NO sirve para estimar prevalencias ni valores predictivos.
  * NO sirve para entrenar un modelo destinado a uso asistencial.
  * NO sustituye el juicio clínico ni ninguna guía de práctica.

  Uso previsto: pruebas de software, demos de pipelines, ejercicios docentes,
  carga de datos de prueba y benchmarking de rendimiento.

===============================================================================

Fundamento clínico del esquema
------------------------------
Las columnas booleanas reproducen el mnemónico **SNNOOP10**, propuesto para la
detección de banderas rojas ("red flags") en pacientes con cefalea:

    Do TP, Remmers A, Schytz HW, et al.
    "Red and orange flags for secondary headaches in clinical practice:
     SNNOOP10 list."
    Neurology. 2019;92(3):134-144. doi:10.1212/WNL.0000000000006697

Las probabilidades de muestreo están informadas por la literatura sobre
cefalea en tumor cerebral confirmado:

    Forsyth PA, Posner JB.
    "Headaches in patients with brain tumors: a study of 111 patients."
    Neurology. 1993;43(9):1678-1683. doi:10.1212/wnl.43.9.1678

  NOTA IMPORTANTE SOBRE LA CALIBRACIÓN: Forsyth & Posner describen
  CARACTERÍSTICAS SEMIOLÓGICAS de la cefalea tumoral (patrón tensional 77%,
  empeoramiento matutino 36%, náusea/vómito 40%, agravamiento con Valsalva...)
  y no las diez tasas SNNOOP10 usadas aquí.  Los valores de
  `PROBABILIDADES_RED_FLAGS` son por tanto PARÁMETROS DE CALIBRACIÓN
  INSPIRADOS en esa literatura, NO tasas extraídas de la publicación.
  No deben citarse como prevalencias reales.

Uso
---
    $ python dataset_a.py --n 500 --out casos.csv --seed 42
    $ python dataset_a.py --n 2000 --out - --seed 7      # '-' = stdout

    >>> from dataset_a import generar_dataset, validar_dataset
    >>> casos = generar_dataset(n=100, seed=42)
    >>> validar_dataset(casos).es_valido
    True

Sin dependencias externas: sólo biblioteca estándar de Python 3.9+.
"""

from __future__ import annotations

import argparse
import csv
import random
import sys
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

__all__ = [
    "RED_FLAGS",
    "SNNOOP10_DESCRIPCION",
    "PROBABILIDADES_RED_FLAGS",
    "EDAD_MINIMA_TIPICA",
    "EDAD_MAXIMA_TIPICA",
    "COLUMNAS",
    "NIVELES_RIESGO",
    "clasificar_riesgo",
    "es_edad_atipica",
    "generar_caso",
    "generar_dataset",
    "ResultadoValidacion",
    "validar_dataset",
    "escribir_csv",
    "main",
]

__version__ = "1.0.0"


# =============================================================================
# 1. ESQUEMA DE DATOS (SNNOOP10)
# =============================================================================

#: Nombres de las diez columnas booleanas de bandera roja, en orden canónico.
#: El orden se mantiene estable porque define el orden de columnas del CSV.
RED_FLAGS: tuple[str, ...] = (
    "sintomas_sistemicos",
    "antecedente_neoplasia",
    "deficit_neurologico",
    "inicio_subito",
    "edad_inicio_atipica",
    "cambio_patron",
    "precipitado_valsalva",
    "dolor_posicional",
    "papiledema",
    "progresivo_atipico",
)

#: Correspondencia entre cada columna y el ítem del mnemónico SNNOOP10
#: (Do et al., Neurology 2019;92(3):134-144).  Se usa en `--explicar` y sirve
#: como documentación viva del esquema.
SNNOOP10_DESCRIPCION: Dict[str, str] = {
    "sintomas_sistemicos": (
        "S — Systemic symptoms: fiebre, pérdida de peso, síndrome constitucional."
    ),
    "antecedente_neoplasia": (
        "N — Neoplasm in history: antecedente personal de cáncer (riesgo de metástasis)."
    ),
    "deficit_neurologico": (
        "N — Neurologic deficit: focalidad neurológica o alteración del nivel de "
        "conciencia (incluye disfunción autonómica)."
    ),
    "inicio_subito": (
        "O — Onset sudden: cefalea en trueno, pico de intensidad en <1 minuto."
    ),
    "edad_inicio_atipica": (
        "O — Older age: edad de inicio fuera del rango típico de cefalea primaria. "
        "DESVIACIÓN DOCUMENTADA: SNNOOP10 fija el umbral en >50 años; aquí se usa "
        "<5 o >65 años (ver EDAD_MINIMA_TIPICA / EDAD_MAXIMA_TIPICA)."
    ),
    "cambio_patron": (
        "P1 — Pattern change: cambio en el patrón o cefalea de novo en paciente "
        "con cefalea previa conocida."
    ),
    "precipitado_valsalva": (
        "P — Precipitated by Valsalva: desencadenada por tos, estornudo, esfuerzo "
        "o maniobra de Valsalva."
    ),
    "dolor_posicional": (
        "P — Positional headache: dolor claramente dependiente de la postura "
        "(sugiere hipo/hipertensión intracraneal)."
    ),
    "papiledema": (
        "P — Papilledema: edema de papila en el fondo de ojo."
    ),
    "progresivo_atipico": (
        "P — Progressive headache and atypical presentations: curso progresivo "
        "o presentación atípica."
    ),
}

# ---------------------------------------------------------------------------
# Umbrales de edad atípica.
# SNNOOP10 usa >50 años como bandera roja ("Older age").  Este proyecto adopta
# un criterio bimodal (pediátrico + geriátrico) por decisión de diseño del
# triage; se declara aquí como constante para que el umbral sea auditable y
# fácilmente ajustable a >50 si se quiere fidelidad estricta al mnemónico.
# ---------------------------------------------------------------------------
EDAD_MINIMA_TIPICA: int = 5    # edad < 5  -> atípica (inicio pediátrico precoz)
EDAD_MAXIMA_TIPICA: int = 65   # edad > 65 -> atípica (inicio geriátrico)

#: Rango admisible de edad en el dataset (años cumplidos), ambos inclusive.
EDAD_MIN_VALIDA: int = 0
EDAD_MAX_VALIDA: int = 120

#: Niveles de riesgo permitidos en la columna `nivel_riesgo`.
NIVELES_RIESGO: tuple[str, ...] = ("bajo", "seguimiento", "urgente")

#: Orden completo de columnas del CSV: identificación, edad, banderas, derivadas.
COLUMNAS: tuple[str, ...] = (
    ("caso_id", "edad") + RED_FLAGS + ("n_red_flags", "nivel_riesgo")
)


# =============================================================================
# 2. CLASIFICACIÓN DE RIESGO
# =============================================================================

def clasificar_riesgo(n_red_flags: int) -> str:
    """Asigna un nivel de triage según el número de banderas rojas presentes.

    Regla de corte (definida por este proyecto, no por la publicación original):

        0 banderas   -> "bajo"          sin criterios de alarma
        1-2 banderas -> "seguimiento"   requiere reevaluación / estudio dirigido
        3 o más      -> "urgente"       derivación / neuroimagen preferente

    Fuente clínica del conjunto de banderas:
        Do TP, Remmers A, Schytz HW, et al. "Red and orange flags for secondary
        headaches in clinical practice: SNNOOP10 list." Neurology.
        2019;92(3):134-144. doi:10.1212/WNL.0000000000006697

    ADVERTENCIA CLÍNICA: SNNOOP10 NO es una escala aditiva. La publicación
    original no pondera ni suma banderas: una sola bandera de alto peso
    (p. ej. papiledema o cefalea en trueno) obliga a estudio urgente por sí
    misma. El conteo simple que se usa aquí es una SIMPLIFICACIÓN para generar
    una etiqueta sintética coherente, y no debe emplearse para decidir sobre
    pacientes reales.

    Args:
        n_red_flags: Número de banderas rojas presentes. Entero >= 0.

    Returns:
        Uno de los literales de `NIVELES_RIESGO`: "bajo", "seguimiento" o
        "urgente".

    Raises:
        TypeError: Si `n_red_flags` no es un entero (los `bool` se rechazan
            explícitamente porque `isinstance(True, int)` es verdadero).
        ValueError: Si `n_red_flags` es negativo o excede el número de banderas
            definidas en `RED_FLAGS`.

    Examples:
        >>> clasificar_riesgo(0)
        'bajo'
        >>> clasificar_riesgo(2)
        'seguimiento'
        >>> clasificar_riesgo(3)
        'urgente'
    """
    if isinstance(n_red_flags, bool) or not isinstance(n_red_flags, int):
        raise TypeError(
            f"n_red_flags debe ser un entero, se recibió {type(n_red_flags).__name__}"
        )
    if n_red_flags < 0:
        raise ValueError(f"n_red_flags no puede ser negativo: {n_red_flags}")
    if n_red_flags > len(RED_FLAGS):
        raise ValueError(
            f"n_red_flags={n_red_flags} excede el máximo posible ({len(RED_FLAGS)})"
        )

    if n_red_flags == 0:
        return "bajo"
    if n_red_flags <= 2:
        return "seguimiento"
    return "urgente"


def es_edad_atipica(edad: int) -> bool:
    """Determina si la edad de inicio constituye bandera roja por edad.

    Criterio del proyecto: edad < `EDAD_MINIMA_TIPICA` (5 años) o edad >
    `EDAD_MAXIMA_TIPICA` (65 años). Es un valor DERIVADO de la edad, nunca
    muestreado al azar, para que el dataset sea internamente consistente.

    Fuente clínica: ítem "O — Older age" de SNNOOP10 (Do et al., Neurology
    2019). La publicación original usa >50 años; ver nota en
    `SNNOOP10_DESCRIPCION["edad_inicio_atipica"]`.

    Args:
        edad: Edad del caso en años cumplidos.

    Returns:
        True si la edad cae fuera del rango típico de cefalea primaria.

    Examples:
        >>> es_edad_atipica(3), es_edad_atipica(40), es_edad_atipica(80)
        (True, False, True)
    """
    return edad < EDAD_MINIMA_TIPICA or edad > EDAD_MAXIMA_TIPICA


# =============================================================================
# 3. GENERADOR DE CASOS SINTÉTICOS
# =============================================================================
#
#  ⚠️  Todo lo que sigue produce DATOS INVENTADOS por un PRNG.
#      Ninguna fila corresponde a una persona real.
#
# ---------------------------------------------------------------------------

#: Probabilidad marginal de cada bandera roja en el muestreo sintético.
#:
#: PARÁMETROS DE CALIBRACIÓN, NO PREVALENCIAS OBSERVADAS. Inspirados en la
#: serie de cefalea en tumor cerebral confirmado de Forsyth & Posner
#: (Neurology 1993;43(9):1678-1683, n=111), que describe características
#: semiológicas de la cefalea tumoral. Los números de abajo son una
#: traducción aproximada de ese perfil al vocabulario SNNOOP10, elegida para
#: que el dataset sintético tenga una mezcla de riesgo realista — no son
#: cifras extraíbles de la publicación y no deben citarse como tales.
#:
#: `edad_inicio_atipica` NO aparece aquí: se deriva de la edad muestreada
#: mediante `es_edad_atipica()`.
PROBABILIDADES_RED_FLAGS: Dict[str, float] = {
    "progresivo_atipico": 0.40,
    "precipitado_valsalva": 0.32,
    "cambio_patron": 0.20,
    "deficit_neurologico": 0.15,
    "dolor_posicional": 0.15,
    "sintomas_sistemicos": 0.10,
    "inicio_subito": 0.08,
    "papiledema": 0.06,
    "antecedente_neoplasia": 0.05,
}

#: Mezcla etaria del generador: (peso, edad_min, edad_max) inclusive.
#: Produce ~8% de casos pediátricos precoces y ~12% geriátricos, de modo que
#: `edad_inicio_atipica` resulte positiva en ~20% de las filas sin forzarla.
_MEZCLA_EDAD: tuple[tuple[float, int, int], ...] = (
    (0.08, 0, 4),      # lactantes / preescolares -> edad atípica
    (0.80, 5, 65),     # rango típico de cefalea primaria
    (0.12, 66, 95),    # adultos mayores -> edad atípica
)


def _muestrear_edad(rng: random.Random) -> int:
    """Muestrea una edad (años) de la mezcla `_MEZCLA_EDAD`. SINTÉTICO.

    Args:
        rng: Generador pseudoaleatorio ya sembrado.

    Returns:
        Edad entera dentro de [`EDAD_MIN_VALIDA`, `EDAD_MAX_VALIDA`].
    """
    umbral = rng.random()
    acumulado = 0.0
    for peso, edad_min, edad_max in _MEZCLA_EDAD:
        acumulado += peso
        if umbral < acumulado:
            return rng.randint(edad_min, edad_max)
    # Salvaguarda por error de redondeo en los pesos: cae en el último tramo.
    return rng.randint(_MEZCLA_EDAD[-1][1], _MEZCLA_EDAD[-1][2])


def generar_caso(
    rng: random.Random,
    caso_id: str,
    probabilidades: Optional[Mapping[str, float]] = None,
) -> Dict[str, Any]:
    """Genera UN caso sintético de cefalea con sus banderas rojas SNNOOP10.

    ⚠️  DATO SINTÉTICO: el caso devuelto NO corresponde a ningún paciente.
    Cada bandera se muestrea como un Bernoulli INDEPENDIENTE, lo cual es
    clínicamente irreal (las banderas correlacionan entre sí en pacientes
    reales). La independencia es deliberada: mantiene el generador simple y
    auditable, a costa de realismo epidemiológico.

    Procedimiento:
      1. Se muestrea la edad de `_MEZCLA_EDAD`.
      2. `edad_inicio_atipica` se DERIVA de la edad (`es_edad_atipica`).
      3. Las nueve banderas restantes se muestrean con `PROBABILIDADES_RED_FLAGS`.
      4. `n_red_flags` = suma de las diez booleanas.
      5. `nivel_riesgo` = `clasificar_riesgo(n_red_flags)`.

    Fuentes clínicas:
        - Esquema de banderas: Do TP, et al. Neurology. 2019;92(3):134-144.
        - Calibración de probabilidades: inspirada en Forsyth PA, Posner JB.
          Neurology. 1993;43(9):1678-1683 (ver nota en
          `PROBABILIDADES_RED_FLAGS`).

    Args:
        rng: Generador pseudoaleatorio sembrado, para reproducibilidad.
        caso_id: Identificador único del caso (p. ej. "SYN-000001"). El prefijo
            "SYN" marca el registro como sintético.
        probabilidades: Mapeo opcional {bandera: p} que sustituye a
            `PROBABILIDADES_RED_FLAGS`. `edad_inicio_atipica` se ignora si
            aparece, porque siempre se deriva de la edad.

    Returns:
        Diccionario con las claves de `COLUMNAS`; las banderas son `bool`,
        `edad` y `n_red_flags` son `int`, `caso_id` y `nivel_riesgo` son `str`.

    Raises:
        ValueError: Si alguna probabilidad queda fuera de [0, 1] o si se
            proporciona una bandera desconocida.

    Examples:
        >>> import random
        >>> generar_caso(random.Random(0), "SYN-000001")["caso_id"]
        'SYN-000001'
    """
    probs = dict(PROBABILIDADES_RED_FLAGS if probabilidades is None else probabilidades)
    probs.pop("edad_inicio_atipica", None)  # siempre derivada, nunca muestreada

    desconocidas = set(probs) - set(RED_FLAGS)
    if desconocidas:
        raise ValueError(
            f"Banderas desconocidas en 'probabilidades': {sorted(desconocidas)}"
        )
    for bandera, p in probs.items():
        if not 0.0 <= p <= 1.0:
            raise ValueError(f"Probabilidad fuera de [0,1] para '{bandera}': {p}")

    edad = _muestrear_edad(rng)

    caso: Dict[str, Any] = {"caso_id": caso_id, "edad": edad}
    for bandera in RED_FLAGS:
        if bandera == "edad_inicio_atipica":
            caso[bandera] = es_edad_atipica(edad)          # DERIVADA
        else:
            caso[bandera] = rng.random() < probs.get(bandera, 0.0)  # Bernoulli

    caso["n_red_flags"] = sum(bool(caso[b]) for b in RED_FLAGS)
    caso["nivel_riesgo"] = clasificar_riesgo(caso["n_red_flags"])
    return caso


def generar_dataset(
    n: int = 500,
    seed: Optional[int] = None,
    probabilidades: Optional[Mapping[str, float]] = None,
    prefijo_id: str = "SYN",
) -> List[Dict[str, Any]]:
    """Genera un dataset completo de `n` casos SINTÉTICOS de cefalea.

    ⚠️  NINGUNA fila representa a un paciente real. Ver la advertencia del
    encabezado del módulo antes de usar la salida para cualquier fin.

    Fuentes clínicas: Do TP, et al. Neurology. 2019;92(3):134-144 (esquema
    SNNOOP10); calibración inspirada en Forsyth PA, Posner JB. Neurology.
    1993;43(9):1678-1683.

    Args:
        n: Número de casos a generar. Debe ser >= 1.
        seed: Semilla del PRNG. Fijarla hace la generación reproducible bit a
            bit; `None` produce una salida distinta en cada ejecución.
        probabilidades: Sustituye a `PROBABILIDADES_RED_FLAGS` (ver
            `generar_caso`).
        prefijo_id: Prefijo de los identificadores. Por defecto "SYN" para que
            el origen sintético sea evidente en cualquier inspección del CSV.

    Returns:
        Lista de `n` diccionarios con las claves de `COLUMNAS`, con
        `caso_id` correlativo y único ("SYN-000001", "SYN-000002", ...).

    Raises:
        ValueError: Si `n` < 1, o si `probabilidades` es inválido.

    Examples:
        >>> casos = generar_dataset(n=3, seed=42)
        >>> len(casos), casos[0]["caso_id"]
        (3, 'SYN-000001')
        >>> generar_dataset(n=5, seed=1) == generar_dataset(n=5, seed=1)
        True
    """
    if not isinstance(n, int) or isinstance(n, bool):
        raise TypeError(f"n debe ser un entero, se recibió {type(n).__name__}")
    if n < 1:
        raise ValueError(f"n debe ser >= 1, se recibió {n}")

    rng = random.Random(seed)
    ancho = max(6, len(str(n)))
    return [
        generar_caso(rng, f"{prefijo_id}-{i:0{ancho}d}", probabilidades)
        for i in range(1, n + 1)
    ]


# =============================================================================
# 4. VALIDACIÓN
# =============================================================================

@dataclass
class ResultadoValidacion:
    """Informe de validación de un dataset sintético de cefaleas.

    Attributes:
        es_valido: True si no se detectó ningún error.
        errores: Mensajes de error, uno por problema detectado (truncado por
            categoría para no explotar en datasets grandes).
        n_filas: Número de filas inspeccionadas.
        resumen: Conteos agregados útiles para inspección rápida
            (distribución de `nivel_riesgo`, prevalencia de cada bandera).
    """

    es_valido: bool
    errores: List[str] = field(default_factory=list)
    n_filas: int = 0
    resumen: Dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:  # pragma: no cover - formato de presentación
        estado = "VÁLIDO" if self.es_valido else "INVÁLIDO"
        lineas = [f"Validación: {estado} ({self.n_filas} filas)"]
        lineas.extend(f"  - {e}" for e in self.errores)
        return "\n".join(lineas)

    def as_dict(self) -> Dict[str, Any]:
        """Devuelve el informe como diccionario serializable (p. ej. a JSON)."""
        return asdict(self)


#: Número máximo de errores reportados por categoría, para acotar la salida.
_MAX_ERRORES_POR_CATEGORIA = 10


def validar_dataset(
    casos: Sequence[Mapping[str, Any]],
    estricto: bool = False,
) -> ResultadoValidacion:
    """Valida la integridad estructural y lógica de un dataset de cefaleas.

    Comprobaciones realizadas:
      1. **Columnas**: cada fila contiene todas las claves de `COLUMNAS`.
      2. **IDs únicos**: `caso_id` no se repite y no está vacío.
      3. **Edad**: entero dentro de [`EDAD_MIN_VALIDA`, `EDAD_MAX_VALIDA`]
         (0-120 años).
      4. **Nivel de riesgo**: pertenece a `NIVELES_RIESGO` y es coherente con
         `clasificar_riesgo(n_red_flags)`.
      5. **Conteo de banderas**: `n_red_flags` coincide exactamente con la suma
         de las diez columnas booleanas de `RED_FLAGS`.
      6. **Coherencia de la derivada**: `edad_inicio_atipica` coincide con
         `es_edad_atipica(edad)`.

    La comprobación (6) es específica de este generador: la bandera de edad es
    un valor derivado, así que cualquier discrepancia indica corrupción del
    dataset o edición manual del CSV.

    Fuente clínica del esquema validado: Do TP, Remmers A, Schytz HW, et al.
    "Red and orange flags for secondary headaches in clinical practice:
    SNNOOP10 list." Neurology. 2019;92(3):134-144.

    Args:
        casos: Secuencia de filas (dict o mapeo) a validar. Acepta tanto la
            salida directa de `generar_dataset` (tipos nativos) como filas
            leídas de CSV (strings), que se normalizan antes de comparar.
        estricto: Si True, lanza `ValueError` al encontrar el primer conjunto
            de errores en lugar de devolver el informe.

    Returns:
        `ResultadoValidacion` con el veredicto, la lista de errores y un
        resumen agregado.

    Raises:
        ValueError: Sólo si `estricto=True` y el dataset es inválido.

    Examples:
        >>> validar_dataset(generar_dataset(n=50, seed=3)).es_valido
        True
        >>> malo = generar_dataset(n=2, seed=3)
        >>> malo[1]["caso_id"] = malo[0]["caso_id"]
        >>> validar_dataset(malo).es_valido
        False
    """
    errores: List[str] = []
    n_filas = len(casos)

    if n_filas == 0:
        errores.append("El dataset está vacío (0 filas).")
        resultado = ResultadoValidacion(False, errores, 0, {})
        if estricto:
            raise ValueError(str(resultado))
        return resultado

    vistos: Dict[str, int] = {}
    conteo_riesgo: Dict[str, int] = {nivel: 0 for nivel in NIVELES_RIESGO}
    conteo_banderas: Dict[str, int] = {b: 0 for b in RED_FLAGS}

    # Contadores por categoría para truncar la salida sin perder el total.
    totales: Dict[str, int] = {}

    def _registrar(categoria: str, mensaje: str) -> None:
        totales[categoria] = totales.get(categoria, 0) + 1
        if totales[categoria] <= _MAX_ERRORES_POR_CATEGORIA:
            errores.append(mensaje)

    for i, fila in enumerate(casos):
        ref = f"fila {i}"

        # --- (1) columnas presentes -----------------------------------------
        faltantes = [c for c in COLUMNAS if c not in fila]
        if faltantes:
            _registrar("columnas", f"{ref}: faltan columnas {faltantes}")
            continue  # sin columnas no tiene sentido seguir validando la fila

        caso_id = str(fila["caso_id"]).strip()
        ref = f"caso_id={caso_id!r} ({ref})"

        # --- (2) IDs únicos y no vacíos -------------------------------------
        if not caso_id:
            _registrar("id_vacio", f"{ref}: caso_id vacío")
        elif caso_id in vistos:
            _registrar(
                "id_duplicado",
                f"{ref}: caso_id duplicado (visto antes en fila {vistos[caso_id]})",
            )
        else:
            vistos[caso_id] = i

        # --- (3) edad en rango ----------------------------------------------
        edad = _a_entero(fila["edad"])
        if edad is None:
            _registrar("edad_tipo", f"{ref}: edad no es un entero: {fila['edad']!r}")
        elif not EDAD_MIN_VALIDA <= edad <= EDAD_MAX_VALIDA:
            _registrar(
                "edad_rango",
                f"{ref}: edad {edad} fuera del rango "
                f"[{EDAD_MIN_VALIDA}, {EDAD_MAX_VALIDA}]",
            )

        # --- banderas booleanas ---------------------------------------------
        banderas: Dict[str, Optional[bool]] = {
            b: _a_booleano(fila[b]) for b in RED_FLAGS
        }
        invalidas = [b for b, v in banderas.items() if v is None]
        if invalidas:
            _registrar(
                "bandera_tipo",
                f"{ref}: valor no booleano en {invalidas}",
            )
        for b, v in banderas.items():
            if v:
                conteo_banderas[b] += 1

        # --- (5) n_red_flags == suma real de booleanas ----------------------
        n_declarado = _a_entero(fila["n_red_flags"])
        n_real = sum(1 for v in banderas.values() if v)
        if n_declarado is None:
            _registrar(
                "conteo_tipo",
                f"{ref}: n_red_flags no es un entero: {fila['n_red_flags']!r}",
            )
        elif not invalidas and n_declarado != n_real:
            _registrar(
                "conteo_incoherente",
                f"{ref}: n_red_flags={n_declarado} pero la suma real es {n_real}",
            )

        # --- (4) nivel de riesgo válido y coherente -------------------------
        nivel = str(fila["nivel_riesgo"]).strip()
        if nivel not in NIVELES_RIESGO:
            _registrar(
                "riesgo_invalido",
                f"{ref}: nivel_riesgo {nivel!r} no está en {list(NIVELES_RIESGO)}",
            )
        else:
            conteo_riesgo[nivel] += 1
            base = n_declarado if n_declarado is not None else n_real
            if 0 <= base <= len(RED_FLAGS):
                esperado = clasificar_riesgo(base)
                if nivel != esperado:
                    _registrar(
                        "riesgo_incoherente",
                        f"{ref}: nivel_riesgo={nivel!r} pero con {base} banderas "
                        f"debería ser {esperado!r}",
                    )

        # --- (6) coherencia de la bandera derivada de la edad ---------------
        if edad is not None and banderas["edad_inicio_atipica"] is not None:
            esperada = es_edad_atipica(edad)
            if banderas["edad_inicio_atipica"] != esperada:
                _registrar(
                    "edad_derivada",
                    f"{ref}: edad_inicio_atipica="
                    f"{banderas['edad_inicio_atipica']} incoherente con edad={edad} "
                    f"(esperado {esperada})",
                )

    # Nota de truncamiento, para no ocultar la magnitud real del problema.
    for categoria, total in sorted(totales.items()):
        if total > _MAX_ERRORES_POR_CATEGORIA:
            errores.append(
                f"... y {total - _MAX_ERRORES_POR_CATEGORIA} error(es) más "
                f"de tipo '{categoria}' (total {total})"
            )

    resumen = {
        "n_filas": n_filas,
        "ids_unicos": len(vistos),
        "distribucion_riesgo": conteo_riesgo,
        "prevalencia_banderas": {
            b: round(c / n_filas, 4) for b, c in conteo_banderas.items()
        },
    }

    resultado = ResultadoValidacion(
        es_valido=not errores,
        errores=errores,
        n_filas=n_filas,
        resumen=resumen,
    )
    if estricto and not resultado.es_valido:
        raise ValueError(str(resultado))
    return resultado


def _a_entero(valor: Any) -> Optional[int]:
    """Normaliza un valor a `int`; devuelve None si no es convertible.

    Permite validar tanto datasets en memoria (int nativos) como filas leídas
    de un CSV (strings). Rechaza `bool` y flotantes no enteros.
    """
    if isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        return valor
    if isinstance(valor, float):
        return int(valor) if valor.is_integer() else None
    try:
        return int(str(valor).strip())
    except (TypeError, ValueError):
        return None


#: Representaciones textuales aceptadas al leer booleanos desde CSV.
_VERDADEROS = frozenset({"true", "1", "yes", "y", "si", "sí", "t", "verdadero"})
_FALSOS = frozenset({"false", "0", "no", "n", "f", "falso", ""})


def _a_booleano(valor: Any) -> Optional[bool]:
    """Normaliza un valor a `bool`; devuelve None si no es interpretable.

    Acepta booleanos nativos, 0/1 y las cadenas de `_VERDADEROS` / `_FALSOS`
    (sin distinguir mayúsculas), de modo que un CSV re-leído valide igual que
    el dataset original en memoria.
    """
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, int) and valor in (0, 1):
        return bool(valor)
    if isinstance(valor, str):
        texto = valor.strip().lower()
        if texto in _VERDADEROS:
            return True
        if texto in _FALSOS:
            return False
    return None


# =============================================================================
# 5. SALIDA CSV
# =============================================================================

#: Cabecera de aviso escrita como comentario al inicio del CSV.
#: Empieza por '#' para que la mayoría de lectores la puedan saltar
#: (`pandas.read_csv(..., comment='#')`) y para que nadie confunda el fichero
#: con un export clínico.
_AVISO_CSV = (
    "# DATOS SINTETICOS GENERADOS ARTIFICIALMENTE - NO SON PACIENTES REALES\n"
    "# Generado por dataset_a.py v{version} (proyecto de triage de cefaleas)\n"
    "# Esquema: SNNOOP10 (Do et al., Neurology 2019;92(3):134-144)\n"
    "# Calibracion inspirada en Forsyth & Posner, Neurology 1993;43(9):1678-1683\n"
    "# NO usar para decisiones clinicas, entrenamiento asistencial ni epidemiologia.\n"
)


def escribir_csv(
    casos: Iterable[Mapping[str, Any]],
    destino: str,
    incluir_aviso: bool = True,
) -> int:
    """Escribe los casos sintéticos en un fichero CSV (o en stdout).

    Las banderas booleanas se serializan como "True"/"False", que
    `_a_booleano` sabe releer, de modo que un ciclo escribir→leer→validar es
    idempotente.

    Args:
        casos: Filas a escribir, con las claves de `COLUMNAS`.
        destino: Ruta del CSV de salida, o "-" para escribir en stdout.
        incluir_aviso: Si True (por defecto), antepone `_AVISO_CSV` como
            líneas de comentario que marcan el fichero como sintético. NO se
            recomienda desactivarlo salvo que el consumidor no tolere
            comentarios.

    Returns:
        Número de filas de datos escritas (sin contar cabecera ni aviso).

    Raises:
        OSError: Si el destino no se puede abrir para escritura.
    """
    filas = list(casos)
    a_stdout = destino == "-"
    manejador = (
        sys.stdout
        if a_stdout
        else open(destino, "w", newline="", encoding="utf-8")
    )
    try:
        if incluir_aviso:
            manejador.write(_AVISO_CSV.format(version=__version__))
        escritor = csv.DictWriter(manejador, fieldnames=list(COLUMNAS))
        escritor.writeheader()
        for fila in filas:
            escritor.writerow({c: fila[c] for c in COLUMNAS})
    finally:
        if not a_stdout:
            manejador.close()
    return len(filas)


# =============================================================================
# 6. CLI
# =============================================================================

def _construir_parser() -> argparse.ArgumentParser:
    """Construye el parser de argumentos de la línea de comandos."""
    parser = argparse.ArgumentParser(
        prog="dataset_a",
        description=(
            "Genera un dataset SINTETICO de triage de cefaleas con banderas "
            "rojas SNNOOP10. LOS DATOS NO CORRESPONDEN A PACIENTES REALES."
        ),
        epilog=(
            "Fuentes: Do TP et al., Neurology 2019;92(3):134-144 (SNNOOP10); "
            "Forsyth PA & Posner JB, Neurology 1993;43(9):1678-1683 "
            "(calibracion). Uso previsto: pruebas de software y docencia."
        ),
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--n",
        type=int,
        default=500,
        metavar="CASOS",
        help="Cantidad de casos sintéticos a generar.",
    )
    parser.add_argument(
        "--out",
        type=str,
        default="dataset_a_sintetico.csv",
        metavar="RUTA",
        help="Fichero CSV de salida ('-' para escribir en stdout).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        metavar="SEMILLA",
        help="Semilla del PRNG para reproducibilidad exacta.",
    )
    parser.add_argument(
        "--sin-aviso",
        dest="incluir_aviso",
        action="store_false",
        help="No escribir la cabecera de comentarios 'DATOS SINTETICOS'.",
    )
    parser.add_argument(
        "--explicar",
        action="store_true",
        help="Mostrar el esquema SNNOOP10 y sus fuentes, y salir.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Punto de entrada del CLI: genera, valida y escribe el dataset.

    Flujo: parsea argumentos -> genera `--n` casos con `--seed` -> valida el
    resultado -> escribe el CSV en `--out` -> imprime un resumen por stderr
    (stderr para no contaminar la salida cuando `--out -` vuelca a stdout).

    Args:
        argv: Argumentos de línea de comandos. `None` usa `sys.argv[1:]`.

    Returns:
        Código de salida: 0 si todo fue bien, 1 si la validación falló,
        2 si los argumentos son inválidos.
    """
    args = _construir_parser().parse_args(argv)

    if args.explicar:
        print("Esquema SNNOOP10 — banderas rojas de cefalea secundaria")
        print("Fuente: Do TP, Remmers A, Schytz HW, et al. Neurology.")
        print("        2019;92(3):134-144. doi:10.1212/WNL.0000000000006697\n")
        for bandera in RED_FLAGS:
            p = PROBABILIDADES_RED_FLAGS.get(bandera)
            tasa = f"p={p:.2f}" if p is not None else "derivada de la edad"
            print(f"  {bandera:24s} [{tasa}]")
            print(f"      {SNNOOP10_DESCRIPCION[bandera]}")
        print("\nCortes de triage: 0 -> bajo | 1-2 -> seguimiento | 3+ -> urgente")
        print("\n*** TODOS LOS DATOS GENERADOS SON SINTETICOS, NO REALES ***")
        return 0

    if args.n < 1:
        print(f"error: --n debe ser >= 1 (se recibió {args.n})", file=sys.stderr)
        return 2

    casos = generar_dataset(n=args.n, seed=args.seed)

    # Se valida SIEMPRE antes de escribir: un generador con un bug no debe
    # producir silenciosamente un CSV incoherente.
    informe = validar_dataset(casos)
    if not informe.es_valido:
        print("error: el dataset generado no pasó la validación", file=sys.stderr)
        print(informe, file=sys.stderr)
        return 1

    escritas = escribir_csv(casos, args.out, incluir_aviso=args.incluir_aviso)

    destino = "stdout" if args.out == "-" else args.out
    dist = informe.resumen["distribucion_riesgo"]
    print(
        f"[dataset_a] {escritas} casos SINTETICOS escritos en {destino} "
        f"(seed={args.seed})",
        file=sys.stderr,
    )
    print(
        "[dataset_a] riesgo: "
        + " | ".join(f"{k}={v}" for k, v in dist.items()),
        file=sys.stderr,
    )
    print(
        "[dataset_a] RECORDATORIO: datos artificiales, NO pacientes reales.",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
