# Sprint 06 · test commun T28 + T27 sur le cluster (séance LN03)

Données de test pour la photo `LN03/IMG_9560.png` : 14 visages, 13 inscrits, 1 personne hors liste (docs/t08-benchmark.md).
Fausses identités (RGPD) : 13 étudiants `LN03-01` à `LN03-13`, que C associe aux 13 dossiers de son manifeste de références.

## UUID fixes

| Quoi | UUID |
| --- | --- |
| Module `LN03-TEST` | `89f14e4a-84f9-563c-acb8-043489b17bba` |
| Séance (21/12/2026, salle LN03) | `3ad55924-340a-52dd-afe8-b454f399952a` |
| Photo (`class_photos`, choisi par C) | `61da171d-f6fb-4b3a-a724-0dd89049c75c` |
| Objet Swift (conteneur `class-photos`) | `3ad55924-340a-52dd-afe8-b454f399952a/61da171d-f6fb-4b3a-a724-0dd89049c75c.png` |

Étudiants (CNE `LN03000001` à `LN03000013`) : un UUID par ligne dans
[`infra/db/test-data/sprint06_ln03_candidats.txt`](../infra/db/test-data/sprint06_ln03_candidats.txt), dans l'ordre LN03-01 à LN03-13.
C'est aussi le fichier `--candidates` de `t28_session.py`.

## Étapes

1. **Base du cluster** (accès kubeconfig) : lancer une fois `infra/db/test-data/sprint06_ln03.sql` avec `psql -v ON_ERROR_STOP=1 -f`.
   La dernière ligne doit afficher `13|13|1|1`. Relançable sans doublon. Ce n'est pas une migration : jamais dans `infra/db/migrations/`.
2. **C** : consentements et photos de référence des 13 UUID, puis T18 (`sync_reference_embeddings.py`).
3. **C** : copier `LN03/IMG_9560.png` dans `class-photos` sous le nom d'objet ci-dessus.
4. **D** : `t28_session.py run --session-id 3ad55924-340a-52dd-afe8-b454f399952a --photo-id 61da171d-f6fb-4b3a-a724-0dd89049c75c --object-name 3ad55924-340a-52dd-afe8-b454f399952a/61da171d-f6fb-4b3a-a724-0dd89049c75c.png --content-type image/png --candidates sprint06_ln03_candidats.txt`.
5. **B** : `GET /api/attendance/sessions/3ad55924-340a-52dd-afe8-b454f399952a/recognized` (jeton admin). Attendu : `photos_processed = 1`, `unknown_faces = 1`, 13 étudiants dans `recognized`.

T27 (#52) doit être déployée, avec V7 appliquée, avant l'étape 4.

## Vérifié (base jetable PostgreSQL 17 + Flyway 11.3.0)

| Test | Résultat |
| --- | --- |
| Script sur le schéma actuel du cluster (V1, V2, V3, V5, V6), lancé deux fois | `13|13|1|1` les deux fois, aucune erreur |
| Arrivée de V4 (#48) et V7 (#52) ensuite, puis script relancé | Migrations appliquées, `13|13|1|1` |
| Événement `faces.recognized` attendu (COMPLETED, 14 visages, 13 reconnus, 1 inconnu) passé au code T27 | `SAVED` ; résumé : 13 reconnus, 1 inconnu, 1 photo traitée sur 1 |
