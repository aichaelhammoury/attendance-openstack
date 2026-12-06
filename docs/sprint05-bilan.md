# Sprint 05 · Bilan de la revue (rôle E, Scrum Master)

## État de la revue de sprint (6 déc. 2026)

| Point de la revue | Tâche | État | Reste à faire |
|---|---|---|---|
| Un upload depuis le téléphone arrive dans Kafka | T24 (D) | Fait, fusionné (PR #40) | — |
| Photo dans Swift avec X-Delete-After, référence dans PostgreSQL | T21 (A) | PR #35 approuvée, CI verte | Fusionner #35 (ajoute `storage-worker` à la CI, donc l'image GHCR) |
| Liste officielle importée | T22 (B) | PR #48 (remplace #41), approuvée, CI verte | Fusionner #48 après #35 |
| Visages détectés sur les photos de test | T23 (C) | PR #48 (remplace #41), approuvée, CI verte | Idem |
| Services en marche sur Kubernetes | T25 (E) | Manifests fusionnés (PR #39, #42), validés en CI | Après #35 : `kubectl apply -k k8s/apps/overlays/devstack` et capture de `kubectl -n attendance get pods` |

T25 (manifests Kubernetes) : Deployment, Service et ConfigMap pour auth, students et storage worker (Kustomize), identifiants dans des Secrets jamais commités, sondes startup, liveness et readiness sur chaque service. Détails : [t25-k8s-manifests.md](t25-k8s-manifests.md). Le bonus Helm n'est pas fait (voir la même page).
