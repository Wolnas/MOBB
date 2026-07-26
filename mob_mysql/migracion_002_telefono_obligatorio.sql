-- =============================================================================
--  Mob — migración 002: el teléfono es la clave de asociación entre canales
-- =============================================================================
--
--  El teléfono pasa a ser OBLIGATORIO y ÚNICO en `pacientes`, porque es lo que
--  identifica a la misma persona en el formulario web y en Telegram. El
--  `chat_id` de Telegram NO sirve para eso: es propio de un chat y de un
--  dispositivo, y la misma persona puede tener otro.
--
--  Aplicar:
--      mysql -h 127.0.0.1 -u root -p mob < mob_mysql/migracion_002_telefono_obligatorio.sql
--
--  IDEMPOTENTE, y NO DESTRUCTIVA: si hay filas con `telefono` NULL, la
--  restricción NOT NULL se SALTA con un aviso en vez de borrar o inventar
--  datos. Hay que resolver esas filas a mano y volver a correr la migración.
-- =============================================================================

USE mob;

DROP PROCEDURE IF EXISTS mob_agregar_columna;
DELIMITER $$
CREATE PROCEDURE mob_agregar_columna(
    IN p_tabla VARCHAR(64), IN p_columna VARCHAR(64), IN p_defin VARCHAR(512)
)
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = p_tabla
          AND COLUMN_NAME = p_columna
    ) THEN
        SET @sql := CONCAT('ALTER TABLE `', p_tabla, '` ADD COLUMN `',
                           p_columna, '` ', p_defin);
        PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;
    END IF;
END$$
DELIMITER ;

-- -----------------------------------------------------------------------------
-- pacientes.telefono: único y obligatorio.
-- -----------------------------------------------------------------------------

-- UNIQUE primero: MySQL admite varios NULL en un índice único, así que esto se
-- puede aplicar aunque queden filas sin teléfono.
SET @existe := (
    SELECT COUNT(*) FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'pacientes'
      AND INDEX_NAME = 'uq_pacientes_telefono'
);
SET @sql := IF(@existe = 0,
    'ALTER TABLE pacientes ADD UNIQUE KEY uq_pacientes_telefono (telefono)',
    'DO 0');
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- NOT NULL sólo si NO hay filas con teléfono nulo.
--
-- ⚠️  Si hay filas pendientes, esto NO las toca. Resolvelas a mano —asignándoles
--     un teléfono real o borrándolas— y volvé a correr la migración. Poner un
--     teléfono inventado para destrabar el ALTER sería peor: quedaría un número
--     falso como clave de asociación de una persona real.
SET @pendientes := (SELECT COUNT(*) FROM pacientes WHERE telefono IS NULL);
SET @sql := IF(@pendientes = 0,
    'ALTER TABLE pacientes MODIFY COLUMN telefono VARCHAR(20) NOT NULL',
    'DO 0');
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SELECT IF(@pendientes = 0,
    'OK: pacientes.telefono ahora es NOT NULL UNIQUE',
    CONCAT('AVISO: ', @pendientes, ' paciente(s) sin telefono. Se aplico UNIQUE ',
           'pero NO NOT NULL. Resolvelos y volve a correr esta migracion. ',
           'Ver: SELECT id, nombre, apellido, carnet FROM pacientes ',
           'WHERE telefono IS NULL;')
) AS resultado;

-- -----------------------------------------------------------------------------
-- conversaciones: estado de un intercambio por un canal de mensajería.
--
-- `canal_id` es el identificador del CHAT (chat_id de Telegram). Sirve para
-- responderle al chat correcto, y NADA MÁS: no identifica a la persona. Quien
-- identifica al paciente en todo el sistema es `pacientes.telefono`.
--
-- `paciente_id` es NULL hasta que la conversación captura un teléfono y se
-- resuelve a un paciente (existente o nuevo).
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS conversaciones (
    id              INT NOT NULL AUTO_INCREMENT,
    canal           ENUM('telegram','whatsapp','otro') NOT NULL DEFAULT 'telegram',
    -- Identificador del chat en el canal (chat_id de Telegram). NO es la
    -- persona: sólo dice a dónde responder.
    canal_id        VARCHAR(64) NOT NULL,
    paciente_id     INT NULL,
    caso_id         INT NULL,
    estado          ENUM(
                        'esperando_telefono',
                        'esperando_nombre',
                        'esperando_apellido',
                        'esperando_carnet',
                        'esperando_edad',
                        'esperando_sintomas',
                        'en_preguntas',
                        'finalizada'
                    ) NOT NULL DEFAULT 'esperando_telefono',
    -- Datos de registro acumulados durante la conversación, en JSON, hasta
    -- que alcanzan para crear el paciente.
    datos_parciales JSON NULL,
    creado_en       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    actualizado_en  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                             ON UPDATE CURRENT_TIMESTAMP,

    PRIMARY KEY (id),
    -- Un chat tiene una sola conversación activa.
    UNIQUE KEY uq_conversaciones_canal (canal, canal_id),
    KEY idx_conversaciones_paciente (paciente_id),
    CONSTRAINT fk_conversaciones_paciente
        FOREIGN KEY (paciente_id) REFERENCES pacientes (id) ON DELETE SET NULL,
    CONSTRAINT fk_conversaciones_caso
        FOREIGN KEY (caso_id) REFERENCES casos (id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Si la tabla ya existía sin `canal_id` (punto 4 del pedido), se agrega.
CALL mob_agregar_columna('conversaciones', 'canal_id',
    "VARCHAR(64) NOT NULL DEFAULT '' AFTER canal");

DROP PROCEDURE IF EXISTS mob_agregar_columna;
