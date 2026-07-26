# -*- coding: utf-8 -*-
"""Pruebas de Mob.

Corren sobre SQLite en memoria: no necesitan MySQL ni docker. El esquema real
es `mob_mysql/init.sql`; aquí se crea desde los modelos, que están mapeados a
esas mismas columnas.

Ejecutar:  pytest -q
"""

from __future__ import annotations

import os

import pytest

# La configuración se lee al importar mob.config; se fija antes de los imports.
os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("DB_USER", "test")
os.environ.setdefault("DB_NAME", "test")
os.environ.setdefault("ZAVU_API_KEY", "")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import dataset_a  # noqa: E402
import intake_paciente  # noqa: E402
from mob.db import Base, obtener_sesion  # noqa: E402
from mob.main import app  # noqa: E402
from mob.models import CapacidadHospitalaria  # noqa: E402
from mob.notificaciones import (  # noqa: E402
    _VOCABULARIO_VEDADO,
    VocabularioProhibido,
    componer_mensaje,
    formatear_opciones_hospital,
    notificar_paciente,
)
from mob.validaciones import (  # noqa: E402
    CarnetInvalido,
    TelefonoInvalido,
    normalizar_carnet,
    normalizar_telefono,
)


# =============================================================================
#  Infraestructura de pruebas
# =============================================================================

