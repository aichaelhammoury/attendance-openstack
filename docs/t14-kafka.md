# T14 – Kafka : topics et tests (Sprint 03)

Responsable : D (Events & Frontend Lead).
S'appuie sur T09 (schémas `docs/events/`, `docs/kafka-topics.md`) et sur le Kafka du docker-compose local de T10.

Comme le demande le guide, Kafka n'est installé qu'une fois sur l'infrastructure : avec Strimzi sur Kubernetes, au Sprint 04. Cette semaine, les topics sont testés en local et les manifests Strimzi sont préparés.

## Ce qui est livré

| Fichier | Rôle |
| --- | --- |
| `scripts/kafka/produce.py` | Producteur de test : envoie l'exemple T09 d'un topic après validation par son schéma |
| `scripts/kafka/consume.py` | Consommateur de test : valide chaque message, ignore les doublons et les messages invalides, commit après traitement |
| `scripts/kafka/run_tests.py` | Les 23 tests en une commande |
| `scripts/kafka/common.py` | Configuration commune, schémas, idempotence |
| `k8s/kafka/00-namespace.yaml` | Namespace `kafka` |
| `k8s/kafka/10-kafka.yaml` | Cluster Kafka Strimzi : 1 nœud KRaft, messages de 10 Mo |
| `k8s/kafka/20-topics.yaml` | Les 7 `KafkaTopic` de T09 |

## 1. Lancer les tests en local

```powershell
docker compose -f docker-compose.dev.yml up -d kafka kafka-init
python -m venv .venv
.\.venv\Scripts\python -m pip install -r scripts/kafka/requirements.txt
.\.venv\Scripts\python scripts/kafka/run_tests.py
```

Résultat attendu : `23 OK, 0 ÉCHEC sur 23 tests`.

Chaque test note la partition et l'offset des messages qu'il envoie, puis relit exactement ces messages. Les résultats ne dépendent donc pas de ce qui se trouve déjà dans les topics.

## 2. Utiliser le producteur et le consommateur à la main

```powershell
# Envoyer l'exemple T09 d'un topic (event_id neuf à chaque fois)
.\.venv\Scripts\python scripts/kafka/produce.py --topic photo.stored
# Photo de 8 Mo dans photo.uploaded, ou une vraie image
.\.venv\Scripts\python scripts/kafka/produce.py --topic photo.uploaded --size-mb 8
.\.venv\Scripts\python scripts/kafka/produce.py --topic photo.uploaded --image ma-photo.jpg
# Doublon : le même message deux fois
.\.venv\Scripts\python scripts/kafka/produce.py --topic faces.recognized --duplicate
# Message invalide : refusé avant l'envoi (ajouter --no-validate pour l'envoyer quand même)
.\.venv\Scripts\python scripts/kafka/produce.py --topic photo.stored --invalid

# Lire un topic depuis le début
.\.venv\Scripts\python scripts/kafka/consume.py --topic faces.recognized
```

Exemple de sortie du consommateur après un envoi avec `--duplicate` :

```
[2]@1      traité           event_id=3cc59a70-fd2a-4809-815e-60cd53647a02 (395 octets)
[2]@2      doublon ignoré   event_id=3cc59a70-fd2a-4809-815e-60cd53647a02
Bilan : traité = 2, doublon ignoré = 1, invalide ignoré = 0
```

Ces scripts montrent le comportement attendu des vrais services (section 3 de `docs/kafka-topics.md`) :

| Situation | Comportement |
| --- | --- |
| Message valide et nouveau | Traité, `event_id` enregistré |
| Même `event_id` déjà vu | Ignoré (Kafka livre « au moins une fois ») |
| Message invalide (schéma, JSON illisible, image corrompue) | Journalisé puis ignoré : la partition n'est pas bloquée |
| Offset | Commité **après** le traitement : si le service plante, le message est relu |

