# Sprint 05 · Bilan et disponibilités pendant les vacances (rôle E, Scrum Master)

## État de la revue de sprint (6 déc. 2026)

| Point de la revue | Tâche | État | Reste à faire |
|---|---|---|---|
| Un upload depuis le téléphone arrive dans Kafka | T24 (D) | Fait, fusionné (PR #40) | — |
| Photo dans Swift avec X-Delete-After, référence dans PostgreSQL | T21 (A) | PR #35 approuvée, CI verte | Fusionner #35 (ajoute `storage-worker` à la CI, donc l'image GHCR) |
| Liste officielle importée | T22 (B) | Sur `feature/sprint05-integration` (PR #41) | Résoudre les conflits de #41 avec `main`, relecture |
| Visages détectés sur les photos de test | T23 (C) | Sur `feature/sprint05-integration` (PR #41) | Idem |
| Services en marche sur Kubernetes | T25 (E) | Manifests fusionnés (PR #39, #42), validés en CI | Après #35 : `kubectl apply -k k8s/apps/overlays/devstack` et capture de `kubectl -n attendance get pods` |
| Tableau des disponibilités pendant les vacances rempli | E | Tableau ci-dessous | Chaque membre remplit sa ligne |

T25 (manifests Kubernetes) : Deployment, Service et ConfigMap pour auth, students et storage worker (Kustomize), identifiants dans des Secrets jamais commités, sondes startup, liveness et readiness sur chaque service. Détails : [t25-k8s-manifests.md](t25-k8s-manifests.md). Le bonus Helm n'est pas fait (voir la même page).

## Disponibilités pendant les vacances (21 déc. 2026 → 3 janv. 2027)

Légende : ✅ disponible · 🟡 partiel (indiquer les heures) · ❌ absent. Le check-in quotidien passe en asynchrone dans le chat d'équipe pendant cette période.

| Membre | 21–27 déc. | 28 déc.–3 janv. | Accès DevStack / VPN | Remarque |
|---|---|---|---|---|
| A (Cloud) | | | | |
| B (Backend) | | | | |
| C (IA) | | | | |
| D (Frontend) | | | | |
| E (DevOps, SM) | | | | |

Règles pour les vacances :
- Si DevStack tombe et qu'A n'est pas là, tout le monde continue sur `docker-compose.dev.yml` (règle anti-blocage).
- Une PR attend au plus 48 h sa relecture ; sinon, la signaler dans le chat.
- Toute personne qui redémarre DevStack suit `infra/devstack/restart-devstack.sh` et le note dans le chat.