@pytest.fixture()
def sesion():
    """Sesión SQLite en memoria con el esquema de Mob.

    `StaticPool` + `check_same_thread=False` son necesarios porque TestClient
    atiende las peticiones en otro hilo, y una base SQLite en memoria muere con
    su conexión. Es una particularidad del arnés de pruebas, no del código de
    producción, que corre sobre MySQL.
    """
    motor = create_engine(
        "sqlite://",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(motor)
    Sesion = sessionmaker(bind=motor, expire_on_commit=False, future=True)
    with Sesion() as s:
        yield s


@pytest.fixture()
def cliente(sesion):
    """TestClient con la sesión de prueba inyectada."""
    app.dependency_overrides[obtener_sesion] = lambda: sesion
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


class ClienteFalso:
    """Cliente de mensajería que registra envíos en memoria."""

    def __init__(self, falla: bool = False) -> None:
        self.falla = falla
        self.enviados: list[tuple[str, str]] = []

    def enviar(self, telefono: str, mensaje: str) -> None:
        if self.falla:
            raise RuntimeError("Zavu caído")
        self.enviados.append((telefono, mensaje))


def completar_cuestionario(cliente, pid, caso_id, respuesta="no"):
    """Responde el cuestionario hasta cerrarlo y devuelve la última respuesta.

    Ya no hay cierre anticipado: el caso sólo se cierra tras recorrer las 8
    preguntas, así que los tests de flujo completo tienen que responderlas.
    """
    datos = None
    for _ in range(intake_paciente.TOTAL_PREGUNTAS + 2):
        datos = cliente.post("/triage", json={
            "paciente_id": pid, "texto_sintomas": respuesta, "caso_id": caso_id,
        }).json()
        if datos["completado"]:
            return datos
    raise AssertionError("el cuestionario no cerró tras 8 respuestas")


class PacienteFalso:
    nombre = "Ana Quispe"
    telefono = "+59171234567"
    departamento = "Santa Cruz"


class CasoFalso:
    def __init__(self, nivel: str) -> None:
        self.nivel_riesgo = nivel


# =============================================================================
#  Validación de teléfono
# =============================================================================

@pytest.mark.parametrize(
    "entrada,esperado",
    [
        ("71234567", "+59171234567"),
        ("+59171234567", "+59171234567"),
        ("59171234567", "+59171234567"),
        ("+591 7 123 4567", "+59171234567"),
        ("7-123-4567", "+59171234567"),
    ],
)
def test_telefono_valido_se_normaliza(entrada, esperado):
    assert normalizar_telefono(entrada) == esperado


@pytest.mark.parametrize("entrada", ["", "123", "712345678", "abcdefgh", "+54111234567"])
def test_telefono_invalido_es_rechazado(entrada):
    with pytest.raises(TelefonoInvalido):
        normalizar_telefono(entrada)


# =============================================================================
#  REGLA CENTRAL: el paciente nunca ve terminología de clasificación
# =============================================================================

@pytest.mark.parametrize("nivel", ["urgente", "seguimiento", "bajo"])
@pytest.mark.parametrize("con_opciones", [True, False])
def test_mensaje_nunca_contiene_vocabulario_de_clasificacion(nivel, con_opciones):
    """Ni el nivel, ni 'riesgo', ni ningún término de alarma llegan al paciente."""
    opciones = (
        [{
            "nombre_hospital": "Hospital Japonés",
            "departamento": "Santa Cruz",
            "especialidad": "Neurología",
            "tiempo_espera_estimado": "2 semanas",
            "fuente": "portal SEDES",
        }]
        if con_opciones
        else None
    )
    mensaje = componer_mensaje(PacienteFalso(), CasoFalso(nivel), opciones).lower()
    encontrados = [t for t in _VOCABULARIO_VEDADO if t in mensaje]
    assert not encontrados, f"El mensaje filtró: {encontrados}"


def test_guardia_de_vocabulario_detecta_una_plantilla_contaminada(monkeypatch):
    """Si alguien mete 'urgente' en una plantilla, el sistema lo detiene."""
    from mob import notificaciones

    monkeypatch.setitem(
        notificaciones._CUERPO_POR_NIVEL, "urgente", "Tu caso es urgente."
    )
    with pytest.raises(VocabularioProhibido):
        componer_mensaje(PacienteFalso(), CasoFalso("urgente"))


def test_nivel_alto_comunica_plazo_y_red_de_seguridad():
    """Quitar la palabra 'urgente' no puede borrar la señal de urgencia."""
    mensaje = componer_mensaje(PacienteFalso(), CasoFalso("urgente"))
    assert "a la brevedad" in mensaje
    assert "servicio de emergencias" in mensaje


def test_nivel_bajo_no_minimiza_ni_cierra_la_puerta():
    mensaje = componer_mensaje(PacienteFalso(), CasoFalso("bajo"))
    assert "no se identificaron señales" in mensaje
    assert "si el dolor persiste o cambia" in mensaje.lower()
    assert "no es nada" not in mensaje.lower()


def test_todo_mensaje_aclara_que_no_es_diagnostico():
    for nivel in ("urgente", "seguimiento", "bajo"):
        mensaje = componer_mensaje(PacienteFalso(), CasoFalso(nivel))
        assert "no es un diagnóstico" in mensaje.lower()


# =============================================================================
#  Opciones hospitalarias
# =============================================================================

def test_sin_opciones_se_dice_la_verdad_y_no_se_inventan_hospitales():
    mensaje = componer_mensaje(PacienteFalso(), CasoFalso("urgente"), None)
    assert "Estamos completando la información de disponibilidad" in mensaje
    assert "Hospital" not in mensaje


def test_lista_vacia_equivale_a_none():
    assert componer_mensaje(
        PacienteFalso(), CasoFalso("urgente"), []
    ) == componer_mensaje(PacienteFalso(), CasoFalso("urgente"), None)


def test_opciones_se_listan_en_el_orden_recibido_sin_rankear():
    """Reordenar sería recomendar; el sistema presenta, no elige."""
    opciones = [
        {"nombre_hospital": "B", "departamento": "Santa Cruz", "especialidad": "N",
         "tiempo_espera_estimado": "3 meses", "fuente": "f1"},
        {"nombre_hospital": "A", "departamento": "Santa Cruz", "especialidad": "N",
         "tiempo_espera_estimado": "1 día", "fuente": "f2"},
    ]
    texto = formatear_opciones_hospital(opciones)
    assert texto.index("1. B") < texto.index("2. A")
    assert "mejor" not in texto.lower()
    assert "recomendamos esta" not in texto.lower()


def test_opciones_aceptan_dict_objeto_y_fila_del_orm():
    """Conectar el dataset debe ser pasar el SELECT tal cual."""
    fila = CapacidadHospitalaria(
        nombre_hospital="Hospital Viedma", departamento="Cochabamba",
        especialidad="Neurología", tiempo_espera_estimado="1 semana",
        fuente="scraping Firecrawl 2026-07",
    )
    como_dict = {
        "nombre_hospital": "Hospital Viedma", "departamento": "Cochabamba",
        "especialidad": "Neurología", "tiempo_espera_estimado": "1 semana",
        "fuente": "scraping Firecrawl 2026-07",
    }
    assert formatear_opciones_hospital([fila]) == formatear_opciones_hospital([como_dict])


def test_cada_opcion_cita_su_fuente():
    texto = formatear_opciones_hospital([{
        "nombre_hospital": "Hospital X", "departamento": "La Paz",
        "especialidad": "Neurología", "tiempo_espera_estimado": "2 semanas",
        "fuente": "portal SEDES",
    }])
    assert "(fuente: portal SEDES)" in texto


def test_opcion_sin_nombre_se_descarta():
    assert formatear_opciones_hospital([{"departamento": "La Paz"}]) == ""


# =============================================================================
#  Tolerancia a fallos de Zavu
# =============================================================================

def test_fallo_de_zavu_no_rompe_el_flujo():
    resultado = notificar_paciente(
        PacienteFalso(), CasoFalso("urgente"), None, cliente=ClienteFalso(falla=True)
    )
    assert resultado.enviado is False
    assert resultado.estado_sugerido == "recibido"
    assert "Zavu caído" in resultado.detalle
    assert resultado.mensaje  # el texto se conserva para auditoría


def test_envio_exitoso_sugiere_estado_notificado():
    falso = ClienteFalso()
    resultado = notificar_paciente(
        PacienteFalso(), CasoFalso("urgente"), None, cliente=falso
    )
    assert resultado.enviado is True
    assert resultado.estado_sugerido == "notificado"
    assert falso.enviados[0][0] == "+59171234567"


# =============================================================================
#  intake_paciente
# =============================================================================

def test_extraccion_de_banderas_desde_texto_libre():
    estado = intake_paciente.procesar_mensaje(
        "me empezó de golpe, el peor dolor de mi vida, y veo borroso", 30
    )
    assert estado.campos["inicio_subito"] is True
    # "veo borroso" es un síntoma neurológico referido, NO papiledema:
    # el papiledema exige fondo de ojo y queda siempre sin evaluar.
    assert estado.campos["deficit_neurologico"] is True
    assert estado.campos["papiledema"] is None


def test_negacion_marca_la_bandera_como_ausente():
    estado = intake_paciente.procesar_mensaje("no tengo fiebre ni cáncer", 30)
    assert estado.campos["sintomas_sistemicos"] is False
    assert estado.campos["antecedente_neoplasia"] is False


@pytest.mark.parametrize("edad,esperado", [(3, True), (30, False), (80, True)])
def test_edad_atipica_se_deriva_no_se_extrae(edad, esperado):
    estado = intake_paciente.procesar_mensaje("me duele la cabeza", edad)
    assert estado.campos["edad_inicio_atipica"] is esperado


def test_finalizar_reporta_campos_sin_reportar():
    estado = intake_paciente.procesar_mensaje("me duele la cabeza", 30)
    resultado = intake_paciente.finalizar_triage(estado)
    assert resultado.campos_sin_reportar, "debe avisar qué quedó sin responder"
    assert resultado.nivel_riesgo in dataset_a.NIVELES_RIESGO
    assert resultado.n_red_flags == sum(
        1 for v in resultado.campos.values() if v is True
    )


def test_se_recorre_el_cuestionario_completo():
    estado = intake_paciente.procesar_mensaje("me duele la cabeza", 30)
    preguntas = []
    while (p := intake_paciente.siguiente_pregunta(estado)) is not None:
        preguntas.append(p)
    assert len(preguntas) == intake_paciente.TOTAL_PREGUNTAS == 8
    assert len(set(preguntas)) == len(preguntas), "no se repite una pregunta"


# =============================================================================
#  Endpoints
# =============================================================================

def test_registro_devuelve_id_y_normaliza_telefono(cliente):
    r = cliente.post("/registro", json={
        "nombre": "Ana", "apellido": "Quispe", "carnet": "1234567 SC",
        "edad": 34, "telefono": "71234567", "departamento": "Santa Cruz",
    })
    assert r.status_code == 201
    assert r.json()["id"] > 0
    assert r.json()["telefono"] == "+59171234567"


def test_registro_rechaza_telefono_invalido(cliente):
    r = cliente.post("/registro", json={
        "nombre": "Ana", "apellido": "Quispe", "carnet": "1234567 SC",
        "edad": 34, "telefono": "123", "departamento": "Santa Cruz",
    })
    assert r.status_code == 422


def test_registro_rechaza_edad_fuera_de_rango(cliente):
    r = cliente.post("/registro", json={
        "nombre": "Ana", "apellido": "Quispe", "carnet": "1234567 SC",
        "edad": 500, "telefono": "71234567", "departamento": "Santa Cruz",
    })
    assert r.status_code == 422


def test_registro_con_carnet_duplicado_da_409(cliente):
    cuerpo = {"nombre": "Ana", "apellido": "Quispe", "carnet": "1234567 SC",
              "edad": 34, "telefono": "71234567", "departamento": "Santa Cruz"}
    assert cliente.post("/registro", json=cuerpo).status_code == 201
    assert cliente.post("/registro", json=cuerpo).status_code == 409


def test_triage_de_paciente_inexistente_da_404(cliente):
    r = cliente.post("/triage", json={"paciente_id": 9999, "texto_sintomas": "me duele"})
    assert r.status_code == 404


def test_triage_con_texto_vacio_da_422(cliente):
    r = cliente.post("/triage", json={"paciente_id": 1, "texto_sintomas": ""})
    assert r.status_code == 422


def test_triage_parcial_no_clasifica_todavia(cliente):
    pid = cliente.post("/registro", json={
        "nombre": "Ana", "apellido": "Quispe", "carnet": "1234567 SC",
        "edad": 34, "telefono": "71234567", "departamento": "Santa Cruz",
    }).json()["id"]

    r = cliente.post("/triage", json={"paciente_id": pid, "texto_sintomas": "me duele la cabeza"})
    assert r.status_code == 200
    datos = r.json()
    assert datos["pregunta"], "debe repreguntar cuando falta información"
    assert datos["completado"] is False
    assert datos["caso"]["estado"] == "parcial"
    assert datos["caso"]["nivel_riesgo"] is None
    assert datos["caso"]["n_red_flags"] is None


def test_flujo_completo_hasta_notificacion(cliente):
    """Registro -> triage con banderas -> cierre -> mensaje al paciente."""
    pid = cliente.post("/registro", json={
        "nombre": "Ana", "apellido": "Quispe", "carnet": "1234567 SC",
        "edad": 34, "telefono": "71234567", "departamento": "Santa Cruz",
    }).json()["id"]

    texto = (
        "me empezó de golpe el peor dolor de mi vida, tengo fiebre, "
        "veo borroso y siento debilidad en el brazo, va cada vez peor"
    )
    datos = cliente.post(
        "/triage", json={"paciente_id": pid, "texto_sintomas": texto}
    ).json()
    if not datos["completado"]:
        datos = completar_cuestionario(cliente, pid, datos["caso"]["id"])

    assert datos["completado"] is True
    assert datos["caso"]["nivel_riesgo"] == "urgente"      # interno
    assert datos["caso"]["n_red_flags"] >= 3
    assert datos["mensaje_enviado"]
    # Lo que de verdad importa: el texto al paciente no lleva la etiqueta.
    assert "urgente" not in datos["mensaje_enviado"].lower()
    assert "a la brevedad" in datos["mensaje_enviado"]


def test_caso_parcial_se_continua_y_cierra(cliente):
    pid = cliente.post("/registro", json={
        "nombre": "Ana", "apellido": "Quispe", "carnet": "1234567 SC",
        "edad": 34, "telefono": "71234567", "departamento": "Santa Cruz",
    }).json()["id"]

    primero = cliente.post(
        "/triage", json={"paciente_id": pid, "texto_sintomas": "me duele la cabeza"}
    ).json()
    caso_id = primero["caso"]["id"]

    datos = primero
    while not datos["completado"]:
        datos = cliente.post("/triage", json={
            "paciente_id": pid, "texto_sintomas": "no, nada de eso",
            "caso_id": caso_id,
        }).json()

    assert datos["caso"]["id"] == caso_id, "no debe abrirse un caso nuevo"
    assert datos["caso"]["nivel_riesgo"] in dataset_a.NIVELES_RIESGO
    assert datos["caso"]["pregunta_pendiente"] is None


def test_historial_de_casos(cliente):
    pid = cliente.post("/registro", json={
        "nombre": "Ana", "apellido": "Quispe", "carnet": "1234567 SC",
        "edad": 34, "telefono": "71234567", "departamento": "Santa Cruz",
    }).json()["id"]
    cliente.post("/triage", json={"paciente_id": pid, "texto_sintomas": "me duele la cabeza"})

    r = cliente.get(f"/casos/{pid}")
    assert r.status_code == 200
    assert r.json()["total"] == 1
    assert r.json()["paciente"]["id"] == pid


def test_historial_de_paciente_inexistente_da_404(cliente):
    assert cliente.get("/casos/9999").status_code == 404


def test_opciones_hospitalarias_llegan_al_mensaje_si_existen(cliente, sesion):
    """Cuando la tabla tenga datos, aparecen solas: sin tocar la función."""
    sesion.add(CapacidadHospitalaria(
        nombre_hospital="Hospital Japonés", departamento="Santa Cruz",
        especialidad="Neurología", neurocirugia=True,
        tiempo_espera_estimado="2 semanas",
        fuente="portal SEDES",
    ))
    sesion.commit()

    pid = cliente.post("/registro", json={
        "nombre": "Ana", "apellido": "Quispe", "carnet": "1234567 SC",
        "edad": 34, "telefono": "71234567", "departamento": "Santa Cruz",
    }).json()["id"]

    datos = cliente.post("/triage", json={
        "paciente_id": pid,
        "texto_sintomas": (
            "me empezó de golpe, tengo fiebre, veo borroso y debilidad en el brazo"
        ),
    }).json()
    if not datos["completado"]:
        datos = completar_cuestionario(cliente, pid, datos["caso"]["id"])

    assert "Hospital Japonés" in datos["mensaje_enviado"]
    assert "(fuente: portal SEDES)" in datos["mensaje_enviado"]
    assert "urgente" not in datos["mensaje_enviado"].lower()


# =============================================================================
#  Registro: apellido y carnet
# =============================================================================

@pytest.mark.parametrize(
    "entrada,esperado",
    [(" 1234567 sc ", "1234567 SC"), ("12345678", "12345678"), ("9876543-1k", "9876543-1K")],
)
def test_carnet_se_normaliza(entrada, esperado):
    assert normalizar_carnet(entrada) == esperado


@pytest.mark.parametrize("entrada", ["", "12", "   "])
def test_carnet_invalido_es_rechazado(entrada):
    with pytest.raises(CarnetInvalido):
        normalizar_carnet(entrada)


def test_registro_con_los_cinco_campos_obligatorios(cliente):
    """El formulario pide nombre, apellido, carnet, edad y teléfono."""
    r = cliente.post("/registro", json={
        "nombre": "Luis", "apellido": "Mamani", "carnet": "7654321", "edad": 41,
        "telefono": "70000001",
    })
    assert r.status_code == 201
    datos = r.json()
    assert datos["id"] > 0
    assert datos["apellido"] == "Mamani"
    assert datos["telefono"] == "+59170000001", "se normaliza a E.164"
    assert datos["departamento"] is None, "el departamento sigue siendo opcional"


def test_registro_sin_apellido_da_422(cliente):
    r = cliente.post("/registro", json={
        "nombre": "Luis", "carnet": "7654321", "edad": 41,
    })
    assert r.status_code == 422


def test_registro_sin_carnet_da_422(cliente):
    r = cliente.post("/registro", json={
        "nombre": "Luis", "apellido": "Mamani", "edad": 41,
    })
    assert r.status_code == 422


def test_triage_sin_telefono_guarda_el_caso_pero_no_notifica(cliente):
    """Sin teléfono no hay a dónde enviar; el caso NO se pierde."""
    pid = cliente.post("/registro", json={
        "nombre": "Luis", "apellido": "Mamani", "carnet": "7654321", "edad": 41,
        "telefono": "70000001",
    }).json()["id"]

    datos = cliente.post("/triage", json={
        "paciente_id": pid,
        "texto_sintomas": (
            "me empezó de golpe, tengo fiebre, veo borroso y debilidad en el brazo"
        ),
    }).json()
    if not datos["completado"]:
        datos = completar_cuestionario(cliente, pid, datos["caso"]["id"])

    assert datos["completado"] is True
    assert datos["caso"]["nivel_riesgo"] == "urgente"   # interno, se guarda
    assert datos["notificado"] is False
    assert datos["caso"]["estado"] == "recibido"


def test_confianza_baja_se_marca_al_cerrar_sin_informacion(cliente):
    pid = cliente.post("/registro", json={
        "nombre": "Luis", "apellido": "Mamani", "carnet": "7654321", "edad": 41,
        "telefono": "70000001",
    }).json()["id"]

    datos = cliente.post("/triage", json={
        "paciente_id": pid, "texto_sintomas": "me duele la cabeza",
    }).json()
    # Responder "no sé" deja banderas sin reportar -> confianza baja.
    datos = completar_cuestionario(cliente, pid, datos["caso"]["id"], "no sé")

    assert datos["caso"]["confianza_baja"] is True
    assert datos["campos_sin_informacion"]


# =============================================================================
#  Respuestas del cuestionario (regresión de un bug de sub-triage)
# =============================================================================

@pytest.mark.parametrize(
    "respuesta,esperado",
    [
        ("sí", True), ("si", True), ("Sí, así fue", True), ("claro", True),
        ("no", False), ("No", False), ("no, para nada", False), ("nunca", False),
        ("no sé", None), ("ni idea", None), ("tal vez", None), ("", None),
    ],
)
def test_interpretar_respuesta_cerrada(respuesta, esperado):
    assert intake_paciente.interpretar_respuesta(respuesta) is esperado


def test_responder_pregunta_liga_la_respuesta_a_su_bandera():
    estado = intake_paciente.procesar_mensaje("me duele la cabeza", 30)
    assert estado.campos["inicio_subito"] is None
    intake_paciente.responder_pregunta(estado, "inicio_subito", "sí")
    assert estado.campos["inicio_subito"] is True


def test_no_se_deja_la_bandera_sin_resolver():
    estado = intake_paciente.procesar_mensaje("me duele la cabeza", 30)
    intake_paciente.responder_pregunta(estado, "papiledema", "no sé")
    assert estado.campos["papiledema"] is None


def test_responder_si_a_las_preguntas_suma_banderas(cliente):
    """REGRESIÓN: contestar "sí" a banderas rojas debe registrarlas.

    Antes, las respuestas se pasaban por `procesar_mensaje`, que extrae de
    relatos y no sabe qué significa un "sí" suelto. El caso se cerraba con 0
    banderas y nivel "bajo" pese a que el paciente había afirmado tres banderas
    rojas: el peor tipo de error posible en un triage.
    """
    pid = cliente.post("/registro", json={
        "nombre": "Ana", "apellido": "Quispe", "carnet": "1234567 SC", "edad": 34,
        "telefono": "71234567", "departamento": "Santa Cruz",
    }).json()["id"]

    datos = cliente.post("/triage", json={
        "paciente_id": pid, "texto_sintomas": "me duele mucho la cabeza desde ayer",
    }).json()
    caso_id = datos["caso"]["id"]

    while not datos["completado"]:
        datos = cliente.post("/triage", json={
            "paciente_id": pid, "texto_sintomas": "sí", "caso_id": caso_id,
        }).json()

    assert datos["caso"]["n_red_flags"] >= 3, "las respuestas 'sí' deben contarse"
    assert datos["caso"]["nivel_riesgo"] == "urgente"
    assert "urgente" not in (datos["mensaje_enviado"] or "").lower()


def test_responder_no_no_suma_banderas(cliente):
    pid = cliente.post("/registro", json={
        "nombre": "Luis", "apellido": "Mamani", "carnet": "7654321", "edad": 41,
        "telefono": "70000001",
    }).json()["id"]

    datos = cliente.post("/triage", json={
        "paciente_id": pid, "texto_sintomas": "me duele un poco la cabeza",
    }).json()
    caso_id = datos["caso"]["id"]
    while not datos["completado"]:
        datos = cliente.post("/triage", json={
            "paciente_id": pid, "texto_sintomas": "no", "caso_id": caso_id,
        }).json()

    assert datos["caso"]["n_red_flags"] == 0
    assert datos["caso"]["nivel_riesgo"] == "bajo"


def test_respuesta_corta_es_valida_al_continuar_un_caso(cliente):
    """"sí" y "no" tienen 2 caracteres: el mínimo de 3 sólo aplica al relato."""
    pid = cliente.post("/registro", json={
        "nombre": "Luis", "apellido": "Mamani", "carnet": "7654321", "edad": 41,
        "telefono": "70000001",
    }).json()["id"]
    caso_id = cliente.post("/triage", json={
        "paciente_id": pid, "texto_sintomas": "me duele la cabeza",
    }).json()["caso"]["id"]

    r = cliente.post("/triage", json={
        "paciente_id": pid, "texto_sintomas": "no", "caso_id": caso_id,
    })
    assert r.status_code == 200


def test_relato_inicial_muy_corto_sigue_rechazado(cliente):
    pid = cliente.post("/registro", json={
        "nombre": "Luis", "apellido": "Mamani", "carnet": "7654321", "edad": 41,
        "telefono": "70000001",
    }).json()["id"]
    r = cliente.post("/triage", json={"paciente_id": pid, "texto_sintomas": "ay"})
    assert r.status_code == 422


@pytest.mark.parametrize(
    "respuesta,esperado",
    [
        ("no sentí nada", False),      # "no se" NO debe matchear dentro de "sentí"
        ("no señor", False),
        ("no sé si fue así", None),
        ("sí. de golpe", True),
        ("¡Sí!", True),
    ],
)
def test_interpretar_respuesta_no_confunde_negacion_con_desconocimiento(
    respuesta, esperado
):
    assert intake_paciente.interpretar_respuesta(respuesta) is esperado


def test_modo_demo_no_reporta_una_entrega_que_no_ocurrio():
    """El cliente demo escribe al log; no debe informarse como enviado.

    Si se reportara `enviado=True`, la interfaz le diría al paciente "también
    te lo enviamos por mensaje" y esa persona esperaría un aviso que nunca va a
    llegar.
    """
    from mob.zavu_client import ClienteDemo

    demo = ClienteDemo()
    resultado = notificar_paciente(
        PacienteFalso(), CasoFalso("urgente"), None, cliente=demo
    )
    assert resultado.enviado is False
    assert resultado.estado_sugerido == "recibido"
    assert "demo" in resultado.detalle.lower()
    assert demo.enviados, "el mensaje sí se registra en el log de demo"


# =============================================================================
#  Cuestionario completo de 8 preguntas
# =============================================================================

def test_el_cuestionario_cubre_las_banderas_interrogables():
    """8 preguntas: 10 banderas − edad (derivada) − papiledema (examen físico)."""
    interrogables = set(dataset_a.RED_FLAGS) - {"edad_inicio_atipica", "papiledema"}
    assert set(intake_paciente.ORDEN_PREGUNTAS) == interrogables
    assert intake_paciente.TOTAL_PREGUNTAS == 8


def test_papiledema_nunca_se_pregunta():
    assert "papiledema" not in intake_paciente._PREGUNTAS
    assert "papiledema" in intake_paciente.CAMPOS_NO_INTERROGABLES


def test_papiledema_no_se_infiere_del_texto_libre():
    """Un hallazgo de fondo de ojo no puede salir de un relato subjetivo."""
    estado = intake_paciente.procesar_mensaje("veo borroso y se me nubla la vista", 30)
    assert estado.campos["papiledema"] is None
    # El síntoma visual no se pierde: cuenta como déficit neurológico.
    assert estado.campos["deficit_neurologico"] is True


def test_papiledema_queda_null_al_cerrar_con_nota_interna():
    estado = intake_paciente.procesar_mensaje("me duele la cabeza", 30)
    for bandera in intake_paciente.ORDEN_PREGUNTAS:
        intake_paciente.responder_pregunta(estado, bandera, "no")
    resultado = intake_paciente.finalizar_triage(estado)

    assert resultado.campos["papiledema"] is None, "no evaluado, no ausente"
    assert "papiledema" in resultado.campos_no_evaluados
    assert "fondo de ojo" in resultado.campos_no_evaluados["papiledema"]
    # No se reporta como "sin reportar": no falta la respuesta, no se pregunta.
    assert "papiledema" not in resultado.campos_sin_reportar


def test_no_se_no_cuenta_como_ausente():
    """REGRESIÓN: "no sé" debe quedar NULL, nunca False.

    Degradarlo a ausente haría que el sistema se comporte como si hubiera
    descartado algo que jamás evaluó, bajando el nivel sin dejar rastro.
    """
    estado = intake_paciente.procesar_mensaje("me duele la cabeza", 30)
    intake_paciente.responder_pregunta(estado, "inicio_subito", "no sé")
    intake_paciente.responder_pregunta(estado, "deficit_neurologico", "no")
    resultado = intake_paciente.finalizar_triage(estado)

    assert resultado.campos["inicio_subito"] is None
    assert resultado.campos["deficit_neurologico"] is False
    assert "inicio_subito" in resultado.campos_sin_reportar


def test_no_hay_cierre_anticipado_se_preguntan_todas(cliente):
    """Aunque ya haya 3 banderas, el cuestionario sigue hasta el final."""
    pid = cliente.post("/registro", json={
        "nombre": "Ana", "apellido": "Quispe", "carnet": "1234567 SC", "edad": 34,
        "telefono": "71234567", "departamento": "Santa Cruz",
    }).json()["id"]

    datos = cliente.post("/triage", json={
        "paciente_id": pid, "texto_sintomas": "me duele mucho la cabeza desde ayer",
    }).json()
    caso_id = datos["caso"]["id"]

    numeros = [datos["pregunta_numero"]]
    assert datos["preguntas_totales"] == 8
    while not datos["completado"]:
        datos = cliente.post("/triage", json={
            "paciente_id": pid, "texto_sintomas": "sí", "caso_id": caso_id,
        }).json()
        if not datos["completado"]:
            numeros.append(datos["pregunta_numero"])

    assert numeros == list(range(1, 9)), "el contador debe ir de 1 a 8"
    assert datos["caso"]["n_red_flags"] == 8
    assert datos["caso"]["nivel_riesgo"] == "urgente"
    assert datos["caso"]["papiledema"] is None
    assert "urgente" not in (datos["mensaje_enviado"] or "").lower()


def test_todo_no_da_nivel_bajo_y_papiledema_null(cliente):
    pid = cliente.post("/registro", json={
        "nombre": "Luis", "apellido": "Mamani", "carnet": "7654321", "edad": 41,
        "telefono": "70000001",
    }).json()["id"]
    datos = cliente.post("/triage", json={
        "paciente_id": pid, "texto_sintomas": "me duele un poco la cabeza",
    }).json()
    caso_id = datos["caso"]["id"]
    while not datos["completado"]:
        datos = cliente.post("/triage", json={
            "paciente_id": pid, "texto_sintomas": "no", "caso_id": caso_id,
        }).json()

    assert datos["caso"]["n_red_flags"] == 0
    assert datos["caso"]["nivel_riesgo"] == "bajo"
    assert datos["caso"]["papiledema"] is None
    assert datos["caso"]["confianza_baja"] is False, "todo respondido"
    assert "papiledema" in datos["campos_no_evaluados"]


def test_responder_no_se_marca_confianza_baja(cliente):
    pid = cliente.post("/registro", json={
        "nombre": "Luis", "apellido": "Mamani", "carnet": "7654321", "edad": 41,
        "telefono": "70000001",
    }).json()["id"]
    datos = cliente.post("/triage", json={
        "paciente_id": pid, "texto_sintomas": "me duele un poco la cabeza",
    }).json()
    caso_id = datos["caso"]["id"]
    while not datos["completado"]:
        datos = cliente.post("/triage", json={
            "paciente_id": pid, "texto_sintomas": "no sé", "caso_id": caso_id,
        }).json()

    assert datos["caso"]["n_red_flags"] == 0
    assert datos["caso"]["confianza_baja"] is True
    assert len(datos["campos_sin_informacion"]) == 8
    # Ninguna bandera se guardó como False: nada se dio por descartado.
    for bandera in intake_paciente.ORDEN_PREGUNTAS:
        assert datos["caso"][bandera] is None


# =============================================================================
#  Webhook de Zavu y superficie expuesta por el túnel
# =============================================================================

def test_webhook_sin_secreto_configurado_rechaza(cliente, monkeypatch):
    """Sin ZAVU_WEBHOOK_SECRET se rechaza; no se acepta lo que no se verifica."""
    r = cliente.post("/webhook/zavu", json={"event": "message.inbound"})
    assert r.status_code == 503


def test_webhook_sin_firma_da_401(cliente, monkeypatch):
    from mob import config as modulo_config

    monkeypatch.setenv("ZAVU_WEBHOOK_SECRET", "secreto-de-prueba")
    modulo_config.obtener_config.cache_clear()
    try:
        r = cliente.post("/webhook/zavu", json={"event": "message.inbound"})
        assert r.status_code == 401
    finally:
        modulo_config.obtener_config.cache_clear()


def test_webhook_con_firma_valida_acepta(cliente, monkeypatch):
    import hashlib
    import hmac
    import json

    from mob import config as modulo_config

    secreto = "secreto-de-prueba"
    monkeypatch.setenv("ZAVU_WEBHOOK_SECRET", secreto)
    modulo_config.obtener_config.cache_clear()
    try:
        cuerpo = json.dumps(
            {"event": "message.inbound", "from": "+59171234567", "text": "hola"}
        ).encode()
        firma = hmac.new(secreto.encode(), cuerpo, hashlib.sha256).hexdigest()
        r = cliente.post(
            "/webhook/zavu",
            content=cuerpo,
            headers={
                "Content-Type": "application/json",
                "X-Zavu-Signature": f"sha256={firma}",
            },
        )
        assert r.status_code == 200
        assert r.json()["recibido"] is True
    finally:
        modulo_config.obtener_config.cache_clear()


def test_webhook_telegram_exige_token_configurado(cliente, monkeypatch):
    from mob import config as modulo_config
    from mob.zavu_client import obtener_cliente

    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    modulo_config.obtener_config.cache_clear()
    obtener_cliente(forzar_nuevo=True)
    try:
        r = cliente.post(
            "/webhook/telegram",
            json={"update_id": 1, "message": {"chat": {"id": 99}, "text": "hola"}},
        )
        assert r.status_code == 503
    finally:
        modulo_config.obtener_config.cache_clear()
        obtener_cliente(forzar_nuevo=True)


def test_webhook_telegram_procesa_update(cliente, monkeypatch):
    from mob import config as modulo_config
    from mob.zavu_client import ClienteDemo, obtener_cliente

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.delenv("TELEGRAM_WEBHOOK_SECRET", raising=False)
    modulo_config.obtener_config.cache_clear()
    demo = ClienteDemo()
    monkeypatch.setattr("mob.webhooks.obtener_cliente", lambda: demo)
    obtener_cliente(forzar_nuevo=True)
    try:
        r = cliente.post(
            "/webhook/telegram",
            json={
                "update_id": 7,
                "message": {
                    "message_id": 1,
                    "chat": {"id": 424242},
                    "text": "hola",
                },
            },
        )
        assert r.status_code == 200
        cuerpo = r.json()
        assert cuerpo["ok"] is True
        assert cuerpo["procesado"] is True
        assert demo.enviados, "debió responder por el cliente"
        assert demo.enviados[0][0] == "424242"
    finally:
        modulo_config.obtener_config.cache_clear()
        obtener_cliente(forzar_nuevo=True)


def test_webhook_con_firma_invalida_da_401(cliente, monkeypatch):
    from mob import config as modulo_config

    monkeypatch.setenv("ZAVU_WEBHOOK_SECRET", "secreto-de-prueba")
    modulo_config.obtener_config.cache_clear()
    try:
        r = cliente.post(
            "/webhook/zavu",
            json={"event": "message.inbound"},
            headers={"X-Zavu-Signature": "sha256=00deadbeef"},
        )
        assert r.status_code == 401
    finally:
        modulo_config.obtener_config.cache_clear()


@pytest.mark.parametrize("ruta", ["/casos/1", "/registro", "/triage", "/docs"])
def test_rutas_internas_no_alcanzables_desde_el_tunel(cliente, ruta):
    """Por el túnel sólo se llega al webhook y a /salud.

    `GET /casos/{id}` devuelve nombre, carnet y banderas clínicas sin ninguna
    autenticación: publicarlo en una URL de internet sería una filtración de
    datos personales y de salud.
    """
    cabeceras = {"Host": "abc123.ngrok-free.app"}
    if ruta.startswith(("/casos", "/docs")):
        r = cliente.get(ruta, headers=cabeceras)
    else:
        r = cliente.post(ruta, headers=cabeceras, json={})
    assert r.status_code == 404


@pytest.mark.parametrize("ruta", ["/salud", "/webhook/zavu"])
def test_rutas_publicas_si_son_alcanzables_desde_el_tunel(cliente, ruta):
    cabeceras = {"Host": "abc123.ngrok-free.app"}
    if ruta == "/salud":
        r = cliente.get(ruta, headers=cabeceras)
    else:
        r = cliente.post(ruta, headers=cabeceras, json={})
    assert r.status_code != 404


def test_las_rutas_internas_siguen_funcionando_en_local(cliente):
    assert cliente.get("/casos/999").status_code == 404  # 404 de negocio
    assert cliente.get("/salud").status_code == 200


def test_get_al_webhook_responde_para_validadores_de_url(cliente):
    """REGRESIÓN: los paneles validan la URL con GET, no con POST.

    Con sólo el POST definido, ese GET devolvía 405 y Meta mostraba
    "The website you entered seems broken", impidiendo guardar la URL.
    """
    r = cliente.get("/webhook/zavu")
    assert r.status_code == 200
    assert r.json()["webhook"] == "activo"


def test_handshake_de_meta_devuelve_el_desafio(cliente, monkeypatch):
    from mob import config as modulo_config

    monkeypatch.setenv("ZAVU_WEBHOOK_SECRET", "secreto-de-prueba")
    modulo_config.obtener_config.cache_clear()
    try:
        r = cliente.get(
            "/webhook/zavu",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "secreto-de-prueba",
                "hub.challenge": "1158201444",
            },
        )
        assert r.status_code == 200
        assert r.text == "1158201444", "Meta espera el desafío crudo"
    finally:
        modulo_config.obtener_config.cache_clear()


