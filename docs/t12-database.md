# T12 – Scripts de base de données (Sprint 03)

Responsable : B (Backend & Data Lead).
Basé sur l'ERD T02 (Wassima, `docs/database/`) et l'environnement local T10 (Aicha, `docker-compose.dev.yml`).

## Ce qui est livré

| Fichier | Rôle |
|---|---|
| `infra/db/init.sql` (T10) | Active pgvector et crée les 5 schémas au premier démarrage du conteneur |
| `infra/db/migrations/V1__schema.sql` | Les 18 tables, clés étrangères, contraintes `CHECK`, index et index HNSW |
| `infra/db/seed/R__donnees_test.sql` | Données de test (environnement local uniquement) |
| `docker-compose.dev.yml` (service `flyway`) | Exécute les migrations puis les données de test, et s'arrête |

## Créer la base en une commande

```bash
cp .env.example .env      # une seule fois, puis définir POSTGRES_PASSWORD
docker compose -f docker-compose.dev.yml up -d flyway
```

`flyway` dépend de `postgres` : Docker démarre PostgreSQL, attend qu'il soit prêt, puis Flyway applique les scripts.

Vérifier :

```bash
docker compose -f docker-compose.dev.yml logs flyway | tail -2
docker exec attendance-postgres psql -U attendance -d attendance -c '\dt (students|faces|attendance|auth).*'
docker exec attendance-postgres psql -U attendance -d attendance -c 'SELECT count(*) FROM students.students;'
```

Résultat attendu : `Successfully applied 2 migrations`, 18 tables, 30 étudiants.

> Si vous aviez déjà lancé l'ancienne version de V1 (identifiants numériques), repartez de zéro avec `down -v` (section suivante) : Flyway refuse une migration déjà appliquée qui a changé.

Repartir de zéro (efface les données locales) :

```bash
docker compose -f docker-compose.dev.yml down -v
docker compose -f docker-compose.dev.yml up -d flyway
```

## Répartition des tables par schéma (un schéma par microservice)

| Schéma | Tables |
|---|---|
| `students` | `students`, `modules`, `enrollments`, `official_lists` |
| `faces` | `reference_photos`, `consents`, `embeddings`, `recognition_jobs`, `processed_events` |
| `attendance` | `sessions`, `session_roster`, `class_photos`, `attendance`, `processed_events` |
| `auth` | `refresh_tokens`, `audit_log` |
| `notification` | `notifications`, `processed_events` |
| `public` | `flyway_schema_history` (table interne de Flyway) |

## Différences avec l'ERD T02

- Tables rangées dans les 5 schémas des microservices (T04 / T10) au lieu de `public`.
- `embeddings.vector` : `vector(512)` remplacé par `vector(128)`, la taille des vecteurs SFace retenus en T08.
- Index ajoutés sur les clés étrangères, et index HNSW (`vector_cosine_ops`) pour la recherche du visage le plus proche.
- `ON DELETE CASCADE` sur les données biométriques (`reference_photos`, `consents`, `embeddings`) : supprimer un étudiant supprime ses données de visage (RGPD).
- Contraintes ajoutées : format `academic_year` (`2026-2027`), checksum SHA-256 en hexadécimal, `end_time > start_time`, `corrected_by` et `corrected_at` remplis ensemble.
- `timestamptz` au lieu de `timestamp` (heure avec fuseau).

## Alignement avec T04 (API) et T09 (Kafka)

- **Identifiants en UUID** (`gen_random_uuid()`) au lieu de `serial` : les API T04 et les messages Kafka T09 transportent des UUID (`student_id`, `session_id`, `photo_id`). `audit_log.id` reste un `bigserial` (jamais exposé).
- **Tables ajoutées** :
  - `attendance.session_roster` : copie de la liste officielle et des inscrits à la création de la séance (seul appel REST entre services, T04) ;
  - `faces.recognition_jobs` : une ligne par photo analysée (`GET /jobs` de face-recognition) ;
  - `notification.notifications` : historique des e-mails, adresse masquée (`GET /notifications`) ;
  - `auth.refresh_tokens` : jetons de rafraîchissement, stockés sous forme de hash SHA-256 ;
  - `processed_events` dans `faces`, `attendance` et `notification` : `event_id` déjà traités, pour ignorer les doublons Kafka (T09, T39).
- **Statuts** : `sessions.status` (OPEN, PROCESSING, READY, FAILED) et `class_photos.status` (UPLOADED, STORED, RECOGNIZED, FAILED), comme dans T04.
- **Colonnes ajoutées** : `sessions.teacher_email` (nécessaire à `attendance.generated`), `official_list_version`, `created_at` ; `class_photos.content_type`, `size_bytes` (8 Mo max), `delete_at`, `faces_detected`, `uploaded_by` ; `attendance.source` (FACE ou MANUAL), `correction_reason`, `updated_at`.
- `class_photos.swift_object` est vide tant que la photo est `UPLOADED` ; il devient obligatoire à `STORED`.
- `attendance.confidence` accepte -1 à 1 : c'est l'échelle de la similarité cosinus.

## Pourquoi Flyway

