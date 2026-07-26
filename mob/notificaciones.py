# -*- coding: utf-8 -*-
"""
Notificaciones de Mob al paciente vía Zavu (Telegram / SMS).

===============================================================================
  REGLA CENTRAL DE ESTE MÓDULO
===============================================================================

  `nivel_riesgo` ("bajo" | "seguimiento" | "urgente") existe SÓLO PUERTAS
  ADENTRO: la base de datos, el equipo médico y el dashboard. El paciente
  NUNCA lo ve, ni esa palabra ni ningún sinónimo de clasificación.

  Lo que el paciente recibe es UNA RECOMENDACIÓN DE ACCIÓN, en tono
  profesional: qué conviene hacer y con qué plazo. No una etiqueta.

    ✗ "Tu caso fue clasificado como urgente"
    ✓ "Según la información que compartiste, te recomendamos agendar una
       evaluación médica a la brevedad."

    ✗ "Riesgo bajo, no es nada"
    ✓ "Según la información que compartiste, no se identificaron señales que
       requieran evaluación inmediata. Si el dolor persiste o cambia, te
       recomendamos consultar."

  La regla se hace cumplir por código, no por disciplina: `_VOCABULARIO_VEDADO`
  se verifica sobre el mensaje ya compuesto en `componer_mensaje()`. Si alguien
  agrega una plantilla que filtra terminología de clasificación, el test falla.

  ESTE SISTEMA NO DIAGNOSTICA. Clasifica riesgo para priorizar derivación.
  Todo mensaje lleva esa aclaración explícita.

-------------------------------------------------------------------------------
  POR QUÉ EL NIVEL "urgente" IGUAL COMUNICA PLAZO
-------------------------------------------------------------------------------
  Quitar la palabra "urgente" NO puede significar quitar la señal de urgencia.
  Un paciente con cefalea en trueno o papiledema que interprete el mensaje como
  "pedí turno cuando puedas" puede demorar la consulta de una hemorragia
  subaracnoidea o una hipertensión intracraneal.

  Por eso el mensaje de mayor prioridad: (a) da un plazo concreto ("a la
  brevedad"), y (b) incluye una red de seguridad con signos ante los cuales hay
  que ir a un servicio de emergencias sin esperar turno. Es lenguaje calmo y
  accionable, no alarmista — y sigue siendo honesto sobre el tiempo disponible.

  Fuente clínica: Do TP, Remmers A, Schytz HW, et al. "Red and orange flags for
  secondary headaches in clinical practice: SNNOOP10 list."
  Neurology. 2019;92(3):134-144. doi:10.1212/WNL.0000000000006697
===============================================================================
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Iterable, List, Optional, Sequence

logger = logging.getLogger(__name__)

__all__ = [
    "OpcionHospital",
    "ResultadoNotificacion",
    "componer_mensaje",
    "formatear_opciones_hospital",
    "notificar_paciente",
    "CAMPOS_OPCION_HOSPITAL",
]

# -----------------------------------------------------------------------------
# Vocabulario que NUNCA puede aparecer en un mensaje al paciente.
#
# Son términos de CLASIFICACIÓN DE RIESGO y de alarma. No incluye "emergencias",
# que sí se usa —pero sólo como nombre del lugar al que acudir ("servicio de
# emergencias"), nunca como etiqueta del caso.
# -----------------------------------------------------------------------------
_VOCABULARIO_VEDADO = (
    "urgente", "urgencia", "nivel de riesgo", "riesgo alto", "riesgo bajo",
    "clasificad", "triage", "triaje", "bandera roja", "banderas rojas",
    "red flag", "grave", "gravedad", "crítico", "critico", "alarma",
    "alarmante", "peligro", "n_red_flags", "snnoop",
)


class VocabularioProhibido(AssertionError):
    """Un mensaje al paciente contenía terminología de clasificación de riesgo."""


# -----------------------------------------------------------------------------
# Opciones hospitalarias
# -----------------------------------------------------------------------------

#: Campos que trae cada opción hospitalaria. Coinciden con las columnas de
#: `capacidad_hospitalaria` en mob_mysql/init.sql, para que conectar el dataset
#: sea pasar el resultado del SELECT sin transformarlo.
CAMPOS_OPCION_HOSPITAL = (
    "nombre_hospital",
    "departamento",
    "especialidad",
    "tiempo_espera_estimado",
    "fuente",
)


@dataclass(frozen=True)
class OpcionHospital:
    """Una opción de atención hospitalaria.

    No hace falta construirla a mano: `notificar_paciente` acepta también
    diccionarios o filas del ORM y las normaliza. Existe para documentar la
    forma esperada y para poder testear sin base de datos.

    Attributes:
        nombre_hospital: Nombre del establecimiento.
        departamento: Departamento de Bolivia donde está.
        especialidad: Servicio relevante (p. ej. "Neurología").
        tiempo_espera_estimado: Texto tal como se obtuvo de la fuente
            (p. ej. "2 semanas"). Es un dato REPORTADO, no una promesa.
        fuente: De dónde salió el dato. Obligatoria: el paciente tiene derecho
            a saber el origen y a verificarlo.
    """

    nombre_hospital: str
    departamento: str
    especialidad: str
    tiempo_espera_estimado: str
    fuente: str


def _leer_campo(opcion: Any, campo: str) -> str:
    """Lee un campo de una opción, sea dict, dataclass o fila del ORM.

    Esto es lo que permite que conectar el dataset hospitalario consista en
    pasarle el resultado de un SELECT: no hay que convertir nada.

    Args:
        opcion: Diccionario, objeto con atributos, o fila de SQLAlchemy.
        campo: Nombre del campo a leer.

    Returns:
        Valor como cadena, o "" si el campo no está o es None.
    """
    if isinstance(opcion, dict):
        valor = opcion.get(campo)
    else:
        valor = getattr(opcion, campo, None)
    return "" if valor is None else str(valor).strip()


def normalizar_opciones(
    opciones: Optional[Iterable[Any]],
) -> List[OpcionHospital]:
    """Convierte cualquier iterable de opciones en `OpcionHospital`.

    Descarta las entradas sin `nombre_hospital`: una opción sin nombre no le
    sirve de nada al paciente, y mostrar un renglón vacío erosiona la confianza
    en el resto de la lista.

    Args:
        opciones: Iterable de dicts / objetos / filas del ORM, o None.

    Returns:
        Lista de opciones normalizadas, EN EL MISMO ORDEN recibido. El orden se
        preserva a propósito: reordenar sería una recomendación implícita.
    """
    if not opciones:
        return []

    normalizadas: List[OpcionHospital] = []
    for opcion in opciones:
        nombre = _leer_campo(opcion, "nombre_hospital")
        if not nombre:
            logger.warning("Opción hospitalaria sin nombre_hospital; se omite.")
            continue
        normalizadas.append(
            OpcionHospital(
                nombre_hospital=nombre,
                departamento=_leer_campo(opcion, "departamento"),
                especialidad=_leer_campo(opcion, "especialidad"),
                tiempo_espera_estimado=_leer_campo(opcion, "tiempo_espera_estimado"),
                fuente=_leer_campo(opcion, "fuente"),
            )
        )
    return normalizadas


def formatear_opciones_hospital(opciones: Optional[Iterable[Any]]) -> str:
    """Formatea las opciones hospitalarias como lista numerada.

    Reglas de presentación:

    1. **No se recomienda ninguna opción como "la mejor".** Se listan todas en
       el orden recibido, sin reordenar por tiempo de espera ni por ningún otro
       criterio: ordenar es rankear, y rankear es recomendar. Quien decide es
       el paciente, o el médico que lo asista, con criterios que el sistema no
       conoce (costo, transporte, seguro, obligaciones familiares).
    2. **No se inventa nada.** Si un campo vino vacío, no aparece. Si no hay
       opciones, se dice que no las hay (ver `_SIN_OPCIONES`).
    3. **Se cita la fuente** de cada dato, para que sea verificable.

    Args:
        opciones: Iterable de opciones, o None.

    Returns:
        Bloque de texto ya formateado. Cadena vacía si no hay opciones —el
        llamador decide qué poner en su lugar.

    Examples:
        >>> print(formatear_opciones_hospital([
        ...     {"nombre_hospital": "Hospital Japonés",
        ...      "departamento": "Santa Cruz",
        ...      "especialidad": "Neurología",
        ...      "tiempo_espera_estimado": "2 semanas",
        ...      "fuente": "portal SEDES"}]))
        1. Hospital Japonés - Santa Cruz - Neurología - espera aprox. 2 semanas
           (fuente: portal SEDES)
    """
    normalizadas = normalizar_opciones(opciones)
    if not normalizadas:
        return ""

    lineas: List[str] = []
    for indice, opcion in enumerate(normalizadas, start=1):
        partes = [opcion.nombre_hospital]
        if opcion.departamento:
            partes.append(opcion.departamento)
        if opcion.especialidad:
            partes.append(opcion.especialidad)
        if opcion.tiempo_espera_estimado:
            partes.append(f"espera aprox. {opcion.tiempo_espera_estimado}")
        lineas.append(f"{indice}. " + " - ".join(partes))
        if opcion.fuente:
            lineas.append(f"   (fuente: {opcion.fuente})")
    return "\n".join(lineas)


# -----------------------------------------------------------------------------
# Plantillas de mensaje
#
# Redactadas en segunda persona, tono profesional y calmo, centradas en LA
# ACCIÓN A TOMAR. Ninguna menciona la clasificación interna del caso.
# -----------------------------------------------------------------------------

_SALUDO = "Hola {nombre}. Gracias por contarnos lo que estás sintiendo."

_CUERPO_POR_NIVEL = {
    # 3+ banderas. Comunica plazo corto SIN usar terminología de clasificación.
    "urgente": (
        "Según la información que compartiste, te recomendamos agendar una "
        "evaluación médica a la brevedad."
    ),
    # 1-2 banderas. Recomienda consulta, con plazo más holgado.
    "seguimiento": (
        "Según la información que compartiste, te recomendamos agendar una "
        "consulta médica para que un profesional evalúe tu caso con más "
        "detalle."
    ),
    # 0 banderas. No minimiza ("no es nada") y deja la puerta abierta.
    "bajo": (
        "Según la información que compartiste, no se identificaron señales que "
        "requieran evaluación inmediata. Si el dolor persiste o cambia, te "
        "recomendamos consultar."
    ),
}

#: Red de seguridad para el nivel de mayor prioridad. Signos ante los cuales no
#: hay que esperar un turno. Descritos en lenguaje corriente, sin tecnicismos y
#: sin adjetivos de alarma.
#:
#: Corresponden a las banderas SNNOOP10 de mayor peso: inicio súbito (cefalea
#: en trueno), déficit neurológico focal, alteración visual, fiebre con rigidez
#: de nuca (Do et al., Neurology 2019).
_RED_DE_SEGURIDAD = (
    "Si en cualquier momento aparece alguno de estos signos, acudí "
    "directamente a un servicio de emergencias, sin esperar el turno:\n"
    "• dolor de cabeza que llega a su punto más fuerte en menos de un minuto\n"
    "• debilidad o adormecimiento de un lado del cuerpo\n"
    "• dificultad para hablar o para entender\n"
    "• cambios en la visión o pérdida de visión\n"
    "• fiebre con rigidez en el cuello\n"
    "• confusión, convulsiones o pérdida de conocimiento"
)

#: Texto honesto para cuando todavía no hay datos hospitalarios.
#: NO se inventan hospitales, esperas ni disponibilidad.
_SIN_OPCIONES = (
    "Estamos completando la información de disponibilidad en hospitales de tu "
    "zona; te contactaremos apenas esté lista."
)

#: Encabezado del bloque de opciones. Deja explícito que la lista NO es un
#: ranking y que la decisión es del paciente o de quien lo asista.
#:
#: Sólo se agrega cuando HAY opciones: anunciar "a continuación compartimos las
#: opciones" y después admitir que no hay ninguna sería contradictorio, y
#: erosiona la confianza justo en el mensaje que más necesita ser creíble.
_ENCABEZADO_OPCIONES = (
    "A continuación compartimos las opciones disponibles cerca tuyo. No están "
    "ordenadas por preferencia; podés revisarlas con tu médico o con quien te "
    "acompañe:"
)

#: Cierre obligatorio. El sistema orienta la derivación, no diagnostica.
_DESCARGO = (
    "Este mensaje es una orientación para ayudarte a decidir dónde y cuándo "
    "consultar. No es un diagnóstico ni reemplaza la evaluación de un "
    "profesional de la salud."
)


def _verificar_vocabulario(mensaje: str) -> None:
    """Verifica que el mensaje no filtre terminología de clasificación.

    Última línea de defensa de la regla central del módulo: si alguien edita
    una plantilla y mete "urgente", esto lo detiene antes de llegar al paciente.

    Args:
        mensaje: Texto ya compuesto.

    Raises:
        VocabularioProhibido: Si aparece algún término de `_VOCABULARIO_VEDADO`.
    """
    minusculas = mensaje.lower()
    encontrados = [t for t in _VOCABULARIO_VEDADO if t in minusculas]
    if encontrados:
        raise VocabularioProhibido(
            "El mensaje al paciente contiene terminología de clasificación de "
            f"riesgo, que nunca debe salir del sistema: {encontrados}. "
            "Revisá las plantillas de mob/notificaciones.py."
        )


def componer_mensaje(
    paciente: Any,
    caso: Any,
    opciones_hospital: Optional[Iterable[Any]] = None,
) -> str:
    """Compone el texto que recibirá el paciente por Zavu.

    Estructura del mensaje:
        1. Saludo con el nombre.
        2. Recomendación de acción según el nivel INTERNO del caso, sin
           nombrarlo nunca.
        3. Opciones hospitalarias, o el aviso honesto de que aún no las hay.
        4. Red de seguridad (sólo en el nivel de mayor prioridad).
        5. Descargo: esto no es un diagnóstico.

    El `nivel_riesgo` del caso se usa ÚNICAMENTE para elegir plantilla. Nunca
    se interpola en el texto. El resultado pasa por `_verificar_vocabulario()`
    antes de devolverse.

    Fuente clínica: Do TP, et al. Neurology. 2019;92(3):134-144 (SNNOOP10).

    Args:
        paciente: Objeto con `.nombre` (fila de `pacientes` o equivalente).
        caso: Objeto con `.nivel_riesgo` (fila de `casos` o equivalente).
        opciones_hospital: Opciones a listar. `None` o vacío produce el aviso
            de información pendiente. Ver `notificar_paciente`.

    Returns:
        Mensaje completo, listo para enviar.

    Raises:
        VocabularioProhibido: Si el texto compuesto filtra terminología de
            clasificación (indica un bug en las plantillas).

    Examples:
        >>> class P: nombre = "Ana"
        >>> class C: nivel_riesgo = "urgente"
        >>> "urgente" in componer_mensaje(P(), C()).lower()
        False
    """
    nombre = (_leer_campo(paciente, "nombre") or "").split(" ")[0] or "hola"
    nivel = _leer_campo(caso, "nivel_riesgo") or "seguimiento"

    if nivel not in _CUERPO_POR_NIVEL:
        # Un nivel desconocido no puede silenciar al paciente: se cae al texto
        # más conservador, que recomienda consultar.
        logger.warning("Nivel interno desconocido %r; se usa 'seguimiento'.", nivel)
        nivel = "seguimiento"

    bloques: List[str] = [
        _SALUDO.format(nombre=nombre),
        _CUERPO_POR_NIVEL[nivel],
    ]

    # --- Opciones hospitalarias -------------------------------------------
    # Sólo tienen sentido cuando se recomienda consultar.
    if nivel in ("urgente", "seguimiento"):
        listado = formatear_opciones_hospital(opciones_hospital)
        if listado:
            bloques.append(_ENCABEZADO_OPCIONES + "\n" + listado)
        else:
            # Sin datos, se dice sin adornos. Jamás se completa con inventos.
            bloques.append(_SIN_OPCIONES)

    # --- Red de seguridad --------------------------------------------------
    if nivel == "urgente":
        bloques.append(_RED_DE_SEGURIDAD)

    bloques.append(_DESCARGO)

    mensaje = "\n\n".join(bloques)
    _verificar_vocabulario(mensaje)
    return mensaje


# -----------------------------------------------------------------------------
# Envío
# -----------------------------------------------------------------------------

@dataclass
class ResultadoNotificacion:
    """Desenlace de un intento de notificación.

    Attributes:
        enviado: True si Zavu aceptó el mensaje.
        mensaje: Texto compuesto (se guarda haya salido o no, para auditoría).
        estado_sugerido: Estado que el caso debería tomar: "notificado" si se
            envió, "recibido" si falló. El caso NUNCA se pierde por un fallo
            de Zavu.
        detalle: Descripción del error, o None si todo fue bien.
    """

    enviado: bool
    mensaje: str
    estado_sugerido: str
    detalle: Optional[str] = None


def notificar_paciente(
    paciente: Any,
    caso: Any,
    opciones_hospital: Optional[Sequence[Any]] = None,
    cliente: Any = None,
) -> ResultadoNotificacion:
    """Compone y envía la notificación del triage al paciente.

    CONECTAR EL DATASET HOSPITALARIO
        `opciones_hospital` acepta directamente el resultado de una consulta a
        `capacidad_hospitalaria`. Cuando el scraping con Firecrawl termine, esto
        alcanza y no hay que tocar nada más de esta función::

            opciones = (
                sesion.query(CapacidadHospitalaria)
                .filter_by(departamento=paciente.departamento)
                .all()
            )
            notificar_paciente(paciente, caso, opciones_hospital=opciones)

        Las filas del ORM, los diccionarios y los `OpcionHospital` se aceptan
        indistintamente: `normalizar_opciones()` lee los cinco campos de
        `CAMPOS_OPCION_HOSPITAL` de cualquiera de las tres formas.

    MIENTRAS TANTO
        Con `None` o lista vacía —el estado actual del proyecto— el mensaje
        avisa que la información está en preparación. No se inventan hospitales,
        tiempos de espera ni disponibilidad bajo ninguna circunstancia.

    TOLERANCIA A FALLOS
        Si Zavu falla, se loguea y se devuelve `estado_sugerido="recibido"`.
        NO se propaga la excepción: el triage ya está guardado y perderlo por
        una caída del proveedor de mensajería sería el peor resultado posible.

    Fuente clínica: Do TP, et al. Neurology. 2019;92(3):134-144 (SNNOOP10).
    Recordatorio: el sistema prioriza derivación, NO diagnostica, y el paciente
    nunca recibe la terminología de clasificación interna.

    Args:
        paciente: Fila de `pacientes` (necesita `.nombre` y `.telefono`).
        caso: Fila de `casos` (necesita `.nivel_riesgo`).
        opciones_hospital: Opciones a incluir. None o vacío por ahora.
        cliente: Cliente de envío. Por defecto, el de `mob.zavu_client`. Se
            inyecta para poder testear sin red.

    Returns:
        `ResultadoNotificacion` con el desenlace y el texto enviado.
    """
    mensaje = componer_mensaje(paciente, caso, opciones_hospital)
    telefono = _leer_campo(paciente, "telefono")

    if not telefono:
        detalle = "El paciente no tiene teléfono registrado."
        logger.error("No se pudo notificar: %s", detalle)
        return ResultadoNotificacion(False, mensaje, "recibido", detalle)

    if cliente is None:
        from mob.zavu_client import obtener_cliente

        cliente = obtener_cliente()

    try:
        cliente.enviar(telefono=telefono, mensaje=mensaje)
    except Exception as error:  # noqa: BLE001 - ningún fallo de Zavu rompe el flujo
        detalle = f"{type(error).__name__}: {error}"
        logger.exception(
            "Zavu no pudo entregar la notificación al paciente; el caso queda "
            "guardado en estado 'recibido' para reintento."
        )
        return ResultadoNotificacion(False, mensaje, "recibido", detalle[:255])

    # Un cliente de demostración escribe al log pero NO entrega nada. Se
    # reporta como no enviado, y el caso queda en 'recibido': informar una
    # entrega inexistente haría que la interfaz le prometa al paciente un
    # mensaje que nunca va a recibir.
    if not getattr(cliente, "entrega_real", True):
        detalle = "Modo demo: sin ZAVU_API_KEY, el mensaje no se envió."
        logger.warning("%s El caso queda en estado 'recibido'.", detalle)
        return ResultadoNotificacion(False, mensaje, "recibido", detalle)

    logger.info("Notificación entregada por Zavu.")
    return ResultadoNotificacion(True, mensaje, "notificado", None)


def componer_cita_confirmada(paciente: Any, cita: Any) -> str:
    """Texto del aviso de cita confirmada por el hospital.

    NO incluye el código de asistencia: ese se lo entrega el médico en persona,
    y mandarlo por mensaje anularía su función de comprobar que el paciente
    realmente fue.
    """
    nombre = _leer_campo(paciente, "nombre") or "Hola"
    fecha = cita.fecha_hora.strftime("%d/%m/%Y")
    hora = cita.fecha_hora.strftime("%H:%M")
    mensaje = (
        f"Hola {nombre}. {cita.hospital_nombre} confirmó tu consulta con "
        f"{cita.doctor_nombre} para el {fecha} a las {hora}.\n\n"
        "Cuando termine la consulta, el equipo del hospital te va a dar un "
        "código. Cargalo en Mob para que quede registrada tu asistencia y "
        "puedan seguir con tu caso.\n\n"
        f"{_DESCARGO}"
    )
    _verificar_vocabulario(mensaje)
    return mensaje


def notificar_cita_confirmada(
    paciente: Any, cita: Any, cliente: Any = None
) -> ResultadoNotificacion:
    """Avisa al paciente que el hospital confirmó el horario.

    Igual que `notificar_paciente`: un fallo de Zavu se registra pero nunca
    rompe la confirmación, que ya está guardada.
    """
    mensaje = componer_cita_confirmada(paciente, cita)
    telefono = _leer_campo(paciente, "telefono")

    if not telefono:
        detalle = "El paciente no tiene teléfono registrado."
        logger.warning("No se pudo avisar la cita confirmada: %s", detalle)
        return ResultadoNotificacion(False, mensaje, "recibido", detalle)

    if cliente is None:
        from mob.zavu_client import obtener_cliente

        cliente = obtener_cliente()

    try:
        cliente.enviar(telefono=telefono, mensaje=mensaje)
    except Exception as error:  # noqa: BLE001 - la cita ya quedó confirmada
        detalle = f"{type(error).__name__}: {error}"
        logger.exception("Zavu no pudo avisar la confirmación de la cita.")
        return ResultadoNotificacion(False, mensaje, "recibido", detalle[:255])

    if not getattr(cliente, "entrega_real", True):
        detalle = "Modo demo: sin ZAVU_API_KEY, el mensaje no se envió."
        logger.warning("%s", detalle)
        return ResultadoNotificacion(False, mensaje, "recibido", detalle)

    return ResultadoNotificacion(True, mensaje, "notificado", None)
