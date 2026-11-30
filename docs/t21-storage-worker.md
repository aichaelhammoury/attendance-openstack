# T21 — Storage worker (Sprint 05, rôle A)

Worker Kafka sans API métier, rattaché au domaine présences (T04). Il reçoit la photo de classe, la range
dans Swift avec une date d'expiration, enregistre sa référence dans PostgreSQL et prévient la reconnaissance.

```
attendance-service ──photo.uploaded (image + en-têtes)──▶ storage-worker
   1. vérifie : en-têtes T09, UUID, JPEG/PNG (octets de début), ≤ 8 Mo, taille et SHA-256 annoncés
   2. Swift  class-photos/<session_id>/<photo_id>.jpg   X-Delete-After = 30 jours, ETag MD5, méta SHA-256
   3. PostgreSQL  attendance.class_photos (status STORED, delete_at)
   4. Kafka  photo.stored (référence Swift + inscrits de la séance) ──▶ face-recognition-service
   5. attendance.processed_events, puis commit de l'offset
```

Code : `services/storage-worker/` (même modèle que les services de T20 : Python 3.12, image non-root, ruff, pytest, CI).

## Choix

| Sujet | Choix | Pourquoi |
|---|---|---|
| Ordre des étapes | Swift → base → photo.stored → processed_events → commit | Un crash à n'importe quel moment ne perd aucune photo : rien n'est marqué traité, le message est relu |
| Doublons | Même nom d'objet Swift, upsert sur `class_photos.id = photo_id`, `event_id` de photo.stored dérivé (UUIDv5) de celui de photo.uploaded | Rejouer un message ne crée aucun doublon, ni pour Swift, ni pour la base, ni pour C (T39) |
| Message invalide | Journalisé puis ignoré (offset commité) | Ne bloque pas la partition (docs/kafka-topics.md §3) |
| Panne Swift / PostgreSQL / Kafka | Pas de commit, relecture du message avec délai croissant (1, 2, 5, 10, 30 s) | Swift lent ou en panne ne fait perdre aucune photo |
| Rétention | Lue dans la métadonnée `retention-days` du conteneur (T11), sinon `RETENTION_SECONDS` (30 j) | Une seule source de vérité : le conteneur créé par Terraform |
| Intégrité | ETag MD5 vérifié par Swift (422 sinon) + SHA-256 comparé à l'en-tête et gardé en métadonnée | Une image corrompue en route est refusée |
| Données biométriques | L'image n'apparaît jamais dans les journaux et ne repart jamais dans Kafka (2 tests le vérifient) | RGPD |
| Inscrits | `candidate_student_ids` lus dans `attendance.session_roster` (`enrolled`) | Copiés à la création de la séance (T04) : pas d'appel à student-service |
| Traces | En-tête `traceparent` recopié dans photo.stored | Suivi de bout en bout (T45) |

## Configuration (variables d'environnement)

| Variable | Défaut | Rôle |
|---|---|---|
| `KAFKA_BOOTSTRAP` | `attendance-kafka-bootstrap.kafka.svc:9092` | Broker Strimzi (T14a) |
| `KAFKA_GROUP`, `TOPIC_IN`, `TOPIC_OUT` | `storage-worker`, `photo.uploaded`, `photo.stored` | docs/kafka-topics.md |
| `OS_AUTH_URL` | — (obligatoire) | Keystone, par exemple `http://172.20.208.98/identity` |
| `OS_USERNAME` / `OS_PASSWORD` | `svc-storage` / — (obligatoire, secret) | Compte de service de T11 |
| `OS_PROJECT_NAME` | `admin` | Compte Swift où Terraform a créé les conteneurs (T11) |
| `SWIFT_CONTAINER` | `class-photos` | |
| `RETENTION_SECONDS` | `2592000` | Utilisé si la métadonnée du conteneur est illisible |
| `DATABASE_URL` | — (obligatoire, secret) | Format `host=… dbname=… user=… password=…` |
| `WORKER_ENABLED` | `1` | `0` : sondes seules (tests) |

## Tests

```bash
cd services/storage-worker
pip install -r requirements-dev.txt
ruff check --config ../ruff.toml . && pytest -q      # 27 tests, sans aucune infrastructure (lancés aussi par la CI)
```

