#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
intake_paciente — Extracción de banderas rojas SNNOOP10 desde texto libre.

===============================================================================
  ⚠️  IMPLEMENTACIÓN DE REFERENCIA ESCRITA POR CLAUDE  ⚠️
===============================================================================

  Este módulo NO existía en el repositorio. Se escribió para que `mob` tenga
  algo real contra qué correr y la demo funcione de punta a punta.

  Es un extractor POR PALABRAS CLAVE, no un modelo de lenguaje:
    * NO entiende negaciones complejas ("no diría que fue de golpe").
    * NO entiende ironía, jerga regional ni errores de tipeo severos.
    * Su cobertura depende de que el paciente use las palabras previstas.

  Si el equipo ya tiene un `intake_paciente` real (con LLM o reglas propias),
  ESTE ARCHIVO DEBE REEMPLAZARSE. `mob` lo consume a través del contrato
  documentado en `mob/intake_contrato.py`, así que sustituirlo no obliga a
  tocar los endpoints.

===============================================================================

Fuente clínica
--------------
Los diez campos extraídos son el mnemónico SNNOOP10:

    Do TP, Remmers A, Schytz HW, et al.
    "Red and orange flags for secondary headaches in clinical practice:
     SNNOOP10 list."
    Neurology. 2019;92(3):134-144. doi:10.1212/WNL.0000000000006697

Este módulo CLASIFICA RIESGO PARA PRIORIZAR DERIVACIÓN. NUNCA DIAGNOSTICA.
Ninguna de sus salidas es una conclusión médica.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

import dataset_a

logger = logging.getLogger(__name__)

__all__ = [
    "EstadoIntake",
    "ResultadoTriage",
    "procesar_mensaje",
    "siguiente_pregunta",
    "finalizar_triage",
    "MAX_PREGUNTAS",
]

#: Máximo de preguntas del cuestionario. Se ajusta automáticamente al total de
#: `_PREGUNTAS` (definido más abajo), de modo que el cuestionario recorra TODAS
#: las banderas interrogables antes de cerrar el caso.
#:
#: Antes valía 3, lo que dejaba 5 banderas sin preguntar y las contaba como
#: ausentes al cerrar — subestimando el riesgo. Se sube al total porque en un
#: formulario web responder ocho preguntas cuesta segundos, y los datos
#: completos valen más que el ahorro de tiempo.
MAX_PREGUNTAS: int  # se asigna tras definir `_PREGUNTAS`

#: Campo derivado de la edad, nunca extraído del texto (igual que en dataset_a).
CAMPO_DERIVADO = "edad_inicio_atipica"


def _normalizar(texto: str) -> str:
    """Pasa a minúsculas y quita tildes, para que 'súbito' == 'subito'."""
    sin_tildes = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in sin_tildes if unicodedata.category(c) != "Mn")


