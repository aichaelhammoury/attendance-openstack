# T12 – Scripts de base de données (Sprint 03)

Responsable : B (Backend & Data Lead).
Basé sur l'ERD T02 (Wassima, `docs/database/`) et l'environnement local T10 (Aicha, `docker-compose.dev.yml`).

## Ce qui est livré

| Fichier | Rôle |
|---|---|
| `infra/db/init.sql` (T10) | Active pgvector et crée les 5 schémas au premier démarrage du conteneur |
| `infra/db/migrations/V1__schema.sql` | Les 11 tables, clés étrangères, contraintes `CHECK`, index et index HNSW |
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

Résultat attendu : `Successfully applied 2 migrations`, 11 tables, 30 étudiants.

Repartir de zéro (efface les données locales) :

```bash
docker compose -f docker-compose.dev.yml down -v
docker compose -f docker-compose.dev.yml up -d flyway
```

## Répartition des tables par schéma (un schéma par microservice)

| Schéma | Tables |
|---|---|
| `students` | `students`, `modules`, `enrollments`, `official_lists` |
| `faces` | `reference_photos`, `consents`, `embeddings` |
| `attendance` | `sessions`, `class_photos`, `attendance` |
| `auth` | `audit_log` |
| `notification` | (vide pour l'instant) |
| `public` | `flyway_schema_history` (table interne de Flyway) |

## Différences avec l'ERD T02

- Tables rangées dans les 5 schémas des microservices (T04 / T10) au lieu de `public`.
- `embeddings.vector` : `vector(512)` remplacé par `vector(128)`, la taille des vecteurs SFace retenus en T08.
- Index ajoutés sur les clés étrangères, et index HNSW (`vector_cosine_ops`) pour la recherche du visage le plus proche.
- `ON DELETE CASCADE` sur les données biométriques (`reference_photos`, `consents`, `embeddings`) : supprimer un étudiant supprime ses données de visage (RGPD).
- Contraintes ajoutées : format `academic_year` (`2026-2027`), checksum SHA-256 en hexadécimal, `end_time > start_time`, `corrected_by` et `corrected_at` remplis ensemble.
- `timestamptz` au lieu de `timestamp` (heure avec fuseau).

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
| `down -v` puis `up -d flyway` | Même résultat : la base est reproductible |

## Limites et suite

- Clés étrangères entre schémas : acceptable avec une base partagée par les services. Une base par service reste possible plus tard.
- Rôles PostgreSQL dédiés par service (ex. seul `faces` lit les embeddings) : T43.
- Sur la VM DevStack, lancer seulement `postgres` et `flyway` : le Swift du docker-compose utilise le port 8080, comme le Swift de DevStack.
- ABAC prévu : `attendance.sessions.teacher_id` (ID Keystone) est indexé, pour limiter chaque enseignant à ses séances.
- La taille `vector(128)` dépend du modèle SFace : changer de modèle demandera une nouvelle migration.

## T12 – Scripts de base de données
- Date : 2026-11-28
- Outil : Claude
- Prompt : « Guide-moi étape par étape pour la tâche T12 (rôle B) : transformer l'ERD T02 en migrations Flyway (tables rangées dans les 5 schémas de T10, clés, index, pgvector), écrire des données de test (30 étudiants, 1 module, inscriptions, une liste officielle) et vérifier que la base se crée en une commande avec le docker-compose local. »
- Utilisation : migration V1__schema.sql, données de test R__donnees_test.sql, service Flyway dans docker-compose.dev.yml, documentation t12-database.md.
