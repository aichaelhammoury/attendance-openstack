# T29 – Service de notification (Sprint 06)

Responsable : D (Events & Frontend Lead).
Contrat : `docs/T04-microservices/openapi/notification-service.yaml`, événements `docs/events/attendance.generated.schema.json` et `notification.send.schema.json` (T09).

## Ce qui est livré

| Élément | Fichier |
| --- | --- |
| Boucle Kafka (`attendance.generated`, `notification.send`), commit après traitement | `services/notification-service/app/worker.py` |
| Traitement : contrat T09, doublons, e-mail, historique, bonus absences répétées | `app/notifier.py` |
| Modèles d'e-mails (texte + HTML, paramètres échappés), masquage d'adresse | `app/templates.py` |
| Envoi SMTP (STARTTLS, Mailtrap), pannes passagères ou refus définitifs | `app/mailer.py` |
| Historique `notification.notifications`, `processed_events`, purge à 90 jours | `app/repository.py` |
| API REST : historique, détail, relance (admin) ; sondes `/health` | `app/main.py` (JWT : `guard.py` de T17) |
| Migration V6 : adresse et paramètres gardés seulement jusqu'à l'envoi | `infra/db/migrations/V6__notification_relance.sql` |
| Tests unitaires (53) et test de bout en bout (PostgreSQL, Kafka, serveur SMTP local) | `tests/`, `scripts/e2e_notification.py` |

## Parcours

```
attendance-service ──attendance.generated──┐        tout service ──notification.send──┐
                                           ▼                                          ▼
                      notification-service (groupe Kafka notification-service)
  1. JSON conforme au schéma T09 ?                       non → journalisé, ignoré, offset commité
  2. event_id déjà dans processed_events ?               oui → ignoré
  3. INSERT notification PENDING (source_event_id UNIQUE : un e-mail déjà parti n'est jamais renvoyé)
  4. SMTP : 1 envoi + 2 nouveaux essais rapides (1 s, 3 s)
       réussi  → SENT, sent_at, adresse complète et paramètres effacés (contrainte V6)
       échec   → FAILED + raison ; l'adresse reste pour POST /notifications/{id}/retry (admin)
  5. INSERT processed_events, puis commit de l'offset
  PostgreSQL en panne → le message est relu (1, 2, 5, 10, 30 s), rien n'est perdu
```

| Événement | E-mail | Destinataire |
| --- | --- | --- |
| `attendance.generated` | « Liste de présence prête — ASC-GI4 — 19/11/2026 » avec présents, absents, à vérifier, visages inconnus et lien vers la séance | `teacher_email` |
| `attendance.generated` (bonus) | « Absences répétées — ASC-GI4 » quand un étudiant atteint 3, 6, 9… absences dans le module | adresse de l'étudiant (`students.students`) |
| `notification.send` | `RECOGNITION_FAILED`, `REFERENCE_PHOTO_REJECTED`, `BIOMETRICS_ERASED`, `REPEATED_ABSENCE` | `to`, ou `ADMIN_EMAIL` si `to = "admins"` |

## Choix

| Choix | Pourquoi |
| --- | --- |
| Un SMTP en panne donne FAILED, mais le message Kafka est quand même commité | Un serveur mail en panne ne bloque pas les autres notifications ; l'admin relance les échecs par l'API |
| `source_event_id` UNIQUE + `processed_events` | Rejouer un message (crash, rééquilibrage du groupe) ne renvoie pas un e-mail déjà parti |
| Identifiant de l'alerte d'absence = UUID v5 (event_id + étudiant) | Une seule alerte par étudiant et par message, même rejoué |
| Adresse complète et paramètres effacés dès l'envoi (V6 + contrainte CHECK) | Le contrat T04 ne garde que l'adresse masquée ; on garde le minimum pour pouvoir relancer un échec |
| Alerte à 3, 6, 9… absences (pas à chaque absence) | Prévient l'étudiant sans l'inonder d'e-mails |
| HTML : chaque paramètre est échappé | Un nom de module ou une raison venant d'un autre service ne peut pas injecter de HTML dans l'e-mail |
| Erreur d'authentification SMTP comptée comme passagère | C'est la configuration qu'il faut corriger ; l'e-mail reste relançable |
| Schémas T09 copiés dans `app/schemas/` + test d'égalité | L'image Docker ne contient que le dossier du service ; le test signale toute copie périmée |
| Même modèle de boucle que le storage-worker (T21) | Une seule logique à comprendre pour l'équipe |

