# T18 · Analyse des embeddings de référence

Exécution du 2026-11-29. Les sept figures sont réservées à un usage local. Les figures 01 et 02 contiennent des portraits et les figures 03 à 06 représentent des données dérivées des visages. Les codes P01, P02, etc. sont attribués par ordre des dossiers et ne publient ni leur nom ni leur UUID.

## Audit et données utilisées

- Sources de calcul : portraits locaux de référence T13, soit **89 fichiers** et **32 personnes avec un vecteur utilisable**. Les photos de séance ne sont pas utilisées. Aucun portrait, vecteur ou score n'est synthétique.
- Code examiné : `scripts/sync_reference_embeddings.py` pilote T18, avec le prétraitement de `scripts/face_features.py`. Le générateur importe le chargeur, le calcul d'embedding et l'agrégation existants.
- Modèles existants : `face_detection_yunet_2023mar.onnx` et `face_recognition_sface_2021dec.onnx`. Pipeline `yunet-2023mar+sface-2021dec`, OpenCV 4.12.0, Matplotlib 3.11.2. Les versions et licences sont documentées dans `docs/t18-embeddings.md`.
- Le schéma GitHub T12 (`infra/db/migrations/V1__schema.sql`) relie les références Swift aux étudiants via `faces.reference_photos`. Il stocke l'agrégat dans `faces.embeddings.vector` de type pgvector `vector(128)` avec son UUID étudiant et sa version de modèle. Aucun accès Swift ni aucune connexion PostgreSQL n'est utilisé pour cette génération.

## Méthode

YuNet fournit une boîte et cinq points par visage. Les portraits avec exactement un visage sont alignés avec `alignCrop()`, puis passés à `feature()`. Le vecteur est normalisé en L2. Pour chaque personne, T18 moyenne ses vecteurs, puis normalise la moyenne. La matrice compare ces moyennes. Les histogrammes comparent les vecteurs de photos par produit scalaire, chaque paire distincte étant comptée une seule fois. L'écart-type est descriptif, avec un diviseur égal au nombre de paires.

## Résultats de cette exécution

**89/89 vecteurs de portrait exploitables**, **32 agrégats** de **128 dimensions**. YuNet a observé 0 portrait(s) sans visage, 89 avec un visage et 0 avec plusieurs visages. Fichiers illisibles : 0.

| Comparaisons | Paires | Moyenne | Médiane | Minimum | Maximum | Écart-type |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Intra-personne | 95 | 0,6676 | 0,6579 | 0,4233 | 0,9367 | 0,1250 |
| Inter-personnes | 3821 | 0,0885 | 0,0847 | −0,2969 | 0,5196 | 0,1018 |

Les moyennes historiques **0,6676** et **0,0885** sont reproduites à quatre décimales. Le recouvrement des plages observées est **0,4233 à 0,5196**. Cette plage n'est pas un seuil de décision.

## Limites

Les paires partagent des images et ne sont donc pas des observations indépendantes. Les personnes qui ont plusieurs portraits contribuent davantage au calcul. Les contrôles couvrent les portraits disponibles, sans annotation manuelle des boîtes, ni mesure de précision ou de rappel sur des photos de classe. L'écart moyen entre les distributions montre une séparation sur ce lot, avec des cas qui se chevauchent. Les résultats historiques d'intégration Swift → pgvector et de `--watch` sont repris de la note T18 et ne sont pas de nouveaux tests.

## Fichiers produits

- [01_yunet_detection.png](01_yunet_detection.png)
- [02_sface_alignment.png](02_sface_alignment.png)
- [03_embedding_heatmap.png](03_embedding_heatmap.png)
- [04_embedding_aggregation.png](04_embedding_aggregation.png)
- [05_cosine_similarity_matrix.png](05_cosine_similarity_matrix.png)
- [06_similarity_distributions.png](06_similarity_distributions.png)
- [07_t18_dashboard.png](07_t18_dashboard.png)

Fichiers impossibles à produire : aucun.