# -----------------------------------------------------------------------------
# Patrones de extracción.
#
# Para cada bandera SNNOOP10: expresiones que sugieren PRESENCIA. La ausencia
# explícita se detecta con `_NEGACIONES` aplicadas a la misma frase.
#
# Estos patrones son un punto de partida razonable en español boliviano, NO una
# herramienta validada. Cualquier despliegue real necesita evaluarlos contra
# transcripciones reales antes de confiar en ellos.
# -----------------------------------------------------------------------------
_PATRONES: Dict[str, List[str]] = {
    "sintomas_sistemicos": [
        r"\bfiebre\b", r"\bescalofrios?\b", r"\btemperatura\b",
        r"\bbaje de peso\b", r"\bperdi(?:da)? de peso\b", r"\badelgac\w+",
        r"\bsudoracion nocturna\b", r"\bmalestar general\b",
    ],
    "antecedente_neoplasia": [
        r"\bcancer\b", r"\btumor\b", r"\boncolog\w+", r"\bquimioterapia\b",
        r"\bradioterapia\b", r"\bmetastasis\b", r"\bneoplasia\b",
    ],
    # Incluye los síntomas visuales referidos por el paciente. Antes estaban
    # bajo `papiledema`, pero el papiledema es un hallazgo de fondo de ojo y no
    # puede inferirse de un relato; la alteración visual sí es un síntoma
    # neurológico legítimo, así que el dato se conserva acá en vez de perderse.
    "deficit_neurologico": [
        r"\bno puedo mover\b", r"\bdebilidad\b", r"\badormec\w+",
        r"\bhormigueo\b", r"\bveo doble\b", r"\bvision doble\b",
        r"\bse me traba la lengua\b", r"\bno puedo hablar\b",
        r"\bconvuls\w+", r"\bdesmay\w+", r"\bperdi el conocimiento\b",
        r"\bmedio cuerpo\b", r"\bparalisis\b", r"\bconfus\w+",
        r"\bvision borrosa\b", r"\bveo borroso\b",
        r"\bse me nubla la vista\b", r"\bperdida de vision\b",
    ],
    "inicio_subito": [
        r"\bde golpe\b", r"\bde repente\b", r"\brepentin\w+", r"\bsubito\b",
        r"\bde un momento a otro\b", r"\bcomo un trueno\b",
        r"\bel peor dolor de mi vida\b", r"\ben segundos\b",
    ],
    "cambio_patron": [
        r"\bdistinto a lo normal\b", r"\bdiferente a mis dolores\b",
        r"\bnunca me habia dolido asi\b", r"\bcambio\b", r"\bempeor\w+",
        r"\bmas fuerte que antes\b", r"\bya no es el mismo\b",
    ],
    "precipitado_valsalva": [
        r"\bal toser\b", r"\bcuando toso\b", r"\bal estornudar\b",
        r"\bal agacharme\b", r"\bal hacer fuerza\b", r"\bal pujar\b",
        r"\bcon el esfuerzo\b", r"\bal levantar peso\b", r"\bal correr\b",
    ],
    "dolor_posicional": [
        r"\bal acostarme\b", r"\bal pararme\b", r"\bal levantarme\b",
        r"\bcuando me siento\b", r"\bsegun la posicion\b",
        r"\bpeor de pie\b", r"\bpeor acostad\w+", r"\bal inclinarme\b",
    ],
    # `papiledema` NO figura acá a propósito: es un hallazgo de fondo de ojo.
    # Ni el texto libre ni el cuestionario pueden establecerlo, así que la
    # bandera queda siempre en None. Ver `CAMPOS_NO_INTERROGABLES`.
    "progresivo_atipico": [
        r"\bcada vez peor\b", r"\bva empeorando\b", r"\bprogresi\w+",
        r"\bmas seguido\b", r"\bmas intenso cada\b", r"\bno se me pasa\b",
        r"\bhace semanas\b", r"\bhace meses\b",
    ],
}

#: Marcas de negación que invierten una coincidencia dentro de la misma frase.
_NEGACIONES = (
    "no ", "sin ", "nunca ", "ninguna ", "ningun ", "jamas ", "tampoco ",
    "niego ", "negativo",
)

# -----------------------------------------------------------------------------
# Banderas que NO se le preguntan al paciente.
#
# `papiledema` es un HALLAZGO DE EXAMEN FÍSICO: sólo se constata con fondo de
# ojo. Preguntarle a alguien "¿tenés papiledema?" no tiene sentido, y usar
# síntomas visuales como sustituto sería atribuirle un hallazgo objetivo a un
# relato subjetivo. Queda SIEMPRE en None ("no evaluado"), nunca en False: no
# es que se descartó, es que todavía no se miró.
#
# La nota es INTERNA, para el equipo médico. El paciente no la ve.
#
# `edad_inicio_atipica` tampoco se pregunta: se deriva de la edad capturada en
# el registro (`dataset_a.es_edad_atipica`, <5 o >65 años).
# -----------------------------------------------------------------------------
CAMPOS_NO_INTERROGABLES: Dict[str, str] = {
    "papiledema": (
        "Pendiente de evaluación médica: requiere fondo de ojo, no puede "
        "obtenerse por interrogatorio."
    ),
}

