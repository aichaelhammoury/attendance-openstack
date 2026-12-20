# T37 · PostgreSQL haute disponibilité (Sprint 08, B)

Objectifs du guide :
1. primaire + réplica avec l'opérateur CloudNativePG, avec pgvector ;
2. sauvegarde quotidienne envoyée dans un conteneur Swift ;
3. restauration et bascule (failover) testées, avec les étapes écrites.

> **État (20/12/2026)** : réplication, copie des données, panne du primaire et bascule des services réussies sur
> un mini-cluster Kubernetes (§5). Sur DevStack, la sauvegarde réelle dans Swift est prouvée (§6) ; l'installation
> du cluster `postgres-ha` est prévue après la démo du Sprint 07.

## 1. Choix

| Choix | Pourquoi |
| --- | --- |
| CloudNativePG **1.31.0** | Compatible avec notre k3s 1.37 ; gère la réplication et la bascule tout seul |
| Image `postgresql:17.12-standard-bookworm` | Contient pgvector (l'image `minimal` ne l'a pas) ; même version majeure qu'avant |
| 2 instances, sur 2 workers si possible | Anti-affinité « preferred » : il n'y a que 2 workers |
| Réplication synchrone `preferred` | Une écriture confirmée existe sur les 2 instances. Si le réplica est arrêté, le primaire continue seul |
| Installé **à côté** de l'ancienne base | Appliquer le cluster ne change rien pour les services |
| Même adresse `postgres:5432` après la bascule | Aucun Secret ni `DATABASE_URL` à changer |
| Hors d'Argo CD, comme `k8s/kafka` | Un `prune` ne peut pas supprimer la base |
| `pg_dump` plutôt que l'archivage WAL | L'archivage de CloudNativePG vise le stockage S3 ; `pg_dump` va directement dans Swift avec `svc-storage` |

`attendance` n'est plus superutilisateur : il possède la base et peut seulement créer des rôles
(`CREATEROLE`), ce que demandent les migrations V3, V5, V8 et V9.

## 2. Fichiers

| Fichier | Rôle |
| --- | --- |
| `k8s/postgres-ha/cluster.yaml` | Primaire + réplica |
| `k8s/apps/base/postgres/backup-cronjob.yaml` | Sauvegarde chaque nuit à 2 h 30 UTC, gardée 14 jours |
| `k8s/apps/base/postgres/scripts/` | `dump.sh`, `restore.sh`, `counts.sql` |
| `services/storage-worker/app/db_backup.py` | Envoi et téléchargement Swift, avec contrôle SHA-256 |
| `k8s/apps/components/postgres-ha/` | Bascule des services en une ligne, réversible |
| `infra/db/ha/t37-secret.sh`, `t37-restore.sh`, `t37-bascule.sh` | Secret du compte `attendance`, restauration, test de bascule |
| `infra/terraform/swift/main.tf` | Conteneur `db-backups`, accessible à `svc-storage` seulement |

## 3. Installation et copie des données

**Quand :** après la démo et la vidéo du Sprint 07, car les services sont arrêtés pendant la copie (décidé avec E).

