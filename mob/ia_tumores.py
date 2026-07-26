# -*- coding: utf-8 -*-
"""
Lectura asistida de estudios cerebrales con la red de tumores.

Qué es el modelo
----------------
ResNet18 (pesos ImageNet) con la última capa reemplazada por cuatro salidas,
afinada sobre el dataset público de **resonancia magnética** cerebral con las
clases ``glioma``, ``meningioma``, ``notumor`` y ``pituitary``. El
preprocesamiento replica exactamente el de ``modelo_tumores/src/predict.py``:
si se cambia acá y no allá, el modelo recibe otra cosa de la que vio al
entrenar y devuelve basura sin avisar.

Qué NO es
---------
No es un diagnóstico. Devuelve una señal de prioridad para que el médico mire
primero lo que probablemente lo necesita. La decisión, el informe y la
responsabilidad son del médico (ver `LecturaMedico`).

Dos límites que el sistema declara en cada lectura:

1. La red se entrenó con RESONANCIA. Una tomografía computarizada es otra
   modalidad de imagen y el modelo nunca la vio; igual va a devolver cuatro
   probabilidades que suman 1, porque un softmax siempre responde algo. Por eso
   `dentro_de_dominio` se apaga y la UI muestra el aviso.
2. No hay clase "no sé". Cualquier imagen —una radiografía, una foto de una
   placa impresa, un gato— cae en una de las cuatro clases. La confianza alta
   no significa que la entrada sea válida.
"""

from __future__ import annotations

import hashlib
import io
import logging
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

RAIZ_REPO = Path(__file__).resolve().parent.parent
RUTA_PESOS = RAIZ_REPO / "modelo_tumores" / "pesos" / "best_model.pth"

#: Orden EXACTO de las clases: es el de `ImageFolder`, alfabético sobre los
#: nombres de carpeta del dataset. Cambiarlo desalinea todas las salidas.
CLASES = ("glioma", "meningioma", "notumor", "pituitary")

#: Cómo se traduce cada clase a la señal que ve el médico. No es un juicio
#: clínico sobre el tumor: ordena a qué mirar primero.
PRIORIDAD_POR_CLASE = {
    "glioma": "prioritario",
    "meningioma": "revisar",
    "pituitary": "revisar",
    "notumor": "sin_hallazgo",
}

ETIQUETA_LEGIBLE = {
    "glioma": "Patrón compatible con glioma",
    "meningioma": "Patrón compatible con meningioma",
    "pituitary": "Patrón compatible con adenoma hipofisario",
    "notumor": "Sin patrón tumoral detectado",
}

MODELO_NOMBRE = "resnet18-tumores-cerebro"

#: Modalidad con la que se entrenó. Cualquier otra queda fuera de dominio.
MODALIDAD_ENTRENAMIENTO = "resonancia"

#: Debajo de esto la salida está repartida entre clases y no distingue nada.
UMBRAL_CONFIANZA_BAJA = 0.60

_modelo: Any = None
_transform: Any = None
_hash_pesos: Optional[str] = None
_error_carga: Optional[str] = None


class ModeloNoDisponible(RuntimeError):
    """El modelo no se pudo cargar (falta torch o faltan los pesos)."""


def hash_pesos() -> Optional[str]:
    """SHA-256 de los pesos: identifica qué red exacta produjo una lectura."""
    global _hash_pesos
    if _hash_pesos is None and RUTA_PESOS.is_file():
        digest = hashlib.sha256()
        with RUTA_PESOS.open("rb") as archivo:
            for bloque in iter(lambda: archivo.read(1024 * 1024), b""):
                digest.update(bloque)
        _hash_pesos = digest.hexdigest()
    return _hash_pesos


def version_modelo() -> str:
    """Versión legible y estable: nombre + prefijo del hash de los pesos."""
    h = hash_pesos()
    return f"1.0+{h[:8]}" if h else "1.0+desconocido"


def _cargar() -> Tuple[Any, Any]:
    """Carga perezosa. El backend arranca aunque no haya torch instalado."""
    global _modelo, _transform, _error_carga

    if _modelo is not None:
        return _modelo, _transform
    if _error_carga is not None:
        raise ModeloNoDisponible(_error_carga)

    try:
        import torch
        from torch import nn
        from torchvision import models, transforms
    except ImportError as exc:
        _error_carga = (
            "PyTorch no está instalado. Instalá las dependencias de IA con "
            "`pip install -r requirements-ia.txt`."
        )
        raise ModeloNoDisponible(_error_carga) from exc

    if not RUTA_PESOS.is_file():
        _error_carga = f"No se encontraron los pesos del modelo en {RUTA_PESOS}."
        raise ModeloNoDisponible(_error_carga)

    # Un solo hilo por inferencia: son imágenes sueltas, y así no compite con
    # los workers de FastAPI.
    torch.set_num_threads(1)

    # `weights=None`: los pesos de ImageNet no hacen falta, se pisan enseguida
    # con los entrenados, y evita una descarga en el arranque.
    red = models.resnet18(weights=None)
    red.fc = nn.Linear(red.fc.in_features, len(CLASES))
    estado = torch.load(RUTA_PESOS, map_location="cpu")
    red.load_state_dict(estado)
    red.eval()

    # Idéntico a modelo_tumores/src/predict.py.
    preparar = transforms.Compose(
        [
            transforms.Resize((224, 224)),
            transforms.ToTensor(),
            transforms.Normalize(
                mean=[0.485, 0.456, 0.406],
                std=[0.229, 0.224, 0.225],
            ),
        ]
    )

    _modelo, _transform = red, preparar
    logger.info("Red de tumores cargada (versión %s).", version_modelo())
    return _modelo, _transform


