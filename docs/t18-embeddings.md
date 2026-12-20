# T18 · Embeddings de référence

Le traitement utilise OpenCV **4.12.0** et les deux fichiers ONNX déjà utilisés pour T08, dans `data/models/`. Les distributions officielles autorisent l'usage dans ce projet sous réserve de respecter les conditions et notices des licences.

| Modèle | Licence | SHA-256 du fichier vérifié |
| --- | --- | --- |
| YuNet `face_detection_yunet_2023mar.onnx` | [MIT](https://huggingface.co/opencv/face_detection_yunet#license) | `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4` |
| SFace `face_recognition_sface_2021dec.onnx` | [Apache 2.0](https://huggingface.co/opencv/face_recognition_sface#license) | `0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79` |

## Calcul et stockage

Le script lit les références Swift associées à un UUID étudiant dans `faces.reference_photos` et disposant d'un consentement actif dans `faces.consents`. Il vérifie le SHA-256, puis décode le portrait en mémoire. YuNet fournit le rectangle et les cinq points faciaux. SFace reçoit cette détection dans `alignCrop()`, puis calcule le vecteur via `feature()`. Le benchmark et T18 partagent ce prétraitement dans `scripts/face_features.py`.

Les portraits illisibles et ceux contenant zéro ou plusieurs visages sont écartés. Chaque vecteur fini de norme non nulle est normalisé en L2. Le script calcule la moyenne par étudiant, la normalise et compare sa dimension réelle à celle de la colonne pgvector du schéma T12. L'agrégat est identifié par l'UUID, la version `yunet-2023mar+sface-2021dec` et une valeur `reference_photo_id` nulle. Le script remplace cet agrégat dans une transaction par étudiant et relit le vecteur écrit avant de valider la transaction. Une erreur Swift ou un SHA-256 différent interrompt le recalcul de l'étudiant concerné.

## Exécution

Appliquer d'abord la migration et le seed local T12 sur PostgreSQL avec pgvector. Les références importées doivent associer chaque nom d'objet Swift et son SHA-256 à un UUID de `students.students`. Enregistrer les consentements vérifiés dans la base. Le compte PostgreSQL doit pouvoir lire les références et consentements, ainsi que lire, insérer et supprimer les agrégats dans `faces.embeddings`.

Une fois connecté à Tailscale, configurer le profil Swift autorisé à lire le conteneur dans un `clouds.yaml` encodé en UTF-8 sans BOM. Fournir l'accès PostgreSQL via la variable d'environnement `ATTENDANCE_DATABASE_URL`. Depuis PowerShell à la racine du dépôt, en gardant les secrets hors de Git et de l'historique des commandes, lancer :

```powershell
.\.venv\Scripts\python.exe -m pip install -r scripts/requirements-t18.txt
$env:OS_CLIENT_CONFIG_FILE = (Resolve-Path .\clouds.yaml).Path
.\.venv\Scripts\python.exe scripts/sync_reference_embeddings.py
```

Pour détecter automatiquement une nouvelle référence enregistrée en base, lancer le script avec `--watch 30`. Une commande ponctuelle avec `--student <uuid>` permet aussi au service d'upload de recalculer l'embedding après l'enregistrement de la référence.

## Validation

```powershell
.\.venv\Scripts\python.exe scripts/sync_reference_embeddings.py --validate-local data/t13/reference-photos
```

Les 89 portraits disponibles localement ont produit 89 vecteurs valides et 32 moyennes de 128 dimensions, chacune normalisée. Le cosinus moyen était de **0,6676** sur 95 paires d'une même personne et de **0,0885** sur 3 821 paires de personnes différentes. La plage des paires d'une même personne était de 0,4233 à 0,9367 et celle des paires de personnes différentes de −0,2969 à 0,5196. Ces similarités de portraits ne mesurent pas la précision sur des photos de classe.

Le script Python a été testé de bout en bout avec les portraits de Swift sur DevStack et un PostgreSQL de test isolé avec pgvector et la migration T12. Le mode `--watch` a calculé un agrégat à partir de deux portraits, puis l'a actualisé automatiquement après l'enregistrement du troisième en base. Après la mise à jour, PostgreSQL contenait une seule ligne de 128 dimensions et de norme proche de 1.

Pour vérifier l'écriture en base après synchronisation :

```sql
SELECT student_id, model_version, vector_dims(vector) AS dimensions,
       vector_norm(vector) AS norme
FROM faces.embeddings
WHERE reference_photo_id IS NULL
  AND model_version = 'yunet-2023mar+sface-2021dec';
```

## Relance sur le cluster avec le rôle `embedding_sync` (20 déc. 2026)

Au Sprint 06, les embeddings des 27 étudiants de test LN04 avaient été calculés avec le rôle `attendance_app`, qui a accès à toutes les tables. Le rôle dédié `embedding_sync` (migration V9, PR #57) les a recalculés depuis un poste de l'équipe, par un `kubectl port-forward` vers PostgreSQL. Le script `scripts/sync_reference_embeddings.py` est identique à celui de `main`.

| Vérification | Résultat |
| --- | --- |
| Synchronisation | Code de sortie 0, en 51 s. 27 étudiants, 74 portraits valides sur 74, chaque vecteur enregistré puis relu. |
| Comparaison avec les embeddings d'avant | 27 vecteurs sur 27 identiques (empreinte SHA-256 du vecteur), aucun ajouté, supprimé ou modifié. |
| Lecture de `faces.reference_photos` et `faces.consents` | Autorisée (74 portraits, 27 consentements). |
| Lecture de `students.students` et `attendance.sessions` | **Refusée** |
| `UPDATE` sur `faces.consents` et `faces.embeddings` | **Refusé** (le script n'utilise que `DELETE` puis `INSERT`) |

T18 fonctionne donc avec le minimum de droits : le calcul des références ne voit ni l'identité des étudiants ni les séances.
