# Sprint 08 · Bilan de la revue et rétrospective (rôle E, Scrum Master)

Sprint 08 · Scalabilité et haute disponibilité. Objectif : prouver que le système s'adapte à la charge et survit
aux pannes, deux points que le jury testera.

**Résultat : objectif atteint sur 4 points de la revue sur 5.** L'application survit à la panne d'un pod et d'une
VM, les pods de reconnaissance suivent la charge (2 → 5 → 2), Kafka absorbe une rafale de 200 photos sans perte,
et les graphiques des tests de charge sont enregistrés. PostgreSQL HA est prêt et testé hors du cluster ; son
installation sur DevStack est prévue après la démo du Sprint 07.

## État de la revue de sprint (21 déc. 2026)

| Point de la revue | Tâche | État | Preuve |
|---|---|---|---|
| L'application survit à la panne d'un pod et d'un nœud | T36 (A) | ✅ Fait | [`t36-haute-disponibilite.md`](t36-haute-disponibilite.md) : suppression d'un pod par service **99,0 %** de requêtes réussies (82,1 % avec 1 réplica) ; VM `k8s-worker-0` arrêtée 4 min dans Nova **98,9 %**, pods recréés sur l'autre worker 30 s après le `NotReady` |
| Réplica PostgreSQL, restauration et bascule testées | T37 (B) | 🟡 Testé hors du cluster | [`t37-postgres-ha.md`](t37-postgres-ha.md) : primaire tué pendant des écritures (mini-cluster kind) → 9,5 s de coupure, 0 écriture confirmée perdue ; copie et pgvector vérifiés ; sauvegarde réelle dans Swift `db-backups` (732 Ko, expiration 14 j, #90). **Installation sur DevStack et restauration de cette sauvegarde après la démo du Sprint 07** |
| Les pods augmentent et diminuent avec la charge | T38 (C) | ✅ Fait | [`t38-autoscaling.md`](t38-autoscaling.md) : HPA 2 → 5 → 2 pods (70 % CPU), retour à 2 en 11 min, 447 à 546 Mi par pod, aucun OOM |
| Rafale de 200 photos absorbée par Kafka | T39 (D) | ✅ Fait | [`t39-kafka-resilience.md`](t39-kafka-resilience.md) : 200 publiées, 200 stockées, 200 reconnues, **0 perdue, 0 doublon**, files vides en 389 s. 1 broker : limite assumée |
| Graphiques des tests de charge enregistrés | T40 (E) | ✅ Fait | [`t40-tests-de-charge.md`](t40-tests-de-charge.md) §5 et `docs/captures/t40/` : 20 enseignants, 877 photos, file `photo.stored` 299 → 0, pods 2 → 5 → 2 |

## Travail de chacun

| Membre | Tâche | PR | Ce qui a été livré |
|---|---|---|---|
| A (Wassima) | T36 Haute disponibilité | #73, #81, #82, #87 | 2 réplicas répartis, PDB, basculement en 30 s, Traefik et CoreDNS à 2 pods, tests de panne ; correctif Argo CD (`ignoreDifferences`) ; aucun pod de l'application sur `k8s-cp` |
| A (Wassima) | T06 (correctif) | #74 | Détection du portproxy Tailscale qui n'écoute plus après un redémarrage |
| B (Salma) | T37 PostgreSQL HA | #77, #90 | CloudNativePG (primaire + réplica synchrone), sauvegarde quotidienne dans Swift, scripts de restauration et de bascule |
| B (Salma) | Données de test et suite de T40 | #80, #89 | Module `T39-TEST` pour les tests de charge ; `resources` et sondes d'attendance-service |
| C (Farah) | T38 Autoscaling | #72, #84 | HPA 2 à 5 pods, mémoire par pod divisée par 2 (photos ramenées à 2 560 px), PDB de la reconnaissance |
| C (Farah) | Reste du Sprint 06, démo | #75, #79 | T18 relancé avec le rôle `embedding_sync` (27/27 identiques) ; noms fictifs pour la démo |
| D (Hajar) | T39 Résilience de Kafka | #70, #78, #83 | Consommateurs idempotents, rafale de 200 photos, `user-operator` en boucle retiré, 1 broker documenté |
| D (Hajar) | T24 (correctif) | #85 | Un envoi de photo ne bloque plus attendance-service (cause des redémarrages trouvés par T40) |
| E (Aïcha) | T40 Tests de charge | #71, #86 | Scripts k6, relevé du cluster, graphiques ; essais sur le cluster et problèmes trouvés |
| E (Aïcha) | DevOps / Scrum Master | #88 | Déploiement par PR « deploy: images » (main protégée) ; relectures de #72, #73, #74, #75, #77 à #82, #85, #87, #89, #91 ; rotation du mot de passe `embedding_sync` |

## Problèmes rencontrés et solutions

| Problème | Cause | Solution |
|---|---|---|
| Sous charge, les 2 pods attendance-service redémarrent (2,2 % d'erreurs 502/503) | L'envoi d'une photo bloquait la boucle asyncio, donc la sonde `/health/live` ; aucune `resources` et délai de sonde de 1 s | Envois dans des threads, 10 à la fois (#85) ; `resources` et sondes à 3 s (#89). À re-mesurer avec T40 après déploiement |
| Pods lourds sur le control-plane `k8s-cp` | Aucune règle de placement | `nodeAffinity` obligatoire « pas de rôle control-plane » sur les 6 Deployments (#87) |
| Le `replicas: 2` de T36 n'était jamais appliqué | `ignoreDifferences` d'Argo CD sur `/spec/replicas` pour **tous** les Deployments | Exception limitée à la reconnaissance, la seule avec un HPA (#81) |
| `user-operator` Kafka en `CrashLoopBackOff` (76 redémarrages) | Sonde liveness ; composant inutilisé (aucun `KafkaUser`) | Retiré (#78) |
| CI bloquée (« spending limit ») | 2 000 minutes gratuites épuisées : 154 exécutions en décembre, ~17 min chacune, même pour la doc | Dépôt passé en **public** (minutes illimitées) après vérification de tout l'historique : aucun secret ni visage |
| Plus aucun déploiement depuis la #79 | En public, la règle `protect-main` (PR + 1 approbation) s'applique aussi au commit automatique de la CI | Le job ouvre une PR « deploy: images » approuvée par l'équipe, sans exception à la règle (#88, en relecture) |
| Mot de passe `embedding_sync` passé dans les messages | Transmission à C pour T18 | Changé dans le rôle, le Secret et `postgres.env` ; ancien mot de passe refusé (vérifié par le réseau) |
| Tests de charge et rafale qui se mélangent | Plusieurs tests en même temps sur un seul cluster | Un test à la fois, attente du retour au calme (2 pods, files vides) avant chaque essai |

## Limites assumées (pour le rapport)

- **Un seul control-plane** : Kubernetes lui-même n'est pas HA (T36).
- **1 broker Kafka** : une panne de son nœud arrête la chaîne photo jusqu'à son retour, sans perte des messages écrits (T39).
- **Toutes les VM sur un seul PC** : la HA protège d'une panne de pod ou de VM, pas d'une panne du PC hôte.
- **Mesures de T40 depuis un poste distant** : le tunnel `port-forward` (~1 Mo/s) fausse les temps d'upload ; les graphes des pods et de Kafka restent valables.
- **Panne d'un worker** : depuis #87, toute l'application tient sur l'autre worker de 4 Go, et le HPA ne peut plus monter à 5.

## Rétrospective (proposition, à valider en équipe)

**Garder**
- Un test à la fois, annoncé dans le groupe, avec un retour au calme vérifié avant chaque mesure.
- Les tests de charge pour trouver des bugs : T40 a révélé la boucle asyncio bloquée, l'absence de `resources` et les pods sur le control-plane.
- La règle `protect-main`, maintenant appliquée : plus de fusion sans relecture.

**Arrêter**
- Lancer la CI complète (13 jobs, ~17 min) pour une PR de doc, qui redémarre en plus tous les pods à cause des nouveaux tags.
- Faire circuler des mots de passe dans les messages : passer par un fichier local ou un gestionnaire de mots de passe.

**Essayer**
- Alléger la CI : ne lancer que les jobs des services modifiés, et ne reconstruire que les images concernées.
- Relancer T40 depuis un poste qui atteint directement l'Ingress (sans tunnel), après le déploiement de #85 et #89.
- Approuver la PR « deploy: images » seulement quand personne ne fait de test ni de démo.

## Reste à faire

| Quoi | Qui |
|---|---|
| Relire et fusionner #88 (déploiement par PR), puis la PR « deploy: images » qui en sortira | A ou B, puis l'équipe |
| Fusionner #89 et #90 | B |
| Re-mesurer la montée T40 après le déploiement de #85 et #89 | E |
| Installer `postgres-ha` sur DevStack, restaurer la sauvegarde de `db-backups`, refaire le test de bascule, puis activer le TLS PostgreSQL | B, avec E, **après la démo du Sprint 07** |
| Rétrospective en équipe : valider ou modifier la section ci-dessus | Toute l'équipe |
