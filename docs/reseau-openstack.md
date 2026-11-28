# Réseau OpenStack (T10, Sprint 02)

Responsable : E. Prérequis : DevStack installé par A (T06), projet `attendance` et compte `user-e` créés par B (T07).

> **État (25/11/2026)** : script exécuté sur le DevStack de l'équipe (PC de A, DevStack dans WSL2), depuis le PC de E via Tailscale, avec `user-e`. Réseau, routeur, security group et VM créés du premier coup ; SSH et accès Internet de la VM validés (résultats en section 5).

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

### Accès depuis le PC de E (constat du 25/11)

DevStack tourne dans WSL2 : le catalogue Keystone annonce l'adresse interne de WSL (`172.20.208.98`), injoignable par Tailscale. Seule l'adresse Tailscale de l'hôte (`100.121.161.27`) répond. Côté client, on force donc cette adresse pour chaque service dans `~/.config/openstack/clouds.yaml` (hors Git ; le mot de passe est dans `secure.yaml`, droits 600) :

```yaml
clouds:
  attendance-e:
    auth:
      auth_url: http://100.121.161.27/identity
      username: user-e
      project_name: attendance
      user_domain_name: Default
      project_domain_name: Default
    region_name: RegionOne
    interface: public
    identity_api_version: 3
    identity_endpoint_override: http://100.121.161.27/identity
    network_endpoint_override: http://100.121.161.27/networking
    compute_endpoint_override: http://100.121.161.27/compute/v2.1
    image_endpoint_override: http://100.121.161.27/image
```

Puis `export OS_CLOUD=attendance-e` avant `bash infra/network/setup.sh`. Rien n'est modifié sur le DevStack.
Les IP flottantes (`172.24.4.0/24`) restent internes à WSL : le test SSH se fait depuis l'hôte DevStack.

### Résultats

| Test | Résultat | Date |
| --- | --- | --- |
| `openstack token issue` avec `user-e` (depuis le PC de E, via Tailscale) | ✅ jeton obtenu, projet `attendance` | 25/11/2026 |
| Vérifications préalables | ✅ réseau externe `public` (172.24.4.0/24), image `cirros-0.6.3-x86_64-disk`, flavor `m1.tiny` ; `10.0.0.0/24` libre (autres sous-réseaux : 172.24.4.0/24, 192.168.233.0/24) | 25/11/2026 |
| Réseau, sous-réseau et routeur créés | ✅ `private-net` / `private-subnet` 10.0.0.0/24 ; `attendance-router` ACTIVE, passerelle `public`, interface 10.0.0.1 | 25/11/2026 |
| Security group : 3 règles entrantes | ✅ TCP 22, 443, 6443 depuis 0.0.0.0/0 | 25/11/2026 |
| VM `ACTIVE`, IP flottante : `172.24.4.107` | ✅ `test-vm` (CirrOS, m1.tiny), IP privée 10.0.0.254 ; journal de démarrage : bail DHCP, route par défaut via 10.0.0.1, métadonnées OK, sshd démarré | 25/11/2026 |
| SSH depuis le PC de E | ❌ direct impossible (IP flottante interne à WSL2, voir ci-dessus) → ✅ SSH depuis l'hôte DevStack (WSL de A), en partage d'écran avec E | 25/11/2026 |
| `ping 8.8.8.8` depuis la VM | ✅ 3 paquets envoyés, 3 reçus, 0 % de perte (rtt moyen 52,7 ms) | 25/11/2026 |
| VM supprimée (`--delete-vm`) | ✅ IP flottante libérée puis `test-vm` supprimée ; `openstack server list` vide (réseau, routeur et `attendance-sg` gardés pour T15) | 27/11/2026 |

## 6. Captures d'écran

Les captures sont dans `docs/captures/reseau/`. Aucune photo de personne ni aucun mot de passe n'y apparaît.

| Fichier | Contenu |
| --- | --- |
| `01-reseaux.png` | Horizon → Réseau → Réseaux : `private-net` 10.0.0.0/24, `public`, `shared` |
| `02-security-groups.png` | Horizon → Groupes de sécurité : `attendance-sg` « T10 : SSH, HTTPS, API Kubernetes » |
| `03-vm-active.png` | Horizon → Instances : `test-vm` Active, 10.0.0.254 + 172.24.4.107, clé `attendance-e` |
| `04-topologie.png` | Horizon → Topologie : `public` → `attendance-router` (10.0.0.1) → `private-net` → `test-vm` |
| `05-routeur.png` | Détail de `attendance-router` : Active, interface 10.0.0.1 |
| `06-ssh-ping.png` | Terminal de l'hôte DevStack : `ssh cirros@172.24.4.107` puis `ping -c 3 8.8.8.8` (0 % de perte) |

![Topologie](captures/reseau/04-topologie.png)
![Réseaux](captures/reseau/01-reseaux.png)
![Security groups](captures/reseau/02-security-groups.png)
![VM active](captures/reseau/03-vm-active.png)
![Routeur](captures/reseau/05-routeur.png)
![SSH et ping](captures/reseau/06-ssh-ping.png)

## 7. Étape 16 : libérer la RAM

Une fois les preuves prises : `bash infra/network/setup.sh --delete-vm`. Ce script vérifie l'existence de la VM : lancé alors que DevStack est arrêté, il affiche à tort « test-vm n'existe pas ». Vérifier d'abord que `openstack token issue` répond. Le réseau, le routeur et le security group sont **gardés**. Ils resserviront aux VM Kubernetes du Sprint 03 (template Heat, T15).
