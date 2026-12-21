# T30 — Déploiement de la reconnaissance et déploiement continu (Sprint 06, rôle E)

## Résumé

| Exigence | Réponse |
|---|---|
| Deployment de la reconnaissance avec requests et limits | `k8s/apps/base/face-recognition-service/` : request 500m CPU / 1 280 Mi, limit 1 CPU / 1 536 Mi |
| CD alors que le cluster n'est pas joignable depuis Internet | **Argo CD dans le cluster** (mode pull) : il lit `k8s/apps/overlays/gitops` sur `main` |
| Une fusion sur `main` déploie automatiquement | Job CI `Déploiement : tags d'image` : il écrit `sha-<commit>` dans l'overlay gitops et ouvre la PR « deploy: images » ; une fois approuvée et fusionnée, Argo CD l'applique (§3) |
| Retour arrière | `git revert` du commit de déploiement (procédure testée ci-dessous) |

```
fusion sur main ──► CI GitHub : tests, images ghcr.io/…:sha-abc1234
                         │
                         └─► job deploy-tags : PR « deploy: images sha-abc1234 » (branche deploy/images)
                                   │ approbation + fusion par l'équipe (règle protect-main)
                                   ▼                      │
cluster k3s (DevStack)   Argo CD ◄── lit Git toutes les 60 s (connexion sortante)
                           └─► kubectl apply de k8s/apps/overlays/gitops → nouveaux pods
```

GitHub n'entre jamais dans le cluster : c'est Argo CD qui sort vers GitHub. Ça marche derrière le NAT de DevStack, sans IP publique ni runner auto-hébergé.

## 1. Ressources du service de reconnaissance

Mesures de C (T08, `docs/t08-benchmark.md`), YuNet + SFace sur un thread CPU :

| Mesure | Valeur | Choix dans le Deployment |
|---|---|---|
| Pic RAM du processus | 1 107 Mio (LN03), 1 134 Mio (LN01, photo 3 024 × 4 032) | `requests.memory: 1280Mi` (pic + ~12 %), `limits.memory: 1536Mi` |
| Temps par photo | 2,3 à 3,9 s sur **un** thread | `requests.cpu: 500m`, `limits.cpu: 1`, `OMP_NUM_THREADS=1` |
| Partitions de `photo.stored` | 6 | Jusqu'à 5 réplicas utiles (autoscaling de C, Sprint 07) |

Autres choix :
- **Modèles dans l'image** : le Dockerfile télécharge YuNet et SFace (opencv_zoo) et vérifie leur SHA-256 au build. Le pod n'a besoin d'aucun volume partagé, donc il est sans état et réplicable (exigence 5 de T28).
- **Aucune image conservée** : système de fichiers en lecture seule, seul `/tmp` est inscriptible (emptyDir de 64 Mi, effacé avec le pod). T28 doit en plus supprimer le fichier après chaque photo.
- `maxSurge: 0` : pendant une mise à jour, on n'ajoute pas un deuxième pod de 1,5 Gi sur des nœuds de 4 Go.
- **À vérifier par C** : les noms de variables de `configmap.yaml` (`KAFKA_GROUP_ID`, `KAFKA_TOPIC_IN`…) reprennent ceux de `reference_worker.py` et du storage-worker. C les ajuste selon son code T28.
- **À remesurer** une fois T28 déployé : `kubectl -n attendance top pod -l app.kubernetes.io/name=face-recognition-service` pendant le traitement d'une photo, puis ajuster requests et limits.

## 2. Installer Argo CD (une fois, A ou E avec le kubeconfig admin)

```bash
kubectl apply -k k8s/argocd/install --server-side
kubectl -n argocd rollout status deploy/argocd-repo-server deploy/argocd-server --timeout=300s
kubectl -n argocd rollout status statefulset/argocd-application-controller --timeout=300s
```

Version figée : v3.6.4. dex, notifications et applicationset sont à 0 réplica pour tenir dans le budget RAM. Les quatre pods restants ont des requests et limits, pour que le scheduler compte leur mémoire :

| Pod | requests | limits |
|---|---|---|
| argocd-application-controller | 100m / 384 Mi | 1 CPU / 768 Mi |
| argocd-repo-server | 50m / 192 Mi | 500m / 512 Mi |
| argocd-server | 50m / 128 Mi | 500m / 256 Mi |
| argocd-redis | 20m / 64 Mi | 200m / 128 Mi |
| **Total demandé** | **≈ 770 Mi** | |

