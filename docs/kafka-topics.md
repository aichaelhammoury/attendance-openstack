# T09 — Topics et événements Kafka

Ce document fixe les topics Kafka et le format de chaque message. Les services qui produisent ou consomment un événement suivent ces schémas. Ils complètent les contrats de T04 (`docs/T04-microservices/asyncapi/events.yaml`).

| Dossier | Contenu |
| --- | --- |
| `docs/events/*.schema.json` | Un JSON Schema (draft 2020-12) par topic |
| `docs/events/examples/*.json` | Un message valide par topic, utilisable dans les tests |
| `scripts/validate_events.py` | Vérifie un message contre son schéma |

## 1. Les topics

| Topic | Producteur → Consommateurs | Partitions | Clé | Rétention | Taille max |
| --- | --- | --- | --- | --- | --- |
| `photo.uploaded` | attendance-service → storage-worker | 3 | `session_id` | **1 h** | **10 Mo** |
| `photo.stored` | storage-worker → face-recognition-service | **6** | `session_id` | 7 jours | 1 Mo |
| `faces.recognized` | face-recognition-service → attendance-service | 3 | `session_id` | 7 jours | 1 Mo |
| `attendance.generated` | attendance-service → notification-service | 3 | `session_id` | 7 jours | 1 Mo |
| `notification.send` | tous → notification-service | 3 | destinataire | 7 jours | 1 Mo |
| `reference.photo.uploaded` *(ajout T04)* | student-service → face-recognition-service | 3 | `student_id` | 7 jours | 1 Mo |
| `biometrics.erased` *(ajout T04)* | student-service → face-recognition-service, attendance-service | 3 | `student_id` | 7 jours | 1 Mo |

Pourquoi ces choix :

- **Clé = `session_id`** : tous les messages d'une séance vont dans la même partition et sont lus dans l'ordre.
- **6 partitions pour `photo.stored`** : la reconnaissance peut monter jusqu'à 5 pods (T38). Chaque pod lit au moins une partition ; avec moins de partitions que de pods, des pods resteraient inactifs.
- **`photo.uploaded` transporte l'image** : c'est la seule donnée biométrique qui passe dans Kafka. Sa rétention est donc courte (1 h) et la taille des messages augmentée. Il faut régler :
  - topic : `max.message.bytes: 10485760`, `retention.ms: 3600000`
  - broker : `message.max.bytes: 10485760`
  - producteur : `max.request.size: 10485760`
  - consommateur : `max.partition.fetch.bytes: 10485760`
- Les autres topics ne contiennent que des ID et des références Swift.
- **Réplication** : 1 en local et sur DevStack (un seul broker). À passer à 3 si le cluster a 3 brokers.

### Groupes de consommateurs

| Groupe | Service | Topics lus |
| --- | --- | --- |
| `storage-worker` | storage-worker | `photo.uploaded` |
| `recognition` | face-recognition-service | `photo.stored`, `reference.photo.uploaded`, `biometrics.erased` |
| `attendance` | attendance-service | `faces.recognized`, `biometrics.erased` |
| `notification` | notification-service | `attendance.generated`, `notification.send` |

## 2. Format des messages

Tous les messages JSON (tous les topics sauf `photo.uploaded`) ont la même enveloppe, en snake_case :

```json
{
  "event_id": "f2b3c4d5-e6f7-4081-92a3-b4c5d6e7f809",
  "event_type": "photo.stored",
  "version": 1,
  "occurred_at": "2026-11-19T08:42:12Z",
  "producer": "storage-worker",
  "data": { "...": "contenu propre au topic" }
}
```

| Champ | Rôle |
| --- | --- |
| `event_id` | UUID unique, sert à ignorer les doublons |
| `event_type` | Nom du topic |
| `version` | Version du schéma (1). On l'incrémente seulement si un champ obligatoire change ou disparaît |
| `occurred_at` | Date UTC ISO 8601 |
| `producer` | Service qui a émis le message |
| `data` | Contenu propre au topic (voir le schéma) |

