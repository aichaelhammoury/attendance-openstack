# T23 · Détection des visages sur les photos de séance

Les 27 photos locales du jeu Facer Classroom, de LN01 à LN05, ont été analysées avec OpenCV 4.12.0, YuNet 2023mar et SFace 2021dec. Le module réutilise le chargement de T18 et conserve les coordonnées dans le référentiel de l'image d'origine. SFace aligne chaque détection retenue en un recadrage de 112 × 112 pixels.

## Détections brutes

A utilise les paramètres initiaux, soit une taille minimale de 20 px sur les deux côtés et une confiance de 0,60. B est une candidate plus stricte, à 30 px et 0,75.

| Séance | Photos | Rectangles A | Rectangles B | Visibles | TP | FN | FP |
| --- | ---: | ---: | ---: | --- | --- | --- | --- |
| LN01 | 4 | 51 | 50 | À annoter | — | — | — |
| LN02 | 6 | 82 | 80 | À annoter | — | — | — |
| LN03 | 5 | 76 | 72 | À annoter | — | — | — |
| LN04 | 7 | 95 | 93 | À annoter | — | — | — |
| LN05 | 5 | 52 | 50 | À annoter | — | — | — |
| **Total** | **27** | **356** | **345** | **À annoter** | — | — | — |

La revue visuelle des aperçus a signalé un faux positif sur le ventre de la même personne dans `LN03/IMG_9560.png` et `LN03/IMG_9561.png`. Aucun autre problème n'a été signalé pendant cette revue.

- Sur `IMG_9560`, A comporte 13 rectangles corrects et un faux positif. B retire uniquement le rectangle 14 (score 0,7408).
- Sur `IMG_9561`, A produit 20 rectangles. B en conserve 18 et retire les rectangles 19 (0,7333) et 20 (0,6308). Il reste à vérifier lequel correspond au ventre et si l'autre rectangle encadrait un vrai visage.

La revue des aperçus ne donne pas de décompte exhaustif des visages sans rectangle. Les totaux de séance et le choix de la configuration restent à valider avec les annotations de référence.

## Annotations et évaluation

À la racine du dépôt, ouvrir la photo d'origine dans l'outil d'annotation local :

```powershell
.\.venv\Scripts\python.exe -B scripts/evaluate_face_detection.py --annotate LN03/IMG_9560.png
```

Tracer une boîte serrée autour de chaque visage visible, même lorsqu'il n'apparaît pas dans l'aperçu YuNet. Utiliser le zoom pour les petits visages. **Retour arrière** retire la dernière boîte. **Entrée** enregistre les boîtes dans `results/sprint05/annotations/reference.json` et marque l'image comme complète. Fermer la fenêtre pour quitter sans enregistrer. Le JSON peut aussi être édité directement, avec des boîtes `[x, y, largeur, hauteur]` en pixels originaux et `complete: true` uniquement après vérification de l'image entière.

```powershell
.\.venv\Scripts\python.exe -B scripts/evaluate_face_detection.py --iou 0.5 --no-previews
```

Le rapprochement maximise le nombre d'associations distinctes entre boîtes manuelles et détections au seuil IoU choisi. Une boîte non appariée est un FN du côté des annotations ou un FP du côté des détections. Les champs de précision et de rappel restent vides pour les photos sans annotation complète, et au niveau d'une séance tant qu'il manque une photo annotée. Les résultats A et B sont disponibles dans `results/sprint05/metrics.csv` et `results/sprint05/session_summary.csv`.

## Cas difficiles à vérifier

| Cas | Facteur à examiner pendant la revue |
| --- | --- |
| Petit visage | Peu de pixels pour distinguer les traits et rejet possible par le filtre de taille |
| Profil | Points faciaux éloignés du profil frontal ou partiellement invisibles |
| Visage caché | Partie du contour ou des traits masquée par une personne ou un objet |
| Flou | Perte des contours et des détails utiles à la détection |
| Éclairage difficile | Ombres, contre-jour ou surexposition réduisant le contraste |
| Visage incliné | Orientation inhabituelle et repères faciaux difficiles à localiser |

Ces facteurs restent à confronter aux erreurs annotées. Le PNG du premier essai et les JPEG des deux configurations restent locaux. Les photos originales, les embeddings et PostgreSQL n'ont pas été modifiés.
