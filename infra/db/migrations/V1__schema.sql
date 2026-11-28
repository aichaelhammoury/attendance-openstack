-- V1 : schéma initial de la base (T12, Sprint 03)
-- Source : ERD T02 (docs/database/Gestion_Absence_T02.dbml),
-- aligné sur les contrats T04 (OpenAPI) et les événements T09 (Kafka).
-- Un schéma PostgreSQL par microservice (T04 / T10).
--
-- Identifiants : UUID partout (gen_random_uuid(), intégré à PostgreSQL 13+),
-- comme dans les API T04 et les messages Kafka T09.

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
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  cne         varchar(20)  NOT NULL UNIQUE,
  first_name  varchar(50)  NOT NULL,
  last_name   varchar(50)  NOT NULL,
  email       varchar(100) NOT NULL UNIQUE,
  created_at  timestamptz  NOT NULL DEFAULT now()
);

CREATE TABLE students.modules (
  id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code      varchar(20)  NOT NULL UNIQUE,
  title     varchar(100) NOT NULL,
  semester  varchar(5)
);

CREATE TABLE students.enrollments (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  student_id     uuid NOT NULL REFERENCES students.students (id),
  module_id      uuid NOT NULL REFERENCES students.modules (id),
  academic_year  varchar(9) NOT NULL CHECK (academic_year ~ '^[0-9]{4}-[0-9]{4}$'),
  UNIQUE (student_id, module_id, academic_year)
);

CREATE TABLE students.official_lists (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  module_id      uuid NOT NULL REFERENCES students.modules (id),
  student_id     uuid NOT NULL REFERENCES students.students (id),
  academic_year  varchar(9) NOT NULL CHECK (academic_year ~ '^[0-9]{4}-[0-9]{4}$'),
  source         varchar(100),
  imported_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (module_id, student_id, academic_year)
);

-- ============ faces : données biométriques (RGPD) ============
-- ON DELETE CASCADE : si l'étudiant est supprimé, ses données de visage aussi.
CREATE TABLE faces.reference_photos (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  student_id       uuid NOT NULL REFERENCES students.students (id) ON DELETE CASCADE,
  swift_container  varchar(100) NOT NULL DEFAULT 'reference-photos',
  swift_object     varchar(255) NOT NULL,
  checksum         char(64) NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$'),
  uploaded_at      timestamptz NOT NULL DEFAULT now(),
  UNIQUE (swift_container, swift_object)
);

CREATE TABLE faces.consents (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  student_id    uuid NOT NULL REFERENCES students.students (id) ON DELETE CASCADE,
  form_version  varchar(20) NOT NULL,
  consented_at  timestamptz NOT NULL DEFAULT now(),
  revoked_at    timestamptz,
  CHECK (revoked_at IS NULL OR revoked_at >= consented_at)
);

CREATE TABLE faces.embeddings (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  student_id          uuid NOT NULL REFERENCES students.students (id) ON DELETE CASCADE,
  reference_photo_id  uuid REFERENCES faces.reference_photos (id) ON DELETE CASCADE,
  vector              vector(128) NOT NULL,
  model_version       varchar(50) NOT NULL,
  created_at          timestamptz NOT NULL DEFAULT now()
);

