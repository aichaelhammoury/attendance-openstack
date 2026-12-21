# T36 — Haute disponibilité (Sprint 08, A)

Objectif : l'application continue de répondre quand un pod ou une VM worker tombe.

## 1. Point de départ (inventaire du 20 déc. 2026)

| Composant | Pods | Nœud(s) | Si ce nœud tombe |
|---|---|---|---|
| auth-service | 2 | k8s-cp, k8s-worker-1 | continue |
| student-service, attendance-service, web | 1 chacun | k8s-cp | coupé |
| storage-worker, face-recognition-service | 1 chacun | k8s-worker-1 | coupé |
| Traefik (Ingress), CoreDNS (noms internes) | 1 chacun | un seul nœud | **toute** l'application coupée |
| PostgreSQL | 1 | k8s-cp | coupé (T37, B) |
| Kafka (broker) | 1 | k8s-worker-1 | chaîne photo arrêtée |

## 2. Changements

| Fichier | Rôle |
|---|---|
| `k8s/apps/base/student-service/deployment.yaml`, `storage-worker/deployment.yaml`, `sprint05.yaml` (attendance-service, web) | **2 réplicas** |
| idem + `auth-service`, `face-recognition-service` | répartition sur des nœuds différents (`topologySpreadConstraints` + anti-affinité *preferred*) et **basculement en 30 s** |
| `k8s/apps/base/ha/pdb.yaml` | PodDisruptionBudget `minAvailable: 1` (auth, student, attendance, web, storage-worker) |
| `k8s/platform/traefik-ha.yaml` | Traefik à 2 pods (valeurs Helm fusionnées par k3s, avec son propre PDB) |
| `infra/k3s/t36-platform-ha.sh` | applique Traefik et passe CoreDNS à 2 pods sur des nœuds différents |
| `infra/k3s/t36-panne.sh` | test de panne avec sondes continues |

Choix :
- **Anti-affinité « preferred » et non « required »** : il n'y a que 3 nœuds (dont k8s-cp, qui accepte aussi des
  pods). En « required », un pod resterait `Pending` si un nœud est plein ou en panne.
- **Basculement en 30 s** : par défaut, Kubernetes attend 5 min avant de recréer ailleurs les pods d'un nœud
  injoignable (`tolerationSeconds: 300`). Les services critiques l'abaissent à 30 s.
- **Répartition de charge** : chaque Service Kubernetes répartit les requêtes entre ses pods prêts ; l'Ingress
  Traefik (2 pods) répartit entre les Services. Un pod qui échoue à sa sonde `readiness` sort du Service.
- **Consommateurs Kafka à 2 réplicas** (storage-worker, attendance-service) : sans risque, car ils sont
  idempotents (`processed_events`) et le groupe de consommateurs partage les partitions.
- **face-recognition-service** : son nombre de pods est piloté par le HPA de T38 (#72) ; T36 demande un minimum
  de 2 (`minReplicas: 2`) pour la haute disponibilité.
- **Budget mémoire** : environ 0,6 Gi de plus sur tout le cluster ; usage réel des workers 22 à 30 % (20 déc.).

**Correctif (20 déc.) — Argo CD et le nombre de réplicas.** L'application Argo CD (`k8s/argocd/apps/attendance.yaml`,
T30) ignorait `/spec/replicas` pour **tous** les Deployments (`ignoreDifferences` + `RespectIgnoreDifferences`),
pour laisser la main à l'autoscaling. Résultat : après la fusion de T36, Argo CD affichait `Synced` mais les services
existants restaient à 1 pod. L'exception est maintenant limitée à `face-recognition-service`, le seul avec un HPA
(T38). Ce fichier n'est pas synchronisé par Argo CD : l'appliquer avec `kubectl apply -f k8s/argocd/apps/attendance.yaml`.

**Pas de pod de l'application sur k8s-cp (20 déc., demande de E après T40).** Pendant le test de charge,
des pods de la reconnaissance et d'attendance-service tournaient sur le control-plane. Les 6 Deployments de
l'application ont maintenant une `nodeAffinity` obligatoire « pas de rôle control-plane ». On n'utilise pas de
taint stricte sur le nœud : PostgreSQL a son volume local-path sur k8s-cp et ne pourrait plus redémarrer.
Conséquence : pendant la panne d'un worker, toute l'application tient sur l'autre worker (4 Go). La
reconnaissance garde ses 2 pods, mais le HPA ne peut plus monter jusqu'à 5 (pods en `Pending`).

**Répartition pendant les mises à jour (21 déc. 2026).** Après la fusion de la #87, `web` et `attendance-service` avaient leurs 2 pods sur le même worker. Pendant une mise à jour progressive, les nouveaux pods sont placés pendant que les anciens tournent encore : la règle de répartition et l'anti-affinité comptaient ces anciens pods et envoyaient les deux nouveaux sur l'autre nœud. Correctif : `matchLabelKeys: [pod-template-hash]` dans `topologySpreadConstraints` et dans `podAntiAffinity` des 6 Deployments, pour ne compter que les pods de la même version. Sans lui, le regroupement revenait à chaque fusion sur `main` (le job `deploy-tags` redémarre tous les pods). Corrigé à la main le jour même en supprimant un pod de chaque service ; validé avec `kubectl apply --dry-run=server`.

