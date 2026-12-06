# T28 · Service de reconnaissance faciale

Le worker de `services/face-recognition-service` consomme la version 1 de `photo.stored`, utilise exclusivement `candidate_student_ids` pour limiter la recherche et publie `faces.recognized` avec `session_id` comme clé Kafka. Les recherches utilisent la distance cosinus pgvector et les agrégats T18 de version `yunet-2023mar+sface-2021dec`. Un étudiant figure au plus une fois dans le résultat, avec son meilleur score. Une détection sous le seuil, ou sans référence candidate, augmente `unknown_faces`.

YuNet et SFace sont chargés au démarrage du worker. Le code T23 aligne les visages avec `alignCrop()` et le worker normalise leur vecteur SFace comme dans T18. La photo Swift, les recadrages et les vecteurs de la photo restent en mémoire pendant le traitement. Le worker ne les écrit pas sur disque.

## Configuration

| Réglage | Valeur ou usage |
| --- | --- |
| `KAFKA_BOOTSTRAP_SERVERS` | Adresse Kafka. Le Compose expose `localhost:9092` pour les processus sur l'hôte et `kafka:29092` pour les autres conteneurs. |
| `ATTENDANCE_DATABASE_URL` | DSN PostgreSQL, à injecter depuis la configuration locale ou un Secret. Appliquer les migrations de B et préparer les embeddings du jeu de test avec T18. |
| `OS_CLOUD`, `OS_CLIENT_CONFIG_FILE` | Profil et chemin de la configuration Keystone/Swift. Le profil par défaut est `attendance-swift`. Le compte doit pouvoir lire `class-photos`. |
| `FACE_MODELS_DIR` | Dossier contenant les deux fichiers ONNX existants. En conteneur, monter ce dossier en lecture seule à `/models`. En local, le défaut est `data/models`. |
| `FACE_SIMILARITY_THRESHOLD` | Seuil cosinus obligatoire. `0.363` permet de reprendre le réglage initial de T08 pour un premier essai, avec validation sur la séance annotée avant de le retenir. |
| `FACE_MIN_SIZE`, `FACE_DETECTION_THRESHOLD` | Paramètres YuNet. Les valeurs initiales de T23 sont `20` et `0.6`. |

Le rôle PostgreSQL du worker a besoin de `SELECT` sur `faces.embeddings`, de `SELECT, INSERT, UPDATE` sur `faces.recognition_jobs` et de `SELECT, INSERT` sur `faces.processed_events`. Les permissions d'écriture de T18 servent au calcul des références et ne sont pas utilisées par le worker T28.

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
