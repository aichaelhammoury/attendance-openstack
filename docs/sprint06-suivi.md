# Sprint 06 · Suivi de la revue (rôle E, Scrum Master)

Sprint du 21 au 27 déc. 2026 : uniquement les tâches obligatoires.

Objectif : une photo stockée est analysée et les étudiants reconnus sont publiés dans Kafka.

## État des tâches (7 déc. 2026)

| Tâche | Responsable | PR | État | Reste à faire |
|---|---|---|---|---|
| T26 · Ingress, API gateway, TLS | A (Wassima) | #45 | ✅ Fusionnée ; Ingress gérés par Argo CD | — |
| T27 · Squelette du service de présences (`faces.recognized`, `GET /sessions/{id}/recognized`) | B (Salma) | #52 | Ouverte, approuvée, sur `main` | Régler le conflit de `infra/db/kustomization.yaml` (V7 après V6), fusion |
| T28 · Microservice de reconnaissance (`photo.stored` → `faces.recognized`) | C (Farah) | #53 (outil de test Kafka : #43, D, approuvée) | Ouverte | Relecture, fusion ; rôle PostgreSQL `face_recognition` déjà sur le cluster (#50) |
| T29 · Service de notification (e-mail) | D (Hajar) | #44 | ✅ Fusionnée (migration V6) | Capture Mailtrap pour la revue |
| T30 · Déploiement de la reconnaissance + CD Argo CD | E (DevOps, SM) | #49, #50 | ✅ Fusionnées ; Argo CD installé, chaque fusion sur `main` est déployée automatiquement | Test de retour arrière |

Fusions déjà faites pour le Sprint 05 : #35 (T21), #47 (bilan), #48 (intégration, remplace #41).

Points d'attention :

1. **Migrations Flyway hors ordre** : V6 (#44) puis V5 (#50) sont passées sur le cluster avant V4 (#48). Le Job `db-migrate` a `FLYWAY_OUT_OF_ORDER=true` (ajouté par #50), donc Flyway applique quand même une migration de numéro plus petit. Historique actuel du cluster : V1, V2, V3, V6, V5, V4. Un numéro n'est jamais réutilisé : la prochaine est V7 (#52).
2. T28 (C) fusionnée : l'image `attendance-face-recognition-service` contient alors le vrai service, et Argo CD la déploie sans action manuelle.
3. Une PR construite sur la branche d'une autre PR : changer sa base vers `main` **avant** de fusionner et supprimer la branche de base, sinon GitHub la ferme.

## Checklist de la revue de sprint

| Point de la revue | Tâche | Preuve attendue | État |
|---|---|---|---|
| Toutes les APIs derrière HTTPS | T26 | `curl -I http://attendance.local/api/...` → 301/308 vers HTTPS ; `curl --cacert infra/tls/attendance-ca.crt https://attendance.local/api/auth/me` → réponse de l'application (401 sans jeton), aucune erreur de certificat | ⬜ |
| Photo de test → bons étudiants publiés dans Kafka | T28 | Message `faces.recognized` lu avec l'outil de #43 | ⬜ |
| Stub de reconnaissance remplacé par le vrai service | T28 + T30 | `kubectl -n attendance get deploy face-recognition-service` avec l'image `sha-…` de main | ⬜ |
| IDs reconnus enregistrés par séance | T27 | `GET /api/attendance/sessions/{id}/recognized` renvoie les IDs et la confiance | ⬜ |
| Email reçu | T29 | Capture de la boîte Mailtrap | ⬜ |
| Une fusion sur main déploie automatiquement | T30 | Commit `deploy:` du job `deploy-tags`, puis Argo CD `Synced/Healthy` sur le même SHA, sans `kubectl apply` manuel | ✅ Vu à chaque fusion du 6 déc. (#49, #35, #44, #50, #45, #48, #47) : pods relancés avec `sha-<commit>` |

Les captures vont dans `docs/captures/sprint06/`.

## Règles du sprint

- Une PR attend au plus 48 h sa relecture ; sinon, la signaler dans le chat.
- Aucune fusion sur `main` sans CI verte (`ci-ok`) et sans une relecture approuvée.
- Si DevStack tombe et qu'A n'est pas là, tout le monde continue sur `docker-compose.dev.yml`.
