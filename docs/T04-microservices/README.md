# T04 — Microservices et APIs

Le système est découpé en 5 services, plus un storage worker rattaché au domaine présences (T21). Chaque service possède ses propres tables et n'écrit jamais dans celles d'un autre. Les appels où l'utilisateur attend une réponse passent par REST ; tout le reste passe par Kafka.

Les contrats suivent le guide des sprints : rôles Keystone `teacher` / `admin` (T07), topics de T09, endpoints cités dans T22, T27, T32 et T42. Les JSON sont en snake_case, comme l'exemple de T09.

| Fichier | Contenu |
| --- | --- |
| `openapi/auth-service.yaml` | Connexion via Keystone, JWT, clés publiques |
| `openapi/student-service.yaml` | Étudiants, consentements, photos de référence, modules, inscriptions, listes officielles, effacement RGPD |
| `openapi/face-recognition-service.yaml` | État du modèle, des traitements et des embeddings |
| `openapi/attendance-service.yaml` | Séances, upload, IDs reconnus, liste P/A, corrections, export |
| `openapi/notification-service.yaml` | Historique des e-mails, relance |
| `asyncapi/events.yaml` | Les 7 topics Kafka et le schéma JSON de chaque événement (sert aussi pour T09) |

---

## 1. Frontières des services

| Service | Responsable (guide) | Rôle | Tables PostgreSQL | Swift |
| --- | --- | --- | --- | --- |
| **auth-service** | B (T17) | Connexion via Keystone, émission du JWT, liste des utilisateurs | `refresh_tokens` | — |
| **student-service** | B (T22, T42) | Étudiants, modules, inscriptions, import de la liste officielle, consentements, photos de référence, effacement RGPD | `students`, `modules`, `enrollments`, `official_lists`, `consents`, `reference_photos` | écrit `reference-photos` |
| **face-recognition-service** | C (T18, T28) | Détection, embeddings, comparaison aux inscrits | `embeddings` (pgvector), `recognition_jobs` | lit `reference-photos` et `class-photos` |
| **attendance-service** | B + D (T24, T27, T32) | Séances, upload, comparaison P/A, corrections, export | `sessions`, `session_roster`, `attendance`, `audit_log` | — |
| ↳ **storage-worker** | A (T21) | Worker sans API : photo.uploaded → Swift → `class_photos` → photo.stored | `class_photos` | écrit `class-photos` |
| **notification-service** | D (T29) | E-mails déclenchés par Kafka | `notifications` | — |

Règles communes :

- **Une base PostgreSQL, un rôle PostgreSQL par service**, avec des droits sur ses propres tables seulement. Seul le rôle de face-recognition lit `embeddings` (T43).
- **Utilisateurs et rôles dans Keystone** (T07). auth-service ne stocke aucun mot de passe. Il vérifie les identifiants auprès de Keystone, puis renvoie un JWT signé. Les autres services valident ce JWT eux-mêmes avec la clé publique `/.well-known/jwks.json`, sans rappeler Keystone à chaque requête. Les comptes de service (`svc-storage`, `svc-recognition`, `svc-attendance`, `svc-students`) se connectent avec le même `POST /login`.
- **Photos dans Swift, jamais dans PostgreSQL** : la base garde le conteneur, le nom d'objet, la taille et le checksum.
- **Point d'entrée unique** (T26) : `/api/auth`, `/api/students`, `/api/faces`, `/api/attendance` et `/api/notifications`. `/api/upload` peut être un alias de `POST /api/attendance/sessions/{id}/photos`.
- Chaque service expose aussi `GET /health/live`, `GET /health/ready` (sondes de T25) et `GET /metrics` (T45).

### Flux complet

```
teacher ─REST─► attendance  POST /sessions          ─REST─► student : liste officielle + inscrits (copiés)
teacher ─REST─► attendance  POST /sessions/{id}/photos  (202)
attendance ──photo.uploaded (image)──► storage-worker ─► Swift class-photos (X-Delete-After) + class_photos
storage-worker ──photo.stored──► face-recognition (lit Swift, compare aux inscrits via pgvector)
face-recognition ──faces.recognized──► attendance (toutes les photos traitées → comparaison P/A)
attendance ──attendance.generated──► notification (e-mail « liste prête » à l'enseignant)
teacher ─REST─► attendance  GET /attendance, PATCH (correction), GET /export?format=csv|xlsx
```

---

## 2. Synchrone (REST) ou Kafka

La règle de décision :

- **REST** quand l'utilisateur attend la réponse et qu'elle arrive en moins d'une seconde.
- **Kafka** quand le traitement est long (stockage, reconnaissance), qu'il faut absorber un pic (rafale de photos, T39), ou qu'un service réagit à un fait sans que l'émetteur ait à le connaître.

### Appels synchrones

| Appelant | Appelé | Appel | Pourquoi |
| --- | --- | --- | --- |
| UI | auth | `POST /login`, `/refresh`, `/logout` | L'utilisateur attend son jeton |
| auth | Keystone | `POST /v3/auth/tokens` | Vérification du mot de passe |
| UI | student | CRUD, consentement, photo de référence, `POST /official-lists/import`, `DELETE /students/{id}/biometrics` | Formulaires de l'admin |
| UI | attendance | Séances, upload (202), `/recognized`, `/attendance`, corrections, export | Écrans de l'enseignant |
| **attendance** | **student** | `GET /modules/{id}/official-list` et `GET /modules/{id}/enrollments`, à la création d'une séance | **Seul appel entre services.** La séance ne peut pas exister sans ses listes. Si student-service ne répond pas, attendance renvoie 503. Les listes sont copiées dans `session_roster`, donc le reste du flux n'en dépend plus |
| UI | face-recognition, notification | Lecture d'état, relance | Consultation |
| Tous | auth | `GET /.well-known/jwks.json` (cache 1 h) | Clé publique pour vérifier les JWT |