Côté producteur : `acks=all` (le broker confirme l'écriture) et `enable.idempotence=true` (une nouvelle tentative réseau ne crée pas de doublon).

## 3. Résultats (28/11/2026, Kafka 4.2.2 local, confluent-kafka 2.16.2)

| Test | Résultat |
| --- | --- |
| Les 7 topics existent, 6 partitions pour `photo.stored` et 3 pour les autres | OK (7 tests) |
| `photo.uploaded` : `max.message.bytes` = 10 Mo, `retention.ms` = 1 h | OK |
| Aller-retour d'un message valide sur chacun des 7 topics | OK (7 tests) |
| 5 messages de la même séance → une seule partition (ordre conservé) | OK |
| Photo de 8 Mo envoyée, relue, sha256 vérifié | OK |
| Photo de 11 Mo refusée | OK : refusée par le client et par le broker (`MSG_SIZE_TOO_LARGE`, vérifié aussi avec un client sans limite à 10,5 Mo) |
| Même `event_id` envoyé 2 fois → traité une fois, ignoré une fois | OK |
| Doublon ignoré même après redémarrage du consommateur (`event_id` gardés dans un fichier SQLite) | OK |
| Message invalide (`photoId` au lieu de `photo_id`) refusé par le producteur | OK |
| Message invalide et JSON illisible ignorés par le consommateur, le message suivant est traité | OK |
| Image corrompue (sha256 différent) détectée | OK |
| **Total** | **23 OK, 0 échec** |

## 4. Kafka sur Kubernetes (Sprint 04)

À faire une fois le cluster k3s de T16 en place (par D, avec A).

```bash
# 1. Opérateur Strimzi dans le namespace kafka
kubectl apply -f k8s/kafka/00-namespace.yaml
# Version figée (1.3.1) plutôt que "latest" : la prochaine version retire Kafka 4.2.x
curl -sL https://github.com/strimzi/strimzi-kafka-operator/releases/download/1.3.1/strimzi-cluster-operator-1.3.1.yaml \
  | sed 's/namespace: myproject/namespace: kafka/' | kubectl create -n kafka -f -
kubectl -n kafka rollout status deployment/strimzi-cluster-operator

# 2. Cluster Kafka puis topics
kubectl apply -f k8s/kafka/10-kafka.yaml
kubectl -n kafka wait kafka/attendance --for=condition=Ready --timeout=600s
kubectl apply -f k8s/kafka/20-topics.yaml
kubectl -n kafka get kafkatopics

# 3. Rejouer les tests depuis un pod du cluster
kubectl -n kafka run kafka-tests --rm -it --image=python:3.12-slim --env KAFKA_BOOTSTRAP=attendance-kafka-bootstrap.kafka.svc:9092 -- bash
```

Choix des manifests :

| Choix | Pourquoi |
| --- | --- |
| 1 nœud KRaft (broker + controller) via `KafkaNodePool` | Pas de ZooKeeper, comme le docker-compose local ; un seul nœud tient dans le budget RAM |
| Broker limité à 1 Gi (JVM 512 Mo) | Les workers Heat ont 4 Go (T15) et doivent aussi faire tourner les services et le modèle |
| Listener interne uniquement, port 9092 | Kafka n'est jamais exposé hors du cluster |
| `message.max.bytes` = 10 Mo sur le broker et le topic `photo.uploaded` | L'image passe dans le message (T04) |
| `auto.create.topics.enable: false` | Une faute de frappe dans un nom de topic donne une erreur au lieu d'un nouveau topic |
| Volume `local-path` de 5 Gi, `deleteClaim: false` | Storage class fournie par k3s ; les données survivent à la suppression du cluster |
| Réplication 1 | Un seul broker. À passer à 3 avec 3 brokers (Sprint 08, haute disponibilité) |

**Mise à jour Sprint 04 (Strimzi 1.3.1) :** depuis Strimzi 1.0, l'API `kafka.strimzi.io/v1beta2` n'existe plus, et Kafka 4.0.0 n'est plus supporté. Les manifests de Sprint 03 auraient donc été refusés. Ils passent en `kafka.strimzi.io/v1`. Les annotations `strimzi.io/kraft` et `strimzi.io/node-pools` sont retirées (KRaft et node pools sont activés par défaut). La version de Kafka passe à 4.2.2, comme dans `docker-compose.dev.yml`. Strimzi 1.3.1 supporte Kafka 4.2.0 à 4.3.2. Tous les champs utilisés ont été vérifiés contre le schéma v1 des CRD de Strimzi 1.3.1.

### Résultat sur le cluster k3s (04/12/2026, user-d)

- **Opérateur :** Strimzi 1.3.1, dans le namespace `kafka`.
- **Cluster Kafka :** `attendance` est `Ready`, en Kafka 4.2.2, avec 1 pod `attendance-dual-role-0` sur `k8s-worker-1`. Son volume `local-path` de 5 Gi est `Bound`.
- **Topics :** les 7 `KafkaTopic` sont `Ready`.
  - `photo.uploaded` : 3 partitions, `max.message.bytes=10485760`, `retention.ms=3600000`.
  - `photo.stored` : 6 partitions.
  - Broker : `message.max.bytes=10485760` et `auto.create.topics.enable=false`.
- **Tests :** `run_tests.py` a été lancé depuis un pod `python:3.12-slim` du namespace `kafka`, avec `KAFKA_BOOTSTRAP=attendance-kafka-bootstrap.kafka.svc:9092`. Résultat : **23 OK, 0 échec sur 23 tests**, dont la photo de 8 Mo acceptée, la photo de 11 Mo refusée, les doublons et les messages invalides. Le pod de test a été supprimé ensuite.
- **Mémoire mesurée :** environ 430 Mi pour le broker, 310 Mi pour l'entity operator et 260 Mi pour l'opérateur Strimzi. Chaque nœud reste sous 30 % de ses 4 Go.

## 5. Séance de test T28 : photo.stored → reconnaissance → faces.recognized (Sprint 05)

Outil pour tester le service de reconnaissance de C seul, avec une photo déjà dans Swift : `scripts/kafka/t28_session.py`. Il joue le storage-worker en amont (publie `photo.stored`) et le service de présences en aval (lit `faces.recognized`). Les deux messages sont validés contre les schémas T09. Le consommateur utilise un groupe jetable et ne commite jamais : il ne déplace pas l'offset de T27.

```bash
# candidats.txt : les UUID des étudiants inscrits de la séance (seed LN03), un par ligne
python scripts/kafka/t28_session.py run --session-id <session_id LN03> \n  --object-name LN03/IMG_9560.png --content-type image/png --candidates candidats.txt
```

La commande publie le message, attend la réponse (2 min maximum), puis affiche le statut, les étudiants reconnus avec leur score, les visages inconnus et le JSON complet. Elle renvoie le code 0 si le statut est `COMPLETED`. On peut aussi faire `wait` puis `publish` dans deux terminaux.

**Où joindre Kafka :**

| Où tourne le service de C | `KAFKA_BOOTSTRAP` du service | Où lancer l'outil |
| --- | --- | --- |
| Sur son PC (développement) | `localhost:9092` (docker-compose, mêmes topics que le cluster) | Sur le même PC |
| Dans le cluster (namespace `attendance`) | `attendance-kafka-bootstrap.kafka.svc:9092` | Depuis un pod du cluster : D le lance dans le namespace `kafka` (procédure du §4, étape 3) |

Kafka n'a qu'un listener interne (choix T14) : il n'est pas joignable depuis un PC hors du cluster, même avec Tailscale. Pour le test commun sur le cluster, le service de reconnaissance doit donc tourner dans un pod.

**Vérifié le 04/12/2026** sur le Kafka du docker-compose, avec un faux service de reconnaissance qui répondait à la place de C. Résultat : `photo.stored` publié et conforme, `faces.recognized` reçu et conforme, scores affichés, code de sortie 0.
