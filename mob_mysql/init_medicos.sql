-- Base aparte para el portal médico (misma instancia MySQL, otro schema).
CREATE DATABASE IF NOT EXISTS mob_medicos
    CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

USE mob_medicos;

CREATE TABLE IF NOT EXISTS medicos (
    id              INT NOT NULL AUTO_INCREMENT,
    nombre          VARCHAR(150) NOT NULL,
    apellido        VARCHAR(150) NOT NULL,
    email           VARCHAR(180) NOT NULL,
    especialidad    VARCHAR(120) NOT NULL DEFAULT 'Neurocirugía',
    hospital        VARCHAR(160) NULL,
    clave_hash      VARCHAR(255) NOT NULL,
    fecha_registro  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_medico_email (email)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Asignación de casos del DB `mob` (referencia por id, sin FK cruzada).
CREATE TABLE IF NOT EXISTS asignaciones (
    id              INT NOT NULL AUTO_INCREMENT,
    medico_id       INT NOT NULL,
    caso_id         INT NOT NULL,
    paciente_id     INT NOT NULL,
    estado          ENUM('asignado','en_diagnostico','tomografia','cerrado')
                    NOT NULL DEFAULT 'asignado',
    notas           TEXT NULL,
    creado_en       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    actualizado_en  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                    ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_asignacion_caso (caso_id),
    KEY idx_asignacion_medico (medico_id),
    CONSTRAINT fk_asig_medico FOREIGN KEY (medico_id)
        REFERENCES medicos(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