#: Preguntas del cuestionario, en orden de prioridad clínica: primero las
#: banderas que más cambian la conducta (hemorragia subaracnoidea, foco
#: neurológico), después las de curso y contexto.
#:
#: NO incluye `papiledema` (ver `CAMPOS_NO_INTERROGABLES`) ni
#: `edad_inicio_atipica` (derivada de la edad). Son 8 preguntas, no 9: de las
#: diez banderas SNNOOP10, una se deriva y otra requiere examen físico.
_PREGUNTAS: Dict[str, str] = {
    "inicio_subito": (
        "¿El dolor apareció de golpe, alcanzando su punto más fuerte en menos "
        "de un minuto, o fue apareciendo de a poco?"
    ),
    "deficit_neurologico": (
        "¿Notaste debilidad, adormecimiento, dificultad para hablar, visión "
        "doble o pérdida de conocimiento junto con el dolor?"
    ),
    "sintomas_sistemicos": (
        "¿Tuviste fiebre, pérdida de peso o sudoración junto con el dolor?"
    ),
    "antecedente_neoplasia": (
        "¿Tenés o tuviste antes un diagnóstico de cáncer?"
    ),
    "cambio_patron": (
        "¿Este dolor es distinto a los dolores de cabeza que sueles tener, o "
        "es la primera vez que te pasa?"
    ),
    "precipitado_valsalva": (
        "¿El dolor empeora al toser, estornudar o hacer esfuerzo físico?"
    ),
    "dolor_posicional": (
        "¿El dolor cambia según la posición, por ejemplo empeora acostado o al "
        "pararte?"
    ),
    "progresivo_atipico": (
        "¿El dolor ha ido empeorando con el paso de los días?"
    ),
}

#: Orden de prioridad para preguntar (claves de `_PREGUNTAS`).
ORDEN_PREGUNTAS = tuple(_PREGUNTAS.keys())

#: Total de preguntas del cuestionario. Se calcula desde `_PREGUNTAS` para que
#: agregar o quitar una actualice el contador "Pregunta X de N" sin tocar nada
#: más, ni en el backend ni en el frontend.
TOTAL_PREGUNTAS = len(_PREGUNTAS)

# El cuestionario recorre todas las banderas interrogables (ver la nota en la
# declaración de MAX_PREGUNTAS, más arriba).
MAX_PREGUNTAS = TOTAL_PREGUNTAS


