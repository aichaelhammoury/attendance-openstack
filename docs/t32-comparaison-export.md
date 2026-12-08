# T32 · Comparaison P/A et export (Sprint 07, rôle B)

Quand la reconnaissance d'une séance est terminée, attendance-service compare les étudiants reconnus (T27) à la
liste officielle, enregistre la liste P/A, publie `attendance.generated` et propose l'export CSV et Excel.

## Règle de comparaison

La liste de référence est `attendance.session_roster`, copiée à la création de la séance (T04).

| Situation | Résultat | Où |
| --- | --- | --- |
| Sur la liste officielle **et** reconnu sur au moins une photo | **P**, confiance = meilleur score | `attendance.attendance` |
| Sur la liste officielle, jamais reconnu | **A**, confiance vide | `attendance.attendance` |
| Reconnu mais hors liste officielle (inscrit au module ou inconnu de la séance) | **signalé** | calculé à la lecture (`flagged`) |

- **Fin de l'envoi :** l'enseignant envoie ses photos une par une (séance `OPEN`), puis clique « Terminer la
  séance » : `POST /sessions/{id}/close` la passe en `PROCESSING` et plus aucune photo n'est acceptée (409).
  Sans photo : 409 `no-photos`. Un second appel (double clic) ne change rien.
- **Déclenchement :** dans une séance `PROCESSING`, la dernière photo qui passe en `RECOGNIZED` ou `FAILED`
  (plus aucune photo `UPLOADED` ou `STORED`) ; ou `/close` lui-même si toutes les photos sont déjà traitées.
  Tout se fait dans la **même transaction** que l'enregistrement du résultat T27 ou que la clôture
  (`app/recognition.py` → `app/attendance.py`), avec un verrou sur la séance : deux photos traitées en même
  temps ne produisent qu'une liste.
- **Pourquoi `/close` :** avant, la liste était produite dès qu'aucune photo n'était en cours. Le test T35 (E)
  a montré le problème : la 1re photo était traitée avant l'envoi de la 2e, la séance passait `READY` et la
  2e photo recevait 409. Seul l'enseignant sait quand il a fini d'envoyer ses photos.
- **Correction manuelle :** une ligne `source = MANUAL` (PATCH de T34) n'est **jamais** écrasée par la
  reconnaissance.
- **Toutes les photos ont échoué :** la séance passe en `FAILED`, sans liste et sans `attendance.generated`
  (sinon tout le monde serait marqué absent). Une photo échouée et une réussie donnent une liste normale.
- **Statut de séance :** `READY` quand la liste est produite. Une séance `READY` refuse les nouvelles photos
  (409, déjà en place depuis T24).

## Événement `attendance.generated`

Publié vers notification-service (T29), conforme au [schéma T09](events/attendance.generated.schema.json) :
compteurs P/A, signalés, visages inconnus, `teacher_email` et `absent_student_ids` (bonus « absences
répétées »). Clé Kafka = `session_id`.

- Publié **avant le COMMIT** : si Kafka refuse, la transaction est annulée (la photo reste `STORED`) et le
  message `faces.recognized` est relu plus tard, avec le délai croissant de T27.
- `event_id` **fixe par séance** (UUID v5 de `session_id`) : si le même travail est rejoué après une panne,
  notification-service reconnaît le doublon (`processed_events`) et n'envoie pas un second e-mail.

## API

Enseignant de la séance ou admin ; sinon 403, séance inconnue 404, sans jeton 401 (erreurs RFC 7807).
Tant que la séance n'est pas `READY` : **409** `not-ready` (avec le statut actuel dans `detail`).

| Route | Réponse |
| --- | --- |
| `POST /api/attendance/sessions/{id}/close` | Enseignant de la séance (pas l'admin) : `{session_id, status}`, statut `PROCESSING`, `READY` ou `FAILED` ; 409 `no-photos` ; 503 si Kafka refuse (rien n'est changé, réessayer) |
| `GET /api/attendance/sessions/{id}/attendance` | `AttendanceSheet` du contrat T04 : `counts`, `records` (une ligne par étudiant de la liste officielle, triée par nom), `flagged` |
| `GET …/attendance?status=P` (ou `A`) | Même chose, filtrée ; autre valeur → 400 |
| `GET /api/attendance/sessions/{id}/export?format=csv` | CSV `cne;nom;prenom;statut`, UTF-8 avec BOM (accents lisibles dans Excel), `Content-Disposition: attachment; filename="<module>_<date>.csv"` |
| `GET …/export?format=xlsx` | Excel : feuille « Présences », en-tête en gras, filtre automatique, ligne d'en-tête figée |
| `GET …/export?format=pdf` | 400 : bonus non fait |

**Sécurité de l'export :** une cellule qui commence par `=`, `+`, `-`, `@`, tabulation ou retour chariot est
préfixée d'une apostrophe. Sinon un nom piégé serait exécuté comme une formule à l'ouverture dans Excel
(injection CSV, OWASP).

La correction manuelle `PATCH /sessions/{id}/attendance/{student_id}` appartient à **T34 (D)** ; elle modifie
les lignes créées ici. Le rôle `attendance_app` peut déjà écrire dans `auth.audit_log` (aucune migration).

## Fichiers

| Fichier | Rôle |
| --- | --- |
| `services/attendance-service/app/attendance.py` | Comparaison, liste P/A, événement |
| `services/attendance-service/app/export.py` | CSV et Excel (openpyxl 3.1.5, ajouté dans `requirements.txt`) |
| `services/attendance-service/app/recognition.py` | Appelle la comparaison après le résultat de la dernière photo |
| `services/attendance-service/app/events.py` | `publish_event` : événement JSON (même producteur idempotent, `acks=all`) |
| `services/attendance-service/app/main.py` | Routes `/attendance` et `/export` ; producteur du consommateur |

Aucune migration : `attendance.attendance` existe depuis V1, `recognized_faces` depuis V7.

## Tests

| Test | Résultat |
| --- | --- |
| `tests/test_attendance.py` (sans base) : routes, droits 401/403, 409, filtre, CSV, Excel relu avec openpyxl, PDF 400, injection CSV, événement validé avec le schéma T09 | OK |
| `tests/test_attendance_db.py` (PostgreSQL jetable) : flux complet (P, A, signalés inscrit et inconnu), correction manuelle préservée, Kafka coupé → tout annulé puis rejoué, toutes les photos échouées → `FAILED`, une échouée + une réussie → liste | OK |
| Suite complète attendance-service + ruff | 69/69, ruff OK |
| `/close` (avec base) : photos envoyées une par une (cas T35), clôture après traitement → liste immédiate, double clic, toutes échouées → `FAILED`, sans photo → 409, photo après clôture → 409, Kafka coupé → séance reste `OPEN` | OK |
| Bout en bout (vrai Kafka 4.2.2 + PostgreSQL 17, consommateur actif) : photo envoyée par l'API (202, message `photo.uploaded` reçu), 409 avant la fin, 2 messages `faces.recognized`, liste 2 P / 1 A, CSV et Excel téléchargés, `attendance.generated` reçu avec la clé `session_id` et **lu sans erreur par le code de notification-service (T29)** | OK |

Lancer les tests avec une base : `ATTENDANCE_TEST_DATABASE_URL=postgresql://…` (base pgvector vide, jamais
celle de l'équipe), puis `pytest` dans `services/attendance-service`.
