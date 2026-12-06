# T24 – Upload de photo (Sprint 05)

Responsable : D (Events & Frontend Lead).
Contrat : `docs/T04-microservices/openapi/attendance-service.yaml` (tag Upload), événement `docs/events/photo.uploaded.schema.json` (T09).

## Ce qui est livré

| Élément | Fichier |
| --- | --- |
| Page d'upload : appareil photo du téléphone ou fichier, aperçu, compression, état de chaque photo | `services/web/src/pages/UploadPage.tsx` |
| Compression avant l'envoi (2560 px max, JPEG, 8 Mo max) | `services/web/src/upload/compress.ts` |
| Lien « Envoyer une photo » sur les séances ouvertes ou en traitement | `services/web/src/pages/SessionsPage.tsx` |
| API d'upload `POST /api/attendance/sessions/{id}/photos` (202) et `GET` (état des photos) | `services/attendance-service/app/main.py` |
| Contrôle du fichier : type lu dans les octets, taille, empreinte SHA-256 | `services/attendance-service/app/photos.py` |
| Publication de `photo.uploaded` (image en valeur, métadonnées en en-têtes) | `services/attendance-service/app/events.py` |
| Ligne `class_photos` en `UPLOADED` et limite de 5 photos | `services/attendance-service/app/repository.py` |
| Vérification du JWT RS256 (copie du `guard.py` de T17, comme prévu par Salma) | `services/attendance-service/app/guard.py`, `problems.py` |
| Tests unitaires (28) et test de bout en bout (PostgreSQL + Kafka réels) | `services/attendance-service/tests/`, `scripts/e2e_upload.py` |
| Tests de l'interface (8 nouveaux, 16 au total) | `services/web/src/app.test.tsx` |

## Parcours

```
Téléphone de l'enseignant
  │  <input type="file" accept="image/jpeg,image/png" capture="environment">
  │  compression (> 2 Mo : 2560 px, JPEG 85 %)
  ▼
POST /api/attendance/sessions/{id}/photos      (multipart, Bearer JWT, Idempotency-Key)
  │  1. JWT RS256 valide, rôle teacher, séance à lui           401 / 403 / 404
  │  2. séance pas encore traitée (OPEN ou PROCESSING)          409
  │  3. fichier non vide, ≤ 8 Mo, JPEG ou PNG (octets lus)      400 / 413 / 415
  │  4. transaction : verrou de la séance, < 5 photos           409
  │     INSERT class_photos (UPLOADED, taille, sha256)
  │     produce photo.uploaded (acks=all, idempotent) ; si Kafka échoue → ROLLBACK   503
  ▼
202 + ClassPhoto (status UPLOADED)
  │
  ▼  storage-worker (T21) : Swift, puis UPDATE de la même ligne en STORED (même photo_id)
L'interface redemande GET …/photos toutes les 3 s tant qu'une photo est UPLOADED ou STORED :
« Envoyée, traitement en cours… » → « Enregistrée, reconnaissance en attente… » → « Analysée »
```

## Choix