@dataclass
class EstadoIntake:
    """Estado acumulado de una conversación de intake.

    Attributes:
        edad: Edad del paciente. Necesaria para derivar `edad_inicio_atipica`.
        campos: {bandera: True | False | None}. `None` = "todavía no se sabe",
            distinto de `False` = "se evaluó y no está presente".
        mensajes: Historial de textos recibidos, para trazabilidad.
        preguntas_hechas: Banderas por las que ya se repreguntó, para no
            repetir la misma pregunta dos veces.
    """

    edad: int
    campos: Dict[str, Optional[bool]] = field(default_factory=dict)
    mensajes: List[str] = field(default_factory=list)
    preguntas_hechas: List[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        for bandera in dataset_a.RED_FLAGS:
            self.campos.setdefault(bandera, None)
        # La bandera de edad se deriva, nunca se pregunta ni se extrae.
        self.campos[CAMPO_DERIVADO] = dataset_a.es_edad_atipica(self.edad)

    @property
    def pendientes(self) -> List[str]:
        """Banderas todavía sin resolver, en orden de prioridad clínica."""
        return [
            b for b in ORDEN_PREGUNTAS
            if self.campos.get(b) is None and b not in self.preguntas_hechas
        ]


@dataclass
class ResultadoTriage:
    """Resultado de cerrar un triage.

    Attributes:
        campos: Las diez banderas. `True` = presente, `False` = ausente,
            `None` = NO REPORTADO. Los tres estados se conservan tal cual; un
            `None` nunca se degrada a `False`.
        n_red_flags: Cantidad de banderas en `True`. Sólo cuentan los "sí".
        nivel_riesgo: "bajo" | "seguimiento" | "urgente".
            ⚠️  CAMPO INTERNO: es para el equipo médico y el dashboard.
            El paciente NUNCA recibe esta palabra (ver mob/notificaciones.py).
        campos_sin_reportar: Banderas interrogables que quedaron en `None`
            porque el paciente respondió "no sé" o no llegó a contestarlas.
        campos_no_evaluados: Banderas que no se preguntan por diseño, con el
            motivo. Hoy: `papiledema`, que requiere fondo de ojo.
    """

    campos: Dict[str, Optional[bool]]
    n_red_flags: int
    nivel_riesgo: str
    campos_sin_reportar: List[str] = field(default_factory=list)
    campos_no_evaluados: Dict[str, str] = field(default_factory=dict)


def _hay_negacion(frase: str, inicio: int) -> bool:
    """Detecta una marca de negación antes de la coincidencia, en la misma frase.

    Heurística deliberadamente conservadora: mira los 40 caracteres previos
    dentro de la misma oración. No resuelve negaciones a distancia ni dobles.
    """
    ventana = frase[max(0, inicio - 40):inicio]
    return any(neg in ventana for neg in _NEGACIONES)


def procesar_mensaje(
    texto: str,
    edad: int,
    estado: Optional[EstadoIntake] = None,
) -> EstadoIntake:
    """Extrae banderas SNNOOP10 de un mensaje en texto libre.

    Recorre cada bandera y busca sus patrones. Si encuentra uno precedido por
    una marca de negación en la misma frase, la marca como False; si no, como
    True. Las banderas sin coincidencia quedan en `None` ("no se sabe"), que es
    lo que dispara la repregunta.

    `edad_inicio_atipica` NO se extrae del texto: se deriva de `edad` con
    `dataset_a.es_edad_atipica()`, igual que en el generador de datos.

    Fuente clínica: Do TP, et al. Neurology. 2019;92(3):134-144 (SNNOOP10).

    ⚠️  Extractor por palabras clave, no un modelo de lenguaje. Un relato que
    no use las palabras previstas deja banderas en `None` (y por eso existe la
    repregunta), pero también puede pasar por alto un hallazgo real. NO es una
    herramienta validada clínicamente.

    Args:
        texto: Mensaje del paciente.
        edad: Edad del paciente en años.
        estado: Estado previo de la conversación. `None` inicia uno nuevo.

    Returns:
        El `EstadoIntake` actualizado (el mismo objeto si se pasó uno).

    Raises:
        ValueError: Si `texto` está vacío o `edad` está fuera de 0-120.

    Examples:
        >>> e = procesar_mensaje("me empezó de golpe el peor dolor de mi vida", 30)
        >>> e.campos["inicio_subito"]
        True
        >>> procesar_mensaje("no tengo fiebre", 30).campos["sintomas_sistemicos"]
        False
    """
    if not isinstance(texto, str) or not texto.strip():
        raise ValueError("El texto de síntomas no puede estar vacío.")
    if not isinstance(edad, int) or isinstance(edad, bool) or not 0 <= edad <= 120:
        raise ValueError(f"Edad inválida: {edad!r}. Se espera un entero 0-120.")

    if estado is None:
        estado = EstadoIntake(edad=edad)

    estado.mensajes.append(texto)
    normalizado = _normalizar(texto)

    for bandera, patrones in _PATRONES.items():
        for patron in patrones:
            coincidencia = re.search(patron, normalizado)
            if not coincidencia:
                continue
            negado = _hay_negacion(normalizado, coincidencia.start())
            valor = not negado
            # Una afirmación posterior no se pisa con un None previo, y una
            # bandera ya afirmada no se degrada a False por otra frase.
            if estado.campos.get(bandera) is not True:
                estado.campos[bandera] = valor
            if valor:
                break

    # Reafirmar la derivada por si el llamador cambió la edad entre mensajes.
    estado.campos[CAMPO_DERIVADO] = dataset_a.es_edad_atipica(estado.edad)
    return estado


#: Respuestas que cuentan como afirmación a una pregunta cerrada.
_AFIRMACIONES = (
    "si", "sip", "claro", "asi es", "correcto", "afirmativo", "exacto",
    "por supuesto", "efectivamente", "obvio", "yes",
)

#: Respuestas que cuentan como negación.
_NEGATIVAS = (
    "no", "nop", "para nada", "ninguno", "ninguna", "negativo", "nunca",
    "en absoluto", "nada",
)

#: Respuestas que expresan desconocimiento. Se evalúan ANTES que `_NEGATIVAS`,
#: porque "no sé" empieza con "no" y se clasificaría mal.
#:
#: Van con límites de palabra (\b) por un motivo concreto: sin ellos, "no se"
#: como subcadena matchea dentro de "no sentí nada", que es una NEGACIÓN clara,
#: y quedaría registrada como "no sabe". Confundir un "no" con un "no sé" deja
#: la bandera sin resolver y baja la calidad del triage sin que nadie lo note.
_RE_DESCONOCE = re.compile(
    r"\b(?:no se|no lo se|ni idea|no recuerdo|no sabria|quizas|tal vez|"
    r"capaz|puede ser|mas o menos)\b|\bno estoy segur"
)


def interpretar_respuesta(texto: str) -> Optional[bool]:
    """Interpreta la respuesta a una pregunta cerrada de sí/no.

    Args:
        texto: Respuesta del paciente.

    Returns:
        True si afirma, False si niega, None si no se puede determinar (lo que
        incluye "no sé", que es una respuesta legítima).

    Examples:
        >>> interpretar_respuesta("sí"), interpretar_respuesta("no")
        (True, False)
        >>> interpretar_respuesta("no sé") is None
        True
    """
    # La puntuación se reemplaza por espacios para que "sí, así fue" y
    # "sí así fue" se interpreten igual.
    normalizado = " ".join(re.sub(r"[^\w\s]", " ", _normalizar(texto)).split())
    if not normalizado:
        return None

    # El desconocimiento se evalúa primero: "no sé" empieza con "no".
    if _RE_DESCONOCE.search(normalizado):
        return None
    for marca in _AFIRMACIONES:
        if normalizado == marca or normalizado.startswith(f"{marca} "):
            return True
    for marca in _NEGATIVAS:
        if normalizado == marca or normalizado.startswith(f"{marca} "):
            return False
    return None


def responder_pregunta(
    estado: EstadoIntake,
    bandera: str,
    texto: str,
) -> Optional[bool]:
    """Asigna a `bandera` la respuesta que el paciente dio a esa pregunta.

    ⚠️  POR QUÉ EXISTE ESTA FUNCIÓN
        `procesar_mensaje()` extrae banderas de un RELATO: busca frases como
        "de golpe" o "veo borroso". No sabe interpretar un "sí" suelto, porque
        un "sí" no significa nada sin la pregunta que lo motivó.

        Si las respuestas del cuestionario se pasaran por `procesar_mensaje`,
        un paciente podría contestar "sí" a "¿el dolor apareció de golpe?" y el
        sistema no registraría nada — y lo clasificaría como si no tuviera esa
        bandera. Es la forma más silenciosa de subestimar un caso, así que la
        respuesta se liga explícitamente a la bandera preguntada.

    Args:
        estado: Estado de la conversación.
        bandera: Bandera SNNOOP10 por la que se preguntó.
        texto: Respuesta del paciente.

    Returns:
        El valor asignado, o None si la respuesta fue indeterminada ("no sé"),
        en cuyo caso la bandera queda sin resolver y el caso se marcará con
        confianza baja.
    """
    if bandera not in dataset_a.RED_FLAGS:
        logger.warning("Se intentó responder una bandera desconocida: %r", bandera)
        return None

    valor = interpretar_respuesta(texto)
    if valor is None:
        logger.info(
            "Respuesta indeterminada para %r; la bandera queda sin resolver.",
            bandera,
        )
        return None

    estado.campos[bandera] = valor
    return valor


def siguiente_pregunta(estado: EstadoIntake) -> Optional[str]:
    """Devuelve la próxima pregunta de aclaración, o None si no hace falta.

    Prioriza las banderas de mayor impacto en la conducta clínica (inicio
    súbito, déficit neurológico, alteración visual) antes que las de menor
    peso, porque el número de repreguntas está topado por `MAX_PREGUNTAS`.

    Fuente clínica del orden: jerarquía implícita de SNNOOP10 (Do et al.,
    Neurology 2019), donde la cefalea en trueno y el déficit focal obligan a
    estudio inmediato.

    El cuestionario recorre TODAS las banderas interrogables, aunque las ya
    confirmadas alcancen el nivel máximo. Una versión previa cortaba apenas
    llegaba a "urgente" —el nivel no podía subir más— pero eso dejaba banderas
    sin registrar, y el equipo médico las necesita para decidir qué estudio
    pedir, no sólo con cuánta prisa. En un formulario web el costo de
    completarlo es de segundos.

    Args:
        estado: Estado de la conversación.

    Returns:
        Texto de la pregunta, o None si ya se recorrieron todas.
    """
    if len(estado.preguntas_hechas) >= MAX_PREGUNTAS:
        return None
    pendientes = estado.pendientes
    if not pendientes:
        return None

    bandera = pendientes[0]
    estado.preguntas_hechas.append(bandera)
    return _PREGUNTAS[bandera]


def finalizar_triage(
    estado: EstadoIntake,
    clasificador: Optional[Callable[[int], str]] = None,
) -> ResultadoTriage:
    """Cierra el triage: consolida las banderas y calcula el nivel de riesgo.

    CONTEO
        `n_red_flags` cuenta ÚNICAMENTE las banderas en `True` (respuestas
        "sí"). Un "no" cuenta como ausente; un "no sé" NO cuenta como ausente:
        queda en `None` y se informa aparte.

    ⚠️  POR QUÉ "NO SÉ" NO ES "NO"
        Degradar un desconocido a ausente hace que el sistema se comporte como
        si hubiera descartado algo que nunca evaluó. Eso SUBESTIMA el riesgo de
        forma invisible: el nivel sale más bajo y nada en el registro delata
        que la información faltaba. Manteniendo `None` en la base, el equipo
        médico ve la diferencia entre "se preguntó y no está" y "no se sabe".

        El conteo sigue siendo conservador —un `None` no suma— pero la
        incertidumbre queda registrada en `campos_sin_reportar` y en la marca
        `confianza_baja` del caso, en lugar de desaparecer.

    Fuente clínica: Do TP, et al. Neurology. 2019;92(3):134-144 (SNNOOP10).
    El corte por conteo lo aporta `dataset_a.clasificar_riesgo`, que documenta
    por qué SNNOOP10 no es en rigor una escala aditiva.

    Args:
        estado: Estado de la conversación.
        clasificador: Función `n_red_flags -> nivel`. Por defecto
            `dataset_a.clasificar_riesgo`; se inyecta para poder testear.

    Returns:
        `ResultadoTriage` con campos (True/False/None), conteo y nivel INTERNO.
    """
    clasificar = clasificador or dataset_a.clasificar_riesgo

    campos: Dict[str, Optional[bool]] = {}
    sin_reportar: List[str] = []
    for bandera in dataset_a.RED_FLAGS:
        valor = estado.campos.get(bandera)
        campos[bandera] = valor
        # Los campos no interrogables no cuentan como "sin reportar": no es que
        # falte la respuesta, es que no se obtienen por interrogatorio.
        if valor is None and bandera not in CAMPOS_NO_INTERROGABLES:
            sin_reportar.append(bandera)

    n_red_flags = sum(1 for valor in campos.values() if valor is True)
    nivel = clasificar(n_red_flags)

    if sin_reportar:
        logger.info(
            "Triage cerrado con %d bandera(s) sin reportar (quedan en NULL, no "
            "se cuentan como ausentes): %s",
            len(sin_reportar), ", ".join(sin_reportar),
        )
    return ResultadoTriage(
        campos=campos,
        n_red_flags=n_red_flags,
        nivel_riesgo=nivel,
        campos_sin_reportar=sin_reportar,
        campos_no_evaluados=dict(CAMPOS_NO_INTERROGABLES),
    )