**RAM à vérifier juste avant :** `kubectl top nodes`. Il faut environ 400 Mo libres, en plus de l'autoscaling de
la reconnaissance (T38, jusqu'à 5 pods de 640 Mi) et des réplicas de la T36. Ne pas installer pendant un test de charge.

```bash
# 1. Conteneur Swift (A) : terraform -chdir=infra/terraform/swift apply
# 2. Opérateur (version figée)
kubectl apply --server-side -f \
  https://raw.githubusercontent.com/cloudnative-pg/cloudnative-pg/release-1.31/releases/cnpg-1.31.0.yaml
kubectl -n cnpg-system rollout status deployment/cnpg-controller-manager
# 3. Cluster vide, à côté de l'ancienne base
bash infra/db/ha/t37-secret.sh
kubectl apply -f k8s/postgres-ha/cluster.yaml
kubectl -n attendance wait --for=condition=Ready cluster/postgres-ha --timeout=600s
# 4. Arrêt des services (plus aucune écriture), sauvegarde, puis restauration dans le nouveau cluster
kubectl -n attendance get deploy -o custom-columns=NOM:.metadata.name,REPLICAS:.spec.replicas  # à noter
kubectl -n attendance scale deploy --all --replicas=0
kubectl -n attendance create job --from=cronjob/postgres-backup backup-migration
kubectl -n attendance wait --for=condition=complete job/backup-migration --timeout=600s
bash infra/db/ha/t37-restore.sh          # dernière sauvegarde -> postgres-ha
```

Vérification : le nombre de lignes par table doit être identique des deux côtés.

```bash
F=k8s/apps/base/postgres/scripts/counts.sql
kubectl -n attendance exec -i postgres-0 -- psql -U attendance -d attendance -XAt < $F > /tmp/avant.txt
P=$(kubectl -n attendance get cluster postgres-ha -o jsonpath='{.status.currentPrimary}')
kubectl -n attendance exec -i "$P" -c postgres -- psql -d attendance -XAt < $F > /tmp/apres.txt
diff /tmp/avant.txt /tmp/apres.txt && echo IDENTIQUES
```

**5. Bascule des services** (petite PR séparée, seulement si `IDENTIQUES`) : ajouter à la fin de
`k8s/apps/overlays/gitops/kustomization.yaml`

```yaml
components:
  - ../../components/postgres-ha
```

Après la synchronisation d'Argo CD, remettre le nombre de réplicas noté à l'étape 4 et relancer T35.

**Retour arrière :** retirer ces deux lignes. L'ancienne base redémarre avec son volume, intact, mais sans ce
qui a été écrit depuis la bascule. Garder ce volume jusqu'à la fin de la démo.

## 4. Restaurer et tester la bascule

**Restaurer une sauvegarde.** `t37-restore.sh` refuse une base qui contient déjà des tables : il faut donc
repartir d'un cluster vide. `kubectl delete cluster` efface les données : faire d'abord une sauvegarde.

```bash
bash infra/db/ha/t37-restore.sh latest                              # ou un nom d'objet précis
```

`pg_dump` ne contient ni les rôles ni leurs mots de passe. Le script les recrée avec `postgres-secrets`, puis
restaure en une seule transaction : une erreur annule tout.

**Tester la bascule.** Le script écrit en continu, tue le primaire, puis mesure la coupure et les pertes.

```bash
mkdir -p docs/captures/sprint08
bash infra/db/ha/t37-bascule.sh | tee docs/captures/sprint08/t37-bascule.txt
```

## 5. Tests faits hors DevStack (20/12/2026)

### Sur un mini-cluster `kind` (Kubernetes 1.37, 2 nœuds)

| Test | Résultat |
| --- | --- |
| Installation de `cluster.yaml` | 2 instances prêtes en 60 s, sur 2 nœuds différents, réplication synchrone active |
| Copie ancienne base → `postgres-ha` (`dump.sh` puis `restore.sh`, sans l'étape Swift) | 22 tables, comptes identiques |
| **Panne du primaire pendant des écritures** | nouveau primaire en 8 s ; coupure de **9,5 s** ; **0 perdue** sur 46 écritures confirmées |
| Retour de l'ancien primaire | redevenu réplica, 2/2 prêtes 26 s après la panne |
| Bascule des services (composant Kustomize) | `postgres:5432` répond depuis le nouveau primaire avec `attendance_app` ; ancien volume conservé |
| Flyway après la bascule | « up to date » |
| pgvector 0.8.7 → 1.0.0 (version de l'image) | 500 vecteurs copiés à l'identique ; index HNSW et opérateur `<=>` de la reconnaissance OK |

Sortie complète du test de panne : `docs/captures/sprint08/t37-bascule-kind.txt`.

### Sans Kubernetes

Deux PostgreSQL 17.12 jetables. La cible imite CloudNativePG : `attendance` n'y est pas superutilisateur.

| Test | Résultat |
| --- | --- |
| Sauvegarde puis restauration (V1 à V9 + données de test) | 22 tables, 101 lignes : identiques |
| Droits des rôles et index | identiques |
| Connexion des 5 rôles avec leurs mots de passe | OK ; `face_recognition` n'a toujours pas accès à `students` |
| Restauration dans une base non vide | refusée (code 2) |
| Flyway rejoué sur la base restaurée | « up to date » |
| V1 à V9 sur une base neuve, sans superutilisateur | 9 migrations appliquées |
| Tests Python de storage-worker, dont `db_backup` | 57 OK |
| Rendu Kustomize, avec et sans bascule | OK ; la bascule ne change que 3 valeurs |

## 6. Résultats sur le cluster

| Test | Résultat |
| --- | --- |
| Sauvegarde réelle dans `db-backups` (20/12/2026, lancée par A) | ✅ Job `postgres-backup` lancé à la main : `attendance-20261220T202315Z.dump`, 732 Ko, expiration après 14 jours |
| 2 instances prêtes sur 2 workers | à faire après la démo |
| Restauration de cette sauvegarde dans `postgres-ha`, comptes identiques | à faire à l'installation (§3, étape 4) |
| Bascule : durée de la coupure, écritures perdues | |
| T35 après la bascule des services | |

## 7. Limites

- **Hôte unique :** les 2 workers et Swift sont sur le même PC. On survit à la panne d'un pod ou d'une VM, pas à
  celle du PC. Une sauvegarde peut être copiée ailleurs, mais elle contient des noms et des embeddings.
- **Perte maximale avec une sauvegarde : 24 h** (une par nuit). La bascule, elle, garde les écritures confirmées
  tant que le réplica suivait.
- **RAM :** environ 256 Mo demandés en plus (2e instance), et 100 Mo pour l'opérateur.
- **Compte Swift partagé :** la sauvegarde utilise `svc-storage`, comme le reste du stockage. Un compte dédié,
  limité à `db-backups`, serait plus sûr.

## 8. Données personnelles (pour l'AIPD, T41)

Chaque sauvegarde contient **toute la base** : noms, e-mails, présences, consentements et **embeddings de visage**
(données biométriques). Le réplica en contient aussi une copie, en continu.

| Point | Mesure |
| --- | --- |
| Accès | `db-backups` est réservé à `svc-storage` |
| Chiffrement | Contenu chiffré au repos par Swift (T31) |
| Durée | Effacement automatique après 14 jours |
| Étudiant supprimé de la base | Il reste dans les sauvegardes déjà faites, 14 jours au plus |
| Restauration d'une sauvegarde | Elle fait revenir les personnes supprimées depuis : **refaire ces suppressions** avant de rouvrir les services |
