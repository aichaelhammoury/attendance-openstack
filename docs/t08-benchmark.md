# Benchmark de YuNet et SFace

YuNet détecte les visages et leurs points de repère. SFace aligne chaque visage et produit le vecteur comparé aux références du manifeste par similarité cosinus. Le seuil initial est 0,363. Il reste à le valider sur des séances distinctes de celles utilisées pour le réglage.

- [YuNet 2023mar, MIT](https://huggingface.co/opencv/face_detection_yunet)
- [SFace 2021dec, Apache 2.0](https://huggingface.co/opencv/face_recognition_sface)

## 1. Préparer l’environnement dans PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r scripts/requirements-t08.txt
New-Item -ItemType Directory -Force data/models | Out-Null
git clone --depth 1 https://github.com/domingomery/facer-classroom.git data/facer-classroom
curl.exe -fL -o data/models/face_detection_yunet_2023mar.onnx https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx
curl.exe -fL -o data/models/face_recognition_sface_2021dec.onnx https://huggingface.co/opencv/face_recognition_sface/resolve/main/face_recognition_sface_2021dec.onnx
```

Les photos restent dans `data/`, ignoré par Git. Le README du dataset autorise l’usage pédagogique et interdit la redistribution des photos. [Source](https://github.com/domingomery/facer-classroom#readme)

## 2. Préparer la liste de référence et vérifier la présence

Créer `data/t08-manifest.csv` avec ces colonnes. Les chemins ci-dessous illustrent le format et doivent être remplacés par les chemins réels.

```csv
type,person,path,present
reference,P01,data/enroll/000001/portrait.jpg,
reference,P02,data/enroll/000002/portrait.jpg,
session,,data/sessions/classe.jpg,P01;P02
```

1. Choisir une photo de classe et vérifier manuellement les correspondances avec les portraits dans `data/enroll`. Utiliser une annotation fournie par la source si elle est disponible et contrôlée.
2. Inscrire une référence individuelle par étudiant évalué. Pour évaluer les 27 étudiants du dataset, utiliser les 27 identifiants de dossier `data/enroll` et conserver leurs zéros initiaux. Utiliser les mêmes identifiants dans la colonne `present`.
3. Ajouter si possible une autre séance où des inscrits sont absents. Inscrire dans `present` uniquement les pseudonymes dont la présence est vérifiée. Une séance où tout le monde est présent ne permet pas d’observer les faux présents au niveau de la liste P/A.

## 3. Lancer le benchmark et remplir le tableau

```powershell
.\.venv\Scripts\python.exe scripts/benchmark_faces.py data/facer-classroom data/models data/t08-manifest.csv | Set-Content data/t08-resultats.json
Get-ChildItem data/models/*.onnx | Get-FileHash -Algorithm SHA256
git -C data/facer-classroom rev-parse HEAD
```

Le temps médian couvre la détection, l’alignement, l’embedding et la comparaison sur un seul thread CPU. Le chargement des fichiers et des modèles est exclu du temps par photo. Le pic RAM couvre le processus Python entier et donne une première mesure à compléter sur le conteneur cible au Sprint 06. Les scores mesurent la liste de présence par séance. Une identification erronée peut passer inaperçue si elle produit la même liste de présents.

| Couple | Précision P | Rappel P | Médiane CPU (ms/photo) | Pic RAM (Mio) |
| --- | --- | --- | --- | --- |
| YuNet + SFace, LN03, 27 références | 100 % (13/13) | 100 % (13/13) | 2 349,28 | 1 106,74 |

Sur `data/sessions/LN03/IMG_9560.png`, la personne C a compté 14 personnes, dont 13 inscrits et une personne hors liste au visage masqué par un carré noir. YuNet renvoie 14 détections et SFace marque 13 inscrits présents. Les 13 présences vérifiées figurent dans le manifeste local. Sur cette photo et cette liste, le benchmark obtient zéro faux présent et zéro faux absent. La mesure CPU a été reproduite avec OpenCV 4.12.0, un thread et cinq passages chronométrés.

Essai préliminaire sur `data/sessions/LN01/IMG_9520.png` (3 024 × 4 032 px), avec OpenCV 4.12.0, un thread CPU, un passage de chauffe et cinq passages mesurés. YuNet a détecté 12 visages. La médiane détection + embeddings était de 3 885 ms et le pic RAM du processus de 1 134 Mio. La galerie de 15 références et la comparaison de présence restent à mesurer.

Ajouter les versions et résultats réels au rapport. Le guide du Sprint 02 demande aussi une comparaison des trois candidats de T03. Reporter leurs mesures sur les mêmes séances ou faire valider par l’équipe le périmètre limité au couple retenu.
