-- =============================================================================
-- Migración 003: auth de paciente + avance + neurocirugía + visitas (demo)
-- Idempotente. Aplicar: mysql -h 127.0.0.1 -u root -p mob < migracion_003_auth_avance.sql
-- =============================================================================

USE mob;

-- Clave de inicio de sesión del paciente (PBKDF2 en la app).
SET @col_existe := (
    SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'pacientes'
      AND COLUMN_NAME = 'clave_hash'
);
SET @sql := IF(
    @col_existe = 0,
    'ALTER TABLE pacientes ADD COLUMN clave_hash VARCHAR(255) NULL AFTER telefono',
    'SELECT 1'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- Flag neurocirugía en capacidad hospitalaria.
SET @col_existe := (
    SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'capacidad_hospitalaria'
      AND COLUMN_NAME = 'neurocirugia'
);
SET @sql := IF(
    @col_existe = 0,
    'ALTER TABLE capacidad_hospitalaria ADD COLUMN neurocirugia TINYINT(1) NOT NULL DEFAULT 0 AFTER especialidad',
    'SELECT 1'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- Doctores de demo (orquestador de visita) — misma DB de pacientes.
CREATE TABLE IF NOT EXISTS medicos_demo (
    id              INT NOT NULL AUTO_INCREMENT,
    codigo          VARCHAR(32)  NOT NULL,
    nombre          VARCHAR(150) NOT NULL,
    hospital_nombre VARCHAR(160) NOT NULL,
    departamento    VARCHAR(60)  NOT NULL,
    activo          TINYINT(1)   NOT NULL DEFAULT 1,
    PRIMARY KEY (id),
    UNIQUE KEY uq_medico_codigo (codigo),
    KEY idx_medico_hospital (hospital_nombre)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Visitas reportadas por el paciente.
CREATE TABLE IF NOT EXISTS visitas (
    id              INT NOT NULL AUTO_INCREMENT,
    paciente_id     INT NOT NULL,
    caso_id         INT NULL,
    hospital_nombre VARCHAR(160) NOT NULL,
    doctor_codigo   VARCHAR(32)  NOT NULL,
    doctor_nombre   VARCHAR(150) NULL,
    resultado       ENUM('pendiente','validada','rechazada') NOT NULL DEFAULT 'pendiente',
    detalle         VARCHAR(255) NULL,
    creado_en       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_visita_paciente (paciente_id),
    CONSTRAINT fk_visita_paciente FOREIGN KEY (paciente_id)
        REFERENCES pacientes(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Seed demo: hospitales con neuro + códigos de doctor (orquestador).
INSERT INTO capacidad_hospitalaria
    (nombre_hospital, departamento, especialidad, neurocirugia, tiempo_espera_estimado, fuente)
SELECT * FROM (
    SELECT
        'Hospital Japonés' AS nombre_hospital,
        'Santa Cruz' AS departamento,
        'Neurocirugía' AS especialidad,
        1 AS neurocirugia,
        'No publicado por la fuente' AS tiempo_espera_estimado,
        'seed demo Mob 2026' AS fuente
) AS t
WHERE NOT EXISTS (
    SELECT 1 FROM capacidad_hospitalaria c
    WHERE c.nombre_hospital = 'Hospital Japonés' AND c.departamento = 'Santa Cruz'
);

INSERT INTO capacidad_hospitalaria
    (nombre_hospital, departamento, especialidad, neurocirugia, tiempo_espera_estimado, fuente)
SELECT * FROM (
    SELECT
        'Clínica Foianini' AS nombre_hospital,
        'Santa Cruz' AS departamento,
        'Neurocirugía' AS especialidad,
        1 AS neurocirugia,
        'No publicado por la fuente' AS tiempo_espera_estimado,
        'seed demo Mob 2026' AS fuente
) AS t
WHERE NOT EXISTS (
    SELECT 1 FROM capacidad_hospitalaria c
    WHERE c.nombre_hospital = 'Clínica Foianini' AND c.departamento = 'Santa Cruz'
);

INSERT INTO medicos_demo (codigo, nombre, hospital_nombre, departamento, activo)
SELECT 'DOC-101', 'Dra. Mariana Soliz', 'Hospital Japonés', 'Santa Cruz', 1
WHERE NOT EXISTS (SELECT 1 FROM medicos_demo WHERE codigo = 'DOC-101');

INSERT INTO medicos_demo (codigo, nombre, hospital_nombre, departamento, activo)
SELECT 'DOC-102', 'Dr. Luis Mercado', 'Hospital Japonés', 'Santa Cruz', 1
WHERE NOT EXISTS (SELECT 1 FROM medicos_demo WHERE codigo = 'DOC-102');

INSERT INTO medicos_demo (codigo, nombre, hospital_nombre, departamento, activo)
SELECT 'DOC-201', 'Dra. Paula Roca', 'Clínica Foianini', 'Santa Cruz', 1
WHERE NOT EXISTS (SELECT 1 FROM medicos_demo WHERE codigo = 'DOC-201');
