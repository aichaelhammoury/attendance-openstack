# T11 – Stockage Swift avec Terraform

## Ressources créées par Terraform (infra/terraform/swift/)
- Rôle Keystone `swift-service` + utilisateurs `svc-storage` et `svc-recognition`
- Conteneurs `reference-photos` et `class-photos`
- ACL lecture/écriture : rôle `swift-service` uniquement (admin a déjà tous les droits)
- Mot de passe des utilisateurs de service passé par `TF_VAR_svc_password` (jamais écrit dans un fichier)

## Rétention
- `class-photos` : métadonnée `retention-days = 30`. Le storage worker (Sprint 05)
  ajoutera `X-Delete-After: 2592000` à chaque photo uploadée.
- `reference-photos` : `retention-policy = keep-until-student-leaves` (pas d'expiration).

## Preuves de test
- ACL : `svc-storage` peut déposer un objet ; il ne peut pas créer/modifier le conteneur (403).
- Expiration : objet avec `X-Delete-After: 60` → inaccessible après 60 s, puis supprimé
  du disque par l'expirer.

## Configuration manuelle (hors Terraform)
### Chiffrement au repos – /etc/swift/proxy-server.conf
- Pipeline : `... symlink keymaster encryption proxy-logging proxy-server`
- `[filter:keymaster]` : `keymaster_config_path = /etc/swift/keymaster.conf`
  (clé d'exemple `changeme` désactivée)
- Clé : `/etc/swift/keymaster.conf`, propriétaire `stack`, droits 600. Jamais dans Git.
- Preuve : texte test introuvable en clair sur le disque (`grep` code=1),
  mais lisible via `swift download`.

### Démons complémentaires (services systemd créés manuellement)
DevStack ne lance que les 4 serveurs Swift. Trois démons ont été ajoutés :
- `swift-object-expirer` : supprime les objets expirés (`dequeue_from_legacy = true` dans 1.conf)
- `swift-container-updater` : déclare les conteneurs de tâches de `.expiring_objects`
  dans le compte. Sans lui, l'expirer ne voit aucune tâche (constaté : « 0 objects expired »).
- `swift-object-updater` : rejoue les mises à jour restées en attente (`async_pending`).

Délai maximal de suppression réelle : environ 10 min après l'expiration (2 passages de 5 min).
Preuve : objets `expire.txt` et `expire2.txt` supprimés (`DELETE … 204`, « 2 objects expired »).

### Expirer – /etc/swift/object-server/1.conf
- `[object-expirer]` : `dequeue_from_legacy = true`
- Service systemd `swift-object-expirer` (activé au démarrage, passage toutes les 5 min)

## ⚠️ Attention
- Relancer `./stack.sh` réécrit `proxy-server.conf` et `1.conf` : refaire ces deux configurations.
- Toujours lancer DevStack avec :
  `PATH=/opt/stack/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/sbin:/usr/bin:/bin ./stack.sh`

## Lancer Terraform (WSL, utilisateur wassima)
Prérequis : l'entrée `devstack-admin` dans `~/.config/openstack/clouds.yaml`.
```bash
cd infra/terraform/swift
export TF_VAR_svc_password='...'   # jamais écrit dans un fichier
terraform init
terraform plan        # première fois : "Plan: 7 to add, 0 to change, 0 to destroy."
terraform apply
terraform state list  # 8 lignes : 7 ressources + la source de données du projet admin
```
Sur une installation neuve : lancer T11 **avant** T07, car T07 attribue `swift-service`
sur `attendance` aux comptes créés ici.
Le script T07 affiche alors « déjà présent » et « mot de passe de svc-storage absent » : c'est normal.
Pour les tests T07 : `export SVC_PASSWORD='...'` (le même mot de passe que `TF_VAR_svc_password`).