Preuve du budget RAM après le déploiement, à garder pour le rapport : `kubectl top nodes` et `kubectl -n argocd top pods`.

### Accès au dépôt privé : clé de déploiement en lecture seule

```bash
ssh-keygen -t ed25519 -N "" -C argocd-attendance -f argocd-deploy-key
# GitHub → Settings → Deploy keys → Add : coller argocd-deploy-key.pub, NE PAS cocher « write access »
kubectl -n argocd create secret generic repo-attendance \
  --from-literal=type=git \
  --from-literal=url=git@github.com:aichaelhammoury/attendance-openstack.git \
  --from-file=sshPrivateKey=argocd-deploy-key
kubectl -n argocd label secret repo-attendance argocd.argoproj.io/secret-type=repository
shred -u argocd-deploy-key        # la clé privée ne vit plus que dans le cluster
```

### Secrets de l'application (jamais dans Git)

L'overlay gitops n'a pas de `secretGenerator` : Argo CD ne voit que Git. Les Secrets sont créés une fois, sous leur nom simple, à partir des fichiers locaux `k8s/apps/overlays/devstack/secrets/*.env` :

```bash
GHCR_USER=<compte GitHub> GHCR_TOKEN=<jeton read:packages> infra/argocd/create-secrets.sh
```

Important : à partir de là, on ne déploie plus avec `kubectl apply -k k8s/apps/overlays/devstack`. Les deux overlays gèrent les mêmes objets et se marcheraient dessus. `devstack` sert seulement aux essais à la main sur un autre namespace.

### Déclarer l'application

```bash
kubectl apply -f k8s/argocd/apps/attendance.yaml
kubectl -n argocd get application attendance -w      # attendu : Synced, Healthy
```

Interface web (pour la démo) :

```bash
kubectl -n argocd port-forward svc/argocd-server 8443:443
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d; echo
# https://localhost:8443, utilisateur admin. Changer le mot de passe puis supprimer argocd-initial-admin-secret.
```

## 3. Déploiement automatique à chaque fusion

1. Une PR est fusionnée sur `main`. La CI construit et publie `ghcr.io/aichaelhammoury/attendance-<service>:sha-<commit>`.
2. Si `ci-ok` est vert, le job `Déploiement : tags d'image` remplace les `newTag` de `k8s/apps/overlays/gitops/kustomization.yaml` par `sha-<commit>`. Il ne le fait que pour les services présents dans `services/`. Il pousse ce changement sur la branche `deploy/images` et ouvre (ou met à jour) la PR **« deploy: images sha-<commit> »**.
3. Un membre de l'équipe **approuve et fusionne** cette PR, quand personne ne fait de test sur le cluster.
4. Argo CD voit le changement sur `main` en 60 s au plus et l'applique. Les Deployments font un rolling update.

On n'utilise pas `latest` pour le déploiement : un tag qui ne change pas ne déclenche aucune mise à jour, et on ne saurait pas quelle version tourne.

**Pourquoi une PR (depuis le 21 déc. 2026).** Depuis que le dépôt est public, la règle `protect-main` (PR + 1 approbation) s'applique aussi à la CI. Jusqu'au 20 déc., le job poussait directement sur `main` ; il a échoué à partir des fusions #79, #83, #84 et #85 (« Changes must be made through a pull request »). On a choisi de **ne créer aucune exception** à la règle : le déploiement passe par une PR comme le reste. Le prix : chaque déploiement attend une approbation, ce qui laisse aussi l'équipe choisir le moment (pas de redéploiement pendant un test de charge ou une démo).

- **Une seule PR de déploiement à la fois** : la branche `deploy/images` repart de `main` à chaque exécution et porte les tags les plus récents, qui contiennent tout ce qui a été fusionné avant.
- **Pas de boucle** : la CI de `main` ignore les push qui ne touchent que `k8s/apps/overlays/gitops/kustomization.yaml` (`paths-ignore`). Sinon, fusionner la PR de déploiement reconstruirait les images et ouvrirait une nouvelle PR, sans fin.
- **Prérequis** : *Settings → Actions → General → Workflow permissions* : cocher « Allow GitHub Actions to create and approve pull requests ». La CI ne s'en sert que pour **créer** la PR ; l'approbation reste humaine.
- Une PR créée par la CI ne relance pas les checks (limite de GitHub pour le `GITHUB_TOKEN`) : ce n'est pas gênant, les images ont déjà été testées par la CI de `main`, et `protect-main` n'exige qu'une approbation.