| Choix | Pourquoi |
| --- | --- |
| Type lu dans les premiers octets (signature JPEG `FF D8 FF`, PNG `89 50 4E 47…`) | Le nom du fichier et le `Content-Type` du navigateur se falsifient facilement |
| Lecture par morceaux de 64 Ko, arrêt dès 8 Mo + 1 octet | Un fichier énorme ne remplit pas la mémoire du pod |
| La ligne `UPLOADED` et le message Kafka dans la même transaction | Si Kafka refuse, rien n'est enregistré (pas de photo « fantôme ») ; si la base échoue après Kafka, le storage-worker crée la ligne lui-même (`INSERT … ON CONFLICT`) |
| `SELECT … FOR UPDATE` sur la séance | Deux envois simultanés ne dépassent pas la limite de 5 photos |
| `photo_id` dérivé de l'`Idempotency-Key` (UUID v5) | Si le réseau coupe et que l'enseignant renvoie, c'est la même photo : 202 avec la photo existante, pas de second message Kafka |
| Producteur `acks=all`, idempotent, sans compression | Le 202 n'est renvoyé qu'une fois le message écrit ; JPEG et PNG sont déjà compressés |
| Clé du message = `session_id` | Toutes les photos d'une séance vont dans la même partition (ordre conservé) |
| Deux boutons : « Prendre une photo » (`capture`) et « Choisir un fichier » | `capture` ouvre directement l'appareil photo, mais empêche de choisir une photo déjà prise |
| Compression seulement au-delà de 2 Mo, côté navigateur | Moins de données sur le réseau mobile ; 2560 px suffisent pour les visages du fond de la salle (T23) |
| Même `Idempotency-Key` gardée tant que la photo n'est pas acceptée | « Réessayer » après une erreur 503 ne crée pas de doublon |
| `/health/ready` vérifie PostgreSQL et Kafka (503 sinon) | La probe readiness de T25 retire le pod du trafic si une dépendance tombe |

**Écart avec T04, à valider :** une photo envoyée pour une séance déjà traitée (`READY` ou `FAILED`) est refusée avec 409. Le contrat ne prévoyait le 409 que pour la limite de 5 photos. Un admin peut consulter les photos (`GET`) mais pas en envoyer.

## Configuration (variables d'environnement, pour T25)

| Variable | Exemple | Secret ? |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql://attendance:***@postgres:5432/attendance` | oui (mot de passe) |
| `KAFKA_BOOTSTRAP` | `attendance-kafka-bootstrap.kafka.svc:9092` | non |
| `JWKS_URL` | `http://auth-service:8000/api/auth/.well-known/jwks.json` | non |
| `JWT_ISSUER` | `attendance-auth-service` | non |
| `MAX_PHOTO_BYTES`, `MAX_PHOTOS_PER_SESSION`, `KAFKA_TIMEOUT_S` | `8388608`, `5`, `10` | non |

## Lancer les tests

```bash
# Unitaires (faux PostgreSQL et faux Kafka, vrais JWT RS256)
cd services/attendance-service
pip install -r requirements-dev.txt
pytest -q

# Bout en bout (vrais PostgreSQL et Kafka du docker-compose)
docker compose -f docker-compose.dev.yml up -d postgres kafka kafka-init flyway
DATABASE_URL=postgresql://attendance:<mot de passe du .env>@localhost:5432/attendance \
KAFKA_BOOTSTRAP=localhost:9092 python scripts/e2e_upload.py

# Interface (API simulée : prof.demo / demo, séance du 15/12 du module CLOUD-S5)
cd services/web && npm test && npm run dev
```

## Résultats

- `pytest` : **28 OK** (type, taille, jeton absent/expiré/mauvaise clé, autre enseignant, admin, séance inconnue ou terminée, limite de 5, Idempotency-Key, Kafka indisponible sans ligne orpheline, en-têtes validés contre le schéma T09).
- `npm test` : **16 OK** (8 de T19 + 8 de T24).
- `scripts/e2e_upload.py` (04/12/2026, PostgreSQL 17 + Kafka 4.2.2 du docker-compose) : **11 OK sur 11**. Une photo de 8 Mo donne 202 et une ligne `class_photos` en `UPLOADED` (taille, sha256, enseignant). Le message `photo.uploaded` est relu dans Kafka : clé = `session_id`, image identique (même sha256), en-têtes cohérents. Avec la même `Idempotency-Key`, on obtient le même id et un seul message. La limite de 5 photos est respectée sur la vraie base. Le module et la séance de test sont supprimés à la fin.
  Sous Windows, lancer avec `PYTHONIOENCODING=utf-8` (accents dans la sortie).

## Reste pour la revue de sprint

- Le test depuis un vrai téléphone passe par l'ingress (T26, Sprint 06) ou par `npm run dev -- --host` sur le même Wi-Fi.
- Le déploiement sur Kubernetes (Deployment, Secret, probes) est la tâche T25 de E.
