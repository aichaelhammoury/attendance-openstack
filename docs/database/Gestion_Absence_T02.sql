CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE "students" (
  "id" serial PRIMARY KEY,
  "cne" varchar(20) UNIQUE NOT NULL,
  "first_name" varchar(50) NOT NULL,
  "last_name" varchar(50) NOT NULL,
  "email" varchar(100) UNIQUE NOT NULL,
  "created_at" timestamp DEFAULT (now())
);

CREATE TABLE "modules" (
  "id" serial PRIMARY KEY,
  "code" varchar(20) UNIQUE NOT NULL,
  "title" varchar(100) NOT NULL,
  "semester" varchar(5)
);

CREATE TABLE "enrollments" (
  "id" serial PRIMARY KEY,
  "student_id" int NOT NULL,
  "module_id" int NOT NULL,
  "academic_year" varchar(9) NOT NULL
);

CREATE TABLE "official_lists" (
  "id" serial PRIMARY KEY,
  "module_id" int NOT NULL,
  "student_id" int NOT NULL,
  "academic_year" varchar(9) NOT NULL,
  "source" varchar(100),
  "imported_at" timestamp DEFAULT (now())
);

CREATE TABLE "sessions" (
  "id" serial PRIMARY KEY,
  "module_id" int NOT NULL,
  "teacher_id" varchar(64) NOT NULL,
  "session_date" date NOT NULL,
  "start_time" time NOT NULL,
  "end_time" time NOT NULL,
  "room" varchar(20)
);

CREATE TABLE "reference_photos" (
  "id" serial PRIMARY KEY,
  "student_id" int NOT NULL,
  "swift_container" varchar(100) NOT NULL,
  "swift_object" varchar(255) NOT NULL,
  "checksum" char(64) NOT NULL,
  "uploaded_at" timestamp DEFAULT (now())
);

CREATE TABLE "consents" (
  "id" serial PRIMARY KEY,
  "student_id" int NOT NULL,
  "form_version" varchar(20) NOT NULL,
  "consented_at" timestamp NOT NULL DEFAULT (now()),
  "revoked_at" timestamp
);

CREATE TABLE "embeddings" (
  "id" serial PRIMARY KEY,
  "student_id" int NOT NULL,
  "reference_photo_id" int,
  "vector" vector(512) NOT NULL,
  "model_version" varchar(50) NOT NULL,
  "created_at" timestamp DEFAULT (now())
);

CREATE TABLE "class_photos" (
  "id" serial PRIMARY KEY,
  "session_id" int NOT NULL,
  "swift_container" varchar(100) NOT NULL,
  "swift_object" varchar(255) NOT NULL,
  "checksum" char(64) NOT NULL,
  "taken_at" timestamp DEFAULT (now())
);

CREATE TABLE "attendance" (
  "id" serial PRIMARY KEY,
  "session_id" int NOT NULL,
  "student_id" int NOT NULL,
  "status" char(1) NOT NULL,
  "confidence" decimal(4,3),
  "corrected_by" varchar(64),
  "corrected_at" timestamp
);

CREATE TABLE "audit_log" (
  "id" bigserial PRIMARY KEY,
  "actor_id" varchar(64) NOT NULL,
  "action" varchar(50) NOT NULL,
  "table_name" varchar(50) NOT NULL,
  "record_id" int,
  "details" jsonb,
  "created_at" timestamp DEFAULT (now())
);

CREATE UNIQUE INDEX ON "enrollments" ("student_id", "module_id", "academic_year");

CREATE UNIQUE INDEX ON "official_lists" ("module_id", "student_id", "academic_year");

CREATE UNIQUE INDEX ON "reference_photos" ("swift_container", "swift_object");

CREATE UNIQUE INDEX ON "class_photos" ("swift_container", "swift_object");

CREATE UNIQUE INDEX ON "attendance" ("session_id", "student_id");

COMMENT ON COLUMN "enrollments"."academic_year" IS 'ex: 2026-2027';

COMMENT ON COLUMN "official_lists"."source" IS 'fichier fourni par l administration';

COMMENT ON COLUMN "sessions"."teacher_id" IS 'ID utilisateur Keystone';

COMMENT ON COLUMN "reference_photos"."checksum" IS 'SHA-256';

COMMENT ON COLUMN "consents"."revoked_at" IS 'NULL si toujours valide';

COMMENT ON COLUMN "embeddings"."vector" IS 'pgvector, taille selon le modèle';

COMMENT ON COLUMN "attendance"."status" IS 'CHECK: P ou A';

COMMENT ON COLUMN "attendance"."confidence" IS 'CHECK: entre 0 et 1, NULL si saisie manuelle';

COMMENT ON COLUMN "attendance"."corrected_by" IS 'ID Keystone de l enseignant, NULL si pas corrigé';

COMMENT ON COLUMN "audit_log"."actor_id" IS 'ID Keystone';

COMMENT ON COLUMN "audit_log"."action" IS 'ex: INSERT, UPDATE, CORRECTION';

ALTER TABLE "enrollments" ADD FOREIGN KEY ("student_id") REFERENCES "students" ("id") DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE "enrollments" ADD FOREIGN KEY ("module_id") REFERENCES "modules" ("id") DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE "official_lists" ADD FOREIGN KEY ("module_id") REFERENCES "modules" ("id") DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE "official_lists" ADD FOREIGN KEY ("student_id") REFERENCES "students" ("id") DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE "sessions" ADD FOREIGN KEY ("module_id") REFERENCES "modules" ("id") DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE "reference_photos" ADD FOREIGN KEY ("student_id") REFERENCES "students" ("id") DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE "consents" ADD FOREIGN KEY ("student_id") REFERENCES "students" ("id") DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE "embeddings" ADD FOREIGN KEY ("student_id") REFERENCES "students" ("id") DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE "embeddings" ADD FOREIGN KEY ("reference_photo_id") REFERENCES "reference_photos" ("id") DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE "class_photos" ADD FOREIGN KEY ("session_id") REFERENCES "sessions" ("id") DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE "attendance" ADD FOREIGN KEY ("session_id") REFERENCES "sessions" ("id") DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE "attendance" ADD FOREIGN KEY ("student_id") REFERENCES "students" ("id") DEFERRABLE INITIALLY IMMEDIATE;

ALTER TABLE "attendance"
  ADD CONSTRAINT chk_attendance_status CHECK (status IN ('P', 'A'));

ALTER TABLE "attendance"
  ADD CONSTRAINT chk_attendance_confidence CHECK (confidence BETWEEN 0 AND 1);