## 4. Retour arrière (rollback) : procédure de test

Avec `selfHeal`, un `kubectl rollout undo` est annulé par Argo CD au bout de 60 s, puisque Git reste la référence. Le retour arrière se fait donc **dans Git**.

Test à faire et à capturer pour la revue :

```bash
# 1. État de départ
kubectl -n attendance get deploy face-recognition-service -o jsonpath='{.spec.template.spec.containers[0].image}'; echo

# 2. Simuler une mauvaise version : tag qui n'existe pas (branche + PR, ou commit direct pour le test)
yq -i '(.images[] | select(.name == "ghcr.io/aichaelhammoury/attendance-face-recognition-service")).newTag = "sha-casse00"' \
  k8s/apps/overlays/gitops/kustomization.yaml
git commit -am "test T30 : version cassée" && git push
kubectl -n argocd get application attendance -w          # → Degraded (ImagePullBackOff)
kubectl -n attendance get pods -l app.kubernetes.io/name=face-recognition-service

# 3. Retour arrière
git revert --no-edit HEAD && git push
kubectl -n argocd get application attendance -w          # → Synced, Healthy (≈ 1 min)
kubectl -n attendance rollout status deploy/face-recognition-service
```

Autre méthode, en urgence et sans Git (CLI `argocd`) : `argocd app set attendance --sync-policy none`, puis `argocd app history attendance` et `argocd app rollback attendance <ID>`. Ensuite, corriger Git et réactiver la synchronisation automatique.

| Étape | Résultat attendu | Résultat obtenu (date, capture) |
|---|---|---|
| Fusion d'une PR → nouveau pod avec `sha-<commit>` | ≤ 2 min après le job CI | ✅ 6 déc. 2026, à chaque fusion (#49, #35, #44, #50, #45, #48, #47, #52) : commit `deploy: images sha-<commit> [skip ci]` écrit par la CI, puis pods relancés par Argo CD avec ce tag, sans `kubectl apply` manuel (ex. #52 : `6e72c8c deploy: images sha-8d5a160`) |
| Version cassée → application `Degraded` | Reconnaissance (`maxSurge: 0`) : l'ancien pod est arrêté, les photos attendent dans Kafka, rien n'est perdu. Services API (`maxUnavailable: 0`) : l'ancien pod continue de servir | ✅ 6 déc. 2026, 23:06 UTC, commit `52405be` (tag `sha-casse00`) : Argo CD l'applique en ≈ 45 s, pod en `ImagePullBackOff`, ancien pod arrêté ; application `Degraded` après l'échéance de progression du Deployment (300 s, soit ≈ 6 min au total). auth-service (2/2) et student-service (1/1) restent disponibles |
| `git revert` → `Healthy` | ≤ 2 min pour la lecture de Git | ✅ 6 déc. 2026, 23:13 UTC, commit `4e15229` : Argo CD lit le revert en 84 s, image `sha-8d5a160` revenue ; `Synced` + `Healthy` en 280 s (démarrage et sondes du pod de reconnaissance compris) |

Remarques sur le test :
- Les deux commits de test portent `[skip ci]` : sinon la CI reconstruit les images et le job `deploy-tags` réécrit tous les tags quelques minutes plus tard, ce qui « répare » la version cassée à la place du revert.
- Le délai de lecture (60 à 90 s) vient de `timeout.reconciliation: 60s` dans `argocd-cm`. Le passage à `Degraded` attend l'échéance de progression du Deployment (`progressDeadlineSeconds: 300` dans le Deployment), d'où les ≈ 6 min.

## Limites assumées

- Argo CD n'a qu'un seul réplica de chaque composant (pas de haute disponibilité), sur un cluster à un seul control-plane (voir T16).
- La synchronisation est en pull toutes les 60 s, pas instantanée. Un webhook GitHub n'est pas possible : le cluster n'est pas joignable depuis Internet.
- Les Secrets restent créés à la main. Le Sprint 09 (secrets) pourra les mettre dans Git sous forme chiffrée (Sealed Secrets ou SOPS).