### Topics Kafka

| Topic | Producteur → Consommateurs | Partitions | Clé | Pourquoi Kafka |
| --- | --- | --- | --- | --- |
| `photo.uploaded` | attendance → storage-worker | 3 | session_id | Découple la réception de la photo et son stockage dans Swift (exigé par l'énoncé) ; Swift lent ou en panne ne bloque pas l'enseignant |
| `photo.stored` | storage-worker → face-recognition | **6** | session_id | Traitement lourd ; absorbe les pics ; jusqu'à 5 pods en parallèle (T38) |
| `faces.recognized` | face-recognition → attendance | 3 | session_id | Renvoie le résultat sans que la reconnaissance connaisse attendance. Contient aussi les échecs (`status: FAILED`) |
| `attendance.generated` | attendance → notification | 3 | session_id | Prévenir l'enseignant sans le ralentir |
| `notification.send` | tous → notification | 3 | destinataire | Un seul point d'envoi d'e-mails (échec de reconnaissance, photo de référence rejetée, effacement RGPD) |
| `reference.photo.uploaded` *(ajout)* | student → face-recognition | 3 | student_id | « Relancer le calcul quand une nouvelle photo arrive » (T18, T22) sans bloquer l'admin |
| `biometrics.erased` *(ajout)* | student → face-recognition, attendance | 3 | student_id | Droit à l'effacement (T42) : chaque service efface ses propres données |

Points d'attention :

- **photo.uploaded transporte l'image.** C'est la seule donnée biométrique qui passe par Kafka. Le topic a donc une rétention courte (1 h) et des messages de 10 Mo maximum. Il faut donc régler `max.message.bytes` sur le topic, `message.max.bytes` sur le broker et `max.partition.fetch.bytes` côté consommateur. Les photos sont limitées à 8 Mo et l'UI les compresse avant l'envoi. Les autres topics ne contiennent que des ID et des références Swift.
- **Consommateurs idempotents** (T39) : chaque message porte un `event_id`. Un message déjà traité est ignoré.
- **Traces** : l'en-tête `traceparent` est propagé dans Kafka pour suivre une photo de bout en bout (T45).

---

## 3. Endpoints (résumé)

**auth** `/api/auth` : `POST /login` · `POST /refresh` · `POST /logout` · `GET /me` · `GET /users` · `GET /.well-known/jwks.json`

**student** `/api/students` : `GET|POST /students` · `GET|PATCH|DELETE /students/{id}` · `GET|POST|DELETE /students/{id}/consent` · `DELETE /students/{id}/biometrics` · `GET|POST /students/{id}/photos` · `DELETE /students/{id}/photos/{photo_id}` · `GET|POST /modules` · `GET|PATCH|DELETE /modules/{id}` · `GET|POST /modules/{id}/enrollments` · `DELETE /modules/{id}/enrollments/{student_id}` · `GET /modules/{id}/official-list` · `POST /official-lists/import`

**face-recognition** `/api/faces` : `GET /models/current` · `GET /jobs` · `GET /jobs/{id}` · `GET /students/{id}/enrollment` · `POST /students/{id}/enrollment/rebuild`

**attendance** `/api/attendance` : `GET|POST /sessions` · `GET|DELETE /sessions/{id}` · `GET|POST /sessions/{id}/photos` · `GET /sessions/{id}/recognized` · `GET /sessions/{id}/attendance` · `PATCH /sessions/{id}/attendance/{student_id}` · `GET /sessions/{id}/export?format=csv|xlsx|pdf`

**notification** `/api/notifications` : `GET /notifications` · `GET /notifications/{id}` · `POST /notifications/{id}/retry`

---

## 4. Codes d'erreur communs

| Code | Quand |
| --- | --- |
| 400 | Requête mal formée |
| 401 | JWT absent, expiré ou invalide |
| 403 | Rôle insuffisant (ex. un teacher qui importe une liste officielle) |
| 404 | Ressource inconnue |
| 409 | Conflit (CNE déjà existant, limite de photos, reconnaissance pas terminée) |
| 413 | Fichier trop lourd (photo > 8 Mo, CSV > 2 Mo) |
| 415 | Format non supporté |
| 422 | Règle métier (pas de consentement, liste officielle absente) |
| 429 | Trop de tentatives de connexion |
| 503 | Dépendance indisponible (Keystone, Swift, Kafka, student-service) |

Format RFC 7807 (`application/problem+json`) :

```json
{
  "type": "https://presence.ensa.local/errors/no-consent",
  "title": "Consentement manquant",
  "status": 422,
  "detail": "L'étudiant D134567890 n'a pas de consentement biométrique enregistré.",
  "instance": "/api/students/students/9a1b…/photos",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736"
}
```

---

## Choix à confirmer avec l'équipe

- **JWT signé par auth-service** au lieu de renvoyer directement le token Keystone. T17 ne tranche pas ; ce choix évite que chaque requête rappelle Keystone. C'est à valider par B.
- **2 topics ajoutés** à la liste de T09 (`reference.photo.uploaded`, `biometrics.erased`). Ils sont à ajouter dans les manifests Strimzi (T14).
- **L'image passe dans Kafka** (`photo.uploaded`), comme le décrivent T21 et T24. Il faut augmenter la taille maximale des messages dans Strimzi.
- **Modèle** : T08 a retenu YuNet + SFace, donc embedding de dimension 128 et seuil cosinus initial 0,363 (à régler en T33). Schémas JSON détaillés des événements : `docs/events` (T09).
- **Valeur supposée** : rétention des photos de classe 30 jours (métadonnée `retention-days` de T11).
