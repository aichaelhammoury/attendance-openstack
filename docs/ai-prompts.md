# Prompts IA utilises (deploiement, Terraform, Swift) 

## Sprint 02 — T10 · Environnement local docker-compose (E)

Outil : Claude Code (Claude Opus 5.5), le 22/11/2026.

Demande (extrait) :

> alors je te donne le projet en détails et mon sprint maintenant [...] moi c'est la personne E [...] aide-moi à compléter mes tâches dans ce sprint 2

Accompagnée du guide des sprints et de la liste des tâches de E (Sprint 02).

Réponse : fichiers générés, puis relus et testés par E :

- `docker-compose.dev.yml` : PostgreSQL 17 + pgvector, Kafka 4.2 en KRaft (1 broker, messages de 10 Mo pour `photo.uploaded`), Swift SAIO, et un conteneur `kafka-init` qui crée les 7 topics de T09.
- `infra/kafka/create-topics.sh`, `infra/db/init.sql` (pgvector + 5 schémas), `.env.example`, `.gitattributes` (LF pour les scripts).
- `scripts/check-env-local.sh` : vérification automatique (base, topics, envoi d'une photo de test dans Swift).
- `docs/env-local.md` (mode d'emploi + problèmes fréquents), `docs/iaas-paas-saas.md` (brouillon).

Test sur le PC de E (Windows 11, Docker Desktop 29.9.3) : `bash scripts/check-env-local.sh` → 15 OK, 0 KO.

Corrections après le premier test :

- Git Bash convertissait `/opt/kafka/...` en `C:/Program Files/Git/opt/...` dans `docker exec` : ajout de `MSYS_NO_PATHCONV=1` dans le script, et du cas dans les problèmes fréquents de `docs/env-local.md`.
- Le fichier temporaire de la photo de test est maintenant créé dans le dossier courant (ignoré par Git), car `curl` ne trouvait plus `/tmp`.