## 3. Mise en place

1. Fusionner la PR : Argo CD applique les réplicas, la répartition et les PDB (namespace `attendance`).
2. Composants de k3s (hors Argo CD), par A avec le kubeconfig admin :
   ```bash
   bash infra/k3s/t36-platform-ha.sh
   ```
   **À relancer après chaque redémarrage** : CoreDNS est un addon de k3s, remis à 1 pod au démarrage de k8s-cp.
3. Vérifier la répartition :
   ```bash
   kubectl -n attendance get pods -o custom-columns=POD:.metadata.name,NOEUD:.spec.nodeName | sort -k2
   kubectl -n attendance get pdb
   ```

## 4. Tests de panne

```bash
bash infra/k3s/t36-panne.sh pod                 # suppression d'un pod de chaque service
bash infra/k3s/t36-panne.sh vm k8s-worker-0     # arrêt de la VM dans Nova (~6 min), puis redémarrage
```
Le script sonde `https://attendance.local` toutes les 0,5 s pendant le test (`/api/...` : 401 attendu, `/` :
200 attendu) et donne, par chemin, le nombre de sondes réussies et la fenêtre des échecs. Garder la sortie
(`~/attendance-preuves/t36-panne-*.txt`) et un enregistrement d'écran pour la soutenance.

Ce qu'on attend :
- **pod** : aucun échec (l'autre pod répond pendant que le premier est recréé) ;
- **VM** : quelques échecs pendant environ 40 à 60 s (le temps que Kubernetes déclare le nœud `NotReady` et
  retire ses pods des Services), puis 100 % ; les pods du nœud arrêté sont recréés ailleurs 30 s plus tard.

Résultats : section 6 (à compléter après les tests).

## 5. Limites assumées

| Limite | Conséquence | En production |
|---|---|---|
| **Un seul control-plane** (k8s-cp) | si k8s-cp tombe, plus d'API Kubernetes ni de planification ; les pods déjà lancés sur les workers continuent | 3 serveurs k3s avec etcd intégré (bonus, RAM insuffisante ici) |
| **Entrée HTTPS par l'IP flottante de k8s-cp** (172.24.4.202) | la panne de k8s-cp coupe aussi l'entrée | répartiteur de charge Octavia (bonus) ou IP virtuelle |
| **Kafka : un seul broker** (réplication 1) | la panne de son nœud arrête la chaîne photo jusqu'à son retour ; aucune donnée perdue (volume local-path) | 3 brokers, réplication 3 (environ 3 Go de RAM en plus) |
| **PostgreSQL : une seule instance** | API indisponible pendant la panne de son nœud | primaire + réplica : T37 (B) |
| **Volumes local-path** | un pod avec volume (PostgreSQL, Kafka) ne peut pas changer de nœud | stockage partagé (Cinder CSI) |
| **Un seul hôte physique** (DevStack dans WSL) | la panne du PC arrête tout | plusieurs hôtes / zones de disponibilité |

C'est pourquoi le test de panne arrête **k8s-worker-0** (sans état) : l'objectif de T36 est de montrer que les
services sans état basculent ; les composants avec état relèvent des limites ci-dessus.

## 6. Résultats

Sondes toutes les 0,5 s sur `https://attendance.local` (4 chemins). Sorties complètes :
[`docs/captures/sprint08/t36-panne-pod.txt`](captures/sprint08/t36-panne-pod.txt) et
[`docs/captures/sprint08/t36-panne-vm.txt`](captures/sprint08/t36-panne-vm.txt).

| Test (20 déc. 2026) | Réplicas | Disponibilité | Détail |
|---|---|---|---|
| Suppression d'un pod par service (18:34) | **1** (avant T36 effective) | 82,1 % | 16 à 19 s de coupure par service ; auth-service (déjà à 2 pods) : 0 échec |
| Suppression d'un pod par service (19:03) | **2** | **99,0 %** | 1 à 2 s d'échecs isolés par chemin ; auth-service : 0 échec |
| VM k8s-worker-0 arrêtée 4 min dans Nova (19:04) | **2** | **98,9 %** | 3 à 5 échecs par chemin sur 401 sondes, juste après l'arrêt |

Déroulé du test de VM : nœud `NotReady` après 54 s ; 30 s plus tard, les 5 pods de worker-0 sont recréés sur
worker-1 ; Traefik et CoreDNS répondent par leur pod de worker-1. L'application n'est jamais coupée : les seuls
échecs viennent des requêtes envoyées aux pods de worker-0 avant que Kubernetes ne le déclare mort.

Après le retour de worker-0, Kubernetes ne redéplace pas les pods : les rééquilibrer avec
`kubectl -n attendance rollout restart deploy/<service>`.

