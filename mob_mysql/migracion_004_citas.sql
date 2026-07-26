-- =============================================================================
-- Migración 004: citas con doble confirmación (paciente + hospital/médico)
-- Idempotente. Aplicar: mysql -h 127.0.0.1 -u root -p mob < migracion_004_citas.sql
-- =============================================================================

USE mob;

CREATE TABLE IF NOT EXISTS citas (
    id                   INT NOT NULL AUTO_INCREMENT,
    paciente_id          INT NOT NULL,
    caso_id              INT NULL,
    hospital_nombre      VARCHAR(160) NOT NULL,
    doctor_codigo        VARCHAR(32)  NOT NULL,
    doctor_nombre        VARCHAR(150) NOT NULL,
    fecha_hora           DATETIME NOT NULL,
    -- El precio se define más adelante; NULL = todavía no informado.
    precio               DECIMAL(10,2) NULL,
    moneda               VARCHAR(8) NOT NULL DEFAULT 'BOB',
    confirmada_paciente  TINYINT(1) NOT NULL DEFAULT 0,
    confirmada_medico    TINYINT(1) NOT NULL DEFAULT 0,
    estado               ENUM('propuesta','confirmada','cancelada')
                         NOT NULL DEFAULT 'propuesta',
    creado_en            DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_cita_paciente (paciente_id),
    KEY idx_cita_hospital (hospital_nombre),
    CONSTRAINT fk_cita_paciente FOREIGN KEY (paciente_id)
        REFERENCES pacientes(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
