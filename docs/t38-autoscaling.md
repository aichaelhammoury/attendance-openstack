# T38 · Autoscaling de la reconnaissance

Le service de reconnaissance (T28) passe automatiquement de **2 à 5 pods** selon la charge CPU : `HorizontalPodAutoscaler`, cible de **70 %** du CPU demandé. Pour que 5 pods tiennent sur les deux workers, chaque pod réserve maintenant **640 Mi** de mémoire au lieu de 1 280 Mi. C'est possible parce que le worker réduit chaque photo à 2 560 px avant l'analyse.

## Ce qui change

| Fichier | Changement |
| --- | --- |
| `k8s/apps/base/face-recognition-service/hpa.yaml` | HPA `autoscaling/v2` : min 2 (haute disponibilité, T36), max 5, CPU 70 %. Montée de 2 pods par minute au plus, sans attente. Descente de 1 pod par minute après 2 min de calme. |
| `k8s/apps/base/face-recognition-service/deployment.yaml` | La ligne `replicas` est retirée : c'est le HPA qui décide du nombre de pods. Sinon, Argo CD remettrait 1 pod à chaque synchronisation. Mémoire : request 640 Mi, limit 1 Gi (avant : 1 280 / 1 536 Mi). |
| `k8s/apps/base/ha/pdb.yaml` (T36) | PodDisruptionBudget `minAvailable: 1` pour la reconnaissance : un `kubectl drain` n'arrête jamais les 2 pods à la fois. |
| `services/face-recognition-service/app/recognition.py` | `limit_size()` ramène le plus grand côté de la photo à 2 560 px avant la détection, comme la page d'upload. |
| `scripts/t38_memory.py` | Mesure du pic mémoire et du temps par photo, sur les 27 photos du dataset. |

## Pourquoi réduire la photo dans le worker

La page d'upload envoie déjà des JPEG de 2 560 px. Mais l'API accepte aussi des PNG jusqu'à 8 Mo, et une photo de 3 024 × 4 032 analysée en pleine résolution fait monter le pic mémoire à plus de 1,1 Gio. En réduisant la photo dans le worker, la mémoire de chaque pod reste bornée, quelle que soit la photo reçue. T33 a montré que la précision ne change pas à 2 560 px : 122/122 présences et 0 faux présent sur les 5 séances.

Mesures locales (`scripts/t38_memory.py`, 1 thread, 27 photos, pic mémoire du processus) :

