ALTER TABLE students.students ADD COLUMN filiere varchar(100);
ALTER TABLE students.modules ADD COLUMN teacher_id varchar(64);
ALTER TABLE students.modules ADD COLUMN academic_year varchar(9)
    CHECK (academic_year ~ '^[0-9]{4}-[0-9]{4}$');

CREATE TABLE students.official_list_imports (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    module_id uuid NOT NULL REFERENCES students.modules (id),
    academic_year varchar(9) NOT NULL,
    version integer NOT NULL,
    filename text NOT NULL,
    csv_content bytea NOT NULL,
    imported_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (module_id, academic_year, version)
);

CREATE TABLE faces.reference_photo_outbox (
    photo_id uuid PRIMARY KEY REFERENCES faces.reference_photos (id) ON DELETE CASCADE,
    payload jsonb NOT NULL,
    published_at timestamptz
);


ALTER TABLE faces.consents ADD COLUMN recorded_by varchar(64);
ALTER TABLE faces.consents ADD COLUMN recorded_at timestamptz NOT NULL DEFAULT now();
