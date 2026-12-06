# T25 — Manifests Kubernetes (Sprint 05, rôle E)

Objectif : déployer **auth-service** (T17), **student-service** (T22) et **storage-worker** (T21)
sur le cluster k3s de T16, avec Kustomize, des Secrets pour les identifiants et des sondes sur chaque service.

**Ajout : PostgreSQL sur le cluster.** Aucune tâche du plan n'installait la base sur Kubernetes
(T12 la crée seulement dans le docker-compose local), alors que l'objectif du Sprint 05 demande la
référence des photos « dans PostgreSQL, sur le cluster DevStack ». T25 l'ajoute (voir plus bas).

## Arborescence
```
k8s/apps/
├── base/                          # commun à tous les environnements, sans aucun secret
│   ├── kustomization.yaml         # namespace attendance + labels communs
│   ├── namespace.yaml             # Pod Security « restricted »
│   ├── postgres/                  # StatefulSet pgvector + Service + Job Flyway + rôle attendance_app
│   ├── auth-service/              # ConfigMap + Deployment (2 réplicas) + Service :8000
│   ├── student-service/           # ConfigMap + Deployment + Service :8000
│   └── storage-worker/            # ConfigMap + Deployment + Service :8000 (sondes seulement)
└── overlays/devstack/             # cluster k3s sur DevStack (T16)
    ├── kustomization.yaml         # images, adresse de Keystone, secretGenerator
    ├── keystone-url.yaml
    └── secrets/                   # vrais secrets : ignorés par Git, seuls les *.example sont versionnés
```

## Ce que contient chaque service
| | auth-service | student-service | storage-worker |
|---|---|---|---|
| Réplicas | 2 (répartis sur les 2 workers) | 1 | 1 (max 3 utiles : 3 partitions) |
| ConfigMap | Keystone, ROLE_MAP, durées des jetons | JWKS, Kafka, Swift `reference-photos` | Kafka, topics, Swift `class-photos`, rétention |
| Secret | `DATABASE_URL` + clé privée JWT (fichier monté) | `DATABASE_URL`, `OS_AUTH_URL`, `OS_PASSWORD` | `DATABASE_URL`, `OS_AUTH_URL`, `OS_PASSWORD` |
| Adresse interne | `http://auth-service.attendance.svc:8000` | `http://student-service.attendance.svc:8000` | `http://storage-worker.attendance.svc:8000` |
| Requests / limits | 50m / 96Mi — 500m / 256Mi | 50m / 128Mi — 500m / 384Mi | 50m / 128Mi — 500m / 384Mi |

**Sondes** (toutes en HTTP sur le port `http`, endpoints créés en T20) :
- `startupProbe` sur `/health/live` : jusqu'à 60 s pour démarrer, sans être tué par la liveness ;
- `livenessProbe` sur `/health/live` : en cas d'échec, Kubernetes **redémarre** le conteneur
  (storage-worker renvoie 503 si son thread Kafka est mort) ;
- `readinessProbe` sur `/health/ready` : en cas d'échec, le pod est **retiré du Service** sans redémarrer
  (storage-worker renvoie 503 tant que la boucle Kafka ne tourne pas).

**Sécurité des pods** : non-root (UID 10001 du Dockerfile T20), `readOnlyRootFilesystem`, aucune
capability, seccomp `RuntimeDefault`, pas de jeton d'API Kubernetes monté. Le namespace applique
Pod Security « restricted », qui refuse tout pod qui ne respecte pas ces règles.

