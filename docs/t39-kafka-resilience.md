# T39 · Résilience de Kafka (Sprint 08, D)

Objectifs du guide :
1. 3 brokers Strimzi, facteur de réplication 3, `min.insync.replicas` 2 (ou 1 broker documenté comme limite) ;
2. un groupe de consommateurs par service, livraison « au moins une fois » avec traitement idempotent ;
3. test de rafale : 200 photos d'un coup, aucune perdue, la file se vide.

## Point 1 : un seul broker, limite assumée (décidé avec A le 20/12/2026)

Le cluster garde **1 broker**, avec une réplication de 1 et `min.insync.replicas` à 1. C'est l'option prévue par le guide quand les ressources manquent.

- **Raison** : 3 brokers demandent environ 3 Go de RAM en plus (estimation de la T36), ce que les nœuds de 4 Go ne permettent pas. Les 3 VM tournent aussi sur le même PC : 3 brokers ne protégeraient pas d'une panne de ce PC.
- **Conséquence** : si le nœud du broker tombe, la chaîne photo s'arrête jusqu'à son retour. Les messages déjà écrits restent sur le disque de ce nœud (volume `local-path`) et les consommateurs reprennent à leur dernier offset commité. Si ce disque est perdu, les messages non traités le sont aussi.
- **En production** : 3 brokers sur 3 machines, réplication 3, `min.insync.replicas` 2. Le cluster accepte alors la perte d'un broker sans perdre de message confirmé (producteurs en `acks=all`). Les topics existants devraient aussi être réassignés : ajouter des brokers ne réplique pas les partitions déjà créées.

## Point 2 : audit des consommateurs (08/12/2026)

Kafka livre « au moins une fois » : un message peut arriver deux fois. Ça arrive après un crash avant le commit de l'offset, ou pendant un rééquilibrage du groupe, quand des réplicas démarrent ou s'arrêtent (T36, T38). Deux cas à couvrir :
- **doublon successif** : le message est relu après coup ;
- **doublon simultané** : deux pods du même service traitent le même message au même moment.

| Consommateur | Topic lu | Groupe | Commit de l'offset | Doublon successif | Doublon simultané | Ce qu'il publie |
| --- | --- | --- | --- | --- | --- | --- |
| storage-worker (T21) | `photo.uploaded` | `storage-worker` | manuel, après traitement | `processed_events` ; chaque étape se rejoue sans effet : même objet Swift, upsert `class_photos`, `ON CONFLICT` | sans danger : toutes les étapes sont idempotentes | `photo.stored`, `event_id` = uuid5 de l'événement reçu |
| face-recognition (T28) | `photo.stored` | `face-recognition-service` | manuel, après publication | `faces.processed_events` | verrou `pg_advisory_xact_lock` sur l'`event_id`, dans la transaction | `faces.recognized`, `event_id` = uuid5 de l'événement reçu |
| reference-embedding-worker (T18) | `reference.photo.uploaded` | `reference-embedding-worker` | manuel, après traitement | embedding déjà présent pour ce portrait → ignoré | lignes `consents` et `reference_photos` verrouillées (`FOR UPDATE`) | rien |
| attendance-service (T27, T32) | `faces.recognized` | `attendance-service` | manuel, après traitement | `INSERT … ON CONFLICT DO NOTHING RETURNING` dans la même transaction | même mécanisme, atomique | `attendance.generated`, `event_id` = uuid5 de la séance |
| notification-service (T29) | `attendance.generated`, `notification.requested` | `notification-service` | manuel, après traitement | `processed_events` + notification `UNIQUE(source_event_id)` : un e-mail déjà parti n'est pas renvoyé | **corrigé dans cette PR** (voir ci-dessous) | rien (e-mail) |

**Conclusion :**
- un groupe par service : oui, 5 groupes distincts ;
- commit manuel de l'offset seulement après le traitement, partout ;
- tout ce qui est republié porte un `event_id` déterministe (uuid5) : un retraitement produit le même `event_id`, que le service suivant reconnaît comme doublon ;
- les doublons successifs sont déjà couverts par des tests dans chaque service.

### Le cas corrigé : deux e-mails pour le même message
Avec 2 réplicas de notification-service, deux pods pouvaient traiter le même `attendance.generated` en même temps :
- les deux trouvaient la notification `PENDING` ;
- les deux envoyaient l'e-mail.

Correction dans `app/notifier.py` et `app/repository.py` :
- avant de traiter un message, le pod prend un verrou PostgreSQL sur son `event_id` (`pg_try_advisory_lock`) ;
- si un autre pod l'a déjà, le message est relu plus tard (`TransientError`, offset non commité). Au nouvel essai, il est déjà traité, donc ignoré ;
- le verrou est lié à la connexion : PostgreSQL le libère tout seul si le pod meurt.