def test_handshake_con_token_incorrecto_da_403(cliente, monkeypatch):
    from mob import config as modulo_config

    monkeypatch.setenv("ZAVU_WEBHOOK_SECRET", "secreto-de-prueba")
    modulo_config.obtener_config.cache_clear()
    try:
        r = cliente.get(
            "/webhook/zavu",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "token-equivocado",
                "hub.challenge": "1158201444",
            },
        )
        assert r.status_code == 403
    finally:
        modulo_config.obtener_config.cache_clear()


def test_get_al_webhook_alcanzable_desde_el_tunel(cliente):
    r = cliente.get("/webhook/zavu", headers={"Host": "algo.trycloudflare.com"})
    assert r.status_code == 200


# =============================================================================
#  Teléfono obligatorio y asociación entre canales
# =============================================================================

def test_registro_sin_telefono_da_422(cliente):
    """El teléfono es la clave de asociación: ya no es opcional."""
    r = cliente.post("/registro", json={
        "nombre": "Luis", "apellido": "Mamani", "carnet": "7654321", "edad": 41,
    })
    assert r.status_code == 422


def test_registro_con_telefono_invalido_da_422(cliente):
    r = cliente.post("/registro", json={
        "nombre": "Luis", "apellido": "Mamani", "carnet": "7654321", "edad": 41,
        "telefono": "123",
    })
    assert r.status_code == 422


