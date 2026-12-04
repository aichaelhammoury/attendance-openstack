# T06 – Installation de DevStack

## 1. Résumé
| Élément | Valeur |
|---|---|
| Hôte | PC Windows (DESKTOP-5FNVDTC), DevStack dans **WSL2**, distribution `Ubuntu-24.04` (Ubuntu 24.04.5 LTS) |
| Ressources WSL | 16 vCPU, 20 Go de RAM + 8 Go de swap (`C:\Users\user\.wslconfig`) |
| DevStack | branche `master`, commit `1d2fc21b` (2026-10-12), version 2027.1 |
| Utilisateur | `stack` (uid 1001), dossier `/opt/stack/devstack` |
| Installation | première installation en octobre 2026 ; réinstallation avec Swift et Heat le 2026-11-21 (`stack.sh completed in 1055 seconds`) |
| Configuration | `infra/devstack/local.conf.example` (copie sans secrets du vrai `local.conf`) |

**Pourquoi `master` et pas une branche stable ?** DevStack était déjà installé en `master` sur Ubuntu 24.04
quand la tâche a été reprise. Une réinstallation aurait effacé Keystone et Swift. On garde donc ce commit
**figé** : ne jamais faire `git pull` dans `/opt/stack/devstack`.

## 2. Services installés
| Service | Rôle | Configuration |
|---|---|---|
| Keystone | IAM | par défaut |
| Nova | VM (KVM, virtualisation imbriquée) | `virt_type = kvm` |
| Neutron (OVN) | réseau, IP flottantes (`public-subnet` 172.24.4.0/24) | par défaut |
| Glance | images | par défaut |
| Swift | stockage objet | `s-proxy s-object s-container s-account`, 1 réplica, disque loop de 10 Go |
| Heat | orchestration | `enable_plugin heat` |
| Horizon | interface web | `http://<HOST_IP>/dashboard` |
| Cinder | **désactivé** | `disable_service c-api c-sch c-vol` pour économiser la RAM |

Vérification (2026-11-24) : `openstack service list` affiche keystone, nova, neutron, glance, swift, heat
(+ placement, heat-cfn) ; 23 services `devstack@` actifs ; Horizon accessible.

## 3. Lancer stack.sh (procédure qui fonctionne)
```bash
sudo -u stack -i
cd /opt/stack/devstack
sed 's/PASSWORD=.*/PASSWORD=****/' local.conf          # vérifier AVANT de lancer
sudo systemctl stop 'devstack@*'                       # si DevStack tourne déjà
./unstack.sh
PATH=/opt/stack/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/sbin:/usr/bin:/bin \
  ./stack.sh 2>&1 | tee ~/stack.log
```
⚠️ `./stack.sh` recrée Keystone et Swift à vide : relancer ensuite T07 (`infra/keystone/t07-keystone.sh`)
et T11 (Terraform), et refaire le chiffrement Swift (T11).

