# Sprint 05 · Pipeline d’upload et de stockage

## Déploiement DevStack

Utiliser les prérequis de [T25](t25-k8s-manifests.md) et les conteneurs de [T11](t11-swift.md). Vérifier que `svc-storage` peut lire les métadonnées de `class-photos` et écrire dans `class-photos` et `reference-photos`. Le worker relit `retention-days` avant chaque envoi. La valeur `RETENTION_SECONDS` sert si la métadonnée est absente ou invalide.

Ajouter `attendance-service.env` à partir du modèle dans `k8s/apps/overlays/devstack/secrets`. Les Secrets contiennent les identifiants et mots de passe. Kubernetes encode ces valeurs en base64. Utiliser les mots de passe réels uniquement dans les fichiers locaux ignorés par Git. Pour les DSN au format URL, encoder les caractères réservés du mot de passe.

Publier les images de ce sprint ou sélectionner leurs tags dans l’overlay avant le déploiement. Sur un cluster déjà migré, suivre la procédure T25 de recréation du Job Flyway afin d’appliquer V4.

```sh
kubectl apply -k k8s/apps/overlays/devstack
kubectl -n attendance wait --for=condition=complete job/db-migrate --timeout=180s
kubectl -n attendance get pods,svc
kubectl -n attendance port-forward --address 0.0.0.0 svc/web 8080:8080
```

Pour la revue sur téléphone, ouvrir le port 8080 via l’adresse du poste sur le même réseau de démonstration. L’admin crée un module avec l’identifiant Keystone de l’enseignant dans `teacher_id`. Un module créé avant V4 doit être affecté à un enseignant et à une année universitaire. Dans la liste des séances, l’enseignant peut créer une séance, sélectionner un JPEG ou un PNG ou utiliser la caméra, puis envoyer la photo. Le message « Photo envoyée, traitement en cours… » confirme la publication Kafka.

## Liste officielle et portraits

Utiliser le préfixe `/api/students` via le Web. Créer le module, puis appeler `POST /official-lists/import` avec `module_id` et `file` en multipart et un jeton admin. Le CSV doit être en UTF-8 avec l’en-tête `cne;nom;prenom;email`. `?dry_run=true` valide le format avant import. Chaque import réussi conserve le fichier et une version distincte. La séance garde une copie des inscrits et des étudiants figurant sur sa liste officielle.

Enregistrer le consentement signé via `POST /students/{id}/consent` avec `form_version` et `signed_at`. Envoyer ensuite le portrait via `POST /students/{id}/photos`. Le service enregistre sa référence dans PostgreSQL et publie l’événement depuis une file persistante en base. Le worker calcule un embedding SFace si le portrait comporte un seul visage et que le consentement est toujours actif.

Préparer le PVC `face-models` dans le namespace `attendance` avec les deux modèles ONNX de [T08](t08-benchmark.md). Remplir le fichier local `secrets/reference-embeddings.env` à partir du modèle, puis déployer le consommateur.

```sh
kubectl -n attendance create secret generic reference-embeddings-secrets \
  --from-env-file=k8s/apps/overlays/devstack/secrets/reference-embeddings.env \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -f k8s/apps/overlays/devstack/reference-embeddings.yaml
```

## Vérification

```sh
python scripts/benchmark_sprint05.py data data/models data/manifest.csv
```

Le script parcourt toutes les lignes `session` du manifeste T08. Il donne un minimum de visages manqués par photo d’après la différence entre les effectifs attendus et détectés. Pour un compte exact en présence de faux positifs, il faut des annotations de cadres et un appariement. Les options `--confidence`, `--min-size` et `--min-sharpness` permettent de mesurer l’effet des seuils.

Les tests d’intégration de student-service utilisent `STUDENT_TEST_DATABASE_URL` vers une base pgvector jetable. Ne pas pointer ces tests vers la base DevStack de l’équipe.

- [ ] Depuis un téléphone, envoyer une photo et relever son ID dans `photo.uploaded`.
- [ ] Vérifier l’expiration de l’objet Swift. À l’écriture, `X-Delete-After` est relatif. La lecture renvoie la date absolue `X-Delete-At`. Comparer l’identifiant, la taille et le SHA-256 avec `attendance.class_photos`, puis vérifier `photo.stored`.
- [ ] Importer un CSV et vérifier la version et les lignes enregistrées.
- [ ] Exécuter le benchmark sur toutes les photos de groupe du manifeste et noter les résultats.
- [ ] Vérifier les pods et leurs sondes sur Kubernetes.
- [ ] Recueillir les disponibilités de l’équipe pendant les vacances.

| Membre | Dates disponibles | Dates indisponibles |
| --- | --- | --- |
| À renseigner | | |
