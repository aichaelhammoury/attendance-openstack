# T40 · Tests de charge (Sprint 08, E)

Objectif : montrer que l'application tient quand **beaucoup d'enseignants envoient leurs photos en même temps**, et produire les graphiques (pods, lag Kafka, temps de réponse) pour le rapport et les slides.

T40 mesure le travail des autres tâches du sprint :

| Tâche | Responsable | Ce que T40 montre |
| --- | --- | --- |
| T38 · HPA de la reconnaissance (1 à 5 pods, 70 % CPU) | C | les pods **augmentent puis diminuent** avec la charge |
| T39 · Kafka 3 brokers, rafale de 200 photos | D | le **lag** monte pendant la rafale puis **revient à 0** (aucune photo perdue) |
| T36 · Réplicas et répartition de charge | A | le **temps de réponse** de l'upload reste stable |

> **État (20/12/2026)** : essais réels faits sur le cluster (scénarios `fumee` et `montee`), avec le HPA de T38 (2 à 5 pods) et le module de test `T39-TEST`. Résultats et graphiques au §5, problèmes trouvés au §5.2.

## 1. Les outils (`tests/load/`)

| Fichier | Rôle |
| --- | --- |
| `t40_upload.js` | Script **k6**. Chaque utilisateur virtuel joue un enseignant : séance → photos (`POST /photos`) → `POST /close`, par les mêmes API publiques que la page web et T35. La connexion se fait **une seule fois** au début du test (voir ci-dessous). |
| `t40_metrics.py` | Relevé du cluster toutes les 5 s, en lecture seule : pods de reconnaissance (demandés et prêts), CPU vu par le HPA, lag Kafka de `photo.uploaded`, `photo.stored` et `faces.recognized`. Seule dépendance : `kubectl`. |
| `t40_graphs.py` | Assemble le CSV de k6 et celui du relevé en PNG sur le même axe de temps (pods, lag, temps de réponse, et une image combinée). |
| `test_t40_outils.py` | Tests sans cluster (lecture des sorties Kafka, Kubernetes et k6), lancés en CI. |

Pourquoi **k6** : un seul exécutable (pas de dépendance Python à installer), scénarios en paliers intégrés, seuils de réussite qui font échouer le test automatiquement.

### Les trois scénarios (`-e SCENARIO=...`)

| Scénario | Charge | Sert à |
| --- | --- | --- |
| `fumee` | 1 enseignant, 1 séance | vérifier la connexion, le module et la photo avant un vrai test |
| `montee` (défaut) | 1 → `VUS_MAX` enseignants (20 par défaut) : 2 min de montée, 3 min jusqu'au maximum, 5 min de plateau, 2 min de descente ; `PHOTOS_PAR_SEANCE` photos par séance (3 par défaut, 5 au plus) avec 1 s entre deux photos | graphique **pods qui montent puis redescendent** (T38) |
| `rafale` | `RAFALE` photos (200 par défaut) d'un coup : 40 séances de 5 photos envoyées en parallèle, sans pause | **rafale de 200 photos absorbée par Kafka** (T39 §3) |

**Rafale T39 et rafale T40 sont complémentaires.** `scripts/kafka/t39_rafale.py` (D) publie les 200 messages **directement dans Kafka** et compte chaque photo à chaque étape : il prouve qu'aucune n'est perdue. Le scénario `rafale` de T40 envoie les 200 photos **par l'API publique**, comme 40 enseignants : il mesure en plus l'upload (attendance-service, Ingress) et produit les graphiques. Les deux CSV peuvent figurer côte à côte dans le rapport.