## 4. Problèmes rencontrés et corrections
| # | Problème | Cause | Correction |
|---|---|---|---|
| 1 | RAM insuffisante (7,8 Go, 2,2 Go libres) | limite par défaut de WSL | `.wslconfig` : `memory=20GB`, `swap=8GB`, puis `wsl --shutdown` |
| 2 | `fatal: detected dubious ownership` sur `/opt/stack/devstack` | commande git lancée en `wassima`, dossier à `stack` | lancer en `stack` : `sudo -u stack git -C /opt/stack/devstack …` |
| 3 | Heat absent après `stack.sh` | `local.conf` modifié mais pas enregistré dans nano | vérifier le fichier avec `sed …` avant chaque lancement |
| 4 | `stack.sh` échoue dans Neutron (`filter_network_api_extensions`) | `/opt/stack/data/venv/bin` dans le `PATH` : DevStack n'active pas son venv et utilise le Python du système | lancer `stack.sh` avec un `PATH` propre (section 3) |
| 5 | anciens services relancés tout seuls avant une réinstallation | systemd est actif dans WSL | `sudo systemctl stop 'devstack@*'` avant `unstack.sh` |
| 6 | **`SWIFT_HASH` = texte d'exemple** (`COLLE_ICI_LE_RESULTAT_DE_OPENSSL`) | valeur non remplacée | **non corrigé** : changer le hash rendrait les objets existants introuvables. À corriger à la prochaine réinstallation |
| 7 | aucun journal de `stack.sh` conservé | `LOGFILE` non défini | à ajouter dans `local.conf` (voir l'exemple) |

## 5. tls-proxy (APIs en HTTPS)
- **État : non activé.** Toutes les APIs sont en `http://` (y compris Swift, port 8080).
- L'activer demande de relancer `stack.sh`, donc d'effacer Keystone, Swift et la config de chiffrement (T07, T11).
- **Tentative prévue juste après la sauvegarde complète (section 6)** : ajouter `enable_service tls-proxy`,
  relancer `stack.sh`. En cas d'échec : restaurer la sauvegarde et noter l'erreur ici.
- En attendant : le chiffrement en transit côté utilisateurs sera assuré par l'ingress (HTTPS) du cluster k3s.

## 6. Sauvegarde
L'hôte est WSL2 : une sauvegarde complète de la distribution joue le rôle de snapshot. Dans **PowerShell** :
```powershell
wsl -d Ubuntu-24.04 -- test -d /opt/stack/devstack   # code 0 = bonne distribution
wsl --shutdown
New-Item -ItemType Directory -Force C:\wsl-backup
wsl --export Ubuntu-24.04 C:\wsl-backup\devstack-Ubuntu-24.04-AAAA-MM-JJ.tar
```
⚠️ Toujours nommer la distribution (`Ubuntu-24.04`) : un premier export fait sur une autre distribution
(`Ubuntu`, sans DevStack) ne faisait que 1,5 Go.

Restauration : `wsl --import devstack-restore C:\wsl\devstack-restore C:\wsl-backup\devstack-Ubuntu-24.04-AAAA-MM-JJ.tar`,
puis `wsl -d devstack-restore` et `bash infra/devstack/restart-devstack.sh`.

La sauvegarde contient aussi `/etc/swift/keymaster.conf` (clé de chiffrement Swift, T11) : sans elle, les
photos chiffrées sont illisibles. Ne jamais mettre cette clé, ni `local.conf`, ni `clouds.yaml` dans Git.

| Sauvegarde | Date | Testée |
|---|---|---|
| `wsl --export Ubuntu-24.04` → `C:\wsl-backup\devstack-Ubuntu-24.04-2026-11-25.tar` (10,6 Go) | 2026-11-25 | export réussi ; restauration non testée |

## 7. Redémarrage (WSL ou Windows)
DevStack supporte mal les redémarrages. Constaté le 2026-11-24 (WSL redémarré à 18:01) :
- ✅ systemd relance les 23 services `devstack@` ; le disque Swift est monté ;
- ✅ WSL a gardé son IP (172.20.208.98), mais **ce n'est pas garanti** : toutes les URL des services contiennent
  cette IP (`HOST_IP` non fixé) ;
- ❌ `br-ex` (pont des IP flottantes) est **DOWN et sans adresse** : plus de route vers 172.24.4.0/24 ;
- ❌ la règle **NAT** des IP flottantes vers Internet n'existe pas (constaté le 2026-11-25) : les VM ne peuvent pas joindre Internet.
- ❌ Open vSwitch s'est donné un **nouvel identifiant** (`system-id`), différent de la machine enregistrée dans OVN
  (constaté le 2026-12-04) : agents Neutron `XXX`, IP flottantes sans réponse (`no route to host`), cluster k3s
  injoignable alors que Nova affiche les VM `ACTIVE`. Correction : remettre l'ancien identifiant (celui de la
  machine OVN qui porte les ports) et l'écrire dans `/etc/openvswitch/system-id.conf` ;
- ❌ les VM du cluster k3s (`k8s-*`) restent `SHUTOFF` après un arrêt de WSL.

