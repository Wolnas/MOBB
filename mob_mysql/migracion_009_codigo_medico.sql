-- =============================================================================
-- Migración 009: cada médico del portal lleva su código
--
-- La agenda que ve el paciente salía de `mob.medicos_demo` y tomaba siempre el
-- primero de la lista. Un médico que se registraba en el portal no aparecía
-- por ningún lado y todas las citas del hospital caían sobre el mismo
-- profesional demo.
--
-- Con el código en `medicos`, el plantel del hospital son sus cuentas reales y
-- los turnos se reparten por carga entre todas. `medicos_demo` queda sólo como
-- compatibilidad para los códigos que ya circulan en citas viejas.
--
-- Después de aplicar esto hay que correr:
--     python -m mob_mysql.cargar_medicos_demo
-- que completa el código de las cuentas @mob.demo ya existentes.
--
-- Aplicar: mysql -h 127.0.0.1 -u root -p < migracion_009_codigo_medico.sql
-- =============================================================================

USE mob_medicos;

SET @existe := (
    SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = 'mob_medicos'
      AND TABLE_NAME = 'medicos'
      AND COLUMN_NAME = 'codigo'
);

SET @sql := IF(
    @existe = 0,
    'ALTER TABLE medicos
       ADD COLUMN codigo VARCHAR(32) NULL AFTER email,
       ADD UNIQUE KEY uq_medico_codigo (codigo)',
    'SELECT "La columna codigo ya existe" AS aviso'
);
PREPARE stmt FROM @sql;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;
