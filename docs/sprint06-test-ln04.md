# Sprint 06 · test commun T28 + T27 sur le cluster (séance LN04)

Photo de test : `LN04/IMG_9719` (choix de C). Résultat attendu : **14 étudiants reconnus** parmi les 27 inscrits.
Fausses identités (RGPD) : 27 étudiants `LN04-01` à `LN04-27`, que C associe aux 27 identités du dataset.

## UUID fixes

| Quoi | UUID |
| --- | --- |
| Module `LN04-TEST` | `89f14e4a-84f9-563c-acb8-043489b17bba` |
| Séance (21/12/2026, salle LN04) | `3ad55924-340a-52dd-afe8-b454f399952a` |
| Photo (`class_photos`, choisi par C) | `61da171d-f6fb-4b3a-a724-0dd89049c75c` |
| Objet Swift (conteneur `class-photos`) | `3ad55924-340a-52dd-afe8-b454f399952a/61da171d-f6fb-4b3a-a724-0dd89049c75c.png` |

Les 27 UUID, un par ligne : [`infra/db/test-data/sprint06_ln04_candidats.txt`](../infra/db/test-data/sprint06_ln04_candidats.txt)
(c'est aussi le fichier `--candidates` de `t28_session.py`).

| Étudiant | CNE | UUID |
| --- | --- | --- |
| LN04-01 | `LN04000001` | `7f3c4481-6009-5dab-be21-1fc20bc84b93` |
| LN04-02 | `LN04000002` | `c7743351-5ac0-560e-9268-83646a291ce4` |
| LN04-03 | `LN04000003` | `1bf1410b-52e3-587e-8daa-2074ecc72184` |
| LN04-04 | `LN04000004` | `0fc21906-bcbc-52c9-8ce5-1e820d939753` |
| LN04-05 | `LN04000005` | `61666f98-9afb-5c1a-a16a-182224f89e07` |
| LN04-06 | `LN04000006` | `2d0dfbc0-4edc-5bf4-be7c-94bc4a5056e4` |
| LN04-07 | `LN04000007` | `5d19a7b6-ca19-5025-b607-e1acc6ed230d` |
| LN04-08 | `LN04000008` | `b4adaa73-21bc-5a7a-8e3d-cb3318d5506e` |
| LN04-09 | `LN04000009` | `204c5d17-e35f-5bee-9e40-877390d3e8f8` |
| LN04-10 | `LN04000010` | `a345715d-73ed-5aeb-81c5-7df703be3891` |
| LN04-11 | `LN04000011` | `5119d6b8-d8c5-5e47-b1da-a787911d00d0` |
| LN04-12 | `LN04000012` | `d05146c7-d436-5316-b2bd-56b8c2ad5826` |
| LN04-13 | `LN04000013` | `38606b54-d96b-5d16-97d6-f28e7a7e044e` |
| LN04-14 | `LN04000014` | `36901776-eee1-5845-87df-69dac33d8470` |
| LN04-15 | `LN04000015` | `3043c8e5-9727-572f-b734-06a55b9cf489` |
| LN04-16 | `LN04000016` | `6bf9f1db-5893-5db2-b242-d81ae721fa98` |
| LN04-17 | `LN04000017` | `ecfbe52f-b933-5fd9-bd16-d8b4979606e8` |
| LN04-18 | `LN04000018` | `9648b7d9-16db-562e-b9cd-97f5f98b239f` |
| LN04-19 | `LN04000019` | `acabb45f-bb00-5d9d-92ee-345e518077ee` |
| LN04-20 | `LN04000020` | `6fa66b45-7aff-5977-bc58-571164223dff` |
| LN04-21 | `LN04000021` | `571eeb50-9f36-59f3-b06c-beebbc20b1d9` |
| LN04-22 | `LN04000022` | `1b756a0a-2d9d-599e-b20a-3936cea6c085` |
| LN04-23 | `LN04000023` | `c81027bc-8882-5f9c-8c38-b7f839b4c215` |
| LN04-24 | `LN04000024` | `491a2340-f168-50d4-8b48-f6c72718ffbc` |
| LN04-25 | `LN04000025` | `acdf20d3-96e4-53f1-bbca-c3fd9ead6b16` |
| LN04-26 | `LN04000026` | `a667f03f-79ae-558e-b10a-efed1bad23e6` |
| LN04-27 | `LN04000027` | `ffca9007-66e6-524b-9adb-d1302534770e` |

## Étapes

1. **Base du cluster** (accès kubeconfig) : lancer une fois `infra/db/test-data/sprint06_ln04.sql` avec `psql -v ON_ERROR_STOP=1 -f`.
   La dernière ligne doit afficher `27|27|1|1`. Relançable sans doublon. Ce n'est pas une migration : jamais dans `infra/db/migrations/`.
2. **C** : consentements et photos de référence des 27 UUID, puis T18 (`sync_reference_embeddings.py`).
3. **C** : copier `LN04/IMG_9719` dans `class-photos` sous le nom d'objet ci-dessus.
4. **D** : `t28_session.py run --session-id 3ad55924-340a-52dd-afe8-b454f399952a --photo-id 61da171d-f6fb-4b3a-a724-0dd89049c75c --object-name 3ad55924-340a-52dd-afe8-b454f399952a/61da171d-f6fb-4b3a-a724-0dd89049c75c.png --content-type image/png --candidates sprint06_ln04_candidats.txt`.
5. **B** : `GET /api/attendance/sessions/3ad55924-340a-52dd-afe8-b454f399952a/recognized` (jeton admin). Attendu : `photos_processed = 1`, 14 étudiants dans `recognized`.

## Vérifié (base jetable PostgreSQL 17 + Flyway 11.3.0, migrations V1 à V7 de `main`)

| Test | Résultat |
| --- | --- |
| Script lancé deux fois | `27|27|1|1` les deux fois, aucune erreur |
| Événement `faces.recognized` (COMPLETED, 14 reconnus parmi les 27) passé au code T27 de `main` | `SAVED` ; résumé : 14 reconnus, 1 photo traitée sur 1 |