**Procédure** : ouvrir la distribution avec `wsl -d Ubuntu-24.04` (et laisser le terminal ouvert : WSL s'arrête quand plus rien ne tourne), puis :
```bash
bash infra/devstack/restart-devstack.sh
```
Le script (relançable sans risque) :
1. attend la fin du démarrage de systemd ;
2. si WSL a changé d'IP, remet l'ancienne (`HOST_IP` de `/opt/stack/devstack/.stackenv`) en alias et redémarre les services ;
3. remonte le disque Swift s'il ne l'est pas ;
4. réactive `br-ex` avec la passerelle `172.24.4.1/24`, puis ajoute le NAT `172.24.4.0/24` vers l'interface de sortie de WSL (+ `ip_forward`, règles FORWARD) ;
4 ter. compare le `system-id` d'OVS à la machine OVN (celle qui porte les ports) et le corrige si besoin ;
5. relance les services `devstack@` en échec ;
6. vérifie Keystone, Nova, Neutron (attend jusqu'à 2 min les agents), Swift, Heat et Horizon ;
7. rallume les VM `k8s-*` arrêtées, attend les nœuds k3s `Ready`, vérifie le relais `k3s-api-relay` et le
   portproxy Windows vers la vraie IP de WSL (code de sortie 0 = tout fonctionne).

| Test de la procédure | Date | Résultat |
|---|---|---|
| `wsl --shutdown`, `wsl -d Ubuntu-24.04`, puis script | 2026-11-25 | ✅ code 0 : systemd `running`, IP 172.20.208.98 inchangée, disque Swift monté, **br-ex réparé** (activé + passerelle 172.24.4.1/24), 23 services actifs, Keystone/Nova/Neutron/Swift/Heat OK, Horizon 302 |

## 8. Accès pour l'équipe
- **Logins** : un compte par membre (`user-a` … `user-e`), créés par T07 ; chaque mot de passe est
  transmis en privé à son seul titulaire. E (`member`) peut créer réseaux et VM ; B, C, D (`reader`) consultent.
- **Réseau** (mis en place le 2026-11-25) : DevStack est en NAT dans WSL, donc joignable seulement depuis le PC hôte.
  - Tailscale sur le PC hôte (`desktop-5fnvdtc`, IP Tailscale `100.121.161.27`) et sur le PC de chaque membre ;
  - la machine est **partagée individuellement** avec chaque membre (« Share », un lien par personne,
    révocable séparément) : les membres n'accèdent qu'à ce PC, pas au reste du réseau Tailscale ;
  - redirection du port 80 de l'IP Tailscale vers Horizon dans WSL, et pare-feu limité aux adresses Tailscale
    (PowerShell administrateur) :
    ```powershell
    netsh interface portproxy add v4tov4 listenaddress=100.121.161.27 listenport=80 connectaddress=172.20.208.98 connectport=80
    New-NetFirewallRule -DisplayName "Horizon via Tailscale (attendance)" -Direction Inbound -Protocol TCP -LocalPort 80 -RemoteAddress 100.64.0.0/10 -Action Allow
    ```
  - **Horizon pour l'équipe : `http://100.121.161.27/dashboard`** (domaine `Default`).
- **Pas d'accès SSH** au PC hôte : un shell dans WSL donnerait accès à tout le disque Windows (`/mnt/c`).
  Les opérations sur les VM (SSH, ping vers les IP flottantes) se font en partage d'écran depuis le PC hôte.
- **Conditions** : PC allumé, terminal Ubuntu ouvert (sinon WSL s'arrête), `restart-devstack.sh` lancé.
- **Limites** : le catalogue Keystone renvoie des URL en `172.20.208.98`, joignables seulement depuis le PC hôte :
  à distance, Horizon fonctionne, mais la CLI et Terraform se lancent sur le PC hôte (rôles A et E).
  Si l'IP de WSL change, refaire la commande `portproxy` avec la nouvelle IP.

## 9. État de T06
| Point | État |
|---|---|
| 1. Utilisateur `stack`, DevStack, `local.conf` | ✅ (branche `master` figée, justifiée en section 1) |
| 2. tls-proxy | ⏳ tentative après la sauvegarde (section 5) |
| 3. Corrections documentées | ✅ section 4 |
| 4. `openstack service list` et Horizon | ✅ |
| 5. Sauvegarde et procédure de redémarrage | ✅ sauvegarde du 2026-11-25 (10,6 Go) ; redémarrage testé avec succès |
| 6. Accès et logins | ✅ logins (T07) ; accès Horizon via Tailscale + portproxy, validé le 2026-11-25 |

Sortie du test de redémarrage (2026-11-25, après `wsl --shutdown`) :
```text
== 1. systemd (démarre les services devstack@ tout seul) ==
  OK   systemd : running
== 2. Adresse IP enregistrée par DevStack ==
  OK   172.20.208.98 est bien présente
== 3. Disque Swift (fichier loop) ==
  OK   /opt/stack/data/swift/drives/sdb1 monté
== 4. Pont public br-ex (IP flottantes) ==
  FIX  br-ex activé
  FIX  passerelle 172.24.4.1/24 ajoutée
== 5. Redémarrage des services si nécessaire ==
  OK   23 services devstack@ actifs
== 6. Vérifications ==
  OK   Keystone répond
  OK   Nova (services) : tout est up
  OK   Neutron (agents) : tout est True
  OK   Swift répond
  OK   Heat (moteurs) : tout est up
  OK   Horizon répond (302)

Résultat : DevStack est opérationnel.
code de sortie : 0
```
