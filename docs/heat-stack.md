# Image Glance + template Heat (T15, Sprint 03)

Responsable : E. Prérequis : DevStack avec Heat (T06, A), `user-e` dans le projet `attendance` (T07), réseau du projet (T10, E).

> **État (26/11/2026)** : template et script écrits et vérifiés hors ligne (syntaxe Bash, YAML lu par `python-heatclient`). **Pas encore lancés sur le DevStack** (éteint) : résultats en section 6.

## 1. Ce qui est créé

| Ressource | Nom | Valeur | Rôle |
| --- | --- | --- | --- |
| Image Glance | `ubuntu-22.04` | Ubuntu 22.04 cloud image (qcow2, ~650 Mo), privée au projet | Le système des VM Kubernetes (CirrOS ne suffit pas pour k3s) |
| Stack Heat | `k8s` | `infra/heat/k8s-cluster.yaml` | Crée et supprime tout le reste d'un bloc |
| VM control-plane | `k8s-cp` | `ds4G` (4 Go, 4 vCPU, 20 Go), IP flottante | Le futur serveur k3s (API Kubernetes 6443) |
| VM workers | `k8s-worker-0`, `k8s-worker-1` | `ds4G`, IP privée seulement | Les futurs nœuds qui font tourner les services |
| Security group | `k8s-internal` | TCP/UDP/ICMP **entre les 3 VM uniquement** | Trafic interne du cluster (kubelet 10250, flannel 8472/udp…) |

Réutilisés de T10 (non créés, non supprimés par la stack) : `private-net`, `private-subnet`, `attendance-router`, `attendance-sg` (22, 443, 6443) et la clé `attendance-e`.

```mermaid
flowchart LR
  subgraph public["public 172.24.4.0/24"]
    FIP["IP flottante"]
  end
  R["attendance-router (T10)"]
  subgraph private["private-net 10.0.0.0/24 (T10)"]
    CP["k8s-cp<br/>control-plane"]
    W0["k8s-worker-0"]
    W1["k8s-worker-1"]
  end
  FIP --- R --- CP
  CP <-->|k8s-internal| W0
  CP <-->|k8s-internal| W1
  W0 <-->|k8s-internal| W1
```

## 2. Choix techniques

- **Flavors** : le budget de T01 prévoit 3 Go (control-plane) + 2 × 5 Go (workers). `user-e` ne peut pas créer de flavor (réservé à `admin`). On prend donc la flavor DevStack existante la plus proche, `ds4G`, pour les 3 VM : 12 Go au total, contre 13 Go dans le budget. Si A crée des flavors sur mesure, il suffit de lancer `FLAVOR_CP=<nom> FLAVOR_WORKER=<nom> bash infra/heat/deploy.sh create`.
- **Une seule IP flottante**, sur le control-plane, pour SSH et `kubectl`. Les workers restent privés : on les joint en rebond (`ssh -J ubuntu@<IP flottante> ubuntu@10.0.0.x`). Cela économise les IP et réduit la surface exposée.
- **Deux security groups par VM** : `attendance-sg` (T10) pour l'accès depuis l'extérieur, et `k8s-internal` (créé par la stack) qui laisse les nœuds se parler entre eux. k3s a besoin de ports internes qu'on ne veut pas ouvrir à tout le monde.
- **cloud-init** : désactive le swap, que Kubernetes refuse, et règle le fuseau horaire. k3s lui-même est installé au Sprint 04 (T16).
- **Image privée** : `user-e` n'a pas le droit de publier une image publique. Une image privée suffit au projet `attendance`. Le script vérifie le SHA256 officiel d'Ubuntu avant l'envoi.

## 3. Utilisation

```bash
export OS_CLOUD=attendance-e            # ou : source ~/devstack/openrc user-e attendance
bash infra/heat/deploy.sh check         # prérequis : réseau T10, flavors, clé, Heat, quotas
bash infra/heat/deploy.sh image         # une seule fois : Ubuntu 22.04 dans Glance
bash infra/heat/deploy.sh create        # 1 control-plane + 2 workers
bash infra/heat/deploy.sh status        # état, IP, commande SSH
bash infra/heat/deploy.sh recreate      # preuve de reproductibilité : suppression puis recréation
bash infra/heat/deploy.sh delete        # libère la RAM (le réseau de T10 reste)
```

Le CLI a besoin de `python-heatclient` (`pip install python-heatclient`) pour la commande `openstack stack`.

**Depuis le PC de E (via Tailscale)** : comme en T10, le catalogue annonce l'adresse interne de WSL. Il faut ajouter dans `~/.config/openstack/clouds.yaml` :

```yaml
    orchestration_endpoint_override: http://100.121.161.27/heat-api/v1/%(project_id)s
```

## 4. Problèmes possibles

| Symptôme | Cause probable | Solution |
| --- | --- | --- |
| `deploy.sh check` : « Heat refuse » | `user-e` n'a pas le droit de créer des stacks | A (admin) : `openstack role add --project attendance --user user-e heat_stack_owner` (prévu dans `docs/t07-iam-keystone.md`) |
| Stack `CREATE_FAILED` : « No valid host » | Plus assez de RAM dans WSL | Vérifier que WSL a 24 Go (T01, `.wslconfig`), supprimer `test-vm`, ou prendre une flavor plus petite (`ds2G`) |
| Stack `CREATE_FAILED` : « Quota exceeded » | Quota de cores ou de RAM du projet | `openstack quota show` ; A augmente le quota du projet `attendance` |
| `ssh` vers l'IP flottante impossible depuis le PC | IP flottantes internes à WSL (constat T10) | SSH depuis l'hôte DevStack |
| VM démarrée mais sans réseau | Ubuntu met 1 à 2 minutes à démarrer (cloud-init) | Attendre, puis `openstack console log show k8s-cp` |

## 5. Lien avec les sprints suivants

- **Sprint 04 (T16, A)** : installer k3s sur `k8s-cp`, puis joindre les 2 workers. Le port 6443 est déjà ouvert (T10).
- **Sprint 10 (T46)** : ajuster les flavors d'après les mesures Grafana. Il suffit de changer `FLAVOR_*` et de relancer `recreate`.

## 6. Résultats

| Test | Résultat | Date |
| --- | --- | --- |
| `deploy.sh check` (prérequis) | ⏳ | |
| Image `ubuntu-22.04` dans Glance (`active`) | ⏳ | |
| `deploy.sh create` : stack `CREATE_COMPLETE`, 3 VM `ACTIVE` | ⏳ | |
| SSH `ubuntu@<IP flottante>` + `ping` d'un worker depuis le control-plane | ⏳ | |
| `deploy.sh recreate` : suppression puis recréation identique | ⏳ | |
| `deploy.sh delete` : RAM libérée | ⏳ | |

Captures à prendre (dans `docs/captures/heat/`) : Horizon → Orchestration → Stacks (`CREATE_COMPLETE`), topologie de la stack, Instances (3 VM `Active`), terminal SSH.