Remarque : si l'e-mail part mais que PostgreSQL tombe juste avant `SENT`, le message est relu et l'e-mail peut partir une seconde fois. On accepte ce cas rare (« au moins une fois ») plutôt que de risquer de perdre un e-mail.

## Configuration (pour T25)

Voir `services/notification-service/.env.example`. Secrets : `DATABASE_URL` (mot de passe) et `SMTP_USER` / `SMTP_PASSWORD` (Mailtrap). Le reste peut aller dans un ConfigMap : `KAFKA_BOOTSTRAP`, `SMTP_HOST`, `SMTP_PORT`, `ADMIN_EMAIL`, `APP_URL`, `JWKS_URL`.

Mailtrap : créer un compte gratuit, ouvrir Email Testing > Inboxes > SMTP Settings, puis recopier l'hôte, le port et les identifiants dans le Secret (jamais dans Git). Les e-mails arrivent dans la boîte de test Mailtrap, pas chez les vrais destinataires.

## Lancer les tests

```bash
cd services/notification-service
pip install -r requirements-dev.txt
pytest -q                          # 53 tests, sans réseau

# Bout en bout : vrais PostgreSQL et Kafka (docker-compose, migration V6 appliquée), serveur SMTP local
docker compose -f docker-compose.dev.yml up -d postgres kafka kafka-init flyway
DATABASE_URL="host=localhost port=5432 dbname=attendance user=attendance password=<.env>" \
KAFKA_BOOTSTRAP=localhost:9092 PYTHONIOENCODING=utf-8 python scripts/e2e_notification.py
```

## Résultats (04/12/2026)

- `pytest` : **53 OK**.
  - E-mail « liste prête », doublons, rejeu après un crash, HTML échappé.
  - `notification.send`, destinataire `admins`, 5 sortes de messages invalides.
  - SMTP : panne passagère puis succès, panne durable, adresse refusée. PostgreSQL en panne.
  - Bonus absences (à 3 mais pas à 4, sans doublon). Schémas identiques à `docs/events`.
  - API : 401, 403, 404, 409, filtres, l'enseignant ne voit que ses séances, adresse jamais exposée, relance réussie ou en 503.
  - Classement des erreurs SMTP, masquage, e-mail multipart (texte + HTML).
- `scripts/e2e_notification.py` : **13 OK sur 13** (PostgreSQL 17, Kafka 4.2.2, serveur SMTP local).
  - E-mail à l'enseignant en texte et HTML. Alerte à l'étudiant à 3 absences, pas à celui qui en a 2.
  - Lignes SENT avec l'adresse effacée, `processed_events` rempli.
  - Doublon et message invalide ignorés.
  - SMTP coupé : notification FAILED et la file continue ; relance réussie quand le serveur revient.
- **Vraie boîte Mailtrap** (sandbox.smtp.mailtrap.io:2525, STARTTLS, identifiants de D dans le `.env`, hors Git) : e-mail « liste prête » envoyé par `SmtpMailer` et le modèle `ATTENDANCE_READY`, **reçu** le 04/12/2026 à 22:09, version HTML et texte. Critère « Email reçu » de la revue du Sprint 06 validé.

![E-mail « Liste de présence prête » reçu dans Mailtrap](captures/t29-mailtrap.png)

## Reste à faire

- Le déploiement sur Kubernetes (Deployment, ConfigMap, Secret avec les identifiants Mailtrap, probes) pour le flux complet du Sprint 07 : manifests à ajouter dans `k8s/apps`, relus par E.
- Le vrai producteur de `attendance.generated` est l'attendance-service (T27/T32, B).