Les schémas refusent les champs inconnus (`additionalProperties: false`). Une faute de frappe comme `photoId` au lieu de `photo_id` est donc détectée tout de suite. Pour ajouter un champ, on modifie le schéma dans une PR.

**`photo.uploaded`** : la valeur du message est l'image brute. Les métadonnées (`event_id`, `session_id`, `photo_id`, `content_type`, `sha256`, `uploaded_by`, `timestamp`) sont dans les en-têtes Kafka. Le schéma décrit ces en-têtes.

### Contenu de `data` par topic

| Topic | Champs obligatoires | Champs optionnels |
| --- | --- | --- |
| `photo.stored` | `session_id`, `photo_id`, `swift_container`, `object_name`, `uploaded_by`, `timestamp`, `candidate_student_ids` | `content_type`, `size_bytes` |
| `faces.recognized` | `session_id`, `photo_id`, `status`, `recognized[]`, `unknown_faces` (+ `error_code` si `FAILED`) | `model_version`, `threshold`, `faces_detected`, `processing_ms` |
| `attendance.generated` | `session_id`, `module_code`, `date`, `teacher_email`, `present`, `absent` | `module_name`, `start_time`, `flagged`, `unknown_faces`, `absent_student_ids` |
| `notification.send` | `to`, `template`, `params` | `session_id` |
| `reference.photo.uploaded` | `student_id`, `photo_ids` | `swift_container` |
| `biometrics.erased` | `student_id`, `reason` | `requested_by` |

## 3. Règles pour les producteurs et les consommateurs

1. **Valider avant d'envoyer** : le producteur vérifie le message contre son schéma (dans les tests au minimum).
2. **Consommateurs idempotents** (T39) : Kafka livre « au moins une fois », donc un message peut arriver deux fois. Chaque consommateur enregistre les `event_id` traités dans sa table `processed_events` et ignore un `event_id` déjà vu.
3. **Commit de l'offset après le traitement**, pas avant : si le pod plante, le message est relu.
4. **Message invalide** : il est journalisé puis ignoré, pour ne pas bloquer la partition. Une file `<topic>.dlq` pourra être ajoutée plus tard.
5. **Traces** : l'en-tête Kafka `traceparent` (W3C) est recopié d'un message à l'autre pour suivre une photo de bout en bout (T45).
6. **Pas de données inutiles** : ni mot de passe, ni image (sauf `photo.uploaded`), ni embedding dans les messages.

## 4. Vérifier un message

```powershell
pip install jsonschema
python scripts/validate_events.py                                   # tous les exemples
python scripts/validate_events.py docs/events/examples/photo.stored.json
```

## 5. Créer les topics

En local (`docker-compose.dev.yml`, conteneur `kafka`) :

```bash
kafka-topics.sh --bootstrap-server localhost:9092 --create --topic photo.uploaded --partitions 3 --replication-factor 1 \
  --config max.message.bytes=10485760 --config retention.ms=3600000
kafka-topics.sh --bootstrap-server localhost:9092 --create --topic photo.stored --partitions 6 --replication-factor 1
for t in faces.recognized attendance.generated notification.send reference.photo.uploaded biometrics.erased; do
  kafka-topics.sh --bootstrap-server localhost:9092 --create --topic $t --partitions 3 --replication-factor 1
done
```

Sur le cluster (Strimzi, T14), un `KafkaTopic` par topic, par exemple :

```yaml
apiVersion: kafka.strimzi.io/v1beta2
kind: KafkaTopic
metadata:
  name: photo.uploaded
  labels:
    strimzi.io/cluster: attendance
spec:
  partitions: 3
  replicas: 1
  config:
    max.message.bytes: 10485760
    retention.ms: 3600000
```

## À confirmer avec l'équipe

- **C** : les valeurs de `faces.recognized` dans l'exemple viennent du benchmark T08 (YuNet + SFace, seuil cosinus 0,363). Le seuil reste à régler en T33.
- **A** : `object_name` = `<session_id>/<photo_id>.jpg` dans le conteneur `class-photos`.
- **B** : `teacher_email` dans `attendance.generated` vient de Keystone au moment de la création de la séance.
- **E / A** : les réglages de taille de message sur le broker Strimzi (T14).
