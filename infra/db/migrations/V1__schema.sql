
-- V1 : schéma initial de la base (T12, Sprint 03)
-- Source : ERD T02 (docs/database/Gestion_Absence_T02.dbml)
-- Un schéma PostgreSQL par microservice (T04 / T10).

-- Ces deux lignes existent aussi dans init.sql (T10). On les répète ici
-- pour que la migration marche seule, par exemple dans Kubernetes.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS auth;
CREATE SCHEMA IF NOT EXISTS students;
CREATE SCHEMA IF NOT EXISTS faces;
CREATE SCHEMA IF NOT EXISTS attendance;
CREATE SCHEMA IF NOT EXISTS notification;

-- ============ students : étudiants, modules, inscriptions ============
CREATE TABLE students.students (
  id          serial PRIMARY KEY,
  cne         varchar(20)  NOT NULL UNIQUE,
  first_name  varchar(50)  NOT NULL,
  last_name   varchar(50)  NOT NULL,
  email       varchar(100) NOT NULL UNIQUE,
  created_at  timestamptz  NOT NULL DEFAULT now()
);

CREATE TABLE students.modules (
  id        serial PRIMARY KEY,
  code      varchar(20)  NOT NULL UNIQUE,
  title     varchar(100) NOT NULL,
  semester  varchar(5)
);

CREATE TABLE students.enrollments (
  id             serial PRIMARY KEY,
  student_id     int NOT NULL REFERENCES students.students (id),
  module_id      int NOT NULL REFERENCES students.modules (id),
  academic_year  varchar(9) NOT NULL CHECK (academic_year ~ '^[0-9]{4}-[0-9]{4}$'),
  UNIQUE (student_id, module_id, academic_year)
);

CREATE TABLE students.official_lists (
  id             serial PRIMARY KEY,
  module_id      int NOT NULL REFERENCES students.modules (id),
  student_id     int NOT NULL REFERENCES students.students (id),
  academic_year  varchar(9) NOT NULL CHECK (academic_year ~ '^[0-9]{4}-[0-9]{4}$'),
  source         varchar(100),
  imported_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (module_id, student_id, academic_year)
);

-- ============ faces : données biométriques (RGPD) ============
-- ON DELETE CASCADE : si l'étudiant est supprimé, ses données de visage aussi.
CREATE TABLE faces.reference_photos (
  id               serial PRIMARY KEY,
  student_id       int NOT NULL REFERENCES students.students (id) ON DELETE CASCADE,
  swift_container  varchar(100) NOT NULL DEFAULT 'reference-photos',
  swift_object     varchar(255) NOT NULL,
  checksum         char(64) NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$'),
  uploaded_at      timestamptz NOT NULL DEFAULT now(),
  UNIQUE (swift_container, swift_object)
);

CREATE TABLE faces.consents (
  id            serial PRIMARY KEY,
  student_id    int NOT NULL REFERENCES students.students (id) ON DELETE CASCADE,
  form_version  varchar(20) NOT NULL,
  consented_at  timestamptz NOT NULL DEFAULT now(),
  revoked_at    timestamptz,
  CHECK (revoked_at IS NULL OR revoked_at >= consented_at)
);

CREATE TABLE faces.embeddings (
  id                  serial PRIMARY KEY,
  student_id          int NOT NULL REFERENCES students.students (id) ON DELETE CASCADE,
  reference_photo_id  int REFERENCES faces.reference_photos (id) ON DELETE CASCADE,
  vector              vector(128) NOT NULL,
  model_version       varchar(50) NOT NULL,
  created_at          timestamptz NOT NULL DEFAULT now()
);

-- ============ attendance : séances, photos de classe, présences ============
CREATE TABLE attendance.sessions (
  id            serial PRIMARY KEY,
  module_id     int NOT NULL REFERENCES students.modules (id),
  teacher_id    varchar(64) NOT NULL,
  session_date  date NOT NULL,
  start_time    time NOT NULL,
  end_time      time NOT NULL,
  room          varchar(20),
  CHECK (end_time > start_time)
);

CREATE TABLE attendance.class_photos (
  id               serial PRIMARY KEY,
  session_id       int NOT NULL REFERENCES attendance.sessions (id) ON DELETE CASCADE,
  swift_container  varchar(100) NOT NULL DEFAULT 'class-photos',
  swift_object     varchar(255) NOT NULL,
  checksum         char(64) NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$'),
  taken_at         timestamptz NOT NULL DEFAULT now(),
  UNIQUE (swift_container, swift_object)
);

CREATE TABLE attendance.attendance (
  id            serial PRIMARY KEY,
  session_id    int NOT NULL REFERENCES attendance.sessions (id) ON DELETE CASCADE,
  student_id    int NOT NULL REFERENCES students.students (id),
  status        char(1) NOT NULL CHECK (status IN ('P', 'A')),
  confidence    numeric(4,3) CHECK (confidence BETWEEN 0 AND 1),
  corrected_by  varchar(64),
  corrected_at  timestamptz,
  UNIQUE (session_id, student_id),
  CHECK ((corrected_by IS NULL) = (corrected_at IS NULL))
);

-- ============ auth : journal d'audit ============
CREATE TABLE auth.audit_log (
  id          bigserial PRIMARY KEY,
  actor_id    varchar(64) NOT NULL,
  action      varchar(50) NOT NULL,
  table_name  varchar(50) NOT NULL,
  record_id   int,
  details     jsonb,
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- ============ Index ============
-- Clés étrangères (celles qui ne sont pas déjà au début d'un UNIQUE)
CREATE INDEX ON students.enrollments (module_id);
CREATE INDEX ON students.official_lists (student_id);
CREATE INDEX ON faces.reference_photos (student_id);
CREATE INDEX ON faces.consents (student_id);
CREATE INDEX ON faces.embeddings (student_id);
CREATE INDEX ON faces.embeddings (reference_photo_id);
CREATE INDEX ON attendance.sessions (module_id, session_date);
CREATE INDEX ON attendance.sessions (teacher_id);   -- utile pour l'ABAC plus tard
CREATE INDEX ON attendance.class_photos (session_id);
CREATE INDEX ON attendance.attendance (student_id);
CREATE INDEX ON auth.audit_log (table_name, record_id);
CREATE INDEX ON auth.audit_log (created_at);

-- Recherche du visage le plus proche (similarité cosinus, comme T08)
CREATE INDEX embeddings_vector_hnsw ON faces.embeddings
  USING hnsw (vector vector_cosine_ops);

-- ============ Commentaires ============
COMMENT ON COLUMN attendance.sessions.teacher_id IS 'ID utilisateur Keystone de l''enseignant';
COMMENT ON COLUMN faces.embeddings.vector IS 'Vecteur SFace (128 dimensions)';
COMMENT ON COLUMN faces.reference_photos.checksum IS 'SHA-256 en hexadécimal';
COMMENT ON COLUMN attendance.attendance.confidence IS 'NULL si saisie manuelle';
