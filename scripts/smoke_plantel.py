# -*- coding: utf-8 -*-
"""Smoke del plantel: un médico que se registra aparece y recibe citas.

Antes la agenda salía de `medicos_demo` y tomaba siempre el primero, así que
un médico nuevo quedaba invisible y todas las citas caían sobre el mismo.

    PYTHONPATH=. python scripts/smoke_plantel.py
"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from mob.main import app

cliente = TestClient(app)
sufijo = uuid.uuid4().hex[:6]
HOSPITAL = "Clínica Foianini"


def esperar(condicion: bool, mensaje: str) -> None:
    if not condicion:
        raise SystemExit(f"FALLO: {mensaje}")
    print(f"ok · {mensaje}")


def nuevo_paciente(etiqueta: str) -> dict:
    unico = uuid.uuid4().hex[:6]
    numero = int(unico, 16) % 9000000 + 1000000
    r = cliente.post(
        "/paciente/registro",
        json={
            "nombre": etiqueta,
            "apellido": f"Prueba{unico}",
            "carnet": str(numero),
            "edad": 40,
            "telefono": f"7{numero}",
            "departamento": "Santa Cruz",
            "clave": "secreta123",
        },
    )
    if r.status_code != 201:
        raise SystemExit(f"FALLO: registro paciente ({r.status_code}) {r.text[:120]}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


def plantel_visible(cabecera: dict) -> list:
    r = cliente.get("/paciente/hospitales-neuro", headers=cabecera)
    hospitales = r.json()["hospitales"]
    elegido = [h for h in hospitales if h["nombre_hospital"] == HOSPITAL]
    if not elegido:
        raise SystemExit(f"FALLO: {HOSPITAL} no está en la lista del paciente")
    return elegido[0]["profesionales"]


print("\n--- 1. Plantel antes del alta ---")

cab_pac = nuevo_paciente("Ines")
antes = plantel_visible(cab_pac)
codigos_antes = {p["codigo"] for p in antes}
print(f"   {len(antes)} profesionales: {sorted(codigos_antes)}")

print("\n--- 2. Se registra un médico nuevo ---")

r = cliente.post(
    "/medico/registro",
    json={
        "nombre": "Nuevo",
        "apellido": f"Medico{sufijo}",
        "email": f"nuevo{sufijo}@hospital.bo",
        "hospital": HOSPITAL,
        "clave": "secreta123",
    },
)
esperar(r.status_code == 201, f"registro médico ({r.status_code}) {r.text[:120]}")
perfil = r.json()["perfil"]
codigo_nuevo = perfil["codigo"]
esperar(bool(codigo_nuevo), f"se le asignó el código {codigo_nuevo}")
esperar(
    codigo_nuevo not in codigos_antes,
    "el código es propio, no reusa el de otro profesional",
)

print("\n--- 3. El paciente ya lo ve ---")

despues = plantel_visible(cab_pac)
codigos_despues = {p["codigo"] for p in despues}
esperar(
    codigo_nuevo in codigos_despues,
    f"el médico nuevo aparece en el plantel de {HOSPITAL}",
)
esperar(
    len(despues) == len(antes) + 1,
    f"el plantel creció de {len(antes)} a {len(despues)}",
)

print("\n--- 4. Los turnos se reparten, no se apilan ---")

asignados = []
for i in range(len(despues)):
    cab = nuevo_paciente(f"Turno{i}")
    r = cliente.post(
        "/paciente/cita", headers=cab, json={"hospital_nombre": HOSPITAL}
    )
    if r.status_code != 200:
        raise SystemExit(f"FALLO: cita {i} ({r.status_code}) {r.text[:120]}")
    asignados.append(r.json()["cita"]["doctor_codigo"])

print(f"   asignaciones: {asignados}")
esperar(
    len(set(asignados)) == len(asignados),
    f"{len(asignados)} pacientes seguidos cayeron en {len(set(asignados))} médicos distintos",
)
esperar(
    codigo_nuevo in asignados,
    "el médico recién registrado recibió una de esas citas",
)

print("\nPlantel OK: el alta de un médico se refleja sola en la agenda.")