-- Une ligne par photo de classe analysée (consomme photo.stored, publie faces.recognized)
CREATE TABLE faces.recognition_jobs (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id      uuid NOT NULL,
  photo_id        uuid NOT NULL UNIQUE,
  status          varchar(10) NOT NULL DEFAULT 'PENDING'
                  CHECK (status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED')),
  error_code      varchar(30)
                  CHECK (error_code IN ('SWIFT_READ_ERROR', 'INVALID_IMAGE', 'NO_FACE_DETECTED', 'MODEL_ERROR')),
  model_version   varchar(50),
  threshold       numeric(4,3),
  faces_detected  int CHECK (faces_detected >= 0),
  unknown_faces   int CHECK (unknown_faces >= 0),
  processing_ms   int CHECK (processing_ms >= 0),
  created_at      timestamptz NOT NULL DEFAULT now(),
  finished_at     timestamptz,
  CHECK (status <> 'FAILED' OR error_code IS NOT NULL)
);

-- ============ attendance : séances, photos de classe, présences ============
CREATE TABLE attendance.sessions (
  id                     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  module_id              uuid NOT NULL REFERENCES students.modules (id),
  teacher_id             varchar(64) NOT NULL,
  teacher_email          varchar(100) NOT NULL,
  session_date           date NOT NULL,
  start_time             time NOT NULL,
  end_time               time NOT NULL,
  room                   varchar(20),
  status                 varchar(10) NOT NULL DEFAULT 'OPEN'
                         CHECK (status IN ('OPEN', 'PROCESSING', 'READY', 'FAILED')),
  official_list_version  int NOT NULL DEFAULT 1,
  created_at             timestamptz NOT NULL DEFAULT now(),
  CHECK (end_time > start_time)
);

-- Copie de la liste officielle et des inscrits faite à la création de la séance (T04) :
-- la suite du flux ne dépend plus de student-service.
CREATE TABLE attendance.session_roster (
  session_id        uuid NOT NULL REFERENCES attendance.sessions (id) ON DELETE CASCADE,
  student_id        uuid NOT NULL,
  cne               varchar(20) NOT NULL,
  first_name        varchar(50) NOT NULL,
  last_name         varchar(50) NOT NULL,
  on_official_list  boolean NOT NULL,
  enrolled          boolean NOT NULL DEFAULT true,
  PRIMARY KEY (session_id, student_id)
);

-- Statut : UPLOADED (dans Kafka) → STORED (dans Swift) → RECOGNIZED | FAILED (T04)
-- swift_object est rempli par le storage-worker au passage à STORED.
CREATE TABLE attendance.class_photos (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id       uuid NOT NULL REFERENCES attendance.sessions (id) ON DELETE CASCADE,
  status           varchar(10) NOT NULL DEFAULT 'UPLOADED'
                   CHECK (status IN ('UPLOADED', 'STORED', 'RECOGNIZED', 'FAILED')),
  swift_container  varchar(100) NOT NULL DEFAULT 'class-photos',
  swift_object     varchar(255),
  content_type     varchar(20) NOT NULL CHECK (content_type IN ('image/jpeg', 'image/png')),
  size_bytes       int NOT NULL CHECK (size_bytes BETWEEN 1 AND 8388608),
  checksum         char(64) NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$'),
  delete_at        timestamptz,
  faces_detected   int CHECK (faces_detected >= 0),
  uploaded_by      varchar(64) NOT NULL,
  uploaded_at      timestamptz NOT NULL DEFAULT now(),
  UNIQUE (swift_container, swift_object),
  CHECK (status = 'UPLOADED' OR status = 'FAILED' OR swift_object IS NOT NULL)
);

CREATE TABLE attendance.attendance (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id         uuid NOT NULL REFERENCES attendance.sessions (id) ON DELETE CASCADE,
  student_id         uuid NOT NULL REFERENCES students.students (id),
  status             char(1) NOT NULL CHECK (status IN ('P', 'A')),
  source             varchar(6) NOT NULL DEFAULT 'FACE' CHECK (source IN ('FACE', 'MANUAL')),
  confidence         numeric(4,3) CHECK (confidence BETWEEN -1 AND 1),
  corrected_by       varchar(64),
  corrected_at       timestamptz,
  correction_reason  varchar(200),
  updated_at         timestamptz NOT NULL DEFAULT now(),
  UNIQUE (session_id, student_id),
  CHECK ((corrected_by IS NULL) = (corrected_at IS NULL)),
  CHECK (source = 'FACE' OR corrected_by IS NOT NULL)
);

-- ============ auth : jetons et journal d'audit ============
CREATE TABLE auth.refresh_tokens (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id     varchar(64) NOT NULL,          -- ID Keystone
  token_hash  char(64) NOT NULL UNIQUE,      -- SHA-256 du jeton, jamais le jeton lui-même
  expires_at  timestamptz NOT NULL,
  revoked_at  timestamptz,
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE auth.audit_log (
  id          bigserial PRIMARY KEY,
  actor_id    varchar(64) NOT NULL,
  action      varchar(50) NOT NULL,
  table_name  varchar(50) NOT NULL,
  record_id   uuid,
  details     jsonb,
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- ============ notification : historique des e-mails ============
CREATE TABLE notification.notifications (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  template          varchar(30) NOT NULL CHECK (template IN
                    ('ATTENDANCE_READY', 'RECOGNITION_FAILED', 'REFERENCE_PHOTO_REJECTED',
                     'BIOMETRICS_ERASED', 'REPEATED_ABSENCE')),
  channel           varchar(10) NOT NULL DEFAULT 'EMAIL' CHECK (channel = 'EMAIL'),
  recipient_masked  varchar(100) NOT NULL,   -- ex. p***@ensa.ac.ma
  subject           varchar(200),
  status            varchar(10) NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'SENT', 'FAILED')),
  attempts          int NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  last_error        text,
  session_id        uuid,
  source_event_id   uuid NOT NULL UNIQUE,    -- event_id Kafka d'origine
  created_at        timestamptz NOT NULL DEFAULT now(),
  sent_at           timestamptz
);

-- ============ Messages Kafka déjà traités (idempotence, T09 / T39) ============
-- Une table par service consommateur : un event_id déjà présent est ignoré.
CREATE TABLE faces.processed_events (
  event_id      uuid PRIMARY KEY,
  event_type    varchar(50) NOT NULL,
  processed_at  timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE attendance.processed_events (LIKE faces.processed_events INCLUDING ALL);
CREATE TABLE notification.processed_events (LIKE faces.processed_events INCLUDING ALL);

-- ============ Index ============
-- Clés étrangères (celles qui ne sont pas déjà au début d'un UNIQUE ou d'une PK)
CREATE INDEX ON students.enrollments (module_id);
CREATE INDEX ON students.official_lists (student_id);
CREATE INDEX ON faces.reference_photos (student_id);
CREATE INDEX ON faces.consents (student_id);
CREATE INDEX ON faces.embeddings (student_id);
CREATE INDEX ON faces.embeddings (reference_photo_id);
CREATE INDEX ON faces.recognition_jobs (session_id);
CREATE INDEX ON attendance.sessions (module_id, session_date);
CREATE INDEX ON attendance.sessions (teacher_id);   -- utile pour l'ABAC plus tard
CREATE INDEX ON attendance.class_photos (session_id);
CREATE INDEX ON attendance.attendance (student_id);
CREATE INDEX ON auth.refresh_tokens (user_id);
CREATE INDEX ON auth.audit_log (table_name, record_id);
CREATE INDEX ON auth.audit_log (created_at);
CREATE INDEX ON notification.notifications (session_id);
CREATE INDEX ON notification.notifications (status);

-- Recherche du visage le plus proche (similarité cosinus, comme T08)
CREATE INDEX embeddings_vector_hnsw ON faces.embeddings
  USING hnsw (vector vector_cosine_ops);

-- ============ Commentaires ============
COMMENT ON COLUMN attendance.sessions.teacher_id IS 'ID utilisateur Keystone de l''enseignant';
COMMENT ON COLUMN attendance.sessions.teacher_email IS 'Lu dans Keystone à la création ; utilisé par attendance.generated';
COMMENT ON COLUMN faces.embeddings.vector IS 'Vecteur SFace (128 dimensions)';
COMMENT ON COLUMN faces.reference_photos.checksum IS 'SHA-256 en hexadécimal';
COMMENT ON COLUMN attendance.attendance.confidence IS 'Similarité cosinus (-1 à 1) ; NULL si saisie manuelle';
COMMENT ON COLUMN attendance.class_photos.id IS 'photo_id des messages Kafka photo.uploaded / photo.stored';
