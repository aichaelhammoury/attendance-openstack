# T33 · Réglage de la précision de la reconnaissance

**Conclusion :** sur les 5 séances du dataset (27 photos, 122 présences à trouver), le réglage déployé, avec un seuil cosinus de **0,363** et une confiance YuNet de **0,6**, donne une **précision et un rappel de 100 %** par séance. On n'a ni faux présent ni faux absent, sur les photos d'origine comme sur les JPEG de 2 560 px envoyés par la page d'upload. Ces valeurs sont **conservées** dans la ConfigMap.

## Méthode

1. **Vérité terrain.** Pour chaque séance LN01 à LN05, on note qui, parmi les 27 étudiants, est présent dans la salle (`data/t33/verite_terrain.csv`, hors Git pour respecter le RGPD).
   - `scripts/t33_annotation_sheets.py` produit une planche par séance : le portrait de référence de chaque étudiant à côté des 3 visages de la séance qui lui ressemblent le plus.
   - C a vérifié chaque ligne sur la planche, puis sur les photos d'origine pour les absents et les cas douteux.
   - Une proposition du modèle a été corrigée : LN05/000299, à 0,43 sur la planche, est en réalité absent. Ce visage était celui d'une étudiante à lunettes.
   - Les visages qui restent inconnus sur certaines photos appartiennent à des personnes absentes du dataset (aucun portrait de référence).
2. **Prédiction.** `scripts/t33_evaluate.py` applique la même règle que `recognition.analyze_image` :
   - Chaque visage dont la confiance est au moins égale au réglage, et dont le plus petit côté fait au moins 20 px, est attribué à l'étudiant le plus proche (cosinus SFace, agrégats T18 calculés sur les 74 portraits T13).
   - Le visage compte comme reconnu si le score atteint le seuil. Sinon, il compte comme inconnu.
   - Un étudiant est présent s'il est reconnu sur **au moins une photo de la séance**. C'est aussi la règle de T32, qui garde le meilleur score sur toutes les photos.
3. **Grille.** Le seuil varie de 0,20 à 0,65 et la confiance YuNet de 0,5 à 0,8. Le réglage est choisi sur **LN01 à LN03**, puis contrôlé sur **LN04 et LN05**, qui n'ont pas servi au choix. Résultats complets : `results/sprint07/t33_grille_faces.csv` (PNG) et `t33_grille_faces_jpeg2560.csv` (JPEG).

## Résultats par séance (seuil 0,363, confiance 0,6)

| Séance | Photos | Visages détectés | Inconnus | Présents (vérité) | Reconnus | Faux présents | Faux absents | Reconnus par photo |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| LN01 | 4 | 51 | 3 | 25 | 25 | 0 | 0 | 10 à 14 |
| LN02 | 6 | 82 | 6 | 26 | 26 | 0 | 0 | 11 à 16 |
| LN03 | 5 | 76 | 13 | 25 | 25 | 0 | 0 | 11 à 15 |
| LN04 | 7 | 95 | 8 | 24 | 24 | 0 | 0 | 9 à 14 |
| LN05 | 5 | 52 | 8 | 22 | 22 | 0 | 0 | 5 à 11 |
| **Total** | **27** | **356** | **38** | **122** | **122** | **0** | **0** | |

On ne trouve aucun doublon : un même étudiant n'est jamais attribué à deux visages de la même photo.

## Marge du seuil

| Photos | Plus haut score d'un absent | Plus bas score d'un présent | Seuils sans erreur (confiance 0,6) |
| --- | --- | --- | --- |
| PNG d'origine (3 024 × 4 032) | 0,256 (LN05, 000299) | 0,592 (LN05, 000312) | 0,26 à 0,59 |
| JPEG 2 560 px, qualité 0,85 | 0,230 (LN05, 000299) | 0,577 (LN02, 000320) | 0,24 à 0,57 |

Le seuil de 0,363 est la valeur de référence d'OpenCV pour SFace, déjà fixée en T08. Il se trouve dans la plage sans erreur, avec 0,11 de marge au-dessus du pire absent et 0,21 sous le plus faible présent. Le milieu de la plage trouvée sur LN01 à LN03 (0,39 à 0,41) donne exactement les mêmes résultats. Rien ne justifie donc de changer une valeur déjà déployée.

La confiance YuNet ne change pas la liste de présence, quelle que soit sa valeur entre 0,5 et 0,8. Passer de 0,6 à 0,75 réduit seulement le nombre de visages inconnus (de 38 à 27), car il élimine des fausses détections. On garde 0,6 pour ne pas perdre de petits visages au fond de la salle sur d'autres photos.

## Points d'attention

