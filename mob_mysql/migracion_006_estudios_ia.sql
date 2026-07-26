-- =============================================================================
-- Migración 006: estudios de imagen y lectura asistida por la red
--
-- `estudios` guarda el archivo ORIGINAL sin recomprimir (LONGBLOB) más sus
-- metadatos. `lecturas_ia` guarda una fila por cada corrida de un modelo sobre
-- un estudio: así se puede volver a correr una versión nueva sobre estudios
-- viejos y comparar, en vez de pisar el resultado anterior.
--
-- La decisión clínica es del médico: `lectura_medico` registra si concuerda o
-- no con la sugerencia de la red.
--
-- Aplicar: mysql -h 127.0.0.1 -u root -p mob < migracion_006_estudios_ia.sql
--
-- Nota: para archivos grandes el servidor necesita
--   SET GLOBAL max_allowed_packet = 67108864;   -- 64 MB
-- =============================================================================

USE mob;

CREATE TABLE IF NOT EXISTS estudios (
    id                INT NOT NULL AUTO_INCREMENT,
    paciente_id       INT NOT NULL,
    caso_id           INT NULL,
    -- Id del médico en la base `mob_medicos` (bases separadas, sin FK).
    medico_id         INT NULL,
    modalidad         ENUM('resonancia','tomografia','otro') NOT NULL DEFAULT 'otro',
    region            VARCHAR(60) NOT NULL DEFAULT 'cerebro',
    nombre_archivo    VARCHAR(255) NOT NULL,
    tipo_mime         VARCHAR(80) NOT NULL,
    tamano_bytes      INT NOT NULL,
    ancho_px          INT NULL,
    alto_px           INT NULL,
    -- Integridad y deduplicación: mismo archivo subido dos veces se detecta.
    sha256            CHAR(64) NOT NULL,
    contenido         LONGBLOB NOT NULL,
    estado            ENUM('pendiente','procesando','listo','error')
                      NOT NULL DEFAULT 'pendiente',
    detalle_error     VARCHAR(255) NULL,
    subido_en         DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_estudio_paciente (paciente_id),
    KEY idx_estudio_caso (caso_id),
    KEY idx_estudio_sha (sha256),
    CONSTRAINT fk_estudio_paciente FOREIGN KEY (paciente_id)
        REFERENCES pacientes(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS lecturas_ia (
    id                  INT NOT NULL AUTO_INCREMENT,
    estudio_id          INT NOT NULL,
    modelo_nombre       VARCHAR(80)  NOT NULL,
    modelo_version      VARCHAR(40)  NOT NULL,
    -- Hash de los pesos: identifica exactamente qué red produjo la salida.
    modelo_hash         CHAR(64)     NULL,
    clase_predicha      VARCHAR(40)  NOT NULL,
    confianza           DECIMAL(5,4) NOT NULL,
    -- Probabilidad de cada clase, tal como sale del softmax.
    probabilidades      JSON         NOT NULL,
    -- Señal de prioridad para el médico, NO un diagnóstico.
    prioridad           ENUM('sin_hallazgo','revisar','prioritario','indeterminado')
                        NOT NULL DEFAULT 'indeterminado',
    -- False cuando la entrada no es del tipo con el que se entrenó la red.
    dentro_de_dominio   TINYINT(1)   NOT NULL DEFAULT 1,
    aviso               VARCHAR(255) NULL,
    latencia_ms         INT          NOT NULL DEFAULT 0,
    creado_en           DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_lectura_estudio (estudio_id),
    CONSTRAINT fk_lectura_estudio FOREIGN KEY (estudio_id)
        REFERENCES estudios(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS lecturas_medico (
    id             INT NOT NULL AUTO_INCREMENT,
    estudio_id     INT NOT NULL,
    medico_id      INT NOT NULL,
    -- Qué dice el médico frente a lo que sugirió la red.
    veredicto      ENUM('concuerda','no_concuerda','no_concluyente')
                   NOT NULL DEFAULT 'no_concluyente',
    hallazgo       VARCHAR(120) NULL,
    notas          TEXT NULL,
    creado_en      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_lectura_medico (estudio_id, medico_id),
    CONSTRAINT fk_lecmed_estudio FOREIGN KEY (estudio_id)
        REFERENCES estudios(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
