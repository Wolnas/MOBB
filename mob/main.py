# -*- coding: utf-8 -*-
"""
API FastAPI de Mob — triage de cefaleas.

===============================================================================
  QUÉ HACE Y QUÉ NO HACE ESTE SISTEMA
===============================================================================
  ✓ Clasifica riesgo a partir de banderas rojas SNNOOP10 para PRIORIZAR LA
    DERIVACIÓN: ayudar a decidir dónde y cuándo consultar.
  ✗ NO emite diagnósticos. Ninguna salida de esta API es una conclusión médica.
  ✗ El paciente NUNCA ve la terminología de clasificación de riesgo: recibe una
    recomendación de acción redactada por `mob.notificaciones`. `nivel_riesgo`
    queda en la base para el equipo médico y el dashboard.

  Fuente clínica: Do TP, Remmers A, Schytz HW, et al. "Red and orange flags for
  secondary headaches in clinical practice: SNNOOP10 list."
  Neurology. 2019;92(3):134-144. doi:10.1212/WNL.0000000000006697
===============================================================================

Arranque:  uvicorn mob.main:app --reload
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import List

from fastapi import Depends, FastAPI, HTTPException, Path, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from mob.config import obtener_config
from mob.db import obtener_sesion, verificar_conexion
from mob.models import Caso, Paciente
from mob.schemas import (
    CasoSalida,
    HistorialSalida,
    PacienteSalida,
    RegistroEntrada,
    TriageEntrada,
    TriageSalida,
)
from mob.triage_service import (
    CasoNoEncontrado,
    PacienteNoEncontrado,
    ejecutar_triage,
    obtener_paciente,
)
from mob.validaciones import es_movil
from mob.webhooks import (
    RUTA_WEBHOOK,
    RUTA_WEBHOOK_TELEGRAM,
    router as router_webhooks,
)
from mob.panel import router as router_panel

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _ciclo_de_vida(_app: FastAPI):
    """Configura logging y valida la configuración al arrancar."""
    config = obtener_config()
    logging.basicConfig(
        level=getattr(logging, config.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    logger.info("Mob iniciando en entorno %r", config.entorno)
    logger.info("Zavu: %r", config.zavu)
    yield


app = FastAPI(
    lifespan=_ciclo_de_vida,
    title="Mob — API de triage de cefaleas",
    version="1.0.0",
    description=(
        "Clasifica riesgo con banderas rojas SNNOOP10 (Do et al., Neurology "
        "2019;92(3):134-144) para PRIORIZAR DERIVACIÓN. NO emite diagnósticos. "
        "El paciente nunca recibe la terminología de clasificación de riesgo."
    ),
)


# -----------------------------------------------------------------------------
# CORS para el frontend React de desarrollo (Vite sirve en :5173).
#
# ⚠️  Esta lista es de DESARROLLO. En producción hay que reemplazarla por el
#     dominio real del frontend. NO usar ["*"]: la API expone `nivel_riesgo`,
#     las banderas SNNOOP10 y el carnet, que son datos internos y personales.
# -----------------------------------------------------------------------------
ORIGENES_PERMITIDOS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGENES_PERMITIDOS,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


# -----------------------------------------------------------------------------
# Restricción de rutas cuando la API se expone por un túnel (ngrok).
#
# ⚠️  POR QUÉ EXISTE ESTO
#     Zavu necesita una URL pública HTTPS para entregar webhooks, y un túnel
#     publica TODO el puerto 8000, no sólo el webhook. Sin este filtro,
#     cualquiera con la URL podría llamar a `GET /casos/{id}` y obtener nombre,
#     apellido, CARNET DE IDENTIDAD, teléfono y banderas clínicas de un
#     paciente — la API no tiene autenticación.
#
#     Una URL de ngrok es temporal y difícil de adivinar, pero no es un
#     mecanismo de control de acceso: aparece en los logs del túnel, en el
#     historial del navegador y en el panel de Zavu.
#
#     Regla: desde un Host que no sea local, sólo se llega al webhook y a
#     /salud. Todo lo demás responde 404, sin revelar que existe.
# -----------------------------------------------------------------------------
HOSTS_LOCALES = {"localhost", "127.0.0.1", "0.0.0.0", "[::1]", "testserver"}

#: Rutas accesibles desde fuera de la máquina.
RUTAS_PUBLICAS = {RUTA_WEBHOOK, RUTA_WEBHOOK_TELEGRAM, "/salud"}


@app.middleware("http")
async def limitar_rutas_publicas(peticion, siguiente):
    """Restringe la superficie expuesta cuando la petición llega por un túnel."""
    host = (peticion.headers.get("host") or "").split(":")[0]
    if host not in HOSTS_LOCALES and peticion.url.path not in RUTAS_PUBLICAS:
        logger.warning(
            "Petición externa bloqueada: %s %s (host=%r). Sólo %s son "
            "accesibles desde fuera.",
            peticion.method, peticion.url.path, host, sorted(RUTAS_PUBLICAS),
        )
        return JSONResponse(status_code=404, content={"detail": "Not Found"})
    return await siguiente(peticion)


app.include_router(router_webhooks)
app.include_router(router_panel)


@app.get("/salud", tags=["infra"])
def salud() -> dict:
    """Comprueba que la API y la base de datos responden."""
    conectado = verificar_conexion()
    return {
        "estado": "ok" if conectado else "degradado",
        "base_de_datos": "conectada" if conectado else "sin conexión",
    }


# =============================================================================
#  POST /registro
# =============================================================================

@app.post(
    "/registro",
    response_model=PacienteSalida,
    status_code=status.HTTP_201_CREATED,
    tags=["pacientes"],
    summary="Registra un paciente",
)
def registrar_paciente(
    datos: RegistroEntrada,
    sesion: Session = Depends(obtener_sesion),
) -> Paciente:
    """Crea un paciente y devuelve su id.

    El teléfono se valida y normaliza a `+591XXXXXXXX` (ver
    `mob.validaciones.normalizar_telefono`); un formato inválido lo rechaza
    Pydantic con HTTP 422 antes de llegar aquí.

    Args:
        datos: Nombre, edad, teléfono y departamento.
        sesion: Sesión de base de datos inyectada.

    Returns:
        El paciente creado, con su `id`.

    Raises:
        HTTPException 409: Si el carnet ya está registrado.
        HTTPException 500: Ante un fallo de base de datos.
    """
    if datos.telefono and not es_movil(datos.telefono):
        # No bloquea: sólo deja constancia de que un SMS o un mensaje de
        # Telegram probablemente no llegue a una línea fija.
        logger.warning(
            "Teléfono registrado que no parece móvil; la notificación podría "
            "no entregarse."
        )
    if not datos.telefono:
        logger.info(
            "Paciente registrado sin teléfono: no se le podrá enviar la "
            "recomendación por Zavu."
        )

    paciente = Paciente(
        nombre=datos.nombre,
        apellido=datos.apellido,
        carnet=datos.carnet,
        edad=datos.edad,
        telefono=datos.telefono,
        departamento=datos.departamento,
    )
    sesion.add(paciente)
    try:
        sesion.commit()
    except IntegrityError:
        sesion.rollback()
        # El carnet es UNIQUE: es la forma de asociar a la misma persona.
        existente = sesion.execute(
            select(Paciente).where(Paciente.carnet == datos.carnet)
        ).scalar_one_or_none()
        if existente:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Ya existe un paciente registrado con ese carnet "
                    f"(id {existente.id})."
                ),
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Los datos entran en conflicto con un registro existente.",
        )
    except SQLAlchemyError:
        sesion.rollback()
        logger.exception("Error de base de datos al registrar paciente")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="No se pudo registrar el paciente por un error interno.",
        )

    sesion.refresh(paciente)
    logger.info("Paciente registrado con id %s", paciente.id)
    return paciente


# =============================================================================
#  POST /triage
# =============================================================================

@app.post(
    "/triage",
    response_model=TriageSalida,
    tags=["triage"],
    summary="Procesa el relato de síntomas y clasifica el caso",
)
def triage(
    datos: TriageEntrada,
    sesion: Session = Depends(obtener_sesion),
) -> TriageSalida:
    """Ejecuta un paso de triage sobre el relato del paciente.

    Orquestación (ver `mob.triage_service.ejecutar_triage`):
      a) Extrae los diez campos SNNOOP10 del texto libre.
      b) Si falta información, responde con una pregunta y deja el caso en
         estado 'parcial', SIN calcular `nivel_riesgo`.
      c) Si no falta nada, cierra el triage con `dataset_a.clasificar_riesgo()`.
      d) Si el nivel es "urgente" o "seguimiento", notifica por Zavu.

    Para continuar un caso parcial, se reenvía la respuesta del paciente junto
    con el `caso_id` devuelto en la llamada anterior.

    ⚠️  `nivel_riesgo` y las banderas viajan en la respuesta porque este
    endpoint es INTERNO (app del equipo, dashboard, demo). Lo que recibe el
    paciente es `mensaje_enviado`, que nunca contiene esa terminología.

    Fuente clínica: Do TP, et al. Neurology. 2019;92(3):134-144.

    Raises:
        HTTPException 404: Paciente o caso inexistente.
        HTTPException 422: Texto de síntomas inválido.
        HTTPException 500: Fallo interno de base de datos.
    """
    try:
        resultado = ejecutar_triage(
            sesion=sesion,
            paciente_id=datos.paciente_id,
            texto_sintomas=datos.texto_sintomas,
            caso_id=datos.caso_id,
        )
    except PacienteNoEncontrado as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(error))
    except CasoNoEncontrado as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(error))
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error))
    except SQLAlchemyError:
        sesion.rollback()
        logger.exception("Error de base de datos durante el triage")
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="No se pudo procesar el triage por un error interno.",
        )

    return TriageSalida(
        caso=CasoSalida.model_validate(resultado.caso),
        pregunta=resultado.pregunta,
        completado=resultado.completado,
        notificado=resultado.notificado,
        mensaje_enviado=resultado.mensaje_enviado,
        campos_sin_informacion=resultado.campos_sin_informacion,
        campos_no_evaluados=resultado.campos_no_evaluados,
        pregunta_numero=resultado.pregunta_numero,
        preguntas_totales=resultado.preguntas_totales,
    )


# =============================================================================
#  GET /casos/{paciente_id}
# =============================================================================

@app.get(
    "/casos/{paciente_id}",
    response_model=HistorialSalida,
    tags=["triage"],
    summary="Historial de casos de un paciente",
)
def historial_casos(
    paciente_id: int = Path(..., gt=0),
    sesion: Session = Depends(obtener_sesion),
) -> HistorialSalida:
    """Devuelve el historial de casos de un paciente, del más reciente al más antiguo.

    Endpoint INTERNO, pensado para debug y para la demo en vivo: expone
    `nivel_riesgo` y las diez banderas, que el paciente nunca ve.

    Raises:
        HTTPException 404: Si el paciente no existe.
    """
    try:
        paciente = obtener_paciente(sesion, paciente_id)
    except PacienteNoEncontrado as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(error))

    casos: List[Caso] = list(
        sesion.execute(
            select(Caso)
            .where(Caso.paciente_id == paciente_id)
            .order_by(Caso.fecha.desc(), Caso.id.desc())
        ).scalars()
    )
    return HistorialSalida(
        paciente=PacienteSalida.model_validate(paciente),
        total=len(casos),
        casos=[CasoSalida.model_validate(c) for c in casos],
    )
