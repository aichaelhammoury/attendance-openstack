-- T25 : rôle applicatif utilisé par auth et students.
-- Le storage worker a son propre rôle limité à 4 tables (storage_worker, migration V3 de B).
-- Callback Flyway exécuté après CHAQUE migrate : rejoue les droits sur les nouvelles tables.
-- attendance_app lit et écrit les données mais ne peut ni créer ni supprimer de table
-- (seul le propriétaire « attendance », via Flyway, modifie la structure).
-- Les rôles séparés par service (ex. seul « faces » lit les embeddings) arrivent en T43.

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'attendance_app') THEN
    CREATE ROLE attendance_app LOGIN;
  END IF;
END
$$;

-- Mot de passe tiré du Secret postgres-secrets (APP_PASSWORD), jamais écrit dans Git
ALTER ROLE attendance_app WITH LOGIN PASSWORD '${app_password}';

GRANT CONNECT ON DATABASE ${flyway:database} TO attendance_app;
GRANT USAGE ON SCHEMA auth, students, faces, attendance, notification TO attendance_app;
GRANT SELECT, INSERT, UPDATE, DELETE
  ON ALL TABLES IN SCHEMA auth, students, faces, attendance, notification TO attendance_app;
GRANT USAGE, SELECT
  ON ALL SEQUENCES IN SCHEMA auth, students, faces, attendance, notification TO attendance_app;