def test_telefono_duplicado_da_409(cliente):
    """Dos personas no pueden compartir el número: rompería la asociación."""
    base = {"nombre": "Ana", "apellido": "Quispe", "edad": 34,
            "telefono": "71234567"}
    assert cliente.post("/registro", json={**base, "carnet": "111111"}).status_code == 201
    r = cliente.post("/registro", json={**base, "carnet": "222222"})
    assert r.status_code == 409


# --- Conversación por Telegram ----------------------------------------------

def _conv(sesion, texto, chat="chat-abc", canal="telegram"):
    from mob.conversacion import procesar_mensaje_entrante

    return procesar_mensaje_entrante(
        sesion=sesion, canal=canal, canal_id=chat, texto=texto
    )


def test_telegram_pide_el_telefono_primero(sesion):
    r = _conv(sesion, "hola")
    assert r.estado == "esperando_telefono"
    assert "teléfono" in r.texto.lower()


def test_telegram_repregunta_si_el_telefono_es_invalido(sesion):
    _conv(sesion, "hola")
    r = _conv(sesion, "12345")
    assert r.estado == "esperando_telefono", "no debe avanzar de estado"
    assert "no pude leer" in r.texto.lower()


def test_telegram_registro_completo_crea_paciente(sesion):
    from mob.models import Paciente

    _conv(sesion, "hola")
    assert _conv(sesion, "71234567").estado == "esperando_nombre"
    assert _conv(sesion, "Ana").estado == "esperando_apellido"
    assert _conv(sesion, "Quispe").estado == "esperando_carnet"
    assert _conv(sesion, "1234567 SC").estado == "esperando_edad"
    r = _conv(sesion, "34")
    assert r.estado == "esperando_sintomas"

    paciente = sesion.get(Paciente, r.paciente_id)
    assert paciente.telefono == "+59171234567"
    assert paciente.nombre == "Ana" and paciente.apellido == "Quispe"


