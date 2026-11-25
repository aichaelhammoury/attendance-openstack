# T01 – Besoins, hôte et architecture v1

## 1. Services OpenStack exigés
| Service | Type | Rôle dans le projet | État |
|---|---|---|---|
| Keystone | identity | IAM : utilisateurs, rôles, jetons | ✅ actif |
| Nova | compute | VM du cluster Kubernetes | ✅ actif |
| Neutron | network | Réseau privé des VM, IP flottantes | ✅ actif |
| Glance | image | Image Ubuntu des VM | ✅ actif |
| Swift | object-store | Stockage des photos (blob storage) | ✅ actif |
| Heat | orchestration | Création des VM du cluster | ✅ actif |

Services annexes présents : placement (requis par Nova), heat-cfn (API CloudFormation de Heat).

## 2. Hôte DevStack
DevStack tourne dans **WSL2** sur un PC Windows (DESKTOP-5FNVDTC).

| Critère | Exigé | Mesuré | Verdict |
|---|---|---|---|
| OS | Ubuntu 22.04 | Ubuntu 24.04.5 LTS (WSL2) | ✅ supporté par la branche utilisée |
| Branche DevStack | stable | master, commit 1d2fc21b | ⚠️ figée : pas de mise à jour |
| vCPU | 8 min | 16 | ✅ |
| RAM | 32 Go | PC 32 Go, WSL limité à 20 Go | ⚠️ voir budget |
| Disque | 150 Go | 597 Go libres sur C: | ✅ |

## 3. Virtualisation imbriquée
- `egrep -c '(vmx|svm)' /proc/cpuinfo` → 32 ✅
- `/dev/kvm` présent ✅
- `virt_type = kvm` dans `/etc/nova/nova-cpu.conf` ✅ : les VM sont accélérées, pas émulées.

## 4. Budget RAM
Mesure du 2026-11-24 (`free -h`) : DevStack utilise **8,6 Go**.

| Composant | Plan initial | Budget ajusté |
|---|---|---|
| Services DevStack | 8 Go | 9 Go (mesuré) |
| VM control-plane k3s | 4 Go | 3 Go |
| VM worker 1 | 8 Go | 5 Go |
| VM worker 2 | 8 Go | 5 Go |
| **Total** | 28 Go | **22 Go** |
| Limite WSL | 20 Go | 24 Go (à appliquer) |

Décisions :
- Passer `memory=24GB` dans `.wslconfig` (Windows garde 8 Go). Ce changement sera appliqué avec la procédure de redémarrage (T06), car `wsl --shutdown` arrête DevStack.
- Remesurer au sprint 4 (k3s + Kafka) et au sprint 6 (RAM du modèle, fournie par C).

## 5. Risques
- **Branche master** : ne jamais faire `git pull` ni relancer `stack.sh` sans figer le commit.
- **WSL2** : DevStack s'arrête avec WSL (redémarrage de Windows, `wsl --shutdown`). La procédure de redémarrage est prévue dans T06.
- **Hôte unique** : c'est un point unique de panne. La sauvegarde est prévue dans T06.
- **RAM serrée** : fermer les applications lourdes de Windows pendant les démos et les tests de charge.

## 6. Schéma d'architecture v1
`docs/architecture/architecture-v1.drawio` et son export `.png` (à venir).
![Architecture v1](architecture-v1.png)