- Les migrations sont de simples fichiers SQL, exécutés par un conteneur : aucun outil à installer.
- `V1__…` = migration **versionnée**, exécutée une seule fois. Une migration déjà appliquée ne se modifie jamais : un changement de structure = un nouveau fichier `V2__…`.
- `R__…` = migration **répétable**, relancée quand son contenu change. Elle est écrite pour ne pas créer de doublons (`ON CONFLICT DO NOTHING`).
- Flyway garde son historique dans `public.flyway_schema_history` (`FLYWAY_DEFAULT_SCHEMA=public`), en dehors des schémas des services.

## Données de test

- 30 faux étudiants : CNE `TEST000001` à `TEST000030`, e-mails en `@exemple.test` (domaine réservé, aucun envoi réel). Aucune donnée réelle (RGPD).
- 1 module : `CLOUD-S5` – Architecture des services cloud.
- 30 inscriptions (année `2026-2027`) et une liste officielle de 30 étudiants.
- Les données de test sont dans un dossier séparé (`infra/db/seed/`). Sur Kubernetes, on lira seulement les migrations : `FLYWAY_LOCATIONS=filesystem:/flyway/migrations`.

## Tests réalisés

| Test | Résultat |
|---|---|
| `V1__schema.sql` dans une base jetable | 11 tables, 13 index, aucune erreur |
| Données de test lancées 2 fois | 1re fois : 1 / 30 / 30 / 30 lignes ; 2e fois : `INSERT 0 0` partout (pas de doublon) |
| `up -d flyway` | `Successfully applied 2 migrations`, comptage `30 / 1 / 30 / 30` |
| Relance de Flyway | `Schema is up to date. No migration necessary.` |
| Version UUID (alignement T04/T09), base jetable | 18 tables, `id` de type `uuid`, données de test 2 fois sans doublon (30 / 30 / 30) |
| Scénario complet (séance → liste → photo → reconnaissance → présence → notification) | 15 tests OK : les cas interdits sont refusés (photo `STORED` sans objet Swift, photo de 9 Mo, job `FAILED` sans `error_code`, correction sans auteur, statut inconnu, `event_id` en double) |
| `down -v` puis `up -d flyway` | Même résultat : la base est reproductible |

## Limites et suite

- Clés étrangères entre schémas : acceptable avec une base partagée par les services. Une base par service reste possible plus tard.
- Rôles PostgreSQL dédiés par service (ex. seul `faces` lit les embeddings) : T43.
- Sur la VM DevStack, lancer seulement `postgres` et `flyway` : le Swift du docker-compose utilise le port 8080, comme le Swift de DevStack.
- ABAC prévu : `attendance.sessions.teacher_id` (ID Keystone) est indexé, pour limiter chaque enseignant à ses séances.
- La taille `vector(128)` dépend du modèle SFace : changer de modèle demandera une nouvelle migration.

## Rôles PostgreSQL par service (T04, T43)

Chaque service se connecte avec son propre rôle, qui n'a des droits que sur ses tables.
Le mot de passe n'est jamais dans Git : Flyway remplace `${…_password}` par une variable
d'environnement (`.env` en local, Secret Kubernetes sur le cluster).

| Migration | Rôle | Droits | Mot de passe |
| --- | --- | --- | --- |
| `V3__role_storage_worker.sql` | `storage_worker` (T21) | `SELECT` sessions, session_roster ; `SELECT, INSERT, UPDATE` class_photos ; `SELECT, INSERT` processed_events (schéma `attendance`) | `FLYWAY_PLACEHOLDERS_STORAGE_WORKER_PASSWORD` (dans `docker-compose.dev.yml` : `STORAGE_WORKER_DB_PASSWORD` du `.env`) |
| `V5__role_face_recognition.sql` | `face_recognition` (T28/T30) | `SELECT` embeddings, consents ; `SELECT, INSERT, UPDATE` recognition_jobs ; `SELECT, INSERT` processed_events (schéma `faces`) | `FLYWAY_PLACEHOLDERS_FACE_RECOGNITION_PASSWORD` (dans `docker-compose.dev.yml` : `FACE_RECOGNITION_DB_PASSWORD` du `.env`) |
| `V8__role_reference_janitor.sql` | `reference_janitor` (T31, CronJob `reference-janitor`) | `SELECT (swift_container, swift_object)` sur reference_photos seulement (droit par colonne) | `FLYWAY_PLACEHOLDERS_REFERENCE_JANITOR_PASSWORD` (dans `docker-compose.dev.yml` : `REFERENCE_JANITOR_DB_PASSWORD` du `.env` ; sur le cluster : `REFERENCE_JANITOR_PASSWORD` de `postgres.env`) |
| `V9__role_embedding_sync.sql` | `embedding_sync` (T18, `scripts/sync_reference_embeddings.py`) | `SELECT` reference_photos, consents ; `SELECT, INSERT, DELETE` embeddings (schéma `faces`) | `FLYWAY_PLACEHOLDERS_EMBEDDING_SYNC_PASSWORD` (dans `docker-compose.dev.yml` : `EMBEDDING_SYNC_DB_PASSWORD` du `.env` ; sur le cluster : `EMBEDDING_SYNC_PASSWORD` de `postgres.env`) |

Les rôles des autres services seront ajoutés de la même façon (T43).