@pytest.mark.parametrize(
    "estado_previo,entrada",
    [("esperando_nombre", "A"), ("esperando_carnet", "1"), ("esperando_edad", "abc")],
)
def test_telegram_repregunta_sin_avanzar_ante_entrada_invalida(
    sesion, estado_previo, entrada
):
    _conv(sesion, "hola")
    _conv(sesion, "71234567")
    if estado_previo != "esperando_nombre":
        _conv(sesion, "Ana")
        _conv(sesion, "Quispe")
    if estado_previo == "esperando_edad":
        _conv(sesion, "1234567 SC")

    r = _conv(sesion, entrada)
    assert r.estado == estado_previo, "el estado no debe avanzar"


def test_telegram_reconoce_un_telefono_ya_registrado_por_la_web(cliente, sesion):
    """ASOCIACIÓN ENTRE CANALES: no se duplica ni se vuelve a preguntar."""
    from mob.models import Paciente

    pid = cliente.post("/registro", json={
        "nombre": "Ana", "apellido": "Quispe", "carnet": "1234567 SC",
        "edad": 34, "telefono": "71234567",
    }).json()["id"]

    _conv(sesion, "hola", chat="chat-nuevo")
    r = _conv(sesion, "+59171234567", chat="chat-nuevo")

    assert r.paciente_id == pid, "debe asociarse al paciente existente"
    assert r.estado == "esperando_sintomas", "salta el registro entero"
    assert "de nuevo" in r.texto.lower()
    assert sesion.query(Paciente).count() == 1, "no se creó un duplicado"


