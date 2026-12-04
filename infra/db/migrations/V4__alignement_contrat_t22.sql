-- V4 : aligner les tables de student-service sur le contrat T04 (T22, Sprint 05)
--
-- Contrat : docs/T04-microservices/openapi/student-service.yaml (utilisé aussi par l'UI T19).
-- Règle Flyway (T12) : V1 n'est jamais modifiée ; chaque changement est une nouvelle version.
-- Les données existantes sont gardées (colonnes ajoutées ou renommées, jamais supprimées).

-- ============ students : filière et niveau ============
-- Facultatifs en base : un étudiant créé par l'import CSV (cne;nom;prenom;email) ne les a pas.
ALTER TABLE students.students
  ADD COLUMN filiere varchar(30),
  ADD COLUMN niveau  varchar(30),
  ALTER COLUMN first_name TYPE varchar(60),
  ALTER COLUMN last_name  TYPE varchar(60),
  ADD CONSTRAINT chk_students_cne CHECK (cne ~ '^[A-Z0-9]{10}$');

-- La copie des étudiants dans chaque séance (session_roster) doit accepter les mêmes longueurs
ALTER TABLE attendance.session_roster
  ALTER COLUMN first_name TYPE varchar(60),
  ALTER COLUMN last_name  TYPE varchar(60);

-- ============ modules : nom, enseignant, année ============
ALTER TABLE students.modules RENAME COLUMN title TO name;
ALTER TABLE students.modules
  ADD COLUMN teacher_id    varchar(64),   -- ID utilisateur Keystone de l'enseignant
  ADD COLUMN academic_year varchar(9);

-- Les modules déjà présents reçoivent des valeurs par défaut, puis les colonnes deviennent obligatoires
UPDATE students.modules SET teacher_id = 'non-assigne' WHERE teacher_id IS NULL;
UPDATE students.modules SET academic_year = '2026-2027' WHERE academic_year IS NULL;
ALTER TABLE students.modules
  ALTER COLUMN teacher_id SET NOT NULL,
  ALTER COLUMN academic_year SET NOT NULL,
  ADD CONSTRAINT chk_modules_academic_year CHECK (academic_year ~ '^[0-9]{4}-[0-9]{4}$');

-- Un même code peut revenir chaque année : unicité sur (code, année)
ALTER TABLE students.modules DROP CONSTRAINT modules_code_key;
ALTER TABLE students.modules ADD CONSTRAINT modules_code_year_key UNIQUE (code, academic_year);

-- ABAC : un enseignant ne voit que ses modules (WHERE teacher_id = sub du JWT)
CREATE INDEX ON students.modules (teacher_id);

-- ============ listes officielles : des versions ============
-- Chaque import du CSV crée une nouvelle version ; les anciennes sont gardées (contrat T04).
CREATE TABLE students.official_list_versions (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  module_id      uuid NOT NULL REFERENCES students.modules (id),
  version        int  NOT NULL CHECK (version > 0),
  academic_year  varchar(9) NOT NULL CHECK (academic_year ~ '^[0-9]{4}-[0-9]{4}$'),
  source         varchar(255),               -- nom du fichier CSV
  imported_by    varchar(64),                -- ID Keystone de l'admin
  imported_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (module_id, version)
);

-- Les lignes existantes deviennent la version 1 de leur module
INSERT INTO students.official_list_versions (module_id, version, academic_year, source, imported_at)
SELECT module_id, 1, academic_year, max(source), min(imported_at)
FROM students.official_lists
GROUP BY module_id, academic_year;

ALTER TABLE students.official_lists
  ADD COLUMN list_id uuid REFERENCES students.official_list_versions (id) ON DELETE CASCADE;
UPDATE students.official_lists ol
SET list_id = v.id
FROM students.official_list_versions v
WHERE v.module_id = ol.module_id AND v.academic_year = ol.academic_year AND v.version = 1;
ALTER TABLE students.official_lists ALTER COLUMN list_id SET NOT NULL;

-- Un étudiant apparaît une fois par version (et non plus une fois pour toutes)
ALTER TABLE students.official_lists DROP CONSTRAINT official_lists_module_id_student_id_academic_year_key;
ALTER TABLE students.official_lists ADD CONSTRAINT official_lists_list_student_key UNIQUE (list_id, student_id);

-- ============ consentements ============
ALTER TABLE faces.consents RENAME COLUMN consented_at TO recorded_at;
ALTER TABLE faces.consents RENAME COLUMN revoked_at TO withdrawn_at;
ALTER TABLE faces.consents
  ADD COLUMN signed_at   date,          -- date de signature du formulaire papier
  ADD COLUMN recorded_by varchar(64);   -- ID Keystone de l'admin qui l'a saisi
UPDATE faces.consents SET signed_at = recorded_at::date WHERE signed_at IS NULL;
ALTER TABLE faces.consents ALTER COLUMN signed_at SET NOT NULL;

-- ============ photos de référence ============
-- Le checksum reste un SHA-256 (plus sûr que le MD5/ETag de Swift) : contrat T04 à mettre à jour.
ALTER TABLE faces.reference_photos
  ADD COLUMN content_type varchar(20) NOT NULL DEFAULT 'image/jpeg'
    CHECK (content_type IN ('image/jpeg', 'image/png')),
  ADD COLUMN size_bytes   int CHECK (size_bytes BETWEEN 1 AND 8388608);

COMMENT ON COLUMN students.modules.teacher_id IS 'ID utilisateur Keystone de l''enseignant (ABAC)';
COMMENT ON TABLE students.official_list_versions IS 'Une ligne par import du CSV de l''administration';