C'est le même principe que le verrou de face-recognition.

**Vérifié :**
- 2 nouveaux tests : un autre pod tient le message, donc aucun e-mail ; et le verrou est libéré même en cas d'erreur. 55 tests OK ;
- sur un vrai PostgreSQL, avec deux connexions jouant les deux pods :
  - le pod A obtient le message, le pod B non ;
  - le pod B l'obtient une fois que A a fini ;
  - le pod B l'obtient aussi quand A meurt en tenant le verrou.

### Limites assumées
- **SMTP** : si le pod meurt entre l'envoi de l'e-mail et l'écriture « SENT », l'e-mail repartira au redémarrage. Aucun serveur SMTP ne permet d'envoyer « exactement une fois ». On garde donc le doublon rare plutôt que la perte.
- **reference-embedding-worker** : pas de contrainte `UNIQUE (reference_photo_id, model_version)` sur `faces.embeddings`. Les verrous de ligne suffisent aujourd'hui ; une contrainte serait une protection de plus, à proposer à C.
- **storage-worker** : rejouer un message remet à zéro le `delete_at` de la photo (durée de conservation recalculée). L'effet est négligeable : quelques secondes de plus.

## Point 3 : test de rafale (`scripts/kafka/t39_rafale.py`)

Le script joue le rôle d'attendance-service au moment de l'upload : il publie **d'un coup** N messages `photo.uploaded` (image et en-têtes validés contre le schéma T09), répartis à tour de rôle sur plusieurs séances. Il suit ensuite la vraie chaîne, sans la toucher :

```
photo.uploaded ─ storage-worker ─▶ photo.stored ─ face-recognition ─▶ faces.recognized ─ attendance-service
```

- Toutes les `--interval` secondes, il mesure la **file d'attente (lag)** de chaque groupe : les messages écrits mais pas encore traités, c'est-à-dire la fin du topic moins l'offset commité. La mesure est en lecture seule : le script ne rejoint pas les groupes des services.
- Il compte les photos de la rafale vues dans `photo.stored` et `faces.recognized` (par `photo_id`), et repère les doublons.
- Il s'arrête quand les N photos sont reconnues **et** que les 3 files sont vides : code 0. Sinon, au `--timeout`, code 1. Les photos encore dans Kafka à ce moment sont dites « en attente », pas « perdues ».
- `--csv` enregistre les mesures pour les graphiques de la T40 (files et photos reconnues dans le temps).

**Pourquoi plusieurs séances :** un message est rangé dans une partition d'après sa séance (clé `session_id`). Avec une seule séance, une seule partition de `photo.stored` est remplie, donc un seul pod de reconnaissance travaille, même avec l'autoscaling de la T38. Il faut **au moins 6 séances** pour remplir les 6 partitions.

### Répétition sur le Kafka local (08/12/2026)
Option `--simulate` : trois faux services avec les vrais noms de groupes, qui commitent après traitement comme les vrais. Elle est **refusée hors du Kafka local** : sur le cluster, ces faux services voleraient les messages des vrais.

```sh
docker compose -f docker-compose.dev.yml up -d --wait kafka
docker compose -f docker-compose.dev.yml run --rm --no-deps kafka-init
docker run --rm --network attendance-dev_default -v "$PWD:/repo" -w /repo -e KAFKA_BOOTSTRAP=kafka:29092 \
  python:3.12-slim sh -c "pip install -q -r scripts/kafka/requirements.txt && \
  python scripts/kafka/t39_rafale.py run --simulate --count 200 --interval 2 --csv /repo/t39-local.csv"
```

(Dans un conteneur, parce que Smart App Control bloque la bibliothèque Kafka de Python sur le poste Windows.)

Résultat : **200 photos de 2 Mo écrites en 1,7 s** (`acks=all`), 200 stockées, 200 reconnues, **0 perdue, 0 doublon**, les 3 files vides au bout de **12 s**. Files les plus longues : storage 128, reconnaissance 97.

| t (s) | file storage | file reconnaissance | file attendance | stockées | reconnues |
| --- | --- | --- | --- | --- | --- |
| 2 | 128 | 42 | 0 | 0 | 0 |
| 4 | 56 | 77 | 0 | 144 | 65 |
| 6 | 0 | 97 | 0 | 200 | 101 |
| 8 | 0 | 62 | 0 | 200 | 136 |
| 10 | 0 | 26 | 0 | 200 | 172 |
| 12 | 0 | 0 | 0 | 200 | 200 |

Kafka absorbe la rafale : les 200 messages sont écrits presque instantanément, puis chaque service vide sa file à son rythme.

Contrôles faits :
- délai trop court → « ÉCHEC », photos « en attente » ;
- fichier qui n'est pas une image → message d'erreur ;
- `--simulate` vers l'adresse du cluster → refusé.

