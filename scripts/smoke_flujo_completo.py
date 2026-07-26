# -*- coding: utf-8 -*-
"""Smoke del recorrido completo, de la cita a la lectura del estudio.

Cubre el tramo que antes quedaba suelto: qué pasa DESPUÉS de que el médico
acepta la cita. La imagen es sintética; verifica la mecánica, no dice nada
clínico.

    PYTHONPATH=. python scripts/smoke_flujo_completo.py
"""

from __future__ import annotations

import io
import uuid

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from mob.main import app

cliente = TestClient(app)
sufijo = uuid.uuid4().hex[:6]
HOSPITAL = "Hospital Japonés"


def esperar(condicion: bool, mensaje: str) -> None:
    if not condicion:
        raise SystemExit(f"FALLO: {mensaje}")
    print(f"ok · {mensaje}")


def imagen_sintetica() -> bytes:
    img = Image.new("L", (512, 512), 8)
    d = ImageDraw.Draw(img)
    d.ellipse([60, 50, 452, 462], fill=95)
    d.ellipse([120, 110, 392, 402], fill=140)
    d.ellipse([250, 190, 330, 270], fill=225)
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


print("\n--- 1. El paciente llega y elige hospital ---")

numero = int(sufijo, 16) % 9000000 + 1000000
r = cliente.post(
    "/paciente/registro",
    json={
        "nombre": "Marta",
        "apellido": f"Prueba{sufijo}",
        "carnet": str(numero),
        "edad": 47,
        "telefono": f"7{numero}",
        "departamento": "Santa Cruz",
        "clave": "secreta123",
    },
)
esperar(r.status_code == 201, f"registro paciente ({r.status_code})")
paciente_id = r.json()["perfil"]["id"]
cab_pac = {"Authorization": f"Bearer {r.json()['token']}"}

r = cliente.post(
    "/paciente/cita", headers=cab_pac, json={"hospital_nombre": HOSPITAL}
)
esperar(r.status_code == 200, f"cita propuesta ({r.status_code}) {r.text[:120]}")
cita_id = r.json()["cita"]["id"]

r = cliente.post(f"/paciente/cita/{cita_id}/confirmar", headers=cab_pac)
esperar(
    r.json()["cita"]["estado"] == "propuesta",
    "con una sola confirmación la cita NO queda en firme",
)

print("\n--- 2. El médico confirma y recibe el código ---")

r = cliente.post(
    "/medico/registro",
    json={
        "nombre": "Ana",
        "apellido": f"Prueba{sufijo}",
        "email": f"ana{sufijo}@hospital.bo",
        "hospital": HOSPITAL,
        "clave": "secreta123",
    },
)
esperar(r.status_code == 201, f"registro médico en {HOSPITAL} ({r.status_code})")
cab_med = {"Authorization": f"Bearer {r.json()['token']}"}

r = cliente.post(f"/medico/cita/{cita_id}/confirmar", headers=cab_med)
esperar(r.status_code == 200, f"el médico confirma ({r.status_code}) {r.text[:120]}")
cita = r.json()["cita"]
codigo = cita["codigo_asistencia"]
esperar(cita["estado"] == "confirmada", "con las dos confirmaciones queda en firme")
esperar(bool(codigo) and codigo.startswith("MOB-"), f"se emitió el código {codigo}")

r = cliente.get("/paciente/cita", headers=cab_pac)
esperar(
    "codigo_asistencia" not in r.json()["cita"],
    "el paciente NO puede ver el código desde su perfil",
)

r = cliente.get("/medico/panel", headers=cab_med)
agenda = r.json()["agenda"]
mia = [c for c in agenda if c["id"] == cita_id]
esperar(len(mia) == 1, "la cita aparece en la agenda del médico")
esperar(
    mia[0]["codigo_asistencia"] == codigo and not mia[0]["asistencia_registrada"],
    "la agenda muestra el código y que todavía no asistió",
)

print("\n--- 3. El paciente asiste y registra el código ---")

r = cliente.post("/paciente/visita", headers=cab_pac, json={"codigo": "MOB-ZZZZ"})
esperar(r.json()["ok"] is False, "un código inventado se rechaza")

r = cliente.get("/medico/panel", headers=cab_med)
esperar(
    all(c["paciente_id"] != paciente_id for c in r.json()["casos_en_espera"]),
    "sin asistencia válida el caso no entra a la cola del médico",
)

r = cliente.post("/paciente/visita", headers=cab_pac, json={"codigo": codigo.lower()})
esperar(r.json()["ok"] is True, "el código correcto valida la asistencia")
esperar(
    r.json()["avance"]["paso_actual"] == "evaluacion",
    "el avance del paciente pasa a evaluación",
)

