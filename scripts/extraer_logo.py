# -*- coding: utf-8 -*-
"""Saca el logo del video de marca y deja los assets del frontend.

El video es un render 3D sobre fondo casi negro. Para que el logo sirva
también sobre superficies claras se recorta el fondo por luminancia: las
piezas del logo (aro blanco, nodos morados) son mucho más brillantes que el
fondo, así que el canal alfa se puede derivar del brillo sin tocar el color.

    PYTHONPATH=. python scripts/extraer_logo.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageFilter

RAIZ = Path(__file__).resolve().parents[1]
VIDEO = RAIZ / "WhatsApp Video 2026-07-26 at 02.26.11.mp4"
DESTINO = RAIZ / "frontend" / "public"

#: Segundo del video donde el logo queda de frente y completo.
SEGUNDO_LOGO = 9.0
#: Recorte del cuadro 1280x720 alrededor del logo, con aire para no cortar el
#: arco izquierdo del aro, que llega más lejos de lo que parece.
RECORTE = (300, 26, 980, 706)

#: El fondo del render no es plano: tiene una neblina que ronda 47/255, tanto
#: afuera del aro como encerrada adentro. El corte va por encima de eso.
#: La pieza más tenue del logo es la barra morada, con luminancia ~110, así que
#: hay margen. El relleno desde los bordes (`_mascara_de_fondo`) queda como
#: segunda pasada para el degradado del vignette.
UMBRAL_FONDO = 56
UMBRAL_LOGO = 100


def ffmpeg() -> str:
    try:
        import imageio_ffmpeg
    except ImportError:
        sys.exit("Falta imageio-ffmpeg: pip install imageio-ffmpeg")
    return imageio_ffmpeg.get_ffmpeg_exe()


def cuadro_del_logo(destino: Path) -> Image.Image:
    subprocess.run(
        [
            ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
            "-ss", str(SEGUNDO_LOGO), "-i", str(VIDEO),
            "-frames:v", "1", "-q:v", "1", str(destino),
        ],
        check=True,
    )
    return Image.open(destino).convert("RGB").crop(RECORTE)


def _mascara_de_fondo(brillo: Image.Image) -> set:
    """Píxeles oscuros conectados con el borde: eso es fondo, seguro.

    Un umbral por sí solo deja islas de neblina flotando dentro del aro. Al
    exigir que además toquen el borde, lo que queda encerrado por el logo se
    respeta.
    """
    ancho, alto = brillo.size
    px = brillo.load()
    fondo = set()
    pila = [
        (x, y)
        for x in range(ancho)
        for y in (0, alto - 1)
        if px[x, y] <= UMBRAL_FONDO
    ]
    pila += [
        (x, y)
        for y in range(alto)
        for x in (0, ancho - 1)
        if px[x, y] <= UMBRAL_FONDO
    ]

    while pila:
        x, y = pila.pop()
        if (x, y) in fondo:
            continue
        if not (0 <= x < ancho and 0 <= y < alto):
            continue
        if px[x, y] > UMBRAL_FONDO:
            continue
        fondo.add((x, y))
        pila.extend(((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))
    return fondo


def recortar_fondo(imagen: Image.Image) -> Image.Image:
    """Alfa por luminancia, con un degradado corto para no dejar bordes duros."""
    brillo = imagen.convert("L")
    alfa = brillo.point(
        lambda v: 0
        if v <= UMBRAL_FONDO
        else 255
        if v >= UMBRAL_LOGO
        else int(255 * (v - UMBRAL_FONDO) / (UMBRAL_LOGO - UMBRAL_FONDO))
    )

    fondo = _mascara_de_fondo(brillo)
    pa = alfa.load()
    for x, y in fondo:
        pa[x, y] = 0

    # Suaviza el escalonado del keying sin comerse el detalle de las esferas.
    alfa = alfa.filter(ImageFilter.GaussianBlur(0.6))
    salida = imagen.convert("RGBA")
    salida.putalpha(alfa)
    return salida


def main() -> int:
    if not VIDEO.exists():
        sys.exit(f"No encontré el video en {VIDEO}")
    DESTINO.mkdir(parents=True, exist_ok=True)

    crudo = DESTINO / "_cuadro_logo.png"
    cuadro = cuadro_del_logo(crudo)
    crudo.unlink(missing_ok=True)

    # Sobre fondo oscuro: el cuadro tal cual, que conserva el brillo del render.
    cuadro.resize((512, 512), Image.LANCZOS).save(DESTINO / "logo-mob.png")

    recortado = recortar_fondo(cuadro)
    recortado.resize((512, 512), Image.LANCZOS).save(DESTINO / "logo-mob-alfa.png")
    recortado.resize((180, 180), Image.LANCZOS).save(DESTINO / "apple-touch-icon.png")
    recortado.resize((64, 64), Image.LANCZOS).save(DESTINO / "favicon-64.png")
    recortado.resize((32, 32), Image.LANCZOS).save(
        DESTINO / "favicon.ico", sizes=[(32, 32)]
    )

    # El video se sirve como animación de portada.
    destino_video = DESTINO / "marca-mob.mp4"
    subprocess.run(
        [
            ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(VIDEO),
            "-an",                      # sin audio: es decorativo
            "-vf", "scale=720:-2",
            "-c:v", "libx264", "-crf", "30", "-preset", "slow",
            "-movflags", "+faststart",
            str(destino_video),
        ],
        check=True,
    )

    for archivo in sorted(DESTINO.iterdir()):
        if archivo.is_file():
            print(f"  {archivo.name:26} {archivo.stat().st_size / 1024:8.1f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
