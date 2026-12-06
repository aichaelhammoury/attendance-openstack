# Sprint 04 · Docker, CI et démonstration locale

Les cinq services Python utilisent des images `python:3.12-slim` et s'exécutent avec l'UID `10001`. Le frontend est construit avec Node et servi par Nginx avec une image non privilégiée.

Sur une pull request, le workflow `CI` vérifie le lint, les tests et la construction des images, puis exécute la démo Kafka et Swift. Le job `ci-ok` regroupe ces résultats. Sur un push sur `main`, les images sont également publiées sous `ghcr.io/<propriétaire>/attendance-<service>` avec les tags `latest` et `sha-<commit court>`.

## Bloquer la fusion quand la CI échoue

Le contrôle à exiger est `ci-ok` : il n'est vert que si les quatre jobs (services Python, web, démo photo → CSV, manifests Kubernetes) sont verts.

Limite constatée le 6 déc. 2026 : le dépôt est privé sur un compte GitHub gratuit, et l'API répond `403 Upgrade to GitHub Pro or make this repository public` pour la protection de branche comme pour les rulesets. Deux façons de l'activer :

1. GitHub Pro gratuit avec le [GitHub Student Developer Pack](https://education.github.com/pack) (adresse de l'école), puis la règle ci-dessous.
2. Rendre le dépôt public (à décider en équipe : aucun secret ni photo n'est versionné, la CI le vérifie pour `k8s/`).

Règle à créer dans *Settings → Branches → Add rule* pour `main` : *Require a pull request* (1 approbation), *Require status checks to pass* avec `ci-ok`, *Require branches to be up to date*. En attendant, l'équipe s'engage à ne fusionner qu'une PR dont `ci-ok` est vert : la règle est rappelée dans le README.

## Images publiées

Sur `main`, les six images sont publiées dans les packages GitHub : `attendance-auth-service`, `attendance-student-service`, `attendance-face-recognition-service`, `attendance-attendance-service`, `attendance-notification-service`, `attendance-web`, avec les tags `latest` et `sha-<commit court>`.

## Validation des manifests

Le job `Manifests Kubernetes` valide le rendu Kustomize avec kubeconform. Les ressources personnalisées (CRD) comme le `Middleware` Traefik de T26 sont validées avec les schémas du catalogue `datreeio/CRDs-catalog`.

## Démo photo → CSV

Depuis la racine, préparer `.env` en suivant [le guide de l'environnement local](env-local.md). Avec Docker Compose et Python 3.12 disponibles, lancer ces commandes dans l'ordre.

```sh
docker compose -f docker-compose.dev.yml up -d --wait kafka swift
docker compose -f docker-compose.dev.yml run --rm --no-deps kafka-init
python -m pip install -r scripts/kafka/requirements.txt
python scripts/kafka/demo_sprint04.py
```

Le script envoie une image synthétique sur `photo.uploaded`. Il la stocke dans Swift, puis la relit après réception de `photo.stored`. La fonction de reconnaissance simulée publie un identifiant fictif dans `faces.recognized`. Le calcul des présences publie `attendance.generated` et l'export génère `data/sprint04-attendance.csv` avec un présent `P` et un absent `A`. Les étapes applicatives sont exécutées par un seul script de démonstration, avec le broker et Swift dans Compose. Les événements sont validés avec les schémas T09. Les objets Swift expirent après cinq minutes.

Si les ports locaux ont été modifiés dans `.env`, définir aussi `KAFKA_BOOTSTRAP=localhost:<port>` et `DEMO_SWIFT_URL=http://127.0.0.1:<port>` dans le shell du script. Le job GitHub Actions conserve le CSV comme artefact `sprint04-attendance`.

Pour la vidéo de revue, enregistrer l'exécution du script et afficher le CSV avec les deux statuts.