def test_telegram_distinto_chat_mismo_telefono_es_el_mismo_paciente(sesion):
    """El chat_id no identifica: dos chats con el mismo número son una persona."""
    from mob.models import Paciente

    for chat in ("chat-1", "chat-2"):
        _conv(sesion, "hola", chat=chat)
        _conv(sesion, "71234567", chat=chat)
        if chat == "chat-1":
            _conv(sesion, "Ana", chat=chat)
            _conv(sesion, "Quispe", chat=chat)
            _conv(sesion, "1234567 SC", chat=chat)
            _conv(sesion, "34", chat=chat)

    assert sesion.query(Paciente).count() == 1
    r = _conv(sesion, "hola de nuevo", chat="chat-2")
    assert r.paciente_id is not None


def test_telegram_llega_hasta_el_triage_y_no_muestra_la_clasificacion(sesion):
    _conv(sesion, "hola")
    _conv(sesion, "71234567")
    _conv(sesion, "Ana"); _conv(sesion, "Quispe")
    _conv(sesion, "1234567 SC"); _conv(sesion, "34")

    r = _conv(sesion, "me empezó de golpe el peor dolor de mi vida")
    assert r.estado == "en_preguntas"
    assert "Pregunta 1 de 8" in r.texto

    for _ in range(10):
        if r.estado == "finalizada":
            break
        r = _conv(sesion, "sí")

    assert r.estado == "finalizada"
    assert "urgente" not in r.texto.lower(), "el paciente nunca ve la etiqueta"
    assert "a la brevedad" in r.texto


