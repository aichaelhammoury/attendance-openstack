-- V8 : rôle PostgreSQL du nettoyage des photos de référence (T31, A)
--
-- Quand un étudiant est supprimé (ON DELETE CASCADE) ou que ses portraits sont retirés, les lignes de
-- faces.reference_photos disparaissent, mais pas les objets dans Swift (conteneur reference-photos).
-- Le CronJob reference-janitor compare les objets Swift à cette table et supprime les orphelins.
--
-- Moindre privilège : le rôle lit SEULEMENT le conteneur et le nom d'objet (droit par colonne).
-- Aucun accès aux étudiants, aux consentements, aux embeddings ni à student_id.
--
-- Le mot de passe ne figure PAS ici : Flyway remplace ${reference_janitor_password} par la variable
-- FLYWAY_PLACEHOLDERS_REFERENCE_JANITOR_PASSWORD (fichier .env en local, Secret postgres-secrets sur le cluster).

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'reference_janitor') THEN
    CREATE ROLE reference_janitor LOGIN;
  END IF;
END
$$;

ALTER ROLE reference_janitor WITH LOGIN PASSWORD '${reference_janitor_password}';

GRANT USAGE ON SCHEMA faces TO reference_janitor;
GRANT SELECT (swift_container, swift_object) ON faces.reference_photos TO reference_janitor;
