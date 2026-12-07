# T27 · Squelette du service de présences : résultats de reconnaissance (Sprint 06, rôle B)

attendance-service consomme `faces.recognized`, enregistre par séance les étudiants reconnus et leur
confiance, et les expose à l'interface. La comparaison avec la liste officielle (P/A) est faite par T32
([t32-comparaison-export.md](t32-comparaison-export.md)).

## Flux

1. face-recognition-service publie un message `faces.recognized` par photo, y compris en cas d'échec
   ([schéma T09](events/faces.recognized.schema.json)).
2. Le consommateur (`app/worker.py`, groupe Kafka `attendance-service`) valide le message avec ce schéma.
   Un message invalide est journalisé puis ignoré.
3. Tout est écrit dans **une transaction** (`app/recognition.py`) :
   - `event_id` dans `attendance.processed_events` : un message reçu deux fois n'est compté qu'une fois ;
   - la photo passe en `RECOGNIZED` ou `FAILED` (`faces_detected`, `unknown_faces`, `error_code`) ;
   - une ligne par étudiant reconnu dans `attendance.recognized_faces` (score arrondi à 3 décimales).
4. L'offset Kafka n'est commité qu'après cette transaction. Si PostgreSQL est coupé, le message est relu
   avec un délai croissant (1, 2, 5, 10, 30 s). Même modèle que T21 et T29.

## API

`GET /api/attendance/sessions/{session_id}/recognized` (enseignant de la séance ou admin ; sinon 403,
séance inconnue 404, sans jeton 401, erreurs RFC 7807). Réponse `RecognizedSummary` du contrat T04 :

```json
{
  "session_id": "3f0c2a8e-6b1d-4c7e-9a52-1d8e4b7c9f10",
  "photos_total": 2,
  "photos_processed": 2,
  "unknown_faces": 3,
  "recognized": [{"student_id": "9a1b4c6d-8e2f-4a3b-9c5d-7e1f2a3b4c5d", "confidence": 0.834}]
}
```

`confidence` = meilleur score de l'étudiant sur toutes les photos de la séance (tri du plus sûr au moins sûr).

## Base de données

Migration `V7__attendance_recognized.sql` : colonnes `unknown_faces`, `error_code`, `recognized_at` sur
`attendance.class_photos`, et table `attendance.recognized_faces` (clé `photo_id, student_id`).
Le rôle `attendance_app` reçoit ses droits par `afterMigrate__app_role.sql`, rien à ajouter.

**Ordre de fusion :** V4 (#48), V5 (#50) et V6 (#44) doivent être fusionnées avant cette migration.
Sinon une base déjà en V7 refuserait ensuite V5 et V6 (Flyway n'applique pas une version plus ancienne).

## Configuration

| Variable | Défaut | Rôle |
|---|---|---|
| `CONSUMER_ENABLED` | `false` | Lance le consommateur au démarrage (`"true"` dans le ConfigMap du cluster) |
| `KAFKA_GROUP` | `attendance-service` | Groupe de consommateurs Kafka |

`/health/ready` ajoute `checks.consumer` : la boucle tourne et a interrogé Kafka il y a moins de 60 s.

## Tests

- `tests/test_recognized.py` : exemple officiel du schéma, échec sans `error_code` refusé, messages invalides,
  doublon, commit après traitement, relecture si PostgreSQL est coupé, droits de l'endpoint.
- `tests/test_recognition_db.py` (PostgreSQL jetable, `ATTENDANCE_TEST_DATABASE_URL`) : enregistrement,
  doublon, meilleur score sur deux photos, photo en échec, photo inconnue.
- Bout en bout sur la VM (Kafka 4.2.2 + PostgreSQL 17) : 1 message invalide ignoré, 1 message valide
  enregistré, son doublon ignoré, `GET /recognized` correct, `checks.consumer` vrai.