- **Une seule photo ne suffit pas.** Une photo reconnaît 5 à 16 étudiants, soit en moyenne 48 % des présents de la séance. Il faut toutes les photos pour atteindre 100 %. Avec une seule photo, les présents non visibles seraient marqués absents. Pour la démo (T35), il faut donc envoyer **toutes les photos de la séance**. L'enseignant peut aussi corriger à la main (T34).
- **Visages difficiles.** Sur IMG_9719 (test cluster T28), l'étudiant tête baissée reste sous le seuil, mais il est reconnu à 0,60 sur une autre photo de LN04. En JPEG 2 560 px, il est même reconnu sur IMG_9719 : 15 reconnus au lieu de 14, aucun inconnu. Le visage masqué de noir n'est détecté sur aucune photo.
- **Format d'upload.** La compression de la page web (`services/web/src/upload/compress.ts`) ne fait rien perdre : mêmes 122 présences et 0 erreur. Le fichier passe de 14 Mo à environ 0,8 Mo, et l'analyse locale prend 0,9 à 1,8 s par photo. Le temps de bout en bout sur le cluster (15,3 s pour le PNG en T28) reste à mesurer en T38.

## Visages inconnus

C a relevé à la main les visages restés inconnus sur les photos des 5 séances (captures dans `data/t33/inconnus/`, hors Git).

- **Fausses détections.** Ce sont de petits morceaux de mur ou de vêtement, ou des visages coupés, avec un score très bas (0,12 sur IMG_9719). Une confiance YuNet à 0,75 en élimine une partie, sans rien changer à la liste de présence.
- **Personnes hors liste.** Deux personnes reviennent dans plusieurs séances sans avoir de portrait de référence dans le dataset. Sur d'autres photos, ces mêmes personnes ont le visage **masqué en noir** par les auteurs du dataset : elles n'ont pas accepté d'être identifiées. Le visage masqué n'est jamais détecté.

Ces personnes **ne sont pas ajoutées aux références**. Les identifier irait contre leur choix. Le service se comporte ici comme prévu : sans référence ni consentement actif (`faces.consents.revoked_at IS NULL`, T28), un visage reste inconnu et compte seulement dans `unknown_faces`. Il n'est jamais rattaché à un étudiant. C'est aussi ce qui se passera pour un étudiant qui refuse ou retire son consentement.

## Listes attendues pour T35

Les photos doivent être envoyées en **JPEG 2 560 px**, comme le fait la page d'upload, car un PNG de 14 Mo dépasse la limite de 8 Mo. `t33_annotation_sheets.as_uploaded()` produit ces JPEG (0,8 Mo chacun).

| Fichier | Photos à envoyer | Attendu |
| --- | --- | --- |
| `tests/e2e/attendus/ln04_seance.csv` (**démo, séance complète**) | IMG_9716, 9717, 9718, 9719 et 9720 | 24 P, 3 A (LN04000005, 000007, 000014) |
| `tests/e2e/attendus/ln04_img9719.csv` (test rapide) | IMG_9719 seule | 15 P, 12 A |

Une séance accepte 5 photos au plus, alors que LN04 en a 7. Il suffit de 3 photos bien choisies pour voir les 24 présents. Parmi les jeux de 5 photos, IMG_9716 à IMG_9720 est l'un de ceux qui laissent le moins d'étudiants visibles sur une seule photo : seul LN04000010 est dans ce cas. Avec ces 5 JPEG, le service retrouve les 24 présents, sans faux présent.

Pour IMG_9719 seule, les 15 présents sont les 14 reconnus du test cluster T28, plus LN04000020 (000320), l'étudiant tête baissée. Il n'est reconnu que sur le JPEG.

## Limites

- Les données sont limitées : 5 séances, 27 étudiants, une seule salle et un seul appareil. Le résultat à 100 % montre que le réglage est adapté à ce dataset, pas qu'il le serait à toutes les salles.
- La vérité terrain a été annotée à partir des propositions du modèle. Pour limiter ce biais, C a vérifié chaque ligne et une erreur du modèle a été corrigée (LN05/000299).
- La mesure se fait par séance : un visage attribué au mauvais étudiant alors que les deux sont présents ne serait pas compté comme une erreur. Aucun cas de ce genre n'a été repéré sur les planches.

## Reproduire

```powershell
.\.venv\Scripts\python.exe scripts/t33_annotation_sheets.py             # planches + data/t33/faces.npz (ne réécrit jamais verite_terrain.csv)
.\.venv\Scripts\python.exe scripts/t33_annotation_sheets.py --jpeg2560  # mêmes photos, telles que la page d'upload les envoie
.\.venv\Scripts\python.exe scripts/t33_evaluate.py
.\.venv\Scripts\python.exe scripts/t33_evaluate.py --faces faces_jpeg2560
```
