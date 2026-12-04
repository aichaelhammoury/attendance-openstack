-- V3 : rôle PostgreSQL du storage-worker (T21), demandé par A
--
-- T04 prévoit un rôle PostgreSQL par service, avec des droits sur ses propres tables seulement
-- (moindre privilège ; les autres rôles arriveront avec T43).
-- Le storage-worker lit la séance et la liste des étudiants, écrit les photos de classe et
-- note les événements Kafka déjà traités (consommateur idempotent).
--
-- Le mot de passe ne figure PAS ici : Flyway remplace ${storage_worker_password} par la variable
-- d'environnement FLYWAY_PLACEHOLDERS_STORAGE_WORKER_PASSWORD (fichier .env en local,
-- Secret Kubernetes sur le cluster).

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'storage_worker') THEN
    CREATE ROLE storage_worker LOGIN;
  END IF;
END
$$;

ALTER ROLE storage_worker WITH LOGIN PASSWORD '${storage_worker_password}';

GRANT USAGE ON SCHEMA attendance TO storage_worker;
GRANT SELECT ON attendance.sessions, attendance.session_roster TO storage_worker;
GRANT SELECT, INSERT, UPDATE ON attendance.class_photos TO storage_worker;
GRANT SELECT, INSERT ON attendance.processed_events TO storage_worker;
