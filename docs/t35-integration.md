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

| Quoi | Qui | État (7 déc., soir) |
|---|---|---|
| Comparaison P/A, `GET /attendance`, exports CSV et Excel | B (T32) | ✅ Fusionnée (#61), plusieurs photos par séance avec `/close` (#67) |
| Données de test LN04 (module, 27 étudiants, liste officielle) | B (#54) | ✅ Sur le cluster ; `teacher_id` et `academic_year` du module complétés le 7 déc. (§6) |
| Consentements, portraits et embeddings des 27 étudiants (T18) | C | ✅ 27 consentements actifs, 27 embeddings |
| **Listes attendues** `tests/e2e/attendus/ln04_img9719.csv` (15 P / 12 A) et `ln04_seance.csv` (24 P / 3 A) | C (T33, #63) | ✅ Fusionnées |
| Compte Keystone **enseignant** `teacher-demo`, avec e-mail, responsable du module LN04-TEST | A | ✅ Créé |
| Photos de groupe LN04 en JPEG 2 560 px (non versionnées : données personnelles) | C | ✅ Le PNG d'origine (14 Mo) dépasse la limite de 8 Mo de l'API |

## 2. Lancer le test

Le poste doit atteindre l'Ingress. Depuis un PC de l'équipe (Tailscale, accès au seul API server), passer par un port-forward vers Traefik :

```bash
export KUBECONFIG=~/.kube/attendance/kubeconfig-user-e.yaml
kubectl -n kube-system port-forward svc/traefik 8443:443 &

python tests/e2e/t35_flux_complet.py \
  --base-url https://attendance.local:8443 --connect-to 127.0.0.1:8443 \
  --username teacher-demo --module-id 89f14e4a-84f9-563c-acb8-043489b17bba \
  --photo <chemin>/LN04_IMG_9719.jpg --attendu tests/e2e/attendus/ln04_img9719.csv \
  --save-dir <dossier hors du dépôt>
```

- `--connect-to` envoie la connexion au port-forward en gardant le nom `attendance.local` du certificat (comme `curl --resolve`) : pas besoin de modifier le fichier `hosts`.
- Le certificat est vérifié avec la CA du projet (`infra/tls/attendance-ca.crt`). Python 3.13 et plus refusent cette CA en mode strict, car elle n'a pas l'extension `keyUsage` : le script désactive seulement ce mode strict, la chaîne et le nom d'hôte restent vérifiés. À corriger côté T26 en régénérant la CA avec `keyUsage = critical, keyCertSign, cRLSign`.
- Le mot de passe est demandé au clavier, ou lu dans `T35_PASSWORD`. Il n'est jamais passé en argument.
- Les photos doivent être des **JPEG 2 560 px** (comme la page d'upload) : un PNG de 14 Mo est refusé (limite 8 Mo).
- `--save-dir` doit être **hors du dépôt** : les exports CSV et Excel contiennent les noms des étudiants. `.gitignore` refuse de toute façon `docs/captures/**/t35-*.csv` et `.xlsx`.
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

| Date | Séance | Photos | Statuts corrects | Précision / rappel | Durée photo → liste P/A | Exports | Résultat |
|---|---|---|---|---|---|---|---|
| 7 déc. 2026, 22:32 | `d2076af7-1845-41c6-8c08-42d22b34cb51` | **Séance complète** : 5 photos LN04 (IMG_9716 à 9720, JPEG 2 560 px), puis `/close` | **27/27** (24 P, 3 A, 3 inconnus hors liste, 0 signalé) | 1,0 / 1,0 | 50 s (1re photo → 5 `RECOGNIZED`) + 1 s (comparaison T32) ; **56 s** de bout en bout | CSV 836 o, Excel 5 651 o | ✅ **RÉUSSI** |
| 7 déc. 2026, 19:27 | `cf1a8a46-7cef-48c4-9fa9-2626bbfcb4a9` | LN04_IMG_9719 (JPEG 2 560 px) | **27/27** (15 P, 12 A, 0 inconnu, 0 signalé) | 1,0 / 1,0 | 13 s (envoi → `RECOGNIZED`) + 3 s (comparaison T32) ; **20 s** de bout en bout | CSV 836 o, Excel 5 658 o | ✅ **RÉUSSI** |
| 7 déc. 2026, 19:23 | `d30a84af-39cc-4016-8ed6-c10fad10a951` | 5 photos (IMG_9716 à 9720) | — | — | — | — | ❌ 409 à la 2e photo : bug T32, corrigé depuis par la #67 |

Preuves : `docs/captures/sprint07/t35-cluster-seance.txt` (séance complète) et `docs/captures/sprint07/t35-cluster-img9719.txt` (une photo), sorties complètes du test. Les exports ne sont pas versionnés (noms des étudiants).

Les deux résultats sont identiques aux mesures de T33 (C) :
- **séance complète** : 24 présents et 3 absents (LN04000005, 000007, 000014), comme `ln04_seance.csv`. Les 3 visages inconnus sont des personnes hors liste, sans portrait de référence, qui ne sont rattachées à aucun étudiant (voir `docs/t33-precision.md`) ;
- **une photo** : 15 présents, dont l'étudiant tête baissée (LN04000020) que le PNG ne reconnaissait pas en T28.

Version testée : images `sha-27bdbda` (avec la #67), Argo CD `Synced` / `Healthy`.

### Problèmes trouvés en lançant le test, et corrections

| Symptôme | Cause | Correction |
|---|---|---|
| 401 à la connexion | Mot de passe recopié avec une erreur | Mot de passe lu dans un fichier local hors dépôt (`T35_PASSWORD`), jamais retapé |
| 422 à la création de la séance | Compte Keystone sans e-mail (`teacher_email` obligatoire, utilisé par T29) | A : e-mail `teacher-demo@presence.ensa.local` ajouté au compte |
| 404 « Module introuvable » | `students.modules.teacher_id` vide pour LN04-TEST | E : `teacher_id` = ID Keystone de `teacher-demo` (B prévenue) |
| Liste P/A vide, 15 visages inconnus | `students.modules.academic_year` vide : la séance copie la liste de l'année du module, donc 0 étudiant et aucun candidat pour la reconnaissance | E : `academic_year = '2026-2027'`, comme la liste officielle et les inscriptions (B prévenue) |
| 409 « liste déjà produite » à la 2e photo | **Bug T32** : la séance passe en `READY` dès qu'aucune photo n'est en cours. Envoyées l'une après l'autre, la 1re photo est traitée avant l'arrivée de la 2e | ✅ **Corrigé par B (#67)** : `POST /sessions/{id}/close` (l'enseignant termine la séance, OPEN → PROCESSING → READY) ; le script T35 l'appelle après les envois, la page d'upload aussi (#68, bouton « Terminer la séance ») |
| (relecture de la #67) Page de résultats et page d'upload en 404 sur le cluster | `GET /sessions/{id}`, prévu par le contrat T04 et appelé par la page web, n'existait pas dans attendance-service (seule l'API simulée de la page l'avait) | ✅ Ajouté par B dans la #67 |

### Reste à faire

- Test de la page web sur le cluster (D, après la #68) : une photo, Terminer, liste, correction, export.
- Démo d'équipe (§4), puis vidéo de secours (§5).
