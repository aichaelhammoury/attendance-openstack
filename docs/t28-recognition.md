# T28 · Service de reconnaissance faciale

Le worker de `services/face-recognition-service` consomme la version 1 de `photo.stored`, limite la recherche aux `candidate_student_ids` qui ont un consentement actif (`faces.consents.revoked_at IS NULL`) et publie `faces.recognized` avec `session_id` comme clé Kafka. Les recherches utilisent la distance cosinus pgvector et les agrégats T18 de version `yunet-2023mar+sface-2021dec`. Un étudiant figure au plus une fois dans le résultat, avec son meilleur score. Une détection sous le seuil, ou sans référence candidate, augmente `unknown_faces`.

YuNet et SFace sont chargés une seule fois, au démarrage du worker. Le code T23 aligne les visages avec `alignCrop()` et le worker normalise leur vecteur SFace comme dans T18. La photo Swift, les recadrages et les vecteurs de la photo restent en mémoire pendant le traitement. Le worker ne les écrit jamais sur disque (point 6 de T28) : il n'y a donc aucun fichier temporaire à supprimer, et le système de fichiers du pod est en lecture seule (T30). Le service ne garde aucun état entre deux messages, ce qui permet de le répliquer jusqu'à 5 pods (6 partitions sur `photo.stored`).

## Configuration

Les noms principaux sont ceux de la ConfigMap et du Secret de T30 (`k8s/apps/base/face-recognition-service/`). Les alias locaux restent acceptés.

| Réglage (alias local) | Valeur ou usage |
| --- | --- |
| `KAFKA_BOOTSTRAP` (`KAFKA_BOOTSTRAP_SERVERS`) | Adresse Kafka. Cluster : `attendance-kafka-bootstrap.kafka.svc:9092`. Compose : `localhost:9092` depuis l'hôte, `kafka:29092` depuis un conteneur. |
| `KAFKA_GROUP_ID`, `KAFKA_TOPIC_IN`, `KAFKA_TOPIC_OUT` | Par défaut : `face-recognition-service`, `photo.stored`, `faces.recognized`. |
| `DATABASE_URL` (`ATTENDANCE_DATABASE_URL`) | DSN PostgreSQL, dans le Secret. Utiliser le rôle `face_recognition` (migration V5). |
| `OS_AUTH_URL`, `OS_USERNAME`, `OS_PASSWORD`, `OS_PROJECT_NAME`… | Cluster : authentification Keystone de `svc-recognition` par variables d'environnement, sans `clouds.yaml`. |
| `OS_CLOUD`, `OS_CLIENT_CONFIG_FILE` | Local : profil `clouds.yaml`, `attendance-swift` par défaut quand `OS_AUTH_URL` est absent. Le compte doit pouvoir lire `class-photos`. |
| `FACE_MODELS_DIR` | Dossier des deux fichiers ONNX. L'image les intègre dans `/models` (SHA-256 vérifié au build). En local, le défaut est `data/models`. |
| `FACE_SIMILARITY_THRESHOLD` | Seuil cosinus **obligatoire** : sans lui, le worker ne démarre pas et `/health/ready` reste à 503. `0.363` dans la ConfigMap reprend le réglage de T08, validé en T33 (`docs/t33-precision.md`). |
| `FACE_MIN_SIZE`, `FACE_DETECTION_THRESHOLD` | Paramètres YuNet. Les valeurs initiales de T23 sont `20` et `0.6`. |

Le rôle PostgreSQL du worker a besoin de `SELECT` sur `faces.embeddings` et `faces.consents`, de `SELECT, INSERT, UPDATE` sur `faces.recognition_jobs` et de `SELECT, INSERT` sur `faces.processed_events`. Ce sont exactement les droits du rôle `face_recognition` de la migration V5. Les permissions d'écriture de T18 servent au calcul des références et ne sont pas utilisées par le worker T28.

## Exécution locale

Depuis la racine du dépôt, une fois PostgreSQL, Kafka et Swift configurés :

```powershell
.\.venv\Scripts\python.exe -m pip install -r services/face-recognition-service/requirements-dev.txt
$env:OS_CLIENT_CONFIG_FILE = (Resolve-Path .\clouds.yaml).Path
$env:KAFKA_BOOTSTRAP_SERVERS = "localhost:9092"
$env:FACE_SIMILARITY_THRESHOLD = "0.363"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir services/face-recognition-service
```

`/health/live` indique si l'API répond. `/health/ready` retourne 503 tant que le worker n'a pas vérifié les modèles, Kafka, les tables PostgreSQL et le conteneur Swift. Pour le test commun, publier un événement conforme au contrat `docs/events/photo.stored.schema.json` avec l'UUID de séance fixé par B, `object_name=LN03/IMG_9560.png`, `swift_container=class-photos` et les UUID candidats du seed. Comparer ensuite les UUID et scores publiés aux résultats reçus par T27.

## Reprise et vérification

Le worker attend l'accusé de publication Kafka, enregistre le traitement dans PostgreSQL puis valide l'offset source. Si le processus s'interrompt après publication et avant la validation PostgreSQL, le message peut être republié avec le même `event_id` déterministe. Le consommateur T27 doit dédupliquer sur cet identifiant. Les photos illisibles, l'absence de visage et les erreurs de lecture Swift produisent un événement `FAILED` conforme au contrat.

```powershell
.\.venv\Scripts\python.exe -m pytest services/face-recognition-service/tests
```

Le test de traitement de `LN03/IMG_9560.png` avec la copie locale de la photo, les 27 références du benchmark dans un pgvector isolé et un seuil cosinus de 0,363 a renvoyé 14 détections. Les 13 UUID attendus ont été reconnus, aucun UUID absent n'a été annoncé et une détection est restée inconnue. Rejouer le même événement a laissé une seule publication dans le récepteur de test. Ce test couvre une seule séance et simule la publication Kafka.

## Test commun sur le cluster (6 déc. 2026)

Image `sha-cf5198f` déployée par Argo CD, photo `LN04/IMG_9719` (3 024 × 4 032 px) dans `class-photos`, 27 étudiants de test inscrits (identités `LN04-NN`, données de B dans la PR #54), embeddings T18 calculés sur la base du cluster, `photo.stored` publié par l'outil de D (`scripts/kafka/t28_session.py`).

| Mesure | Attendu (essai local) | Obtenu sur le cluster |
| --- | --- | --- |
| Statut | `COMPLETED` | `COMPLETED` |
| Visages détectés | 16 | 16 |
| Étudiants reconnus | 14 | 14, mêmes UUID et mêmes scores (0,522 à 0,737) |
| Visages inconnus | 2 | 2 |
| Enregistrement par T27 (`attendance.recognized_faces`) | 14 | 14 |

Les deux inconnus sont un étudiant tête baissée (meilleur score 0,32, sous le seuil ; reconnu sur une autre photo de la séance, voir T33) et une fausse détection voisine (0,12). Le traitement a pris 15,3 s, contre 2,3 à 3,9 s mesurées en T08 : la photo PNG de 14 Mo est téléchargée depuis Swift et le pod est limité à un CPU. Depuis T38, le worker ramène chaque photo à 2 560 px avant l'analyse (voir `docs/t38-autoscaling.md`). Le pod est resté `1/1 Running` sans redémarrage. Preuve : `docs/captures/sprint06/t28-test-ln04.txt`.