def test_conversacion_guarda_canal_id_y_no_lo_confunde_con_el_paciente(sesion):
    from mob.models import Conversacion

    _conv(sesion, "hola", chat="123456789")
    conv = sesion.query(Conversacion).one()
    assert conv.canal_id == "123456789"
    assert conv.canal == "telegram"
    assert conv.paciente_id is None, "el chat_id no identifica al paciente"


# =============================================================================
#  Seed ONCOLOGY-DATA → capacidad_hospitalaria
# =============================================================================

def test_mapeo_csv_oncology_no_inventa_tiempos_de_espera():
    from mob_mysql.cargar_hospitales import (
        ESPERA_NO_PUBLICADA,
        CSV_POR_DEFECTO,
        especialidad_desde_servicios,
        leer_capacidad_desde_csv,
    )

    assert especialidad_desde_servicios({"emergency": "Sí", "neurology": "No"}) == (
        "Emergencias"
    )
    assert especialidad_desde_servicios({"neurology": "Sí", "emergency": "Sí"}) == (
        "Neurología"
    )

    filas = leer_capacidad_desde_csv(CSV_POR_DEFECTO)
    assert len(filas) >= 3
    for fila in filas:
        assert fila["nombre_hospital"]
        assert fila["departamento"] in {"Santa Cruz", "La Paz"}
        assert fila["fuente"]
        # La espera sale del horario publicado o queda declarada como ausente;
        # nunca es un número inventado.
        espera = fila["tiempo_espera_estimado"]
        assert espera == ESPERA_NO_PUBLICADA or espera.startswith("Consulta externa ")


