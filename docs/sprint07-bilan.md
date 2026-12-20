# Sprint 07 · Bilan de la revue et rétrospective (rôle E, Scrum Master)

Sprint 07 · Présences et flux complet réel. Objectif : le flux complet tourne sur DevStack avec les vrais
services, de la photo à l'export P/A.

**Résultat : objectif atteint pour le code.** Le test d'intégration T35 passe sur le cluster avec une séance
complète (5 photos → 24 P / 3 A, 27/27 statuts corrects, 56 s de bout en bout). Il reste la démo d'équipe et la
vidéo de secours.

## État de la revue de sprint (20 déc. 2026)

| Point de la revue | Tâche | État | Preuve |
|---|---|---|---|
| Flux complet réel sur DevStack | T35 (E) | ✅ Fait | [`t35-integration.md`](t35-integration.md) §6, [`t35-cluster-seance.txt`](captures/sprint07/t35-cluster-seance.txt) |
| Export CSV et Excel corrects | T32 (B) | ✅ Fait | Exports vérifiés par T35 (`cne;nom;prenom;statut`, Excel lisible) |
| Précision mesurée et documentée | T33 (C) | ✅ Fait | [`t33-precision.md`](t33-precision.md) : 122/122 présences, 0 faux présent, 0 faux absent, seuil 0,363 validé |
| L'enseignant peut corriger la liste | T34 (D) | 🟡 Code fusionné | Page de résultats, correction (PATCH + `audit_log`), exports et bouton « Terminer la séance » dans `main` ; test de la page sur le cluster en cours (D) |
| Rétention, ACL et chiffrement Swift prouvés | T31 (A) | ✅ Fait | [`t31-swift-policies.md`](t31-swift-policies.md) : rétention (`X-Delete-After`), ACL 32/32, fichier `.data` illisible, nettoyage des portraits orphelins |
| Vidéo de secours enregistrée | T35 (E) | ❌ À faire | Après la démo d'équipe ([`t35-integration.md`](t35-integration.md) §5) |

## Travail de chacun

| Membre | Tâche | PR | Ce qui a été livré |
|---|---|---|---|
| A (Wassima) | T31 Politiques Swift | #56, #62, #64 | Rétention par objet, ACL par compte, chiffrement au repos, CronJob `reference-janitor` (rôle V8) |
| A (Wassima) | T26 (correctif) | #69 | `/api/students` via l'Ingress (`stripPrefix`), page web servie en HTTPS sur `https://attendance.local/` |
| B (Salma) | T32 Comparaison P/A et export | #61, #67 | Comparaison à la liste officielle, `attendance.generated`, liste P/A, exports CSV/Excel, `POST /close`, `GET /sessions/{id}` |
| B (Salma) | V9 (pour T18) | #57 | Rôle PostgreSQL `embedding_sync` au moindre privilège |
| C (Farah) | T33 Précision | #63 | Planches d'annotation, grille seuil × confiance, listes attendues pour T35 |
| D (Hajar) | T34 Page de résultats | #60, #66, #68 | Liste P/A et confiance, correction par l'enseignant, boutons d'export, proxy nginx corrigé, bouton « Terminer la séance » |
| E (Aïcha) | T35 Tests d'intégration et démo | #59, #65 | `tests/e2e/t35_flux_complet.py` (CI + cluster), plan de démo et de vidéo, résultats sur le cluster |
| E (Aïcha) | Scrum Master | — | Relectures de #57, #63, #66, #67, #69 ; ajout du secret `EMBEDDING_SYNC_PASSWORD` ; corrections des données de test LN04 |

## Problèmes rencontrés et solutions

| Problème | Cause | Solution |
|---|---|---|
| Une séance n'acceptait qu'une photo (409 à la 2e) | T32 clôturait la séance dès qu'aucune photo n'était en cours | `POST /sessions/{id}/close` : l'enseignant termine la séance (#67) |
| Page de résultats et page d'upload en 404 sur le cluster | `GET /sessions/{id}`, prévu par le contrat T04, n'existait pas dans attendance-service ; seule l'API simulée de la page l'avait | Ajouté dans la #67, repéré en relecture |
| Toute la partie séances de la page web en 404 | Le nginx de la page retirait le préfixe `/api/attendance` | Corrigé dans la #66 |
| `/api/students` en 404 par l'Ingress | student-service n'a pas de préfixe ; les faux services de test T26 acceptaient tous les chemins | Middleware `stripPrefix` (#69) |
| Création de séance refusée (422 puis 404) | Compte enseignant sans e-mail ; module LN04-TEST sans `teacher_id` ni `academic_year` | E-mail ajouté (A) ; deux lignes corrigées sur le cluster (E), B prévenue |
| CI bloquée (`startup_failure`) | Panne de GitHub Actions (githubstatus.com), pas notre configuration ni le quota | Relance automatique après la panne |
| Cluster injoignable après un redémarrage du PC | Le portproxy Tailscale n'écoutait plus | Détection et commande de réparation dans `restart-devstack.sh` (#74) |
| CA du projet refusée par Python 3.13+ | Extension `keyUsage` absente | Contourné dans le script T35 sans affaiblir la vérification ; à régénérer côté T26 |

## Rétrospective (proposition, à valider en équipe)

**Garder**
- La relecture croisée : elle a trouvé `GET /sessions/{id}`, le préfixe de student-service et `minReplicas: 2` avant la démo.
- Le test de bout en bout sur le **vrai** cluster : il a trouvé les problèmes que les tests avec faux services ne voyaient pas.
- Les preuves rangées dans `docs/captures/` (sans données personnelles) et les entrées de `docs/ai-prompts.md`.

**Arrêter**
- Fusionner sans relecture : le dépôt privé n'a pas de protection de branche, donc « changements demandés » ne bloque rien. Attendre l'approbation, même pour un petit correctif.
- Se fier seulement aux faux services (API simulée, `whoami`) : ils acceptent des routes qui n'existent pas.

**Essayer**
- Un contrôle en CI qui compare les routes du contrat OpenAPI (T04) à celles des services.
- Un script de données de test complet (`teacher_id`, `academic_year`, e-mail de l'enseignant) relancé après chaque réinstallation.
- Prévenir le groupe avant d'éteindre le PC de DevStack, et lancer `restart-devstack.sh` après chaque redémarrage.

## Reste à faire

| Quoi | Qui |
|---|---|
| Test de la page web sur le cluster (photo, Terminer, liste, correction, export) | D |
| Démo d'équipe (déroulé : [`t35-integration.md`](t35-integration.md) §4) | Toute l'équipe, animée par E |
| Vidéo de secours (5 min, sans mot de passe à l'écran, hors Git) | E |
| Rétrospective en équipe : valider ou modifier la section ci-dessus | Toute l'équipe |

Points ouverts reportés au Sprint 08 : pod Strimzi `attendance-entity-operator` en `CrashLoopBackOff` (user-operator,
sans effet sur les messages, à corriger avec T39) ; CA à régénérer avec `keyUsage` (T26).
