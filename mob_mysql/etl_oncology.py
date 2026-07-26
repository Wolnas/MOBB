# -*- coding: utf-8 -*-
"""
ETL de ONCOLOGY-DATA: scrapes crudos de Firecrawl → CSV de capacidad hospitalaria.

Los CSV de `datasets/oncology/processed/` y `datasets/oncology/datasets/`
llegaron vacíos: lo único con contenido real son los JSON de
`datasets/oncology/raw/hospitals/`, que son respuestas de Firecrawl con la
forma ``{"markdown": ..., "metadata": {...}}``.

Este script los lee, extrae lo que la página REALMENTE dice (nombre, contacto,
dirección, horarios, servicios) y arma un CSV normalizado. Regla de oro: si la
fuente no lo dice, acá queda vacío. Nada de inventar camas, esperas ni
especialidades.

Uso::

    python -m mob_mysql.etl_oncology
    python -m mob_mysql.etl_oncology --resumen     # muestra tabla por consola
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

RAIZ_REPO = Path(__file__).resolve().parent.parent
DIR_ONCOLOGY = RAIZ_REPO / "datasets" / "oncology"
DIR_CRUDO = DIR_ONCOLOGY / "raw" / "hospitals"
CSV_SALIDA = DIR_ONCOLOGY / "processed" / "hospital_capacity.csv"

logger = logging.getLogger(__name__)

COLUMNAS = (
    "hospital_name",
    "ownership",
    "department",
    "city",
    "address",
    "phone",
    "email",
    "website",
    "opening_hours",
    "emergency",
    "icu",
    "laboratory",
    "imaging",
    "ct_scan",
    "mri",
    "neurology",
    "neurosurgery",
    "neurosurgery_verified",
    "oncology",
    "operating_rooms",
    "source",
    "scrape_date",
)

#: Ubicación por dominio. Los scrapes no traen departamento; el host sí lo
#: identifica sin ambigüedad (gmsantacruz.gob.bo, santacruz.gob.bo, etc.).
UBICACION_POR_HOST = {
    "hospitalelbajio.gmsantacruz.gob.bo": ("Santa Cruz", "Santa Cruz de la Sierra"),
    "hospitalpampadelaisla.gmsantacruz.gob.bo": (
        "Santa Cruz",
        "Santa Cruz de la Sierra",
    ),
    "hospitalplan3000.gmsantacruz.gob.bo": ("Santa Cruz", "Santa Cruz de la Sierra"),
    "hospitalvilla1erodemayo.gmsantacruz.gob.bo": (
        "Santa Cruz",
        "Santa Cruz de la Sierra",
    ),
    "sjdd.santacruz.gob.bo": ("Santa Cruz", "Santa Cruz de la Sierra"),
    "www.hospitaltercernivelmontero.gob.bo": ("Santa Cruz", "Montero"),
    "clinicafoianini.com": ("Santa Cruz", "Santa Cruz de la Sierra"),
    "www.clinicaincor.com": ("Santa Cruz", "Santa Cruz de la Sierra"),
    "www.clinicadelasamericas.com.bo": ("Santa Cruz", "Santa Cruz de la Sierra"),
    "www.clinicahumd.com": ("Santa Cruz", "Santa Cruz de la Sierra"),
    "medicalcenter.bo": ("Santa Cruz", "Santa Cruz de la Sierra"),
    "hospitaldeclinicas.com.bo": ("La Paz", "La Paz"),
    "clinicadelsur.com.bo": ("La Paz", "La Paz"),
    "www.cns.gob.bo": ("La Paz", "La Paz"),
}

#: Centros de tercer nivel / referencia donde la derivación neuroquirúrgica es
#: plausible pero la página scrapeada NO lo dice. Se cargan con
#: `neurosurgery_verified = No` para que la UI pueda distinguirlos de los
#: confirmados. Sirven para que la demo tenga opciones; NO son dato clínico.
NEUROCIRUGIA_PARA_DEMO = {
    "sjdd.santacruz.gob.bo",
    "www.clinicahumd.com",
    "clinicafoianini.com",
    "www.clinicaincor.com",
    "www.hospitaltercernivelmontero.gob.bo",
    "medicalcenter.bo",
    "hospitaldeclinicas.com.bo",
}

_SUFIJOS_A_QUITAR = (
    " - Gobierno Municipal Autónomo de Santa Cruz de La Sierra",
    " — Santa Cruz de la Sierra",
    " – Pagina Web Hospital de Tercer Nivel Montero",
    " » Neurología en Santa Cruz – Bolivia …",
)


def _normalizar(texto: str) -> str:
    """Minúsculas sin tildes, para comparar palabras clave."""
    sin_tildes = unicodedata.normalize("NFD", texto or "")
    return "".join(c for c in sin_tildes if unicodedata.category(c) != "Mn").casefold()


def _limpiar(texto: str) -> str:
    return " ".join((texto or "").replace("**", "").split())


def _si_no(hay: bool) -> str:
    return "Sí" if hay else "No"


def _tiene(texto_normalizado: str, *palabras: str) -> bool:
    return any(_normalizar(p) in texto_normalizado for p in palabras)


def nombre_hospital(metadata: Dict[str, Any], markdown: str) -> str:
    titulo = _limpiar(metadata.get("title") or "")
    for sufijo in _SUFIJOS_A_QUITAR:
        titulo = titulo.replace(sufijo, "")
    titulo = titulo.replace("Inicio - ", "").replace("Instalaciones — ", "")
    # Títulos con la marca repetida: "Clinica Incor | Centro médico…Clinica Incor".
    titulo = titulo.split("|")[0].strip()
    if titulo:
        return titulo
    primera = next((l for l in markdown.splitlines() if l.strip()), "")
    return _limpiar(primera.lstrip("# "))


def tipo_gestion(nombre: str, host: str) -> str:
    n = _normalizar(nombre)
    if "clinica" in n and "hospital" not in n:
        return "Privado"
    if host.endswith(".gob.bo") or "municipal" in n or "hospital" in n:
        return "Público"
    return "Desconocido"


def _formatear_telefono(bruto: str) -> str:
    digitos = re.sub(r"\D", "", bruto)
    if digitos.startswith("591") and len(digitos) >= 10:
        resto = digitos[3:]
        return f"+591 {resto[0]} {resto[1:4]} {resto[4:]}".strip()
    if len(digitos) >= 7:
        return digitos
    return ""


def buscar_telefono(markdown: str) -> str:
    """Prioriza enlaces tel: (dato estructurado) sobre texto suelto."""
    enlace = re.search(r"tel:\+?([0-9][0-9\s\-]{6,})", markdown)
    if enlace:
        return _formatear_telefono(enlace.group(1))
    etiquetado = re.search(
        r"Tel[eé]fonos?[:\s\*]*([0-9][0-9\s\-/]{6,})", markdown, re.IGNORECASE
    )
    if etiquetado:
        return _formatear_telefono(etiquetado.group(1))
    return ""


def buscar_email(markdown: str) -> str:
    encontrado = re.search(r"[\w\.\-]+@[\w\.\-]+\.\w{2,}", markdown)
    return encontrado.group(0) if encontrado else ""


def buscar_direccion(markdown: str) -> str:
    """Busca un bloque 'Dirección' o una línea con prefijo vial reconocible."""
    lineas = [l.strip() for l in markdown.splitlines()]
    for i, linea in enumerate(lineas):
        if _normalizar(linea).strip("#* ").startswith("direccion"):
            resto = re.sub(r"(?i)^#*\s*direcci[oó]n[:\s]*", "", linea).strip()
            if resto:
                return _limpiar(resto)
            for siguiente in lineas[i + 1 : i + 4]:
                if siguiente and not siguiente.startswith("!["):
                    return _limpiar(siguiente)
    calle = re.search(
        r"^((?:Av\.|Avenida|Calle|C\.|Barrio|Zona)\s+[^\n\[\]!]{5,90})",
        markdown,
        re.MULTILINE,
    )
    return _limpiar(calle.group(1)) if calle else ""


def buscar_horarios(markdown: str) -> str:
    """Rangos horarios publicados (para agendar sobre horas reales)."""
    rangos = re.findall(r"\b([01]?\d|2[0-3]):([0-5]\d)\s*[–\-—a]\s*([01]?\d|2[0-3]):([0-5]\d)", markdown)
    vistos: List[str] = []
    for h1, m1, h2, m2 in rangos:
        texto = f"{int(h1):02d}:{m1}-{int(h2):02d}:{m2}"
        if texto not in vistos:
            vistos.append(texto)
    return ", ".join(vistos[:4])


def fila_desde_scrape(datos: Dict[str, Any]) -> Optional[Dict[str, str]]:
    markdown = datos.get("markdown") or ""
    metadata = datos.get("metadata") or {}
    url = metadata.get("url") or metadata.get("source_url") or ""
    if not url or not markdown.strip():
        return None

    host = re.sub(r"^https?://", "", url).split("/")[0]
    nombre = nombre_hospital(metadata, markdown)
    if not nombre:
        return None

    texto = _normalizar(markdown + " " + (metadata.get("description") or ""))
    departamento, ciudad = UBICACION_POR_HOST.get(host, ("Santa Cruz", ""))

    neuro_en_fuente = _tiene(texto, "neurocirugía", "neurocirugia", "neuroquirúrgic")
    neuro_demo = host in NEUROCIRUGIA_PARA_DEMO

    return {
        "hospital_name": nombre[:160],
        "ownership": tipo_gestion(nombre, host),
        "department": departamento,
        "city": ciudad,
        "address": buscar_direccion(markdown)[:200],
        "phone": buscar_telefono(markdown)[:60],
        "email": buscar_email(markdown)[:120],
        "website": url,
        "opening_hours": buscar_horarios(markdown)[:120],
        "emergency": _si_no(_tiene(texto, "emergencia", "urgencia")),
        "icu": _si_no(
            _tiene(texto, "cuidados intensivos", "terapia intensiva", " uti ", " uci ")
        ),
        "laboratory": _si_no(_tiene(texto, "laboratorio")),
        "imaging": _si_no(_tiene(texto, "imagenología", "imagenologia", "rayos x")),
        "ct_scan": _si_no(_tiene(texto, "tomografía", "tomografia")),
        "mri": _si_no(_tiene(texto, "resonancia")),
        "neurology": _si_no(_tiene(texto, "neurología", "neurologia")),
        "neurosurgery": _si_no(neuro_en_fuente or neuro_demo),
        "neurosurgery_verified": _si_no(neuro_en_fuente),
        "oncology": _si_no(_tiene(texto, "oncología", "oncologia", "oncológic")),
        "operating_rooms": _si_no(_tiene(texto, "quirófano", "quirofano")),
        "source": url,
        "scrape_date": metadata.get("cached_at") or metadata.get("cachedAt") or "",
    }


def extraer_hospitales(dir_crudo: Path = DIR_CRUDO) -> List[Dict[str, str]]:
    """Lee los scrapes y devuelve una fila por hospital (sin duplicados)."""
    if not dir_crudo.is_dir():
        raise FileNotFoundError(f"No existe la carpeta de scrapes: {dir_crudo}")

    por_host: Dict[str, Dict[str, str]] = {}
    for archivo in sorted(dir_crudo.glob("*.json")):
        if archivo.name.endswith("_metadata.json") or archivo.stat().st_size == 0:
            continue
        try:
            datos = json.loads(archivo.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            logger.warning("Scrape ilegible, se omite: %s (%s)", archivo.name, exc)
            continue

        fila = fila_desde_scrape(datos)
        if fila is None:
            logger.warning("Scrape sin URL o sin contenido: %s", archivo.name)
            continue

        host = re.sub(r"^https?://", "", fila["website"]).split("/")[0]
        previa = por_host.get(host)
        # Varios archivos apuntan al mismo sitio; nos quedamos con el más rico.
        if previa is None or _densidad(fila) > _densidad(previa):
            por_host[host] = fila

    return sorted(por_host.values(), key=lambda f: f["hospital_name"])


def _densidad(fila: Dict[str, str]) -> int:
    """Cuántos campos útiles trae la fila (para elegir entre duplicados)."""
    return sum(1 for c in ("address", "phone", "email", "opening_hours") if fila[c])


def escribir_csv(filas: List[Dict[str, str]], destino: Path = CSV_SALIDA) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    with destino.open("w", encoding="utf-8", newline="") as archivo:
        escritor = csv.DictWriter(archivo, fieldnames=list(COLUMNAS))
        escritor.writeheader()
        escritor.writerows(filas)
    return destino


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="ETL de scrapes ONCOLOGY-DATA.")
    parser.add_argument("--salida", type=Path, default=CSV_SALIDA)
    parser.add_argument("--resumen", action="store_true", help="Imprime la tabla.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    filas = extraer_hospitales()
    if not filas:
        logger.error("Los scrapes no produjeron ninguna fila.")
        return 1

    destino = escribir_csv(filas, args.salida)
    logger.info("%d hospitales escritos en %s", len(filas), destino)

    if args.resumen:
        for f in filas:
            print(
                f"  · {f['hospital_name'][:44]:44} | {f['department']:10} | "
                f"neuro={f['neurosurgery']}/{f['neurosurgery_verified']} | "
                f"tel={f['phone'] or '—':14} | horario={f['opening_hours'] or '—'}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