def disponible() -> bool:
    """True si el modelo se puede usar ahora mismo."""
    try:
        _cargar()
        return True
    except ModeloNoDisponible:
        return False


def estado_modelo() -> Dict[str, Any]:
    """Diagnóstico para el panel: qué modelo hay y si está listo."""
    listo = disponible()
    return {
        "disponible": listo,
        "nombre": MODELO_NOMBRE,
        "version": version_modelo(),
        "clases": list(CLASES),
        "modalidad_entrenamiento": MODALIDAD_ENTRENAMIENTO,
        "detalle": None if listo else _error_carga,
    }


def leer_dimensiones(contenido: bytes) -> Tuple[Optional[int], Optional[int]]:
    """Ancho y alto del original, sin modificarlo."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(contenido)) as imagen:
            return imagen.width, imagen.height
    except Exception:  # noqa: BLE001 - formato desconocido, no es fatal
        return (None, None)


def _armar_aviso(
    modalidad: str, confianza: float, clase: str
) -> Tuple[bool, Optional[str]]:
    """Decide si la lectura es confiable y con qué advertencia mostrarla."""
    dentro = modalidad == MODALIDAD_ENTRENAMIENTO
    avisos = []

    if not dentro:
        avisos.append(
            "La red se entrenó con resonancia magnética; este estudio es "
            f"{modalidad}. Tomá la salida como orientativa, no como lectura."
        )
    if confianza < UMBRAL_CONFIANZA_BAJA:
        avisos.append(
            "La salida está repartida entre varias clases: el modelo no "
            "distingue con claridad."
        )
    if clase == "notumor":
        avisos.append(
            "Ausencia de patrón no descarta lesión: la red mira un corte y "
            "sólo conoce tres tipos de tumor."
        )

    return dentro, " ".join(avisos) if avisos else None


def analizar(contenido: bytes, modalidad: str = "resonancia") -> Dict[str, Any]:
    """Corre la red sobre la imagen y devuelve la lectura completa.

    Args:
        contenido: bytes del archivo original, tal como lo subió el médico.
        modalidad: 'resonancia', 'tomografia' u 'otro'.

    Returns:
        Dict con clase predicha, confianza, probabilidad de cada clase,
        prioridad sugerida, si la entrada está dentro del dominio y avisos.

    Raises:
        ModeloNoDisponible: si falta torch o los pesos.
        ValueError: si el archivo no se puede abrir como imagen.
    """
    import torch
    import torch.nn.functional as F
    from PIL import Image, UnidentifiedImageError

    red, preparar = _cargar()

    try:
        # 'RGB' porque la red espera tres canales, igual que en entrenamiento.
        imagen = Image.open(io.BytesIO(contenido)).convert("RGB")
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError(
            "El archivo no se pudo abrir como imagen. Se aceptan JPG y PNG."
        ) from exc

    inicio = time.perf_counter()
    tensor = preparar(imagen).unsqueeze(0)
    with torch.no_grad():
        salida = red(tensor)
        probabilidades = F.softmax(salida, dim=1)[0]
    latencia_ms = int((time.perf_counter() - inicio) * 1000)

    por_clase = {
        nombre: round(float(probabilidades[i]), 4)
        for i, nombre in enumerate(CLASES)
    }
    clase = max(por_clase, key=por_clase.get)
    confianza = por_clase[clase]

    dentro, aviso = _armar_aviso(modalidad, confianza, clase)
    prioridad = PRIORIDAD_POR_CLASE.get(clase, "indeterminado")
    # Fuera de dominio o con la salida repartida, no se propone prioridad.
    if not dentro or confianza < UMBRAL_CONFIANZA_BAJA:
        prioridad = "indeterminado"

    return {
        "modelo_nombre": MODELO_NOMBRE,
        "modelo_version": version_modelo(),
        "modelo_hash": hash_pesos(),
        "clase_predicha": clase,
        "etiqueta": ETIQUETA_LEGIBLE.get(clase, clase),
        "confianza": confianza,
        "probabilidades": por_clase,
        "prioridad": prioridad,
        "dentro_de_dominio": dentro,
        "aviso": aviso,
        "latencia_ms": latencia_ms,
    }
