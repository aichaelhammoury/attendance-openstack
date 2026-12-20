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

Le relevé du nombre de pods, du CPU du HPA et du lag Kafka se fait avec `tests/load/t40_metrics.py`, et les graphiques avec `tests/load/t40_graphs.py` (T40). Les résultats seront ajoutés ici.

## Limites

- Le CPU ne reflète la file d'attente qu'indirectement. Le bonus **KEDA** ferait monter les pods selon le lag de `photo.stored`. Il n'est pas installé, pour garder la mémoire des workers libre.
- Si un worker tombe (T36), les pods de reconnaissance restants n'ont plus que 4 Go pour tout le système. Le HPA peut alors demander des pods qui resteront en `Pending` faute de mémoire. Kafka garde les photos en attente : aucune n'est perdue, le traitement est seulement plus lent.
