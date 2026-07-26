-- =============================================================================
-- Migración 008: código de asistencia y evaluación médica
--
-- Dos cosas que faltaban entre "el hospital confirma la cita" y "el médico
-- lee el estudio":
--
-- 1. CÓDIGO DE ASISTENCIA. Antes el paciente tipeaba a mano el código del
--    doctor (`NEU-SJD-01`), que es público y adivinable, y un typo lo dejaba
--    afuera. Ahora el sistema emite un código por cita cuando el hospital
--    confirma; el médico lo ve en su agenda y se lo entrega al paciente en la
--    consulta. Sólo quien estuvo ahí lo tiene.
--
-- 2. EVALUACIÓN. El médico registra su impresión y deriva a un estudio de
--    imagen. Es lo que ata el caso con la tomografía que después lee la red.
--
-- Aplicar: mysql -h 127.0.0.1 -u root -p mob < migracion_008_codigo_y_evaluacion.sql
-- =============================================================================

USE mob;

DROP PROCEDURE IF EXISTS mob_add_column;
DELIMITER //
CREATE PROCEDURE mob_add_column(
    IN p_tabla VARCHAR(64),
    IN p_columna VARCHAR(64),
    IN p_definicion TEXT
)
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = p_tabla
          AND COLUMN_NAME = p_columna
    ) THEN
        SET @sql = CONCAT('ALTER TABLE `', p_tabla, '` ADD COLUMN `',
                          p_columna, '` ', p_definicion);
        PREPARE stmt FROM @sql;
        EXECUTE stmt;
        DEALLOCATE PREPARE stmt;
    END IF;
END //
DELIMITER ;

-- 1. Código de asistencia y médico que confirmó ------------------------------

CALL mob_add_column('citas', 'codigo_asistencia',
                    'VARCHAR(12) NULL AFTER doctor_nombre');
-- Id en la base `mob_medicos`: bases separadas, por eso sin FOREIGN KEY.
CALL mob_add_column('citas', 'medico_id',
                    'INT NULL AFTER codigo_asistencia');

-- 2. Evaluación médica del caso ----------------------------------------------

CREATE TABLE IF NOT EXISTS evaluaciones (
    id                     INT NOT NULL AUTO_INCREMENT,
    paciente_id            INT NOT NULL,
    caso_id                INT NULL,
    -- Id en `mob_medicos.medicos`, sin FOREIGN KEY por estar en otra base.
    medico_id              INT NOT NULL,
    hospital_nombre        VARCHAR(160) NOT NULL,
    diagnostico_presuntivo VARCHAR(200) NOT NULL,
    indicacion             ENUM('resonancia','tomografia','ninguno')
                           NOT NULL DEFAULT 'ninguno',
    notas                  TEXT NULL,
    estado                 ENUM('abierta','espera_estudio','cerrada')
                           NOT NULL DEFAULT 'abierta',
    creado_en              DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_evaluacion_paciente (paciente_id),
    CONSTRAINT fk_evaluacion_paciente FOREIGN KEY (paciente_id)
        REFERENCES pacientes(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. El estudio cuelga de la evaluación que lo pidió -------------------------

CALL mob_add_column('estudios', 'evaluacion_id', 'INT NULL AFTER caso_id');

DROP PROCEDURE IF EXISTS mob_add_column;