| Photo reçue | Analyse | Pic mémoire | Temps par photo |
| --- | --- | --- | --- |
| PNG 3 024 × 4 032 (14 Mo) | pleine résolution (avant T38) | 1 123 Mio | 2,7 à 6,4 s (moyenne 3,9 s) |
| PNG 3 024 × 4 032 (14 Mo) | réduite à 2 560 px par le worker | **563 Mio** | 2,3 à 3,4 s (moyenne 2,9 s) |
| JPEG 2 560 px (0,8 Mo, page d'upload) | telle quelle | **522 Mio** | 1,1 à 2,0 s (moyenne 1,4 s) |

La request de 640 Mi correspond au pic, plus environ 15 %. La limite de 1 Gi laisse de la marge, au cas où le conteneur Linux consommerait un peu plus que Windows. Ces chiffres sont à confirmer avec `kubectl top` pendant le test de charge.

## Pourquoi 5 pods au plus

`photo.stored` a **6 partitions** (`k8s/kafka/20-topics.yaml`). Dans un groupe de consommateurs Kafka, une partition est lue par un seul pod à la fois. Avec 5 pods, chacun lit au moins une partition. Au-delà de 6 pods, certains n'auraient rien à lire. Le budget mémoire suit : 5 × 640 Mi = 3,2 Gi, répartis sur les deux workers par la contrainte `topologySpreadConstraints` déjà en place.

Le HPA calcule l'utilisation par rapport à la request CPU de 500m. Un pod qui traite des photos en continu utilise environ 1 cœur, soit 200 % de sa request. Une rafale de photos fait donc monter le nombre de pods dès la première minute. Quand la file Kafka est vide, les pods redescendent un par un jusqu'à 2. Le minimum est de 2 et non de 1 à la demande de T36 (A) : un pod par worker, grâce à `topologySpreadConstraints`. Si un nœud tombe, l'autre pod continue à lire les 6 partitions pendant que Kubernetes recrée le second. Un pod arrêté termine sa photo et valide son offset avant de s'arrêter (`terminationGracePeriodSeconds: 30`). La livraison au moins une fois et l'idempotence de T28 et T39 évitent les doublons pendant ces rééquilibrages.

## Vérification sur le cluster

Avant le déploiement (20 déc. 2026, kubeconfig en lecture seule `user-c`) :

| Point | Résultat |
| --- | --- |
| metrics-server | `Running` dans `kube-system`. `kubectl top pods` répond dans `attendance` et `kafka`. |
| Partitions de `photo.stored` | 6 (`photo.stored-0` à `photo.stored-5` dans les journaux du broker). |
| Pod de reconnaissance au repos | 19m CPU, 127 Mi de mémoire (modèles chargés). |
| HPA | Absent : il arrive avec cette PR. |


À faire après le déploiement par Argo CD, avec un kubeconfig en lecture seule :

```powershell
kubectl top nodes                                          # metrics-server répond (inclus dans k3s)
kubectl -n attendance get hpa face-recognition-service     # TARGETS cpu: x%/70%, MINPODS 2, MAXPODS 5
kubectl -n kafka get kafkatopic photo-stored -o jsonpath='{.spec.partitions}'   # 6
kubectl -n attendance top pods -l app.kubernetes.io/name=face-recognition-service
```

Test de montée en charge, avec la rafale de T39 (D) ou le scénario k6 de T40 (E) :

```powershell
kubectl -n attendance get hpa face-recognition-service --watch    # REPLICAS passe de 2 à 5, puis redescend à 2
```

Le relevé du nombre de pods, du CPU du HPA et du lag Kafka se fait avec `tests/load/t40_metrics.py`, et les graphiques avec `tests/load/t40_graphs.py` (T40).

### Résultat : rafale T39 du 20 déc. 2026

D a envoyé 200 photos d'un coup à 19:25, toutes stockées dans Swift. Le relevé complet est dans `docs/captures/sprint08/t38-rafale-t39.txt` (toutes les 30 s, `kubectl top` et HPA).

| Heure (environ) | CPU du HPA (cible 70 %) | Pods | Événement du HPA |
| --- | --- | --- | --- |
| 19:25 | 4 % | 2 | Repos, un pod par worker |
| 19:27 | 147 % | 2 → 4 | `cpu resource utilization above target` |
| 19:27–19:29 | 118 à 130 % | 4 → **5** | Maximum atteint |
| 19:29–19:31 | 80 % | 5 | La file se vide |
| 19:32 | 5 % | 5 | File vide, 2 min de calme avant de descendre |
| 19:34–19:36 | 4 à 7 % | 5 → 4 → 3 → **2** | `All metrics below target`, un pod par minute |

- **Les pods augmentent puis diminuent** avec la charge, de 2 à 5 puis retour à 2 en 11 minutes. Il n'y a eu aucun redémarrage, aucun OOMKill et aucun pod en `Pending`.
- **Mémoire réelle : 447 à 546 Mi par pod**, sous la request de 640 Mi et loin de la limite de 1 Gi. Cela confirme la mesure locale (522 Mio pour un JPEG). Avec l'ancienne request de 1 280 Mi, 5 pods n'auraient pas tenu.
- **Un pod occupé utilise environ 970m de CPU**, soit un cœur (OMP_NUM_THREADS=1), c'est-à-dire près de 200 % de sa request.
- **Seuls 3 pods sur 5 ont vraiment travaillé.** `photo.stored` a pour clé `session_id`, donc toutes les photos d'une séance vont dans la même partition, lue par un seul pod. Le parallélisme utile est limité par le nombre de séances traitées en même temps. C'est voulu, puisque l'ordre est garanti à l'intérieur d'une séance. Avec de nombreux enseignants en parallèle (T40), les 6 partitions se remplissent.
- **Photos de la rafale (T31).** Elles ne sont pas effacées tout de suite. Le storage-worker pose `X-Delete-After` à 30 jours sur chaque objet : d'ici là, les 200 photos occupent environ 170 Mo dans `class-photos`. Leurs lignes restent en base, dans les séances du module T39-TEST.
- Le HPA a placé 2 pods sur `k8s-cp`, qui accueille aussi PostgreSQL et l'API Kubernetes. Pendant la rafale, l'API a parfois mis plus de 20 s à répondre. Ce point est à suivre avec T36.

### Résultat : test de charge k6 T40 du 20 déc. 2026

E a lancé le scénario k6 de T40 juste après la rafale. Le relevé commence à 19:49, alors que les pods étaient déjà montés. La montée est connue par les événements du HPA : 2 → 4 vers 19:38, puis 4 → 5 vers 19:39. Le relevé complet est dans `docs/captures/sprint08/t38-k6-t40.txt`.

| Heure | CPU du HPA (cible 70 %) | Pods | Pods occupés (> 500m) |
| --- | --- | --- | --- |
| 19:49–19:51 | 153 à 155 % | 5 | **4** |
| 19:52–19:56 | 79 % | 5 | 2 |
| 19:57–19:58 | 21 % puis 2 % | 5 | 0 |
| 19:58–20:00 | 2 à 7 % | 5 → 4 → 3 → **2** | 0 |

- Avec plusieurs enseignants, donc plusieurs séances, **4 pods sur 5 ont travaillé en même temps**, contre 3 pendant la rafale. Cela confirme que le parallélisme suit le nombre de séances, c'est-à-dire de clés Kafka.
- **Mémoire maximale : 581 Mi**, toujours sous la request de 640 Mi. Aucun redémarrage, aucun OOMKill, aucun pod en `Pending`.
- Retour à 2 pods à 20:00, 2 min après la fin de la charge, comme prévu par `scaleDown`.

## Limites

- Le CPU ne reflète la file d'attente qu'indirectement. Le bonus **KEDA** ferait monter les pods selon le lag de `photo.stored`. Il n'est pas installé, pour garder la mémoire des workers libre.
- Si un worker tombe (T36), les pods de reconnaissance restants n'ont plus que 4 Go pour tout le système. Le HPA peut alors demander des pods qui resteront en `Pending` faute de mémoire. Kafka garde les photos en attente : aucune n'est perdue, le traitement est seulement plus lent.
