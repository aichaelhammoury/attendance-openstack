# Image Glance + template Heat (T15, Sprint 03)

Responsable : E. Prérequis : DevStack avec Heat (T06, A), `user-e` dans le projet `attendance` (T07), réseau du projet (T10, E).

> **État (28/11/2026)** : exécuté sur le DevStack de l'équipe (PC de A, WSL2) avec `user-e`, depuis le PC de E via Tailscale. Image envoyée, stack créée (40 s), supprimée et recréée à l'identique (14 s + 19 s), SSH et réseau validés depuis l'hôte DevStack, puis stack supprimée pour libérer la RAM : résultats en section 6.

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

Constat du 27/11 : le plugin `python-heatclient` du CLI **ignore** cette ligne et appelle quand même l'adresse WSL du catalogue (`Request to http://172.20.208.98/heat-api/... timed out`). Sur le PC de E, on lance donc le CLI via un petit lanceur hors Git, `~/.config/openstack/osc-tailscale.py`. Il force l'adresse Tailscale pour Heat uniquement :

```bash
openstack() { python ~/.config/openstack/osc-tailscale.py "$@"; }; export -f openstack
bash infra/heat/deploy.sh create
```

Depuis l'hôte DevStack lui-même, rien de tout cela n'est nécessaire.

## 4. Problèmes possibles

| Symptôme | Cause probable | Solution |
| --- | --- | --- |
| `deploy.sh check` : « Heat refuse » | `user-e` n'a pas le droit de créer des stacks | A (admin) : `openstack role add --project attendance --user user-e heat_stack_owner` (prévu dans `docs/t07-iam-keystone.md`) |
| Stack `CREATE_FAILED` : « No valid host » | Plus assez de RAM dans WSL | Vérifier que WSL a 24 Go (T01, `.wslconfig`), supprimer `test-vm`, ou prendre une flavor plus petite (`ds2G`) |
| Stack `CREATE_FAILED` : « Quota exceeded » | Quota de cores ou de RAM du projet | `openstack quota show` ; A augmente le quota du projet `attendance` |
| `ssh` vers l'IP flottante impossible depuis le PC | IP flottantes internes à WSL (constat T10) | SSH depuis l'hôte DevStack |
| VM démarrée mais sans réseau | Ubuntu met 1 à 2 minutes à démarrer (cloud-init) | Attendre, puis `openstack console log show k8s-cp` |
| VM `SHUTOFF` après un redémarrage de WSL | Nova ne relance pas les VM | `openstack server start k8s-cp k8s-worker-0 k8s-worker-1` |
| `ping 8.8.8.8` à 100 % de perte dans la VM | NAT des IP flottantes perdu au redémarrage | Relancer `infra/devstack/restart-devstack.sh` **à jour** (étape « 4 bis », dans `main` depuis le 25/11) |
| `unknown url type: c` sous Git Bash | Chemin Windows `C:/...` pris pour une URL | Corrigé dans `deploy.sh` (chemin relatif) |
| Pas de menu « Orchestration » dans Horizon | Plugin `heat-dashboard` non installé sur ce DevStack | Preuves en CLI (`openstack stack list`, voir `docs/captures/heat/`) |

## 5. Lien avec les sprints suivants

- **Sprint 04 (T16, A)** : installer k3s sur `k8s-cp`, puis joindre les 2 workers. Le port 6443 est déjà ouvert (T10).
- **Sprint 10 (T46)** : ajuster les flavors d'après les mesures Grafana. Il suffit de changer `FLAVOR_*` et de relancer `recreate`.

## 6. Résultats

| Test | Résultat | Date |
| --- | --- | --- |
| `deploy.sh check` (prérequis) | ✅ `private-net`, `public`, `private-subnet`, `attendance-sg`, clé, flavor `ds4G` (4096 Mo) ; quotas 20 cores / 51 200 Mo / 10 instances. Heat d'abord injoignable depuis le PC de E (adresse WSL), corrigé par le lanceur de la section 3 | 27/11/2026 |
| Image `ubuntu-22.04` dans Glance (`active`) | ✅ SHA256 officiel vérifié (`OK`), 717 777 408 octets, privée | 27/11/2026 |
| `deploy.sh create` : stack `CREATE_COMPLETE`, 3 VM `ACTIVE` | ✅ en **40 s** ; `k8s-cp` 10.0.0.193 + 172.24.4.195, workers 10.0.0.239 / 10.0.0.115 ; 3 instances, 12 Go de RAM | 27/11/2026 |
| `deploy.sh recreate` : suppression puis recréation identique | ✅ suppression complète en **14 s**, recréation en **19 s**, `CREATE_COMPLETE` (avec `KEY_NAME=wassima-wsl` pour le test SSH) ; `k8s-cp` 10.0.0.232 + **172.24.4.251** | 27/11/2026 |
| SSH `ubuntu@172.24.4.251` depuis l'hôte DevStack | ✅ `hostname` → `k8s-cp` | 28/11/2026 |
| `ping` des 2 workers depuis le control-plane (security group `k8s-internal`) | ✅ 10.0.0.166 et 10.0.0.167 : 0 % de perte | 28/11/2026 |
| `ping 8.8.8.8` depuis le control-plane | ✅ 0 % de perte, 41,9 ms (après relance du script de redémarrage à jour, voir section 4) | 28/11/2026 |
| `deploy.sh delete` : RAM libérée | ✅ stack supprimée en 16 s, 0 VM restante ; réseau, routeur et `attendance-sg` de T10 gardés pour T16 | 28/11/2026 |

## 7. Preuves (`docs/captures/heat/`)

| Fichier | Contenu |
| --- | --- |
| `01-stack-cli.txt` | `openstack stack list` (`k8s` `CREATE_COMPLETE`), ressources de la stack, 3 VM `ACTIVE` |
| `02-recreate-cli.txt` | Événements de la suppression puis de la recréation |
| `03-instances-usage.png` | Horizon → Vue d'ensemble : 3 instances actives, 12 Go de RAM |
| `04-k8s-cp-detail.png` | Horizon → `k8s-cp` : Active, `ds4G`, 10.0.0.193 + 172.24.4.195, groupes `k8s-internal` + `attendance-sg` |
| `05-ssh-ping.txt` | Terminal de l'hôte DevStack : SSH dans `k8s-cp`, pings des workers et d'Internet |
| `06-topologie.png` | Horizon → Topologie du réseau : `public` → `attendance-router` (10.0.0.1) → `private-net` → `k8s-cp`, `k8s-worker-0`, `k8s-worker-1` (1re création, 27/11) |

![Topologie](captures/heat/06-topologie.png)
![Instances](captures/heat/03-instances-usage.png)
![Détail du control-plane](captures/heat/04-k8s-cp-detail.png)
