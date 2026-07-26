# -*- coding: utf-8 -*-
"""Smoke test de subida de estudio + lectura de la red + veredicto del médico.

La imagen es sintética: verifica la mecánica del flujo, no dice nada clínico.
"""

from __future__ import annotations

import io
import uuid

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from mob.main import app

cliente = TestClient(app)
sufijo = uuid.uuid4().hex[:6]


def esperar(condicion: bool, mensaje: str) -> None:
    if not condicion:
        raise SystemExit(f"FALLO: {mensaje}")
    print(f"ok · {mensaje}")


def imagen_sintetica(semilla: int) -> bytes:
    img = Image.new("L", (512, 512), 8)
    d = ImageDraw.Draw(img)
    d.ellipse([60, 50, 452, 462], fill=95)
    d.ellipse([120, 110, 392, 402], fill=140)
    d.ellipse([240 + semilla, 180 + semilla, 320 + semilla, 260 + semilla], fill=225)
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


numero = int(sufijo, 16) % 9000000 + 1000000
r = cliente.post(
    "/paciente/registro",
    json={
        "nombre": "Rosa",
        "apellido": f"Prueba{sufijo}",
        "carnet": str(numero),
        "edad": 54,
        "telefono": f"7{numero}",
        "departamento": "Santa Cruz",
        "clave": "secreta123",
    },
)
esperar(r.status_code == 201, f"registro paciente ({r.status_code})")
paciente_id = r.json()["perfil"]["id"]
cab_pac = {"Authorization": f"Bearer {r.json()['token']}"}

# El médico sólo accede a pacientes de su hospital, así que primero hay que
# crear ese vínculo asistencial.
HOSPITAL = "Hospital San Juan de Dios"
r = cliente.post(
    "/paciente/cita", headers=cab_pac, json={"hospital_nombre": HOSPITAL}
)
esperar(r.status_code == 200, f"cita en {HOSPITAL} ({r.status_code}) {r.text[:120]}")

r = cliente.post(
    "/medico/registro",
    json={
        "nombre": "Elena",
        "apellido": f"Prueba{sufijo}",
        "email": f"elena{sufijo}@hospital.bo",
        "hospital": HOSPITAL,
        "clave": "secreta123",
    },
)
esperar(r.status_code == 201, f"registro médico ({r.status_code})")
cab = {"Authorization": f"Bearer {r.json()['token']}"}

ajeno = cliente.post(
    "/medico/registro",
    json={
        "nombre": "Otro",
        "apellido": f"Hospital{sufijo}",
        "email": f"otro{sufijo}@hospital.bo",
        "hospital": "Hospital de Clínicas",
        "clave": "secreta123",
    },
)
cab_ajeno = {"Authorization": f"Bearer {ajeno.json()['token']}"}
r = cliente.get(f"/medico/paciente/{paciente_id}/estudios", headers=cab_ajeno)
esperar(
    r.status_code == 403,
    f"un médico de otro hospital no accede al paciente ({r.status_code})",
)

modelo = cliente.get("/medico/modelo", headers=cab).json()
esperar(modelo["disponible"], f"modelo cargado: {modelo['nombre']} v{modelo['version']}")

contenido = imagen_sintetica(0)
r = cliente.post(
    "/medico/estudio",
    headers=cab,
    files={"archivo": ("corte.png", contenido, "image/png")},
    data={"paciente_id": str(paciente_id), "modalidad": "resonancia"},
)
esperar(r.status_code == 201, f"subida del estudio ({r.status_code}) {r.text[:140]}")
estudio = r.json()["estudio"]
lectura = estudio["lectura_ia"]
esperar(estudio["estado"] == "listo", "el estudio quedó en estado listo")
esperar(
    estudio["tamano_bytes"] == len(contenido),
    f"guardado sin recomprimir ({estudio['tamano_bytes']} bytes = original)",
)
esperar(lectura is not None, "la red devolvió lectura")
print(
    f"   clase={lectura['clase_predicha']} confianza={lectura['confianza']:.3f} "
    f"prioridad={lectura['prioridad']} latencia={lectura['latencia_ms']}ms"
)
esperar(
    abs(sum(lectura["probabilidades"].values()) - 1.0) < 0.01,
    "las probabilidades suman 1",
)

r = cliente.get(f"/medico/estudio/{estudio['id']}/imagen", headers=cab)
esperar(
    r.status_code == 200 and r.content == contenido,
    "la imagen devuelta es byte a byte la original",
)

r = cliente.get(f"/medico/estudio/{estudio['id']}/imagen")
esperar(r.status_code in (401, 403), f"sin sesión la imagen no se sirve ({r.status_code})")

r = cliente.post(
    "/medico/estudio",
    headers=cab,
    files={"archivo": ("corte.png", contenido, "image/png")},
    data={"paciente_id": str(paciente_id), "modalidad": "resonancia"},
)
esperar(r.json().get("duplicado") is True, "el mismo archivo no se guarda dos veces")

r = cliente.post(
    "/medico/estudio",
    headers=cab,
    files={"archivo": ("corte2.png", imagen_sintetica(30), "image/png")},
    data={"paciente_id": str(paciente_id), "modalidad": "tomografia"},
)
fuera = r.json()["estudio"]["lectura_ia"]
esperar(
    fuera["dentro_de_dominio"] is False and fuera["prioridad"] == "indeterminado",
    "una tomografía se marca fuera de dominio y sin prioridad",
)
print(f"   aviso: {fuera['aviso']}")

r = cliente.post(
    "/medico/estudio",
    headers=cab,
    files={"archivo": ("notas.txt", b"esto no es una imagen", "text/plain")},
    data={"paciente_id": str(paciente_id), "modalidad": "resonancia"},
)
esperar(r.status_code == 415, f"un archivo no-imagen se rechaza ({r.status_code})")

r = cliente.post(
    f"/medico/estudio/{estudio['id']}/lectura",
    headers=cab,
    json={
        "veredicto": "no_concuerda",
        "hallazgo": "sin lesión evidente",
        "notas": "Imagen de prueba, no clínica.",
    },
)
esperar(
    r.json()["estudio"]["lectura_medico"]["veredicto"] == "no_concuerda",
    "el veredicto del médico queda registrado por encima de la red",
)

r = cliente.get(f"/medico/paciente/{paciente_id}/estudios", headers=cab)
esperar(len(r.json()["estudios"]) == 2, "el paciente lista sus dos estudios")

r = cliente.get(f"/medico/estudio/{estudio['id']}/imagen", headers=cab_ajeno)
esperar(
    r.status_code == 403,
    f"la imagen tampoco se sirve a otro hospital ({r.status_code})",
)

print("\nFlujo de estudios OK.")
