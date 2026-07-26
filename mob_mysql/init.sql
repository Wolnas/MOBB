-- =============================================================================
--  Mob — esquema de base de datos (MySQL 8)
-- =============================================================================
--
--  ⚠️  ARCHIVO GENERADO POR CLAUDE — RECONCILIAR CON EL init.sql REAL
--
--  Este archivo NO existía en el repositorio al momento de escribir el backend.
--  Los modelos SQLAlchemy de mob/models.py se derivaron de ESTE esquema.
--  Si el equipo ya tiene un init.sql propio con otros nombres de columna,
--  este archivo debe reemplazarse y mob/models.py ajustarse en consecuencia.
--
-- -----------------------------------------------------------------------------
--  CONTEXTO CLÍNICO
--  Las diez columnas booleanas de `casos` reproducen el mnemónico SNNOOP10:
--    Do TP, Remmers A, Schytz HW, et al. "Red and orange flags for secondary
--    headaches in clinical practice: SNNOOP10 list."
--    Neurology. 2019;92(3):134-144. doi:10.1212/WNL.0000000000006697
--
--  Este sistema CLASIFICA RIESGO PARA PRIORIZAR DERIVACIÓN.
--  NUNCA emite un diagnóstico médico.
--  `nivel_riesgo` es información INTERNA (equipo médico y dashboard);
--  el paciente NUNCA ve esta terminología. Ver mob/notificaciones.py.
-- =============================================================================

CREATE DATABASE IF NOT EXISTS mob
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE mob;

-- -----------------------------------------------------------------------------
-- Tabla: pacientes
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS pacientes (
    id            INT UNSIGNED NOT NULL AUTO_INCREMENT,
    nombre        VARCHAR(120)  NOT NULL,
    edad          SMALLINT      NOT NULL,
    -- Formato normalizado a E.164 boliviano: +591XXXXXXXX (8 dígitos).
    -- La validación de entrada vive en mob/validaciones.py.
    telefono      VARCHAR(20)   NOT NULL,
    departamento  VARCHAR(60)   NOT NULL,
    creado_en     TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (id),
    UNIQUE KEY uq_pacientes_telefono (telefono),
    KEY idx_pacientes_departamento (departamento),
    CONSTRAINT ck_pacientes_edad CHECK (edad >= 0 AND edad <= 120)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- -----------------------------------------------------------------------------
-- Tabla: casos
--
-- Las diez columnas SNNOOP10 son NULLABLE a propósito: un caso en estado
-- 'parcial' todavía no tiene todos los campos extraídos del texto libre, y
-- NULL ("no se sabe") es semánticamente distinto de FALSE ("se preguntó y no
-- está presente"). Sólo se calcula n_red_flags cuando el intake se cierra.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS casos (
    id                     INT UNSIGNED NOT NULL AUTO_INCREMENT,
    paciente_id            INT UNSIGNED NOT NULL,
    texto_sintomas         TEXT         NOT NULL,

    -- --- Banderas rojas SNNOOP10 (Do et al., Neurology 2019) ---------------
    sintomas_sistemicos    TINYINT(1)   NULL,  -- S  síntomas sistémicos/fiebre
    antecedente_neoplasia  TINYINT(1)   NULL,  -- N  antecedente de neoplasia
    deficit_neurologico    TINYINT(1)   NULL,  -- N  déficit neurológico
    inicio_subito          TINYINT(1)   NULL,  -- O  inicio súbito (en trueno)
    edad_inicio_atipica    TINYINT(1)   NULL,  -- O  edad de inicio atípica
    cambio_patron          TINYINT(1)   NULL,  -- P  cambio de patrón
    precipitado_valsalva   TINYINT(1)   NULL,  -- P  precipitada por Valsalva
    dolor_posicional       TINYINT(1)   NULL,  -- P  dolor posicional
    papiledema             TINYINT(1)   NULL,  -- P  papiledema
    progresivo_atipico     TINYINT(1)   NULL,  -- P  progresiva / atípica

    -- --- Derivados del triage (NULL mientras el caso está 'parcial') -------
    n_red_flags            TINYINT      NULL,
    nivel_riesgo           ENUM('bajo','seguimiento','urgente') NULL,

    -- --- Estado del flujo --------------------------------------------------
    --   parcial              intake incompleto, hay una pregunta pendiente
    --   recibido             triage cerrado y guardado, sin notificar
    --   notificado           mensaje entregado por Zavu al paciente
    --   error_notificacion   triage cerrado, Zavu falló (reintentable)
    estado                 ENUM('parcial','recibido','notificado','error_notificacion')
                                        NOT NULL DEFAULT 'parcial',
    pregunta_pendiente     TEXT         NULL,
    -- Banderas por las que ya se repreguntó, separadas por comas. Se persiste
    -- porque cada petición HTTP reconstruye el estado del intake desde cero:
    -- sin esto, un caso parcial repreguntaría indefinidamente.
    banderas_preguntadas   VARCHAR(255) NULL,
    detalle_notificacion   VARCHAR(255) NULL,

    creado_en              TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    actualizado_en         TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
                                        ON UPDATE CURRENT_TIMESTAMP,

    PRIMARY KEY (id),
    KEY idx_casos_paciente (paciente_id),
    KEY idx_casos_estado (estado),
    KEY idx_casos_nivel_riesgo (nivel_riesgo),
    CONSTRAINT fk_casos_paciente
        FOREIGN KEY (paciente_id) REFERENCES pacientes (id)
        ON DELETE CASCADE,
    CONSTRAINT ck_casos_n_red_flags
        CHECK (n_red_flags IS NULL OR (n_red_flags >= 0 AND n_red_flags <= 10))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- -----------------------------------------------------------------------------
-- Tabla: capacidad_hospitalaria  (PENDIENTE DE POBLAR)
--
-- Todavía no tiene datos: el dataset se está armando con Firecrawl.
-- Se crea vacía para que `opciones_hospital` de mob/notificaciones.py se
-- conecte con un simple SELECT cuando el scraping termine, sin tocar la
-- lógica de composición del mensaje.
--
-- ⚠️  MIENTRAS ESTÉ VACÍA, EL SISTEMA LO DICE EXPLÍCITAMENTE AL PACIENTE.
--     Nunca se inventan hospitales, esperas ni disponibilidad.
--     `fuente` es obligatoria: toda fila debe poder rastrearse a su origen.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS capacidad_hospitalaria (
    id                      INT UNSIGNED NOT NULL AUTO_INCREMENT,
    nombre_hospital         VARCHAR(160) NOT NULL,
    departamento            VARCHAR(60)  NOT NULL,
    especialidad            VARCHAR(120) NOT NULL,
    tiempo_espera_estimado  VARCHAR(80)  NOT NULL,
    fuente                  VARCHAR(255) NOT NULL,
    verificado_en           TIMESTAMP    NULL,
    creado_en               TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (id),
    KEY idx_capacidad_departamento (departamento),
    KEY idx_capacidad_especialidad (especialidad)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