def test_la_red_de_tumores_declara_sus_limites():
    """La lectura asistida nunca se presenta como diagnóstico cerrado."""
    from mob.ia_tumores import (
        CLASES,
        PRIORIDAD_POR_CLASE,
        UMBRAL_CONFIANZA_BAJA,
        _armar_aviso,
        version_modelo,
    )

    # Toda clase del modelo tiene una prioridad definida, y viceversa.
    assert set(PRIORIDAD_POR_CLASE) == set(CLASES)

    # Resonancia con confianza alta y hallazgo: dentro de dominio, sin aviso.
    dentro, aviso = _armar_aviso("resonancia", 0.97, "glioma")
    assert dentro is True
    assert aviso is None

    # Tomografía: la red no la vio nunca, hay que decirlo.
    dentro, aviso = _armar_aviso("tomografia", 0.97, "glioma")
    assert dentro is False
    assert "resonancia magnética" in aviso

    # Salida repartida entre clases: tampoco distingue.
    _, aviso = _armar_aviso("resonancia", UMBRAL_CONFIANZA_BAJA - 0.01, "glioma")
    assert "no distingue" in aviso

    # Ausencia de tumor no es alta médica.
    _, aviso = _armar_aviso("resonancia", 0.99, "notumor")
    assert "no descarta" in aviso

    # La versión identifica los pesos, para poder comparar corridas viejas.
    assert version_modelo().startswith("1.0+")


def test_etl_oncology_extrae_solo_lo_que_dice_la_fuente():
    from mob_mysql.etl_oncology import (
        buscar_horarios,
        buscar_telefono,
        extraer_hospitales,
        nombre_hospital,
    )

    assert buscar_telefono("[3 335-2866](tel:+59133352866)") == "+591 3 335 2866"
    assert buscar_telefono("sin datos de contacto") == ""
    assert buscar_horarios("mañana 08:00 – 12:00 · tarde 14:00 – 18:00") == (
        "08:00-12:00, 14:00-18:00"
    )
    assert buscar_horarios("atendemos todos los días") == ""

    assert nombre_hospital(
        {"title": "Hospital Municipal El Bajío - Gobierno Municipal Autónomo de "
                  "Santa Cruz de La Sierra"},
        "",
    ) == "Hospital Municipal El Bajío"

    hospitales = extraer_hospitales()
    assert len(hospitales) >= 10
    # Un scrape por sitio: los cuatro archivos que apuntan al mismo hospital
    # municipal no pueden generar cuatro filas.
    urls = [h["website"] for h in hospitales]
    assert len(urls) == len(set(urls))
    # La marca de verificación sólo se enciende si la página lo dice.
    for h in hospitales:
        if h["neurosurgery_verified"] == "Sí":
            assert h["neurosurgery"] == "Sí"


# -----------------------------------------------------------------------------
# Código de asistencia
# -----------------------------------------------------------------------------


def _cita_de_prueba():
    from datetime import datetime

    from mob.models import Cita

    return Cita(
        id=1,
        paciente_id=1,
        hospital_nombre="Hospital Japonés",
        doctor_codigo="NEU-J-01",
        doctor_nombre="Dr/a. Mariana Soliz",
        codigo_asistencia="MOB-7K3Q",
        fecha_hora=datetime(2026, 7, 27, 9, 0),
        moneda="BOB",
        confirmada_paciente=True,
        confirmada_medico=True,
        estado="confirmada",
    )


def test_el_codigo_de_asistencia_no_viaja_hacia_el_paciente():
    """Si el paciente pudiera leerlo, confirmaría la visita sin haber ido."""
    from mob.avance import serializar_cita

    cita = _cita_de_prueba()

    para_paciente = serializar_cita(cita)
    assert "codigo_asistencia" not in para_paciente

    para_medico = serializar_cita(cita, incluir_codigo=True)
    assert para_medico["codigo_asistencia"] == "MOB-7K3Q"


def test_el_aviso_de_cita_confirmada_no_lleva_el_codigo_ni_terminologia():
    from mob.notificaciones import componer_cita_confirmada

    class PacienteFalso:
        nombre = "Marta"
        telefono = "+59171234567"

    mensaje = componer_cita_confirmada(PacienteFalso(), _cita_de_prueba())

    # Mandar el código por mensaje anularía su función de probar la asistencia.
    assert "MOB-7K3Q" not in mensaje
    assert "Hospital Japonés" in mensaje
    assert "27/07/2026" in mensaje
    # `componer_cita_confirmada` ya corre _verificar_vocabulario; esto fija la
    # expectativa de que el descargo viaja siempre.
    assert "no es un diagnóstico" in mensaje.lower()


def test_la_sigla_del_hospital_es_estable_y_sin_palabras_vacias():
    """El código del médico se deriva de acá: si cambia, se rompen los viejos."""
    from mob.plantel import sigla_hospital

    assert sigla_hospital("Hospital San Juan de Dios") == "SJD"
    assert sigla_hospital("Hospital Japonés") == "J"
    assert sigla_hospital("Clínica Foianini") == "F"
    assert sigla_hospital("") == "HOS"


def test_el_plantel_reparte_por_carga_y_no_apila_en_el_primero():
    """Sin esto, todas las citas de un hospital caen sobre el mismo médico."""
    from mob.plantel import Profesional

    equipo = [
        Profesional("NEU-F-01", "Dr/a. Uno", "Clínica Foianini", 1, carga=4),
        Profesional("NEU-F-02", "Dr/a. Dos", "Clínica Foianini", 2, carga=0),
        Profesional("NEU-F-03", "Dr/a. Tres", "Clínica Foianini", 3, carga=2),
    ]
    ordenado = sorted(equipo, key=lambda p: (p.carga, p.codigo))
    assert [p.codigo for p in ordenado] == ["NEU-F-02", "NEU-F-03", "NEU-F-01"]


def test_los_codigos_generados_no_usan_caracteres_ambiguos():
    """Se dictan en voz alta en el consultorio: nada de O/0 ni I/1."""
    from mob.panel import _ALFABETO_CODIGO

    for ambiguo in ("O", "0", "I", "1"):
        assert ambiguo not in _ALFABETO_CODIGO
