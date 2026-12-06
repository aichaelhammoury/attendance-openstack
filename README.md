# Gestion d'absence par reconnaissance faciale sur OpenStack

[![CI](https://github.com/aichaelhammoury/attendance-openstack/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/aichaelhammoury/attendance-openstack/actions/workflows/ci.yml)

Projet cloud : DevStack, Kubernetes, Kafka, PostgreSQL, Swift.

## Structure du dépôt

| Dossier | Contenu |
|---|---|
| `services/` | Les 5 microservices et l'interface web |
| `infra/terraform/` | Terraform (Swift) |
| `infra/heat/` | Modèles Heat (VM) |
| `k8s/` | Manifests Kubernetes (Kustomize, Strimzi) |
| `scripts/` | Outils Kafka, démo du Sprint 04, benchmark du modèle |
| `docs/` | Documentation et prompts IA |

## Démarrage rapide

- Environnement local (PostgreSQL, Kafka, Swift) : [docs/env-local.md](docs/env-local.md)
- Docker, CI et démo photo → CSV : [docs/ci-docker.md](docs/ci-docker.md)

## Règles de travail

- Pas de push direct sur `main` : chacun travaille sur une branche (`feature/nom-de-la-tache`) et ouvre une pull request relue par un coéquipier.
- Une PR n'est fusionnée que si le contrôle `ci-ok` est vert (voir [docs/ci-docker.md](docs/ci-docker.md)).
- Aucun secret ni photo dans Git (le `.gitignore` aide, mais restez vigilants).
- Chaque prompt IA est noté dans `docs/ai-prompts.md`.
- Une tâche est « Done » quand : code fusionné via PR relue, CI verte, note dans `docs/`, statut mis à jour dans le tableau.

## Équipe

A (cloud), B (backend), C (IA), D (interface), E (DevOps)