### Résultat sur le cluster (20/12/2026, 19:25 UTC)
Conditions : 10 séances du module `T39-TEST`, une photo de classe en JPEG 1 920 × 2 560 (864 Ko) publiée 200 fois, 1 broker, 2 storage-workers, reconnaissance en autoscaling de 2 à 5 pods (T38).

**200 photos publiées, 200 stockées, 200 reconnues (`COMPLETED`), 0 perdue, 0 doublon.** Les 3 files sont vides au bout de **389 s** (6 min 29 s). Écriture des 200 messages dans Kafka : 22 s (`acks=all`). Files les plus longues : storage 67, reconnaissance 191.

| t (s) | file storage | file reconnaissance | file attendance | stockées | reconnues |
| --- | --- | --- | --- | --- | --- |
| 23 | 67 | 131 | 0 | 1 | 0 |
| 33 | 0 | 191 | 0 | 200 | 9 |
| 74 | 0 | 170 | 0 | 200 | 30 |
| 135 | 0 | 131 | 0 | 200 | 69 |
| 196 | 0 | 86 | 0 | 200 | 114 |
| 257 | 0 | 49 | 0 | 200 | 151 |
| 319 | 0 | 23 | 0 | 200 | 177 |
| 389 | 0 | 0 | 0 | 200 | 200 |

- **Kafka absorbe la rafale** : toutes les photos sont stockées en 33 s, puis la reconnaissance, plus lente, vide sa file à son rythme.
- **L'autoscaling suit** : le CPU dépasse 140 % de la requête (seuil 70 %) et la reconnaissance passe de 2 à 5 pods en moins de 2 minutes.
- **La fin est plus lente** : 10 séances sur 6 partitions donnent des partitions inégales. C'est l'explication probable : en fin de test, une partie des pods n'a plus de travail.

Limites de la mesure : la même photo est répétée 200 fois ; le script publie directement dans Kafka, donc l'API d'upload n'est pas testée (c'est le rôle de la T40) ; les files sont relevées toutes les 10 s, et le relevé de l'autoscaling a un trou entre 19:25:50 et 19:27:14 (liaison lente).

Mesures : `docs/captures/sprint08/t39-rafale.csv` (files) et `t39-rafale-hpa.csv` (CPU et pods).

### Refaire le test sur le cluster
1. Créer **10 séances dédiées au test**, sur un module de test, **pas sur LN04-TEST**. Utiliser la page web ou l'API, puis mettre leurs UUID dans `seances.txt`.
   Le script écrit directement dans Kafka, sans passer par les contrôles de l'API. Or le storage-worker accepte une photo dès que la séance existe, **même si elle est terminée** (remarque de B). Sur une séance de la démo, les 200 photos s'ajouteraient à sa liste.
2. Depuis un pod du namespace `kafka`, comme pour le test T28 :
   ```sh
   KAFKA_BOOTSTRAP=attendance-kafka-bootstrap.kafka.svc:9092 python scripts/kafka/t39_rafale.py run \
     --sessions seances.txt --photo LN04_IMG_9719.jpg --count 200 --interval 10 --csv t39-rafale.csv
   ```
3. Vérifier que l'autoscaling de la T38 est actif (`kubectl -n attendance get hpa`) et que personne ne fusionne de PR pendant le test : chaque fusion redémarre les pods. Durée mesurée avec 2 à 5 pods : environ 6 min 30 s.
4. Les 200 photos sont effacées de Swift par la règle de conservation de la T31.

## `user-operator` en boucle de redémarrage (20/12/2026)

Constat sur le cluster : dans le pod `attendance-entity-operator`, le conteneur `user-operator` a redémarré 76 fois en 16 jours (4 fois pour `topic-operator`, dans le même pod).

- **Cause directe** : la sonde liveness échoue (connexion refusée, puis HTTP 500), donc Kubernetes arrête le conteneur (code de sortie 0, pas de manque de mémoire signalé).
- **Cause probable, non prouvée** : un démarrage Java trop lent avec 250m de CPU quand le cluster est chargé ou vient de redémarrer.
- **Effet** : aucun sur les messages. Le broker et les 7 topics restent prêts. Mais le pod est souvent affiché en erreur, et il consomme de la RAM.

Ce composant gère les ressources `KafkaUser`. Le projet n'en a aucune (ni dans le dépôt, ni sur le cluster). Il est donc **retiré** de `k8s/kafka/10-kafka.yaml` au lieu d'ajuster ses sondes. `topic-operator`, qui gère les topics, reste en place.

Ces manifestes ne sont pas gérés par Argo CD. Après la fusion, les appliquer et vérifier :
```sh
kubectl apply -f k8s/kafka/10-kafka.yaml
kubectl -n kafka get pods          # attendance-entity-operator : 1/1, sans redémarrage
kubectl -n kafka get kafkatopic    # 7 topics READY=True
```