**Une seule connexion pour tout le test.** auth-service accepte 5 tentatives de connexion par minute et par IP, réussies ou non (contrat T04, `LOGIN_RATE_LIMIT`). Si chaque utilisateur virtuel se connectait, 35 des 40 de la rafale recevraient un 429 (relu par D dans la #71). Le script se connecte donc une fois dans `setup()` et tous les utilisateurs virtuels partagent le jeton. Il est valable 15 min et le scénario le plus long (`montee`) dure 13 min. Au-delà de 14 min, ou au premier 401, k6 arrête le test avec un message clair.

### Critères de réussite (seuils k6)

- moins de 1 % d'uploads en erreur (`http_req_failed{etape:upload}`) ;
- 95 % des uploads en moins de 3 s (`t40_upload_ms`) ;
- plus de 99 % des vérifications réussies (`checks`).

Si un seuil n'est pas atteint, k6 se termine avec un code d'erreur et l'indique dans son résumé.

À vérifier en plus avec le relevé : le lag de `photo.stored` **revient à 0** après le test (aucune photo perdue ni bloquée), et le nombre de pods **redescend** à 2, le minimum du HPA (T38 attend 2 min de calme, puis retire 1 pod par minute).

## 2. Prérequis

| Quoi | Qui | Comment |
| --- | --- | --- |
| Cluster allumé, application déployée | A | `kubectl get pods -n attendance` : tout en `Running` |
| Compte enseignant et **module de test** | B | `teacher-demo`, mais un **module de test dédié**, pas LN04 : sinon des dizaines de séances « T40 » rempliraient la liste de `teacher-demo` avant la démo. Le même module sert à la rafale T39 de D. |
| Photo(s) de groupe | C | photos de test du jeu LN, **jamais commitées** (visages d'étudiants) |
| HPA de la reconnaissance | C (T38) | `kubectl -n attendance get hpa` |
| Kafka 3 brokers | D (T39) | `kubectl -n kafka get pods` |
| k6 | E | Windows : `winget install k6 --source winget` ; Ubuntu : paquet `k6` du dépôt officiel Grafana |
| matplotlib | E | `pip install "matplotlib>=3.10"` (seulement pour les graphiques) |

**D'où lancer k6.** Le plus fiable est un poste qui atteint directement l'Ingress (par exemple la VM `k8s-cp` ou une VM de test du réseau `private-net`). Le `kubectl port-forward` de T35 marche pour `fumee`, mais il fait passer tout le trafic par un seul tunnel : pour `montee` et `rafale` il devient lui-même le goulet et fausse les temps de réponse. Si on n'a pas le choix, l'écrire dans les résultats.

## 3. Lancer un test

Deux terminaux, sur un poste avec `kubectl` configuré sur le cluster.

**Terminal 1 — relevé du cluster** (à lancer avant k6, à arrêter avec Ctrl+C environ 5 min après la fin de k6, pour voir la file se vider et les pods redescendre) :

```bash
python tests/load/t40_metrics.py --sortie resultats/montee-metriques.csv
```

**Terminal 2 — charge k6** :

```bash
export T40_PASSWORD='…'          # mot de passe de teacher-demo, jamais dans Git ni en argument
k6 run -e SCENARIO=montee -e VUS_MAX=20 \
  -e BASE_URL=https://attendance.local -e INSECURE=1 \
  -e USERNAME=teacher-demo -e MODULE_ID=<UUID du module de test> \
  -e PHOTO=LN04_IMG_9719.png \
  --out csv=resultats/montee-k6.csv --summary-export=resultats/montee-resume.json \
  tests/load/t40_upload.js
```

- Depuis un PC avec port-forward (`kubectl -n kube-system port-forward svc/traefik 8443:443`), ajouter `-e CONNECT_TO=127.0.0.1:8443` : k6 garde le nom `attendance.local` du certificat (comme `--connect-to` de T35).
- `INSECURE=1` : k6 ne sait pas charger la CA de T26 ; le certificat n'est pas vérifié, **uniquement pour ce test**.
- Plusieurs photos : `-e PHOTO=a.png,b.png,c.png` (utilisées à tour de rôle).
- Toujours commencer par `-e SCENARIO=fumee`.

**Graphiques** :

```bash
python tests/load/t40_graphs.py --k6 resultats/montee-k6.csv \
  --metriques resultats/montee-metriques.csv --nom montee --dossier docs/captures/t40
```

Le script affiche aussi les chiffres clés (enseignants max, photos envoyées et refusées, p95 max, pods min/max, lag max et lag final) à reporter dans le tableau du §5.

Recommencer avec `SCENARIO=rafale` et `--nom rafale`.

Les CSV bruts restent dans `resultats/`, ignoré par Git. Seuls les PNG vont dans `docs/captures/t40/`.

## 4. Après le test : nettoyage

Chaque itération crée une séance (salle `T40`) **dans le module de test** et des photos dans Swift. Ces séances ne doivent pas apparaître dans la démo : c'est pour ça qu'on n'utilise pas LN04. Après les essais, les lister avec B et les supprimer, ou les laisser expirer avec la rétention Swift de T31. Ne pas lancer de test de charge **pendant** une démo ou un test de quelqu'un d'autre.

## 5. Résultats

Essais du 20 déc. 2026, module `T39-TEST` (`teacher-demo`), 4 photos de groupe en JPEG 2 560 px (0,76 à 0,89 Mo), lancés depuis le PC de E par `kubectl port-forward` à travers Tailscale (voir la limite au §5.1). Le cluster était au calme avant chaque essai (2 pods, CPU 5 %, files vides), après la rafale T39 de D.

| Scénario | Date | Enseignants max | Photos envoyées / refusées | p95 upload | Pods min → max | Lag `photo.stored` max → fin | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| fumee | 20/12, 19:36 | 1 | 3 / 0 | 0,99 s | 2 → 2 | ~0 → 0 | ✅ 3 seuils sur 3 |
| montee | 20/12, 19:37–19:49 | 20 | 877 / 20 (2,2 %) | 25,2 s | **2 → 5 → 2** | **299 → 0** | ❌ seuils k6 (erreurs et p95) ; ✅ autoscaling et Kafka |
| rafale | — | 40 | — | — | — | — | Non lancée depuis ce poste (§5.1) ; la rafale de 200 photos est prouvée par T39 (D) : 200/200, 0 perte, 0 doublon |

![Montée de charge : pods, lag Kafka et temps d'upload](captures/t40/t40-montee-combine.png)

Graphiques : `docs/captures/t40/t40-montee-combine.png`, et les vues séparées `t40-montee-pods.png`, `t40-montee-lag.png`, `t40-montee-temps-reponse.png`.

**Ce que montre la montée de charge**
- **Autoscaling (T38)** : le CPU passe au-dessus de 70 % dès quelques enseignants ; le HPA demande 4 pods vers 90 s, puis 5 (le maximum). Pendant le plateau, les 5 pods travaillent en même temps, à environ 1 CPU chacun (leur limite) et 505 à 579 Mi de mémoire, sans plantage. Plusieurs enseignants donnent plusieurs séances, donc plusieurs partitions de `photo.stored` : la charge se répartit sur les 5 pods. Les pods redescendent à 2 (une minute par pod) une fois la file vide, environ 21 min après le début.
- **Kafka (T39)** : pendant la charge, les enseignants envoient plus vite que 5 pods ne reconnaissent. La file `photo.stored` monte jusqu'à 299 photos, puis revient à 0 : **aucune photo perdue ni bloquée**. `photo.uploaded` et `faces.recognized` restent proches de 0 : le stockage et l'enregistrement suivent.
- Deux trous dans la courbe du lag : au plus fort de la charge, `kafka-consumer-groups` n'a pas répondu à temps pendant quelques relevés, et 40 s séparent la fin du relevé principal du relevé de suite (fichiers fusionnés).

### 5.1 Limite de la mesure : le tunnel

k6 a envoyé 747 Mo en 12 min, soit **environ 1 Mo/s** : c'est le débit du `kubectl port-forward` à travers Tailscale (relais DERP), pas celui de l'application. Avec 20 enseignants qui envoient chacun une photo de 0,85 Mo, chaque upload attend son tour dans le tunnel. Le p95 de 25 s mesure donc surtout le tunnel : avec 1 enseignant, l'upload prend moins de 1 s.

Les graphes des **pods** et du **lag Kafka** restent valables : ils sont relevés dans le cluster. Pour mesurer le vrai temps d'upload, et lancer le scénario `rafale` (200 photos d'un coup), il faut lancer k6 depuis un poste qui atteint directement l'Ingress (VM du réseau `private-net` ou PC qui héberge DevStack).

### 5.2 Problèmes trouvés par le test

| Problème | Preuve | Correction proposée | Qui |
| --- | --- | --- | --- |
| **Les 2 pods attendance-service ont redémarré** pendant la charge (19:41 et 19:45), d'où les 47 erreurs 502/503 (séance, upload, `/close`) | `lastState: Completed`, code 0, aux heures des erreurs : arrêt par la sonde liveness. Elle exige une réponse de `/health/live` en 1 s (`timeoutSeconds: 1`, 3 échecs) ; sous la charge des uploads, le service n'a pas répondu à temps. Le Deployment n'a **aucune** `resources` (ni request ni limit). | Ajouter des `resources` à attendance-service ; passer le `timeoutSeconds` de la sonde liveness à 3 s ; vérifier que `/health/live` ne dépend pas du travail en cours | B, E |
| **Des pods lourds tournent sur `k8s-cp`** (control-plane) : 2 pods de reconnaissance à ~1 CPU chacun et 1 pod attendance-service | `kubectl get pods -o wide` pendant le test | Empêcher les services de l'application d'aller sur `k8s-cp` (taint du control-plane, ou affinité de nœud), pour que Kubernetes lui-même ne manque pas de CPU | A (T36) |

### 5.3 Nettoyage

Les essais ont créé 300 séances (salle `T40`) dans le module `T39-TEST`, jamais dans LN04-TEST : la démo n'est pas touchée. Leurs lignes restent en base ; les photos sont effacées de Swift au bout de 30 jours (`X-Delete-After` posé par le storage-worker, T31) et occupent d'ici là environ 750 Mo dans `class-photos`. Les CSV bruts et les photos restent sur le PC de E, hors du dépôt.

## 6. Limites assumées

- Charge générée depuis **un seul poste** : on simule des dizaines d'enseignants, pas des milliers ; c'est l'ordre de grandeur d'une école.
- Un seul compte et **une seule connexion** pour tous les utilisateurs virtuels (limite de 5 connexions par minute et par IP) : le test charge l'upload et la reconnaissance, pas auth-service ni Keystone. Tester 40 connexions simultanées voudrait dire 40 IP différentes ou relever la limite, ce qui affaiblirait la protection contre la force brute.
- Le temps de bout en bout (photo → liste P/A) n'est pas mesuré par k6, car il est asynchrone : il se lit sur le graphe du lag (le temps que la file met à revenir à 0). T35 le mesure pour une séance.
- Si T39 garde 1 seul broker Kafka (manque de RAM), la rafale teste quand même la file d'attente, mais pas la tolérance à la panne d'un broker.