r = cliente.get("/medico/panel", headers=cab_med)
en_cola = [c for c in r.json()["casos_en_espera"] if c["paciente_id"] == paciente_id]
esperar(len(en_cola) == 1, "ahora sí el caso está en la cola del médico")
caso_id = en_cola[0]["caso_id"]

print("\n--- 4. Otro hospital no ve nada de este paciente ---")

r = cliente.post(
    "/medico/registro",
    json={
        "nombre": "Luis",
        "apellido": f"Ajeno{sufijo}",
        "email": f"luis{sufijo}@hospital.bo",
        "hospital": "Hospital de Clínicas",
        "clave": "secreta123",
    },
)
cab_ajeno = {"Authorization": f"Bearer {r.json()['token']}"}

r = cliente.get("/medico/panel", headers=cab_ajeno)
esperar(
    all(c["paciente_id"] != paciente_id for c in r.json()["casos_en_espera"]),
    "el caso no aparece en el panel de otro hospital",
)
r = cliente.post(f"/medico/cita/{cita_id}/confirmar", headers=cab_ajeno)
esperar(r.status_code == 403, f"ni puede tocar la cita ajena ({r.status_code})")

print("\n--- 5. Diagnóstico, derivación e imagen ---")

r = cliente.post(
    "/medico/evaluacion",
    headers=cab_med,
    json={
        "paciente_id": paciente_id,
        "caso_id": caso_id,
        "diagnostico_presuntivo": "Cefalea persistente, descartar lesión ocupante",
        "indicacion": "resonancia",
        "notas": "Paciente de prueba.",
    },
)
esperar(r.status_code == 201, f"evaluación registrada ({r.status_code}) {r.text[:140]}")
evaluacion = r.json()["evaluacion"]
esperar(
    evaluacion["estado"] == "espera_estudio",
    "al pedir imagen la evaluación queda esperando el estudio",
)

r = cliente.post(
    "/medico/evaluacion",
    headers=cab_ajeno,
    json={
        "paciente_id": paciente_id,
        "diagnostico_presuntivo": "Intento desde otro hospital",
        "indicacion": "resonancia",
    },
)
esperar(r.status_code == 403, f"otro hospital no puede evaluarlo ({r.status_code})")

contenido = imagen_sintetica()
r = cliente.post(
    "/medico/estudio",
    headers=cab_med,
    files={"archivo": ("corte.png", contenido, "image/png")},
    data={
        "paciente_id": str(paciente_id),
        "evaluacion_id": str(evaluacion["id"]),
        "modalidad": "resonancia",
    },
)
esperar(r.status_code == 201, f"estudio subido ({r.status_code}) {r.text[:140]}")
estudio = r.json()["estudio"]
esperar(
    estudio["evaluacion_id"] == evaluacion["id"],
    "el estudio queda colgado de la derivación que lo pidió",
)
esperar(
    estudio["tamano_bytes"] == len(contenido),
    f"guardado sin recomprimir ({estudio['tamano_bytes']} bytes)",
)

lectura = estudio["lectura_ia"]
esperar(lectura is not None, "la red devolvió su lectura")
print(
    f"   clase={lectura['clase_predicha']} confianza={lectura['confianza']:.3f} "
    f"prioridad={lectura['prioridad']} latencia={lectura['latencia_ms']}ms"
)

print("\n--- 6. La lectura que vale es la del médico ---")

r = cliente.post(
    f"/medico/estudio/{estudio['id']}/lectura",
    headers=cab_med,
    json={
        "veredicto": "no_concuerda",
        "hallazgo": "sin lesión evidente",
        "notas": "Imagen sintética de prueba, sin valor clínico.",
    },
)
esperar(
    r.json()["estudio"]["lectura_medico"]["veredicto"] == "no_concuerda",
    "el veredicto del médico queda por encima de la red",
)

r = cliente.get(f"/medico/paciente/{paciente_id}/estudios", headers=cab_med)
datos = r.json()
esperar(len(datos["estudios"]) == 1, "el estudio figura en la historia del paciente")
esperar(len(datos["evaluaciones"]) == 1, "y también su evaluación")

r = cliente.get("/medico/panel", headers=cab_med)
mia = [c for c in r.json()["agenda"] if c["id"] == cita_id]
esperar(mia[0]["asistencia_registrada"], "la agenda ya marca la asistencia")

print("\nFlujo completo OK: cita → código → asistencia → diagnóstico → imagen → lectura.")
