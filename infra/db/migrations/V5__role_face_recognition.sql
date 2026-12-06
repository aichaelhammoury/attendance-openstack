-- V5 : rôle PostgreSQL du service de reconnaissance (T28 de C, déployé par T30), demandé par A
--
-- Même principe que V3 (storage_worker) : un rôle par service, au moindre privilège (T04, T43).
-- Le service de reconnaissance :
--   - lit les embeddings de référence et les consentements (on ne compare que les étudiants consentants) ;
--   - suit chaque photo analysée dans faces.recognition_jobs ;
--   - note les événements Kafka déjà traités (consommateur idempotent).
-- Il ne lit aucune donnée d'identité (nom, CNE, e-mail) : seulement des UUID et des vecteurs.
--
-- Le mot de passe ne figure PAS ici : Flyway remplace ${face_recognition_password} par la variable
-- FLYWAY_PLACEHOLDERS_FACE_RECOGNITION_PASSWORD (fichier .env en local, Secret postgres-secrets sur le cluster).

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'face_recognition') THEN
    CREATE ROLE face_recognition LOGIN;
  END IF;
END
$$;

ALTER ROLE face_recognition WITH LOGIN PASSWORD '${face_recognition_password}';

GRANT USAGE ON SCHEMA faces TO face_recognition;
GRANT SELECT ON faces.embeddings, faces.consents TO face_recognition;
GRANT SELECT, INSERT, UPDATE ON faces.recognition_jobs TO face_recognition;
GRANT SELECT, INSERT ON faces.processed_events TO face_recognition;
