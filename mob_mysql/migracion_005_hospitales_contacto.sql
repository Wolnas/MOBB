-- =============================================================================
-- Migración 005: datos de contacto y trazabilidad de hospitales
--
-- El ETL de ONCOLOGY-DATA extrae ciudad, dirección, teléfono, sitio y horarios
-- publicados. `neurocirugia_verificada` distingue lo que la fuente afirma
-- explícitamente de lo que se marcó para que la demo tenga opciones.
--
-- Aplicar: mysql -h 127.0.0.1 -u root -p mob < migracion_005_hospitales_contacto.sql
-- =============================================================================

USE mob;

SET @db := DATABASE();

-- Helper: agrega la columna sólo si falta (script re-ejecutable).
DROP PROCEDURE IF EXISTS mob_add_column;
DELIMITER //
CREATE PROCEDURE mob_add_column(IN tabla VARCHAR(64), IN columna VARCHAR(64), IN definicion TEXT)
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = tabla
          AND COLUMN_NAME = columna
    ) THEN
        SET @sql := CONCAT('ALTER TABLE `', tabla, '` ADD COLUMN `', columna, '` ', definicion);
        PREPARE stmt FROM @sql;
        EXECUTE stmt;
        DEALLOCATE PREPARE stmt;
    END IF;
END //
DELIMITER ;

CALL mob_add_column('capacidad_hospitalaria', 'ciudad', 'VARCHAR(80) NULL AFTER departamento');
CALL mob_add_column('capacidad_hospitalaria', 'tipo_gestion', "VARCHAR(20) NULL AFTER ciudad");
CALL mob_add_column('capacidad_hospitalaria', 'direccion', 'VARCHAR(200) NULL AFTER especialidad');
CALL mob_add_column('capacidad_hospitalaria', 'telefono', 'VARCHAR(60) NULL AFTER direccion');
CALL mob_add_column('capacidad_hospitalaria', 'sitio_web', 'VARCHAR(255) NULL AFTER telefono');
CALL mob_add_column('capacidad_hospitalaria', 'horario_atencion', 'VARCHAR(120) NULL AFTER sitio_web');
CALL mob_add_column('capacidad_hospitalaria', 'neurocirugia_verificada', 'TINYINT(1) NOT NULL DEFAULT 0 AFTER neurocirugia');

DROP PROCEDURE IF EXISTS mob_add_column;
