# T35 — Tests d'intégration et démo complète (Sprint 07, personne E)

## Résumé

| Exigence | Réponse |
|---|---|
| 1. Test automatisé : photo de test → attente → la liste P/A correspond à l'attendu | `tests/e2e/t35_flux_complet.py`, lancé contre le cluster DevStack par l'Ingress HTTPS (T26) |
| 2. Démo complète avec l'équipe | Déroulé ci-dessous (§4), chaque étape montrée par une commande ou un écran |
| 3. Vidéo de secours pour la soutenance | Liste de prises ci-dessous (§5) |

Le test ne passe que par les **API publiques**, comme l'application web. Il ne lit ni la base ni Kafka :

```
POST /api/auth/login ─► POST /api/attendance/sessions ─► POST /sessions/{id}/photos (photo.uploaded)
   ─► storage-worker (Swift, photo.stored) ─► reconnaissance (faces.recognized) ─► attendance-service (T27)
   ─► attente : GET /sessions/{id}/photos jusqu'à RECOGNIZED
   ─► T32 : GET /sessions/{id}/attendance (409 tant que la comparaison n'est pas faite)
   ─► comparaison avec la liste attendue (cne;statut) : statuts, précision, rappel
   ─► T32 : GET /sessions/{id}/export?format=csv puis format=xlsx
```

Code de sortie 0 si tout correspond, 1 sinon. Le test affiche le temps de chaque étape, les faux présents et les faux absents.

## 1. Ce que chacun doit fournir

| Quoi | Qui | État (7 déc.) |
|---|---|---|
| Comparaison P/A, `GET /attendance`, exports CSV et Excel | B (T32) | À faire : aujourd'hui `GET /attendance` renvoie 404 |
| Données de test LN04 (module, 27 étudiants, liste officielle) | B (#54) | PR ouverte |
| Consentements, portraits et embeddings des 27 étudiants (T18) | C | En cours |
| **Liste attendue** `tests/e2e/attendus/ln04_img9719.csv` (`cne;statut`, 14 P sur 27) | C, d'après les étiquettes du dataset | À faire (modèle : `ln04_img9719.csv.example`) |
| Compte Keystone **enseignant**, responsable du module LN04-TEST (`students.modules.teacher_id`) | A | À faire |
| Photo de groupe `LN04/IMG_9719` (non versionnée : données personnelles) | C | Existe |

## 2. Lancer le test

Le poste doit atteindre l'Ingress. Depuis un PC de l'équipe (Tailscale, accès au seul API server), passer par un port-forward vers Traefik :

```bash
export KUBECONFIG=~/.kube/attendance/kubeconfig-user-e.yaml
kubectl -n kube-system port-forward svc/traefik 8443:443 &

python tests/e2e/t35_flux_complet.py \
  --base-url https://attendance.local:8443 --connect-to 127.0.0.1:8443 \
  --username <enseignant> --module-id 89f14e4a-84f9-563c-acb8-043489b17bba \
  --photo <chemin>/IMG_9719.png --attendu tests/e2e/attendus/ln04_img9719.csv \
  --save-dir docs/captures/sprint07
```

- `--connect-to` envoie la connexion au port-forward en gardant le nom `attendance.local` du certificat (comme `curl --resolve`) : pas besoin de modifier le fichier `hosts`.
- Le certificat est vérifié avec la CA du projet (`infra/tls/attendance-ca.crt`). Python 3.13 et plus refusent cette CA en mode strict, car elle n'a pas l'extension `keyUsage` : le script désactive seulement ce mode strict, la chaîne et le nom d'hôte restent vérifiés. À corriger côté T26 en régénérant la CA avec `keyUsage = critical, keyCertSign, cRLSign`.
- Le mot de passe est demandé au clavier, ou lu dans `T35_PASSWORD`. Il n'est jamais passé en argument.
- Chaque lancement crée une **nouvelle séance** (une séance accepte 5 photos au plus). `--session-id` réutilise une séance existante.

Vérifié le 7 déc. 2026 sur le cluster : connexion TLS par l'Ingress, réponse d'auth-service (401 avec un faux compte), `GET /attendance` → 404 (T32 pas encore livrée).

## 3. Tests sans cluster (CI)

Le job CI « Test d'intégration T35 (logique) » lance `pytest` dans `tests/e2e` :

- `test_t35_comparaison.py` : lecture de la liste attendue, comparaison (faux présents, faux absents, manquants), précision et rappel, contrôle des exports CSV et Excel ;
- `test_t35_scenario.py` : tout le scénario contre une fausse API locale (connexion, séance, upload multipart, attente, 409 puis liste P/A, exports), réussi puis avec un écart détecté.

## 4. Démo complète avec l'équipe

| Étape | Montré par | Qui parle |
|---|---|---|
| 1. Connexion de l'enseignant, choix de la séance | Application web (T19, T34) | D |
| 2. Upload de la photo depuis le téléphone | Page d'upload (T24) | D |
| 3. Photo dans Swift, avec `X-Delete-After` | `swift stat class-photos <objet>` | A |
| 4. Reconnaissance : message `faces.recognized` | `scripts/kafka/t28_session.py wait` (#43) | C |
| 5. PostgreSQL : visages reconnus enregistrés | `GET /sessions/{id}/recognized` | B |
| 6. Comparaison P/A et `attendance.generated` | `GET /sessions/{id}/attendance` | B |
| 7. Correction manuelle (audit_log) puis export CSV et Excel | Page de résultats (T34) | D |
| 8. E-mail à l'enseignant | Boîte Mailtrap (T29) | D |
| 9. Le tout automatisé, et le déploiement continu | `t35_flux_complet.py`, Argo CD `Synced/Healthy` | E |

## 5. Vidéo de secours

À enregistrer une fois la démo réussie (OBS Studio ou l'enregistreur de Windows, `Win+Alt+R`), 5 minutes au plus :

1. Argo CD : `kubectl -n argocd get application attendance` (`Synced`, `Healthy`) et `kubectl -n attendance get pods`.
2. Étapes 1 à 8 du §4, sans coupure entre l'upload et la liste P/A.
3. Lancement de `t35_flux_complet.py` jusqu'à `RÉUSSI`.
4. Fichiers exportés ouverts (CSV et Excel).

Ne pas montrer de mot de passe ni de jeton à l'écran (terminal effacé, `T35_PASSWORD` saisi hors champ). La vidéo n'est pas versionnée dans Git (taille et visages) : lien de partage dans le rapport.

## 6. Résultats

| Date | Séance | Statuts corrects | Précision / rappel | Durée photo → liste P/A | Exports | Résultat |
|---|---|---|---|---|---|---|
| | | | | | | |
