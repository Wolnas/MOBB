-- =============================================================================
-- Migración 007: el hospital del médico pasa a ser obligatorio
--
-- El hospital es lo que ata al médico con las citas que tiene que confirmar.
-- Mientras admitía NULL, un médico sin hospital veía y podía confirmar citas
-- de CUALQUIER hospital, porque el filtro se salteaba.
--
-- Las cuentas que quedaron sin hospital (o con uno que no está en el catálogo
-- de neurocirugía) no pueden funcionar: no ven ninguna cita. Hay que
-- reasignarlas o borrarlas ANTES de correr el ALTER.
--
-- Aplicar: mysql -h 127.0.0.1 -u root -p < migracion_007_hospital_obligatorio.sql
-- =============================================================================

USE mob_medicos;

-- Diagnóstico: cuentas que van a romper el ALTER.
SELECT id, email, IFNULL(hospital, '(sin hospital)') AS hospital
FROM medicos
WHERE hospital IS NULL OR hospital = '';

-- Si la consulta de arriba devuelve filas, resolvelas primero. Por ejemplo:
--   UPDATE medicos SET hospital = 'Hospital San Juan de Dios' WHERE id = 28;
--   DELETE FROM medicos WHERE id = 28;

ALTER TABLE medicos MODIFY COLUMN hospital VARCHAR(160) NOT NULL;

-- El portal es exclusivo de neurocirugía: la especialidad deja de ser un dato
-- que el médico elige.
UPDATE medicos SET especialidad = 'Neurocirugía' WHERE especialidad <> 'Neurocirugía';
ALTER TABLE medicos MODIFY COLUMN especialidad VARCHAR(120) NOT NULL DEFAULT 'Neurocirugía';
