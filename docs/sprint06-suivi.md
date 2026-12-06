# Sprint 06 · Suivi de la revue (rôle E, Scrum Master)

Sprint du 21 au 27 déc. 2026 (semaine de vacances) : uniquement les tâches obligatoires, réparties selon le tableau des disponibilités du Sprint 05 ([sprint05-bilan.md](sprint05-bilan.md)).

Objectif : une photo stockée est analysée et les étudiants reconnus sont publiés dans Kafka.

## État des tâches (6 déc. 2026)

| Tâche | Responsable | PR | État | Reste à faire |
|---|---|---|---|---|
| T26 · Ingress, API gateway, TLS | A (Wassima) | #45 | Ouverte, CI verte | Relecture, fusion |
| T27 · Squelette du service de présences (`faces.recognized`, `GET /sessions/{id}/recognized`) | B (Salma) | — | Pas encore de PR | Ouvrir la PR |
| T28 · Microservice de reconnaissance (`photo.stored` → `faces.recognized`) | C (Farah) | — (outil de test Kafka : #43, D) | Pas encore de PR pour le service | Ouvrir la PR ; rôle PostgreSQL prêt dans #50 |
| T29 · Service de notification (e-mail) | D (Hajar) | #44 | Ouverte | Relecture, fusion |
| T30 · Déploiement de la reconnaissance + CD Argo CD | E (DevOps, SM) | #49 (approuvée), #50 | Ouvertes | Fusion, installation d'Argo CD, test de retour arrière |

Dépendances à respecter :

1. #35 (storage-worker, A) puis #48 (intégration du Sprint 05) : elles débloquent les images GHCR et le déploiement.
2. #48 avant #50 (migration V5, rôle `face_recognition`).
3. #49 avant l'installation d'Argo CD sur le cluster (voir [t30-recognition-cd.md](t30-recognition-cd.md) une fois fusionnée).
4. T28 (C) fusionnée : l'image `attendance-face-recognition-service` contient alors le vrai service, et Argo CD la déploie sans action manuelle.

## Checklist de la revue de sprint

| Point de la revue | Tâche | Preuve attendue | État |
|---|---|---|---|
| Toutes les APIs derrière HTTPS | T26 | `curl -I http://…` → 301/308 vers HTTPS ; `curl --cacert ca.crt https://attendance.local/api/...` → 200 | ⬜ |
| Photo de test → bons étudiants publiés dans Kafka | T28 | Message `faces.recognized` lu avec l'outil de #43 | ⬜ |
| Stub de reconnaissance remplacé par le vrai service | T28 + T30 | `kubectl -n attendance get deploy face-recognition-service` avec l'image `sha-…` de main | ⬜ |
| IDs reconnus enregistrés par séance | T27 | `GET /api/attendance/sessions/{id}/recognized` renvoie les IDs et la confiance | ⬜ |
| Email reçu | T29 | Capture de la boîte Mailtrap | ⬜ |
| Une fusion sur main déploie automatiquement | T30 | Commit `deploy:` du job `deploy-tags`, puis Argo CD `Synced/Healthy` sur le même SHA, sans `kubectl apply` manuel | ⬜ |

Les captures vont dans `docs/captures/sprint06/`.

## Règles pendant les vacances

- Check-in quotidien en asynchrone dans le chat d'équipe.
- Une PR attend au plus 48 h sa relecture ; sinon, la signaler dans le chat.
- Aucune fusion sur `main` sans CI verte (`ci-ok`) et sans une relecture approuvée.
- Si DevStack tombe et qu'A n'est pas là, tout le monde continue sur `docker-compose.dev.yml`.
