# Sprint 04 · Docker, CI et démonstration locale

Les cinq services Python utilisent des images `python:3.12-slim` et s'exécutent avec l'UID `10001`. Le frontend est construit avec Node et servi par Nginx avec une image non privilégiée.

Sur une pull request, le workflow `CI` vérifie le lint, les tests et la construction des images, puis exécute la démo Kafka et Swift. Le job `ci-ok` regroupe ces résultats. Sur un push sur `main`, les images sont également publiées sous `ghcr.io/<propriétaire>/attendance-<service>` avec les tags `latest` et `sha-<commit court>`.

Après le premier lancement sur une PR, un administrateur du dépôt peut sélectionner `ci-ok` comme contrôle obligatoire dans la règle de protection de `main`, avec une approbation requise. Après la fusion, vérifier l'exécution sur `main` et les six images dans les packages GitHub.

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
