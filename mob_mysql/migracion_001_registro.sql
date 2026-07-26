-- =============================================================================
--  Mob — migración 001: registro de pacientes (nombre, apellido, carnet, edad)
-- =============================================================================
--
--  Aplicada sobre la base `mob` local el 2026-07-26, con ambas tablas VACÍAS
--  (0 filas), por lo que no hubo migración de datos que preservar.
--
--  Aplicar:
--      mysql -h 127.0.0.1 -u root -p mob < mob_mysql/migracion_001_registro.sql
--
--  IDEMPOTENTE: cada ALTER va precedido de una consulta a information_schema.
--  MySQL (a diferencia de MariaDB) NO soporta `ADD COLUMN IF NOT EXISTS`, de
--  ahí el rodeo con PREPARE/EXECUTE.
-- =============================================================================

USE mob;

-- Procedimiento auxiliar: agrega una columna sólo si todavía no existe.
DROP PROCEDURE IF EXISTS mob_agregar_columna;
DELIMITER $$
CREATE PROCEDURE mob_agregar_columna(
    IN p_tabla   VARCHAR(64),
    IN p_columna VARCHAR(64),
    IN p_defin   VARCHAR(512)
)
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = p_tabla
          AND COLUMN_NAME = p_columna
    ) THEN
        SET @sql := CONCAT('ALTER TABLE `', p_tabla, '` ADD COLUMN `',
                           p_columna, '` ', p_defin);
        PREPARE stmt FROM @sql;
        EXECUTE stmt;
        DEALLOCATE PREPARE stmt;
    END IF;
END$$
DELIMITER ;

-- -----------------------------------------------------------------------------
-- pacientes: campos del formulario de registro.
-- -----------------------------------------------------------------------------

-- Apellido, separado del nombre para poder buscar y ordenar por él.
CALL mob_agregar_columna('pacientes', 'apellido',
    "VARCHAR(150) NOT NULL DEFAULT '' AFTER nombre");

-- Carnet de identidad: es el identificador con el que se asocia al paciente,
-- por eso va UNIQUE (evita registrar dos veces a la misma persona).
--
-- ⚠️  DATO PERSONAL SENSIBLE: identifica de forma directa a una persona real.
--     No debe exportarse a CSV de pruebas, ni loguearse, ni viajar en una
--     respuesta destinada a un canal de paciente.
CALL mob_agregar_columna('pacientes', 'carnet',
    "VARCHAR(20) NOT NULL DEFAULT '' AFTER apellido");

-- -----------------------------------------------------------------------------
-- telefono y departamento pasan a ser OPCIONALES.
--
-- El formulario de registro pide sólo nombre, apellido, carnet y edad, así que
-- estas columnas ya no pueden ser NOT NULL.
--
-- ⚠️  CONSECUENCIAS, para que sea una decisión y no una sorpresa:
--     * SIN telefono     -> Zavu no tiene a dónde enviar. El triage se guarda
--                           igual, pero el paciente no recibe la recomendación
--                           (el caso queda en estado 'recibido').
--     * SIN departamento -> no se pueden filtrar hospitales de su zona cuando
--                           el dataset de Firecrawl esté listo.
--     Ambos siguen aceptándose en /registro para quien quiera cargarlos.
-- -----------------------------------------------------------------------------
ALTER TABLE pacientes MODIFY COLUMN telefono     VARCHAR(20) NULL;
ALTER TABLE pacientes MODIFY COLUMN departamento VARCHAR(50) NULL;

-- Índice único de carnet (asociar un cuestionario con su paciente).
SET @existe := (
    SELECT COUNT(*) FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'pacientes'
      AND INDEX_NAME = 'uq_pacientes_carnet'
);
SET @sql := IF(@existe = 0,
    'ALTER TABLE pacientes ADD UNIQUE KEY uq_pacientes_carnet (carnet)',
    'DO 0');
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- -----------------------------------------------------------------------------
-- casos: campos que necesita el cuestionario por pasos.
--
-- El intake puede quedar a mitad de camino (el paciente mandó el texto libre
-- pero faltan datos). Ese estado intermedio necesita:
--   * el valor 'parcial' en el ENUM de estado,
--   * la pregunta que quedó pendiente,
--   * qué banderas ya se preguntaron — si no se persiste, cada petición HTTP
--     reinicia el contador y el cuestionario no termina nunca.
--
-- Se AGREGAN valores al ENUM: 'recibido', 'notificado' y 'derivado' se
-- conservan intactos, ninguna fila existente cambia de significado.
-- -----------------------------------------------------------------------------
ALTER TABLE casos
    MODIFY COLUMN estado
    ENUM('parcial','recibido','notificado','derivado','error_notificacion')
    NOT NULL DEFAULT 'parcial';

CALL mob_agregar_columna('casos', 'pregunta_pendiente',   'TEXT NULL');
CALL mob_agregar_columna('casos', 'banderas_preguntadas', 'VARCHAR(255) NULL');
CALL mob_agregar_columna('casos', 'detalle_notificacion', 'VARCHAR(255) NULL');

-- -----------------------------------------------------------------------------
-- capacidad_hospitalaria: tabla nueva, VACÍA a propósito.
-- El dataset se está armando con Firecrawl. Mientras no tenga filas, el sistema
-- se lo dice al paciente en vez de inventar hospitales.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS capacidad_hospitalaria (
    id                      INT NOT NULL AUTO_INCREMENT,
    nombre_hospital         VARCHAR(160) NOT NULL,
    departamento            VARCHAR(60)  NOT NULL,
    especialidad            VARCHAR(120) NOT NULL,
    tiempo_espera_estimado  VARCHAR(80)  NOT NULL,
    -- Obligatoria: todo dato debe poder rastrearse a su origen.
    fuente                  VARCHAR(255) NOT NULL,
    verificado_en           DATETIME     NULL,
    creado_en               DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_capacidad_departamento (departamento)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

DROP PROCEDURE IF EXISTS mob_agregar_columna;
