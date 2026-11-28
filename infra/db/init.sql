-- Initialisation de la base locale (T10, Sprint 02)
-- Exécuté automatiquement par l'image PostgreSQL au PREMIER démarrage
-- (volume pg-data vide). Pour le relancer : docs/env-local.md, « Repartir de zéro ».

-- pgvector : stockage et recherche des embeddings de visages
CREATE EXTENSION IF NOT EXISTS vector;

-- Un schéma par microservice (frontières définies en T04)
CREATE SCHEMA IF NOT EXISTS auth;
CREATE SCHEMA IF NOT EXISTS students;
CREATE SCHEMA IF NOT EXISTS faces;
CREATE SCHEMA IF NOT EXISTS attendance;
CREATE SCHEMA IF NOT EXISTS notification;

-- Les tables viennent de B : schéma T02 (docs/database/), puis scripts
-- et migrations en T12 (Sprint 03). Les rôles PostgreSQL dédiés par
-- service (ex. seul « faces » lit les embeddings) arrivent en T43.
