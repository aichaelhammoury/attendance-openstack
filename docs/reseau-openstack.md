# Réseau OpenStack (T10, Sprint 02)

Responsable : E. Prérequis : DevStack installé par A (T06), projet `attendance` et compte `user-e` créés par B (T07).

> **État** : le script est écrit, mais **pas encore exécuté** sur le DevStack de l'équipe. Les sections marquées _(à compléter)_ seront remplies après l'exécution.

## 1. Ce qui est créé

| Ressource | Nom | Valeur | Rôle (image) |
| --- | --- | --- | --- |
| Réseau privé | `private-net` | — | Le couloir : les VM du projet s'y parlent |
| Sous-réseau | `private-subnet` | `10.0.0.0/24`, DNS `8.8.8.8` | Les adresses 10.0.0.x des VM |
| Routeur | `attendance-router` | Passerelle vers `public` | La porte vers Internet (NAT) |
| Security group | `attendance-sg` | TCP 22, 443, 6443 en entrée | Le gardien |
| VM de test | `test-vm` | CirrOS, `m1.tiny` (512 Mo) | L'appartement témoin, supprimé après le test |
| IP flottante | — | Prise dans le réseau `public` (172.24.4.x sur DevStack) | L'adresse visible de l'extérieur |

## 2. Schéma

```mermaid
flowchart LR
  PC["PC d'un membre<br/>(Tailscale)"] -->|SSH 22 vers l'IP flottante| FIP
  subgraph DevStack["Hôte DevStack (A)"]
    subgraph public["Réseau public 172.24.4.0/24"]
      FIP["IP flottante<br/>172.24.4.x"]
    end
    R["attendance-router<br/>(NAT)"]
    subgraph private["private-net 10.0.0.0/24"]
      VM["test-vm<br/>10.0.0.x<br/>security group attendance-sg"]
    end
    FIP --- R --- VM
  end
  R -->|"sortie (ping 8.8.8.8)"| NET((Internet))
```

Version texte :

```
Internet ◄── hôte DevStack ◄── public (172.24.4.0/24) ◄── attendance-router ◄── private-net (10.0.0.0/24) ◄── test-vm
                                     ▲ IP flottante 172.24.4.x  ──NAT 1:1──►  10.0.0.x
```

- **Sortie** : la VM (10.0.0.x) passe par le routeur, qui traduit son adresse (SNAT). L'hôte DevStack la fait ensuite sortir vers Internet.
- **Entrée** : l'IP flottante est associée à l'adresse privée de la VM (NAT 1:1). Seuls les ports autorisés par le security group passent.

## 3. Pourquoi ces ports, et seulement ceux-là

| Port | Protocole | Pourquoi | Utilisé à partir de |
| --- | --- | --- | --- |
| 22 | SSH | Administrer les VM (installer k3s, dépanner) | Sprint 02 (VM de test), Sprint 04 (k3s) |
| 443 | HTTPS | Point d'entrée unique de l'application (ingress avec TLS) | Sprint 06 (T26) |
| 6443 | HTTPS | API Kubernetes (`kubectl`, jonction des workers k3s) | Sprint 04 (T16) |

- **Tout le reste est fermé** : un security group refuse par défaut tout trafic entrant non autorisé. PostgreSQL (5432), Kafka (9092) et les services internes ne sont **jamais** exposés. Ils restent accessibles uniquement à l'intérieur du cluster.
- **Pas d'ICMP entrant** : la VM ne répond pas au ping venant de l'extérieur. Elle peut en revanche pinguer Internet, car les règles de sortie par défaut sont conservées et le security group est *stateful* : les réponses reviennent.
- **HTTP 80 n'est pas ouvert** : à ajouter au Sprint 06 seulement si l'on veut rediriger HTTP vers HTTPS sur l'ingress.
- **Sources** : `0.0.0.0/0` par défaut. Sur DevStack, les IP flottantes ne sont de toute façon joignables que depuis l'hôte ou le réseau Tailscale. Pour restreindre, il suffit de relancer le script avec `SSH_CIDR=100.64.0.0/10` (plage Tailscale), par exemple.

## 4. Recréer le réseau en une commande

