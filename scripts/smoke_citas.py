# -*- coding: utf-8 -*-
"""Smoke test del flujo de cita con doble confirmación (paciente + médico)."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from mob.main import app

cliente = TestClient(app)
sufijo = uuid.uuid4().hex[:6]


def esperar(condicion: bool, mensaje: str) -> None:
    if not condicion:
        raise SystemExit(f"FALLO: {mensaje}")
    print(f"ok · {mensaje}")


r = cliente.post(
    "/paciente/registro",
    json={
        "nombre": "Ana",
        "apellido": f"Prueba{sufijo}",
        "carnet": f"{int(sufijo, 16) % 9000000 + 1000000}",
        "edad": 41,
        "telefono": f"7{int(sufijo, 16) % 9000000 + 1000000}",
        "departamento": "Santa Cruz",
        "clave": "secreta123",
    },
)
esperar(r.status_code == 201, f"registro paciente ({r.status_code})")
tok_pac = r.json()["token"]
cab_pac = {"Authorization": f"Bearer {tok_pac}"}

r = cliente.get("/paciente/hospitales-neuro", headers=cab_pac)
hospitales = r.json()["hospitales"]
medicos = r.json()["medicos_demo"]
esperar(bool(hospitales), f"{len(hospitales)} hospitales con neurocirugía")
con_agenda = next(
    h["nombre_hospital"]
    for h in hospitales
    if any(m["hospital_nombre"] == h["nombre_hospital"] for m in medicos)
)

r = cliente.post(
    "/paciente/cita", json={"hospital_nombre": con_agenda}, headers=cab_pac
)
esperar(r.status_code == 200, f"elegir hospital ({r.status_code}) {r.text[:120]}")
cita = r.json()["cita"]
print("   aviso:", r.json()["aviso"])
esperar(cita["estado"] == "propuesta", "cita queda en propuesta")

avance = cliente.get("/paciente/avance", headers=cab_pac).json()["avance"]
esperar(avance["paso_actual"] == "cita", f"avance en paso cita ({avance['paso_actual']})")

r = cliente.post(f"/paciente/cita/{cita['id']}/confirmar", headers=cab_pac)
esperar(
    r.json()["cita"]["confirmada_paciente"] and r.json()["cita"]["estado"] == "propuesta",
    "paciente confirma, pero sigue sin estar en firme",
)

r = cliente.post(
    "/medico/registro",
    json={
        "nombre": "Vega",
        "apellido": f"Prueba{sufijo}",
        "email": f"vega{sufijo}@hospital.bo",
        "hospital": con_agenda,
        "clave": "secreta123",
    },
)
esperar(r.status_code == 201, f"registro médico ({r.status_code}) {r.text[:120]}")
esperar(
    r.json()["perfil"]["hospital"] == con_agenda,
    "el médico queda atado al hospital de la cita",
)
cab_med = {"Authorization": f"Bearer {r.json()['token']}"}

sin_hospital = cliente.post(
    "/medico/registro",
    json={
        "nombre": "Sin",
        "apellido": "Hospital",
        "email": f"sinhosp{sufijo}@hospital.bo",
        "clave": "secreta123",
    },
)
esperar(sin_hospital.status_code == 422, "sin hospital no se puede registrar")

inventado = cliente.post(
    "/medico/registro",
    json={
        "nombre": "Hospital",
        "apellido": "Inventado",
        "email": f"inventado{sufijo}@hospital.bo",
        "hospital": "Hospital Que No Existe",
        "clave": "secreta123",
    },
)
esperar(
    inventado.status_code == 422,
    "un hospital fuera del catálogo tampoco se acepta",
)

panel = cliente.get("/medico/panel", headers=cab_med).json()
pendientes = [c["id"] for c in panel["citas_pendientes"]]
esperar(cita["id"] in pendientes, "la cita aparece en el panel del médico")

r = cliente.post(f"/medico/cita/{cita['id']}/confirmar", headers=cab_med)
esperar(r.json()["cita"]["estado"] == "confirmada", "con ambas confirmaciones queda en firme")

avance = cliente.get("/paciente/avance", headers=cab_pac).json()["avance"]
esperar(avance["paso_actual"] == "visita", f"avance pasa a visita ({avance['paso_actual']})")

print("\nFlujo de cita OK.")
