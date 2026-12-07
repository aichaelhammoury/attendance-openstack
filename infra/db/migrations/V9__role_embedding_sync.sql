-- V9 : rôle PostgreSQL de la synchronisation des embeddings de référence (T18 de C), demandé par A
--
-- Même principe que V3 et V5 : un rôle par programme, au moindre privilège (T04, T43).
-- (V8 est réservée au rôle reference_janitor de A, T31.)
-- scripts/sync_reference_embeddings.py :
--   - lit les photos de référence et les consentements (on ne calcule un vecteur que pour un étudiant consentant) ;
--   - remplace le vecteur moyen d'un étudiant dans faces.embeddings (DELETE puis INSERT, jamais d'UPDATE).
-- Il ne lit aucune donnée d'identité (nom, CNE, e-mail) : seulement des UUID, des noms d'objets Swift et des vecteurs.
--
-- Le mot de passe ne figure PAS ici : Flyway remplace ${embedding_sync_password} par la variable
-- FLYWAY_PLACEHOLDERS_EMBEDDING_SYNC_PASSWORD (fichier .env en local, Secret postgres-secrets sur le cluster).

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'embedding_sync') THEN
    CREATE ROLE embedding_sync LOGIN;
  END IF;
END
$$;

ALTER ROLE embedding_sync WITH LOGIN PASSWORD '${embedding_sync_password}';

GRANT USAGE ON SCHEMA faces TO embedding_sync;
GRANT SELECT ON faces.reference_photos, faces.consents TO embedding_sync;
GRANT SELECT, INSERT, DELETE ON faces.embeddings TO embedding_sync;
