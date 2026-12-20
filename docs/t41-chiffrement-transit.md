# T41 — Chiffrement des données en transit (Sprint 09, A)

Objectif : aucune donnée de l'application (photos, embeddings, présences, jetons) ne circule en clair sur le réseau.

## 1. Inventaire des flux (20 déc. 2026)

| Flux | Avant T41 | Après T41 |
|---|---|---|
| Navigateur → Traefik (Ingress) | HTTPS (T26) | inchangé |
| Pod → pod **sur deux VM différentes** (API, PostgreSQL, Kafka, Swift via le worker…) | VXLAN UDP 8472, **en clair** | **WireGuard** UDP 51820, chiffré |
| Pod → pod sur la même VM | ne quitte pas la VM | inchangé |
| Pods → Keystone / Swift (DevStack, `http://172.20.208.98`) | HTTP | limite documentée (section 5) |
| Applications → PostgreSQL | sans TLS | `sslmode=require` après la bascule CloudNativePG (T37, B) |

Le chiffrement entre VM couvre **tous** les protocoles d'un coup (HTTP interne, PostgreSQL, Kafka 9092), sans modifier les services.

## 2. Mise en place

Script : `infra/k3s/t41-wireguard.sh` (actions `check`, `apply`, `verify`, `rollback`).

- `check` (lecture seule) : mode flannel actuel, module `wireguard` du noyau, `/etc/rancher/k3s/config.yaml`, groupe de sécurité, état de l'application.
- `apply` : écrit `flannel-backend: wireguard-native` dans `/etc/rancher/k3s/config.yaml` de k8s-cp, redémarre k3s, puis les 2 agents.
- `rollback` : même chose avec `vxlan`.

Prérequis vérifiés avant :
- noyau 5.15 sur les 3 VM, module `wireguard` présent (aucune installation) ;
- `flannel-backend` absent de `/etc/systemd/system/k3s.service` (sinon l'option de la ligne de commande passerait avant le fichier de config) ;
- UDP 51820 entre les VM déjà autorisé par le groupe `k8s-internal` de la pile Heat (tout l'UDP entre membres du groupe).

Après `apply`, relancer `infra/k3s/t36-platform-ha.sh` (Traefik et CoreDNS à 2 pods), comme après tout redémarrage de k3s.

## 3. Résultats (20 déc. 2026)

| Mesure | Résultat |
|---|---|
| Coupure | ≈ 1 min (20:36:50 → 20:37:44, 3 nœuds `Ready`) |
| Mode des nœuds | `wireguard` sur k8s-cp, k8s-worker-0, k8s-worker-1 |
| Interface | `flannel-wg` sur les 3 VM, plus de `flannel.1` |
| Application | 401 / 401 / 401 / 200 avant et après |
| Trafic capturé sur `ens3` (k8s-cp, 5 s) | 20 paquets, tous UDP **51820**, **aucun** sur 8472 (VXLAN) |
| Pods en erreur | aucun |
| Traefik, CoreDNS | 2 pods chacun, sur worker-0 et worker-1 |

Sorties complètes : `docs/captures/sprint09/` (`t41-apply.txt`, `t41-verify.txt`, `t41-preuve-chiffrement.txt`).

Rejouer la preuve :

```bash
ssh ubuntu@172.24.4.202 "sudo timeout 5 tcpdump -ni ens3 -c 20 'udp port 51820 or udp port 8472'"
kubectl get nodes -o custom-columns=NOEUD:.metadata.name,MODE:.metadata.annotations.flannel\\.alpha\\.coreos\\.com/backend-type
```

`wg` (wireguard-tools) n'est pas installé sur les VM : il n'est pas nécessaire, flannel gère les clés lui-même (clé publique de chaque nœud dans l'annotation `flannel.alpha.coreos.com/backend-data`).

## 4. Pourquoi WireGuard et pas un service mesh (Istio, Linkerd)

- une seule option k3s, aucun conteneur ajouté (pas de sidecar sur des VM de 4 Go déjà chargées par la reconnaissance) ;
- couvre aussi Kafka et PostgreSQL, qui ne parlent pas HTTP ;
- chiffrement moderne (ChaCha20-Poly1305), clés gérées automatiquement par flannel ;
- limite : il protège le **réseau entre VM**, pas l'identité des services (pas de mTLS par service). L'accès aux données reste contrôlé par Keystone, les rôles PostgreSQL et les ACL Swift (T07, T31).

## 5. Limites restantes

- **Keystone et Swift en HTTP** : DevStack est installé sans TLS. Le trafic part des VM vers l'hôte WSL ; pour la démo il reste sur la machine locale. Activer TLS sur DevStack demanderait de relancer `stack.sh` (exclu pour ne pas recréer le cloud).
- **Données au repos** : Swift chiffré (keymaster, T31) ; PostgreSQL voir T37.
- **Kafka** : listener `plain` sur 9092, déjà chiffré entre VM par WireGuard. Un listener TLS Strimzi reste un bonus possible.