```bash
source ~/devstack/openrc user-e attendance   # identifiants de T07 (mot de passe donné par B)
bash infra/network/setup.sh                  # réseau + VM de test
bash infra/network/setup.sh --no-vm          # réseau seulement (après une réinstallation)
bash infra/network/setup.sh --delete-vm      # supprime la VM de test et libère son IP flottante
```

Le script est **relançable sans risque** : il ne crée que ce qui manque. Il s'exécute avec `user-e` (rôle `member`), et non `admin`, pour respecter le moindre privilège de T07.

**Après un `./stack.sh`**, il faut d'abord relancer `infra/keystone/setup-iam.sh` (B), puis `infra/network/setup.sh --no-vm`.

## 5. Vérifications (étape 13)

Avant de commencer, à vérifier avec A :

- Le réseau externe s'appelle bien `public` : `openstack network list --external`. Sinon, lancer le script avec `EXT_NET=<nom>`.
- Une image CirrOS est présente : `openstack image list`. DevStack en charge une par défaut.
- `10.0.0.0/24` ne chevauche pas le réseau de la box ni celui de Tailscale (`100.64.0.0/10`). Le réseau `private` du projet `demo` de DevStack peut aussi utiliser 10.0.0.x. Ce n'est pas gênant, car les deux projets ont des routeurs séparés.
- **Accès depuis un PC distant** : Tailscale donne accès à l'hôte DevStack (et à Horizon), mais pas forcément au réseau 172.24.4.x des IP flottantes. Si le SSH direct échoue, se connecter d'abord en SSH à l'hôte DevStack, puis à la VM depuis celui-ci. Autre solution : A annonce la route 172.24.4.0/24 avec `tailscale up --advertise-routes=172.24.4.0/24`.
- **Pas d'Internet dans la VM** : vérifier sur l'hôte que le NAT est actif (`sudo iptables -t nat -S | grep 172.24.4`) et que `net.ipv4.ip_forward = 1`.

Commandes de vérification :

```bash
openstack network list ; openstack subnet list ; openstack router show attendance-router
openstack security group rule list attendance-sg
openstack server list
ssh cirros@<IP flottante>        # depuis le PC (ou depuis l'hôte DevStack)
# dans la VM :
ping -c 3 8.8.8.8
```

### Résultats _(à compléter)_

| Test | Résultat | Date |
| --- | --- | --- |
| `openstack token issue` avec `user-e` | | |
| Réseau, sous-réseau et routeur créés | | |
| Security group : 3 règles entrantes | | |
| VM `ACTIVE`, IP flottante : `172.24.4.__` | | |
| SSH depuis le PC de E | | |
| `ping 8.8.8.8` depuis la VM | | |
| VM supprimée (`--delete-vm`) | | |

## 6. Captures d'écran _(à compléter)_

Les captures vont dans `docs/captures/reseau/`. Les `.png` de ce dossier sont autorisés par `.gitignore`. Ne capturer **aucune** photo de personne ni aucun mot de passe.

| Fichier | Contenu |
| --- | --- |
| `01-horizon-topologie.png` | Horizon → Project → Network → Network Topology |
| `02-security-group.png` | Les 3 règles de `attendance-sg` |
| `03-vm-active.png` | Horizon → Instances : `test-vm` Active avec son IP flottante |
| `04-ssh-ping.png` | Terminal : connexion SSH + `ping 8.8.8.8` réussi |
| `05-vm-supprimee.png` | Liste des instances vide après suppression |

<!-- Décommenter une fois les captures ajoutées :
![Topologie](captures/reseau/01-horizon-topologie.png)
![Security group](captures/reseau/02-security-group.png)
![VM active](captures/reseau/03-vm-active.png)
![SSH et ping](captures/reseau/04-ssh-ping.png)
![VM supprimée](captures/reseau/05-vm-supprimee.png)
-->

## 7. Étape 16 : libérer la RAM

Une fois les preuves prises : `bash infra/network/setup.sh --delete-vm`. Le réseau, le routeur et le security group sont **gardés**. Ils resserviront aux VM Kubernetes du Sprint 03 (template Heat, T15).