Faux Swift, PostgreSQL et Kafka : cas normal validé contre `docs/events/photo.stored.schema.json`, doublon,
9 messages invalides, séance inconnue, panne de chaque dépendance, boucle Kafka (commit après traitement,
relecture après panne).

### Preuve sur le Swift de DevStack (2026-11-30)

`scripts/swift_check.py` utilise le vrai `SwiftStore` avec `svc-storage`, puis vérifie avec `user-c` (swift-viewer) :

```text
$ export OS_AUTH_URL=http://172.20.208.98/identity OS_PROJECT_NAME=admin
$ read -rsp "Mot de passe svc-storage : " OS_PASSWORD; export OS_PASSWORD
$ python scripts/swift_check.py
OK  1. rétention lue sur le conteneur : 2592000 s
OK  2. écriture par svc-storage : class-photos/t21-check/8986f432-4b5e-44e7-aced-4c9bd74ee4df.jpg
OK  3. svc-storage peut aussi relire les photos : lecture autorisée par l'ACL
OK  4a. X-Delete-At posé : expire dans 60 s
OK  4b. métadonnée SHA-256
OK  4c. ETag (MD5) vérifié par Swift
... attente de 70 s pour l'expiration
OK  5. objet expiré (inaccessible) : HTTP 404
Résultat : tout est conforme
```

Premier essai avec `OS_PROJECT_NAME=attendance` : `403 Forbidden`. Les conteneurs de T11 sont dans le compte
Swift du projet `admin`, et leurs ACL (`swift-service`) ne valent que là : d'où le défaut `admin`.

## Déploiement sur le cluster k3s (T16)

Prérequis : Kafka Strimzi (T14a, D) et PostgreSQL joignables depuis le cluster.

```bash
export KUBECONFIG=~/.kube/attendance-k3s.yaml
kubectl apply -f k8s/storage-worker/deployment.yaml          # namespace attendance + Deployment
# Secret créé à la main, jamais dans Git (saisie masquée) :
read -rsp "Mot de passe svc-storage : " SVC; echo
read -rsp "DATABASE_URL : " DBURL; echo
kubectl -n attendance create secret generic storage-worker-secrets \
  --from-literal=OS_AUTH_URL=http://172.20.208.98/identity \
  --from-literal=OS_PASSWORD="$SVC" --from-literal=DATABASE_URL="$DBURL"
unset SVC DBURL
kubectl -n attendance rollout status deploy/storage-worker
kubectl -n attendance logs deploy/storage-worker
```

Le pod tourne en non-root, sans privilège, avec un système de fichiers en lecture seule, sans jeton de
l'API Kubernetes, et avec des limites CPU / mémoire. Les sondes `/health/live` (thread Kafka vivant) et
`/health/ready` (boucle Kafka active) permettent à Kubernetes de le redémarrer.

### Rôle PostgreSQL du worker (à ajouter par B dans les migrations, T04 : un rôle par service)

```sql
CREATE ROLE storage_worker LOGIN PASSWORD '…';           -- mot de passe hors Git
GRANT USAGE ON SCHEMA attendance TO storage_worker;
GRANT SELECT ON attendance.sessions, attendance.session_roster TO storage_worker;
GRANT SELECT, INSERT, UPDATE ON attendance.class_photos TO storage_worker;
GRANT SELECT, INSERT ON attendance.processed_events TO storage_worker;
```

## Limites et suites

- **Test de bout en bout sur le cluster** : à faire quand Kafka (T14a) et PostgreSQL seront sur le cluster.
- **Moindre privilège Swift** : avec l'ACL de T11, `swift-service` lit et écrit. `svc-storage` peut donc aussi
  relire les photos. Amélioration : rôles séparés (`swift-writer` pour le worker, `swift-reader` pour C).
- **Projet `admin`** : les conteneurs de T11 sont dans le compte Swift du projet `admin`. Les migrer vers
  `attendance` est possible plus tard (Terraform + copie des photos de référence de C).
- **Image GHCR** : si le paquet est privé, ajouter un `imagePullSecret` au Deployment (à voir avec E).