## PostgreSQL sur le cluster
| Élément | Choix |
|---|---|
| Image | `pgvector/pgvector:0.8.7-pg17`, la même qu'en local (T10) |
| Ressource | StatefulSet à 1 réplica, volume `local-path` de 5 Go (le pod reste lié à son nœud, T16) |
| Adresse | `postgres.attendance.svc:5432`, base `attendance` |
| Tables | Job `db-migrate` : Flyway 11.3.0 applique `infra/db/migrations` de T12 (**jamais** `seed/`) |
| Comptes | `attendance` = propriétaire, utilisé seulement par Flyway ; `attendance_app` = auth et students (lecture/écriture des données, aucune modification de structure) ; `storage_worker` = storage worker, 4 tables seulement (migration V3 de B) |
| Sondes | `pg_isready` (startup jusqu'à 150 s pour le premier `initdb`, liveness, readiness) |
| Ressources | 100m / 256Mi demandés, 1 CPU / 512Mi max |

- `infra/db/kustomization.yaml` publie les migrations de B dans une ConfigMap. **Toute nouvelle
  migration** doit y être ajoutée (V1, V2 de T17 et V3 de T21 y sont) ; la CI le vérifie.
- Le callback Flyway `afterMigrate__app_role.sql` crée `attendance_app` et lui redonne les droits
  après chaque migration (nouvelles tables comprises).
- Des rôles séparés par service : `storage_worker` existe déjà (V3) ; les autres sont prévus en **T43**.
- Un Job est immuable : pour relancer les migrations,
  `kubectl -n attendance delete job db-migrate --ignore-not-found` puis `kubectl apply -k …`.

## Secrets
Les Secrets sont générés par Kustomize (`secretGenerator`) à partir de fichiers locaux :

```bash
cd k8s/apps/overlays/devstack/secrets
for f in *.env.example; do cp "$f" "${f%.example}"; done   # puis remplir les valeurs
openssl genrsa -out jwt-private.pem 2048
chmod 600 *.env jwt-private.pem
```

- Dans `postgres.env`, choisir trois mots de passe (`openssl rand -hex 24`, lettres et chiffres seulement),
  puis recopier `APP_PASSWORD` dans le `DATABASE_URL` d'auth et de students, et `STORAGE_WORKER_PASSWORD` dans celui du storage worker.

- Le dossier `secrets/` a son propre `.gitignore` (tout est ignoré sauf les `*.example`), et la CI
  échoue si un vrai fichier de secret y est versionné.
- Kustomize ajoute un suffixe de hachage au nom de chaque Secret : modifier un mot de passe puis
  relancer `kubectl apply -k` **redémarre automatiquement** les pods concernés.
- La clé JWT est commune aux 2 réplicas d'auth-service : sans elle, chaque pod signerait avec sa propre
  clé temporaire et un jeton émis par un pod serait refusé par l'autre.
- **Limite connue** : un Secret Kubernetes n'est qu'encodé en base64, pas chiffré. Toute personne qui
  peut lire les Secrets du namespace voit les mots de passe. Ce point est traité au **Sprint 09**
  (chiffrement au repos dans etcd ou Sealed Secrets / External Secrets).

## Déployer sur le k3s (T16)
```bash
export KUBECONFIG=~/.kube/attendance/user-e.kubeconfig
kubectl kustomize k8s/apps/overlays/devstack | less     # relire le rendu avant d'appliquer
kubectl apply -k k8s/apps/overlays/devstack
kubectl -n attendance rollout status deploy/auth-service deploy/student-service deploy/storage-worker
kubectl -n attendance get pods,svc
```

Vérifier les sondes :
```bash
kubectl -n attendance port-forward svc/auth-service 8000:8000 &
curl -s localhost:8000/health/live; curl -s localhost:8000/health/ready
kubectl -n attendance describe pod -l app.kubernetes.io/name=storage-worker | grep -A3 -E 'Liveness|Readiness'
```

### Adresse de Keystone
`keystone-url.yaml` et les fichiers `secrets/*.env` utilisent l'adresse de DevStack vue depuis les VM
(`OS_AUTH_URL` de `~/devstack/openrc`). Si l'IP de WSL change après un redémarrage (voir T16), mettre à
jour ces valeurs puis relancer `kubectl apply -k`.

### Images
Les images viennent de GHCR (publiées par la CI de T20 à chaque fusion sur `main`). Pour un déploiement
reproductible, remplacer `newTag: latest` par le tag d'un commit (`sha-xxxxxxx`) dans l'overlay.
Si les paquets GHCR sont privés, créer un Secret `ghcr-pull` (jeton `read:packages`) et l'ajouter en
`imagePullSecrets` par un patch dans l'overlay.

## Dépendances avec les autres tâches
- **T21 (PR #35)** : cette PR ajoute aussi `k8s/storage-worker/deployment.yaml`. T25 le remplace
  (même Deployment, découpé en ConfigMap + Secret). Supprimer ce fichier lors de la fusion de T21, et le
  Secret créé à la main `storage-worker-secrets` n'est plus utilisé.
- **T22 (B)** : les variables de `student-service-config` sont une proposition alignée sur T17/T21 ;
  B les ajuste selon son code.
- **T12 (B)** : les migrations sont reprises telles quelles ; B a été informé·e que la base est
  maintenant aussi déployée sur le cluster.

## Vérification automatique (CI)
Job `k8s-manifests` dans `.github/workflows/ci.yml`, exigé par `ci-ok` :
1. aucun vrai secret versionné dans `secrets/`, et chaque migration de `infra/db/migrations` est publiée ;
2. `kubectl kustomize` de la base et de l'overlay (avec des secrets factices tirés des `.example`) ;
3. `kubeconform -strict` : chaque ressource respecte le schéma Kubernetes.

## État (6 déc. 2026)
Manifests fusionnés et validés en CI. Le déploiement réel du storage-worker attend la fusion de T21 (PR #35), qui ajoute l'image à la CI. Bilan du sprint : [sprint05-bilan.md](sprint05-bilan.md).

## Bonus non fait
Chart Helm à la place de Kustomize : non retenu pour l'instant, Kustomize est intégré à `kubectl`
et suffit pour 3 services et un seul environnement.
