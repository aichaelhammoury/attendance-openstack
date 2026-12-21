# Prompts IA utilises (deploiement, Terraform, Swift) 
## T07 – IAM Keystone
- Date : 2026-11-24
- Outil : Claude
- Prompt : « [apres avoir finir mon sprint 1 autant que personne B , fesons ensemble le sprint 2 en respectant de pousser sur github et la clarté , donner moi tout a suivre je veus la faire à main B – IAM Keystone (T07) — Obligatoire

1. Créer le projet attendance.
2. Créer les utilisateurs A–E, les rôles teacher et admin, et des utilisateurs de service (svc-storage, svc-recognition…).
3. Attribuer les rôles au moindre privilège ; tester avec `openstack token issue` pour chaque utilisateur.
4. Écrire un tableau : qui peut faire quoi.

C – Choisir le modèle (T08) — Obligatoire

1. Réunir 10 à 20 photos d'essai (membres de l'équipe, avec consentement).
2. Tester les 3 modèles : précision, temps par photo sur CPU, mémoire.
3. Retenir un modèle de détection + un modèle d'embedding ; rédiger le tableau comparatif pour le rapport. Noter la RAM du modèle : elle fixe les limites des pods.

D – Topics et événements Kafka (T09) — Obligatoire

1. Définir les topics : photo.uploaded, photo.stored, faces.recognized, attendance.generated, notification.send.
2. Écrire un schéma JSON par événement (ex. photo.stored = session_id, swift_container, object_name, uploaded_by, timestamp).
3. (corrigé) Partitions : 6 pour photo.stored (au moins autant que le maximum de pods de reconnaissance, 5) et 3 pour les autres. Clé de message : session_id, pour garder l'ordre par séance.] »
- Utilisation : scripts de création Keystone, tests de moindre privilège, tableau des droits.

## T07 – IAM Keystone (améliorations après revue)
- Date : 2026-11-24
- Outil : Claude
- Prompt : « Applique sur la branche T07 de Wassima toutes les améliorations de la revue (enforce_new_defaults, tests de moindre privilège, exit 1, mots de passe hors ligne de commande) et garde les points solides de la PR #6. Rester dans le périmètre du Sprint 02 (Swift/ACL = Sprint 03). »
- Utilisation : scripts t07-keystone.sh / t07-tests.sh et documentation t07-iam-keystone.md.
## T01 – Besoins, hôte et architecture v1
- Date : 2026-11-24
- Outil : Claude
- Prompt : « Guide-moi pour la tâche T01 (rôle A) : lister les services
  OpenStack exigés (Keystone, Nova, Neutron, Glance, Swift, Heat), vérifier
  que l'hôte DevStack respecte les exigences (8 vCPU, 32 Go de RAM, 150 Go
  de disque, version d'Ubuntu supportée), vérifier la virtualisation
  imbriquée, établir un budget RAM et dessiner le schéma d'architecture v1. »
- Utilisation : commandes de vérification de l'hôte, document de besoins,
  budget RAM, génération du schéma d'architecture v1 (fichier draw.io).
## T06 – Installer DevStack
- Date : 2026-11-24
- Outil : Claude
- Prompt : « Valider T06 : vérifier l'installation de DevStack (local.conf, services,
  tls-proxy), documenter les corrections, la sauvegarde, la procédure de redémarrage
  et l'accès de l'équipe. »
- Utilisation : diagnostic de l'hôte, docs/devstack-install.md, local.conf.example,
  script restart-devstack.sh.

## T11 – Terraform pour Swift
- Date : 2026-11-22
- Outil : Claude
- Prompt : « Sprint 03, A – Terraform pour Swift (T11) : installer Terraform et le provider openstack
  (authentification clouds.yaml), créer les conteneurs reference-photos et class-photos, ACL réservées
  aux comptes de service et à admin, métadonnée de rétention (retention-days = 30), vérifier
  swift-object-expirer, chiffrement au repos (keymaster + encryption dans proxy-server.conf),
  terraform apply. Guide-moi étape par étape. »
- Utilisation : providers.tf, main.tf, outputs.tf ; configuration manuelle du chiffrement
  et des démons Swift ; docs/t11-swift.md.

## T11 – Vérification finale
- Date : 2026-11-26
- Outil : Claude
- Prompt : « On a déjà fait T11 : vérifie avec moi que tout est fait (fichier des prompts, commits GitHub). »
- Utilisation : contrôle point par point, ajout de la section « Lancer Terraform » dans docs/t11-swift.md.

## T19 – Squelette de l'interface web
- Date : 2026-11-28
- Outil : Claude
- Prompt : « Fais ma tâche T19 du Sprint 04 : frontend adapté au mobile, page de connexion qui appelle auth-service (contrat T04), stockage sûr du token, déconnexion, page de choix du module et de la séance avec une liste simulée. »
- Utilisation : services/web (React + Vite + TypeScript), API simulée conforme à T04, 8 tests automatiques, docs/t19-ui-web.md.
## T09 – Topics et événements Kafka
- Date : 2026-11-21
- Outil : Claude
- Prompt : « Fais la T09 : un schéma JSON par événement Kafka à partir des contrats T04 (asyncapi/events.yaml), la documentation des topics (partitions, clés, rétention) et un script pour valider les messages. »
- Utilisation : docs/events/*.schema.json, docs/events/examples/*.json, docs/kafka-topics.md, scripts/validate_events.py ; exemples validés contre les schémas.
## Sprint 02 — T10 · Environnement local docker-compose (E)

Outil : Claude Code (Claude Opus 5.5), le 22/11/2026.

Demande originale (extrait, orthographe corrigée) :

> alors je te donne le projet en détails et mon sprint maintenant [...] moi c'est la personne E [...] aide-moi à compléter mes tâches dans ce sprint 2

Accompagnée du guide des sprints et de la liste des tâches de E (Sprint 02).

Réponse : fichiers générés, puis relus et testés par E :

- `docker-compose.dev.yml` : PostgreSQL 17 + pgvector, Kafka 4.2 en KRaft (1 broker, messages de 10 Mo pour `photo.uploaded`), Swift SAIO, et un conteneur `kafka-init` qui crée les 7 topics de T09.
- `infra/kafka/create-topics.sh`, `infra/db/init.sql` (pgvector + 5 schémas), `.env.example`, `.gitattributes` (LF pour les scripts).
- `scripts/check-env-local.sh` : vérification automatique (base, topics, envoi d'une photo de test dans Swift).
- `docs/env-local.md` (mode d'emploi + problèmes fréquents), `docs/iaas-paas-saas.md` (brouillon).

Test sur le PC de E (Windows 11, Docker Desktop 29.9.3) : `bash scripts/check-env-local.sh` → 15 OK, 0 KO.

Corrections après le premier test :

- Git Bash convertissait `/opt/kafka/...` en `C:/Program Files/Git/opt/...` dans `docker exec` : ajout de `MSYS_NO_PATHCONV=1` dans le script, et du cas dans les problèmes fréquents de `docs/env-local.md`.
- Le fichier temporaire de la photo de test est maintenant créé dans le dossier courant (ignoré par Git), car `curl` ne trouvait plus `/tmp`.

### Prompts reformulés (T10)

Les demandes réelles de E ont été écrites rapidement (voir l'extrait ci-dessus). Voici les mêmes demandes reformulées clairement, à réutiliser comme modèles par l'équipe.

**1. Environnement local**

> Je suis la personne E (DevOps & Scrum Master) du projet « Gestion d'absence par reconnaissance faciale sur OpenStack ». Voici le guide des sprints et ma liste de tâches du Sprint 02 (T10). Aide-moi à créer l'environnement de développement local :
> 1. un fichier `docker-compose.dev.yml` à la racine du dépôt, avec PostgreSQL + pgvector, Kafka en mode KRaft (1 broker) et Swift All In One (SAIO) ;
> 2. un fichier `infra/db/init.sql` qui active pgvector et crée un schéma par service : auth, students, faces, attendance, notification ;
> 3. un fichier `.env.example` sans vrai mot de passe (le `.env` ne doit jamais aller dans Git) ;
> 4. la création automatique des 7 topics Kafka de `docs/kafka-topics.md` (T09), avec 6 partitions pour `photo.stored` ;
> 5. un moyen de vérifier en une commande que la base, Kafka et Swift fonctionnent ;
> 6. un mode d'emploi `docs/env-local.md` : installation, lancement, arrêt, vérification, problèmes fréquents.
>
> Mon PC est sous Windows 11. Explique-moi ce que fait chaque fichier.

**2. Installation de Docker**

> Docker n'est pas installé sur mon PC (Windows 11). Explique-moi étape par étape comment installer Docker Desktop avec WSL 2, puis comment vérifier qu'il fonctionne.

**3. Test et correction**

> Docker est installé. Lance l'environnement local, exécute le script de vérification et corrige les erreurs s'il y en a. Note les corrections dans `docs/ai-prompts.md`.

**4. Réseau OpenStack**

> Prépare la partie réseau de ma tâche T10, à exécuter plus tard sur le DevStack de l'équipe :
> 1. un script `infra/network/setup.sh` qui crée le réseau privé `private-net` (10.0.0.0/24), un routeur vers le réseau public, un security group qui n'ouvre que les ports 22, 443 et 6443, et une VM de test CirrOS avec une IP flottante ;
> 2. le script doit pouvoir être relancé sans erreur et proposer une option pour supprimer la VM de test ;
> 3. une documentation `docs/reseau-openstack.md` avec un schéma, la raison de chaque port ouvert et l'emplacement des captures d'écran.
>
> Utilise le compte `user-e` créé par B en T07, pas le compte admin.

**5. Tableau IaaS / PaaS / SaaS**

> Rédige le fichier `docs/iaas-paas-saas.md` pour le rapport : un tableau qui classe les composants du projet en IaaS (VM, réseau, Swift), PaaS (Kubernetes, PostgreSQL, Kafka) et SaaS (l'application de présence pour les enseignants), avec un exemple concret pour chaque couche.

**6. Git et GitHub**

> Pousse mon travail sur GitHub dans la branche `feature/t10-env-local`, puis dis-moi clairement ce qui est terminé, ce qui reste à faire et ce qui dépend des autres membres.


## Sprint 02 — T10 · Réseau Neutron (E)

Outil : Claude Code (Claude Opus 5.5), du 21 au 22/11/2026.

Demandes (extraits) :

> nous sommes dans le sprint 2 alors je suis la personne E [...] je voudrais réaliser ma tâche dans sprint 2

> alors faire tout ce qui reste et tout ce qui est nécessaire svp mais il faut dire ce qui reste et ce qui n'est pas fait

Réponse :

- `infra/network/setup.sh` : création relançable du réseau `private-net` (10.0.0.0/24), du routeur `attendance-router`, du security group `attendance-sg` (22, 443, 6443) et de la VM CirrOS de test avec IP flottante. Option `--delete-vm` pour l'étape 16.
- `docs/reseau-openstack.md` : schéma, justification des ports, vérifications, emplacements des captures.

Exécution sur le DevStack de l'équipe (25/11/2026) : script lancé par E depuis son PC via Tailscale, avec `user-e`. L'IA a aidé à diagnostiquer que le catalogue annonçait l'adresse interne de WSL2 (172.20.208.98) et à configurer `clouds.yaml` avec des `*_endpoint_override` vers l'adresse Tailscale. Tout a été créé du premier coup ; SSH + `ping 8.8.8.8` validés depuis l'hôte DevStack (0 % de perte). Correction ajoutée ensuite : `--delete-vm` vérifie la connexion avant de conclure que la VM n'existe pas.

## T12 – Scripts de base de données
- Date : 2026-11-28
- Outil : Claude
- Prompt : « Guide-moi étape par étape pour la tâche T12 (rôle B) : transformer l'ERD T02 en migrations Flyway (tables rangées dans les 5 schémas de T10, clés, index, pgvector), écrire des données de test (30 étudiants, 1 module, inscriptions, une liste officielle) et vérifier que la base se crée en une commande avec le docker-compose local. »
- Utilisation : migration V1__schema.sql, données de test R__donnees_test.sql, service Flyway dans docker-compose.dev.yml, documentation t12-database.md.

## T12 – Alignement avec T04 et T09
- Date : 2026-11-28
- Outil : Claude
- Prompt : « Corrige les écarts entre le schéma T12 et les contrats T04/T09 : identifiants UUID, tables manquantes (session_roster, recognition_jobs, notifications, refresh_tokens, processed_events), statuts des séances et des photos. »
- Utilisation : infra/db/migrations/V1__schema.sql, docs/t12-database.md ; testé dans une base jetable (18 tables, 15 tests de contraintes).

## T17 – Service d'authentification (Sprint 04)
- Date : 2026-11-29
- Outil : Claude
- Prompt : « Guide-moi étape par étape pour T17 (rôle B) : service d'authentification FastAPI dans services/auth-service (squelette T20), en respectant le contrat T04 et l'interface T19. POST /login vérifie les identifiants auprès de Keystone et traduit les rôles (teacher, attendance-admin, swift-service), JWT RS256 avec clé publique JWKS, refresh tokens dans PostgreSQL avec rotation (migration V2), middleware réutilisable pour les autres services, limite de 5 tentatives par minute, tests unitaires (jeton valide, expiré, mauvais rôle) sans Keystone ni base pour la CI. »
- Utilisation : services/auth-service/app (config, keystone, jwt_tokens, refresh_store, guard, problems, rate_limit, main), tests/, infra/db/migrations/V2__refresh_tokens_identite.sql, docs/t17-auth-service.md.

## Sprint 03 — T15 · Image Glance + template Heat (E)

Outil : Claude Code (Claude Opus 5.5), le 26/11/2026.

Demande (extrait) :

> [guide des sprints collé] [...] oui svp commencer

Prompt reformulé, réutilisable :

> Je suis E (DevOps). Prépare ma tâche T15 du Sprint 03 sur le DevStack de l'équipe : un script qui envoie une image cloud Ubuntu 22.04 dans Glance (avec vérification SHA256), et un template Heat (HOT) qui crée 1 VM control-plane + 2 VM workers sur le réseau privé de T10, avec security group, paire de clés et IP flottante, en respectant le budget RAM de T01. Le script doit pouvoir créer, supprimer et recréer la stack pour prouver qu'elle est reproductible. Utilise `user-e` (rôle member), pas admin.

Réponse : `infra/heat/k8s-cluster.yaml` (template HOT), `infra/heat/deploy.sh` (check / image / create / status / delete / recreate), `docs/heat-stack.md`. Choix proposés par l'IA et validés par E : flavor `ds4G` existante (pas de droit de créer une flavor avec `user-e`), une seule IP flottante sur le control-plane, security group `k8s-internal` limité aux nœuds du cluster, swap désactivé par cloud-init. Exécuté sur le DevStack de l'équipe les 27 et 28/11 (create 40 s, recreate 14 s + 19 s, SSH + pings OK, delete). L'IA a aussi aidé à corriger trois problèmes : le plugin heatclient ignorait `orchestration_endpoint_override` (lanceur `osc-tailscale.py` hors Git), le chemin Windows du template était lu comme une URL (chemin relatif dans `deploy.sh`), et le NAT était perdu après le redémarrage (relance du script T06 à jour).
## T11 – Accès en lecture à Swift pour l'équipe
- Date : 2026-11-27
- Outil : Claude
- Prompt : « Farah (personne C) veut voir les photos de reference-photos dans Horizon. »
- Utilisation : rôle swift-viewer, option project_reader_roles de keystoneauth, tests de lecture seule,
  mise à jour de docs/t11-swift.md.

## T14 – Kafka : topics et tests
- Date : 2026-11-28
- Outil : Claude
- Prompt : « Fais ma tâche T14 du Sprint 03 : vérifier les topics dans le Kafka du docker-compose, écrire des scripts Python producteur/consommateur pour chaque topic, tester les cas difficiles (photo de 8 Mo, doublon, message invalide) et préparer les manifests Strimzi (1 broker KRaft, un KafkaTopic par topic). »
- Utilisation : scripts/kafka (produce, consume, run_tests), k8s/kafka (namespace, Kafka, 7 KafkaTopic), docs/t14-kafka.md ; 23 tests OK en local.

## T16 – Cluster Kubernetes (k3s)
- Date : 2026-11-28
- Outil : Claude
- Prompt : « Guide-moi pour la tâche T16 (rôle A) : vérifier si Magnum est
  disponible, sinon installer k3s sur les 3 VM créées par Heat, joindre les
  2 workers, garder Traefik et local-path, vérifier avec kubectl get nodes,
  partager le kubeconfig de façon sécurisée avec E ; bonus : storage class
  Cinder (CSI). »
- Utilisation : commandes de vérification (Magnum, stack Heat), installation
  de k3s (server + agents), vérification du cluster, partage du kubeconfig.
## Sprint 04 — T20 · Docker et CI (E)
- Date : 2026-11-28 / 2026-11-29
- Outil : Claude
- Prompt : « Fais ma tâche T20 du Sprint 04 : squelette des 5 services Python avec un endpoint /health et des tests, Dockerfiles non-root pour chaque service et pour l'interface web, pipeline GitHub Actions (lint, tests, construction des images, publication sur GHCR sur main, job ci-ok) et une démo locale photo → Kafka → Swift → CSV de présence. »
- Utilisation : services/*/Dockerfile, services/web/Dockerfile + nginx.conf, .github/workflows/ci.yml (jobs python, web, sprint04-demo, ci-ok), scripts/kafka/demo_sprint04.py, docs/ci-docker.md.

## T21 – Storage worker (photo.uploaded → Swift → class_photos → photo.stored)
- Date : 2026-11-30
- Outil : Claude
- Prompt : « Guide-moi pour la tâche T21 (rôle A) : storage worker qui consomme photo.uploaded, envoie la photo
  dans Swift (class-photos) avec X-Delete-After, enregistre la référence dans attendance.class_photos et publie
  photo.stored, en respectant les schémas T09, l'idempotence et le modèle de service de T20. »
- Utilisation : code du worker (services/storage-worker), tests unitaires, test Swift sur DevStack, Dockerfile,
  manifests Kubernetes, documentation docs/t21-storage-worker.md.
## T06 – Redémarrage : identité OVN et cluster k3s
- Date : 2026-12-04
- Outil : Claude
- Prompt : « Après un redémarrage, le port 6443 ne répond plus (no route to host) et les agents Neutron
  sont XXX : diagnostique, corrige, puis ajoute la vérification à restart-devstack.sh avec le
  redémarrage automatique des VM du cluster. »
- Utilisation : diagnostic OVN (system-id d'OVS différent de la machine enregistrée), correction, sections
  4 ter et 7 de infra/devstack/restart-devstack.sh.
## Sprint 04 — T14a · Kafka sur Kubernetes, manifests Strimzi 1.x (D)
- Date : 2026-12-03
- Outil : Claude
- Prompt : « Wassima a besoin de mon Kafka Strimzi pour tester son storage-worker (T21) : vérifie que mes manifests k8s/kafka marchent avec la version actuelle de Strimzi. »
- Utilisation : k8s/kafka/10-kafka.yaml et 20-topics.yaml passés en kafka.strimzi.io/v1, annotations retirées, Kafka 4.2.2 ; installation figée sur Strimzi 1.3.1 dans docs/t14-kafka.md ; 9 ressources validées contre les schémas CRD v1.
- Prompt (04/12) : « Wassima a réparé le cluster, installe Strimzi, Kafka et les topics, puis rejoue les tests. » Utilisation : installation sur le k3s de T16, 23/23 tests OK depuis un pod, résultats dans docs/t14-kafka.md.

## Sprint 05 — T24 · Upload de photo (D)
- Date : 2026-12-04
- Outil : Claude
- Prompt : « On passe au Sprint 05 : fais ma tâche T24. Page d'upload (fichier ou appareil photo du téléphone avec <input capture>), API d'upload qui vérifie le token, le type et la taille puis publie photo.uploaded avec l'ID de séance, et affichage de l'état à l'enseignant. »
- Utilisation : services/attendance-service (POST/GET /sessions/{id}/photos, guard.py de T17, transaction class_photos + Kafka, Idempotency-Key, 28 tests + scripts/e2e_upload.py), services/web (UploadPage, compression, API simulée, 8 tests), docs/t24-upload.md.
## Sprint 05 — T25 · Manifests Kubernetes (E)
- Date : 2026-12-04
- Outil : Claude Code
- Prompt : « Je suis E, je veux faire le sprint 5 » (guide des sprints collé). Reformulé : « Fais ma tâche T25 : Deployment, Service et ConfigMap pour auth-service, student-service et storage-worker avec Kustomize ; identifiants dans des Secrets Kubernetes (mot de passe DB, utilisateur Swift, utilisateur de service Keystone) ; probes liveness et readiness sur chaque service. »
- Suite : « Personne n'a la tâche d'installer PostgreSQL sur le cluster : fais-le dans T25. » → StatefulSet pgvector, Job Flyway (migrations T12 sans seed), rôle attendance_app.
- Utilisation : k8s/apps (base + overlay devstack, postgres, secretGenerator depuis des fichiers locaux ignorés par Git), job CI k8s-manifests (kustomize + kubeconform), docs/t25-k8s-manifests.md. Rendu vérifié en local avec kubectl kustomize ; déploiement sur le k3s à faire par E.

## T30 — Déploiement de la reconnaissance et CD (Sprint 06, E)
- Date : 2026-12-06
- Outil : Claude (Claude Code)
- Prompt : « Je suis E, voici le Sprint 06 » (énoncé collé) : Deployment Kubernetes du service de reconnaissance avec requests et limits CPU/mémoire d'après la RAM mesurée ; CD avec Argo CD dans le cluster (DevStack non joignable depuis Internet) ; vérifier un rollback.
- Réponse utilisée : `k8s/apps/base/face-recognition-service/` (ressources d'après docs/t08-benchmark.md), modèles ONNX intégrés à l'image avec vérification SHA-256, `k8s/argocd/` (Argo CD v3.6.4 + Application), overlay `k8s/apps/overlays/gitops` sans secret, `infra/argocd/create-secrets.sh`, job CI `deploy-tags` (tags sha-<commit> écrits dans Git), procédure de rollback par `git revert` dans docs/t30-recognition-cd.md. Manifests validés en local (kustomize + kubeconform, 37 ressources valides). Installation sur le cluster et test du rollback à faire par E.
## Sprint 06 — T29 · Service de notification (D)
- Date : 2026-12-04
- Outil : Claude
- Prompt : « Commence ma tâche T29 du Sprint 06 : consommer notification.send et attendance.generated, envoyer un e-mail (SMTP, Mailtrap) à l'enseignant quand la liste est prête, et le bonus d'alerte pour les étudiants absents plusieurs fois. »
- Utilisation : services/notification-service (boucle Kafka, modèles d'e-mails, SMTP, historique, API REST et relance, 53 tests, scripts/e2e_notification.py 13/13), migration V6 (adresse gardée jusqu'à l'envoi), docs/t29-notification.md.
## Sprint 05 — Outil de test Kafka pour T28 (D, pour C)
- Date : 2026-12-04
- Outil : Claude
- Prompt : « Farah a besoin, pour finir T28, de l'adresse du broker et d'un moyen de publier dans photo.stored et de lire faces.recognized pendant le test. »
- Utilisation : scripts/kafka/t28_session.py (publish / wait / run, validation T09, groupe jetable), section 5 de docs/t14-kafka.md ; testé sur le Kafka local avec un faux service de reconnaissance.

## Sprint 07 — T32 · Comparaison P/A et export (B)
- Date : 2026-12-07
- Outil : Claude Code
- Prompt : « Fais ma tâche T32 de B (comparaison P/A, attendance.generated, export CSV/Excel) ; vérifie tout avant la PR. » (guide des sprints ouvert)
- Utilisation : comparaison déclenchée par la dernière photo traitée, dans la transaction de T27 (P / A / signalés, corrections manuelles jamais écrasées, séance FAILED si toutes les photos échouent), attendance.generated publié avant le COMMIT avec un event_id fixe par séance, GET /sessions/{id}/attendance et export CSV/Excel (openpyxl, protection contre l'injection CSV), 19 tests ajoutés (69 au total), test de bout en bout avec un vrai Kafka et lecture par notification-service ; docs/t32-comparaison-export.md. Placée ici pour éviter un conflit avec les entrées ajoutées en fin de fichier.

## Sprint 07 — T32 · Terminer la séance, POST /close (B)
- Date : 2026-12-07
- Outil : Claude Code
- Prompt : « Bug T32 trouvé par T35 (E) : la séance passe READY dès qu'aucune photo n'est en cours, la 2e photo reçoit 409. Idée : POST /sessions/{id}/close appelé par la page d'upload. Tu peux regarder ? »
- Utilisation : la comparaison ne part plus que pour une séance terminée par l'enseignant (PROCESSING) ; POST /close (OPEN → PROCESSING, liste tout de suite si tout est traité, second appel sans effet, 409 sans photo, 503 et rien de changé si Kafka refuse), photo refusée après la clôture (revérifiée sous le verrou), contrat T04 et script T35 mis à jour ; 99 tests attendance-service et 10 tests T35.

## T26 — Ingress, API gateway et TLS (Sprint 06, A)

Prompt utilisé : « Faisons le sprint 6 manuellement pas à pas : configurer l'ingress comme point d'entrée
unique (/api/auth, /api/students, /api/upload…), certificat TLS sur l'ingress (autorité de certification
auto-signée sur DevStack), rediriger HTTP vers HTTPS et tester chaque route ; bonus cert-manager. »
- Utilisation : Ingress Traefik (k8s/apps/base/ingress), CA et certificat créés avec openssl (clés privées hors Git, Secret attendance-tls créé à la main), redirection HTTP → HTTPS (301/308), tests curl gardés comme preuve ; docs/t26-ingress-tls.md. Bonus cert-manager non fait.

## Sprint 06 — T30 · Test du retour arrière (E)
- Date : 2026-12-06
- Outil : Claude Code
- Prompt : « fais le test de rollback »
- Utilisation : version cassée (tag inexistant) puis `git revert` sur l'overlay gitops, commits `[skip ci]` ; temps mesurés avec kubectl et notés dans docs/t30-recognition-cd.md §4.
## Sprint 06 — T28 · Service de reconnaissance (C)
- Date : 2026-12-06
- Outil : Claude (Claude Code)
- Prompt : « Je suis en sprint 6 et je suis la personne C : vérifie mes sprints précédents puis termine le sprint 6 avec moi (YuNet et SFace déjà choisis). » (guide des sprints collé)
- Utilisation : alignement du worker T28 sur la ConfigMap et le Secret de T30 (KAFKA_BOOTSTRAP, DATABASE_URL, variables OS_*), seuils ajoutés à la ConfigMap, filtre des consentements actifs dans la recherche pgvector, Secret d'exemple sur le rôle face_recognition (V5), corrections ruff, 5 tests ajoutés (12 au total), docs/t28-recognition.md. Compatibilité vérifiée avec l'outil de D (scripts/kafka/t28_session.py) : messages conformes au schéma T09 dans les deux sens. Test sur le cluster à faire par C.

## Sprint 06 — Suivi de la revue (E, Scrum Master)
- Date : 2026-12-06
- Outil : Claude Code
- Prompt : « En attendant Wassima pour les autres, est-ce que tu peux envoyer des pull requests ? » (énoncé du Sprint 06 collé plus tôt).
- Utilisation : docs/sprint06-suivi.md (état des tâches A à E, dépendances entre PR, checklist de la revue avec la preuve attendue pour chaque point).

## T31 – Politiques Swift : rétention, ACL par rôle, chiffrement au repos (Sprint 07, A)
- Date : 2026-12-06
- Outil : Claude
- Prompt : « On commence T31 : prouver la rétention (objet de test avec X-Delete-After court qui disparaît, suppression des photos de référence quand un étudiant est retiré), les ACL par rôle (les enseignants ne lisent jamais Swift directement, seuls les comptes de service), et le chiffrement au repos (fichier .data sous /opt/stack/data/swift illisible) ; garder commandes et captures pour le rapport. Fichier de prompts, branche, puis étape par étape. »
- Utilisation : infra/swift/t31-retention.sh (X-Delete-After 120 s → 404 → .data supprimé par l'expirer), nettoyage des portraits orphelins (services/storage-worker/app/purge_references.py, 11 tests, CronJob reference-janitor, rôle V8 reference_janitor), ACL Swift par compte dans Terraform + infra/swift/t31-acl.sh (32/32), infra/swift/t31-encryption.sh (fichier .data illisible, relecture identique), docs/t31-swift-policies.md.

## Sprint 07 — T35 · Tests d'intégration et démo complète (E)
- Date : 2026-12-07
- Outil : Claude Code
- Prompt : « Commencer le sprint 7 » (énoncé du Sprint 07 collé), « moi toujours c'est la personne E ».
- Utilisation : tests/e2e/t35_flux_complet.py (test de bout en bout par les API publiques et l'Ingress HTTPS : connexion, séance, upload, attente, liste P/A comparée à l'attendu, exports CSV et Excel), tests sans cluster (comparaison et scénario contre une fausse API) dans le job CI e2e-outils, docs/t35-integration.md (prérequis par personne, lancement par port-forward, déroulé de la démo, liste de prises de la vidéo). Vérifié sur le cluster jusqu'à la connexion (T32 pas encore livrée).
- Suite (7 déc., soir) : prompts « lance T35 », « corrige le teacher_id », « corrige l'année », « prépare la PR des résultats ». Claude a lancé le test sur le cluster, diagnostiqué les échecs (e-mail Keystone, teacher_id et academic_year du module, bug T32 à plusieurs photos) dans le code et en lecture seule dans PostgreSQL, appliqué avec mon accord les deux corrections de données (une ligne chacune) et rédigé le §6 de docs/t35-integration.md.
- Suite (7 déc., nuit) : prompts « relis #67 », « lance T35 complet », « mets à jour la #65 ». Claude a relu la #67 (et repéré l'absence de GET /sessions/{id}), puis lancé le test de la séance complète (5 photos + /close, 27/27) et mis à jour le §6.
## Sprint 07 — T34 · Page de résultats (D)
- Date : 2026-12-07
- Outil : Claude
- Prompt : « Commence ma T34 du Sprint 07 : page de résultats avec la liste P/A et la confiance, correction manuelle par l'enseignant (corrected_by, audit_log) et boutons d'export, d'après le contrat T04, en mode mock en attendant la T32. »
- Utilisation : services/web (ResultsPage, appels T04 getSession/getAttendance/correctAttendance/downloadExport, téléchargement authentifié, API simulée P/A + PATCH + export CSV, 9 tests, 25 au total) ; attendance-service : PATCH de correction (app/corrections.py, audit_log, 16 tests) ; docs/t34-resultats.md.

## Sprint 07 — T33 · Réglage de la précision (C)
- Date : 2026-12-07
- Outil : Claude (Claude Code)
- Prompt : « c quoi la suite pour sprint 7 » puis « ok » (préparation des planches d'annotation et évaluation).
- Utilisation : scripts/t33_annotation_sheets.py (planches portrait / visages par séance, simulation de la compression de la page d'upload), scripts/t33_evaluate.py (précision et rappel par séance sur une grille seuil × confiance, choix sur LN01–LN03 et contrôle sur LN04–LN05), docs/t33-precision.md. La vérité terrain a été annotée et vérifiée par C sur les planches et les photos d'origine (une proposition du modèle corrigée).

## T26 (correctif, Sprint 07, A) – /api/students via l'Ingress et page web en HTTPS
- Date : 2026-12-07
- Outil : Claude
- Prompt : relecture de la #66 (proxy nginx de la page web) : « vérifie que l'Ingress HTTPS transmet bien chaque préfixe au bon service ».
- Utilisation : test sans jeton (401 = route existante, 404 = absente) qui a révélé le 404 sur /api/students ; middleware stripPrefix, Ingress séparé, page web sur / ; docs/t26-ingress-tls.md section 5.

## Sprint 08 — T39 · Idempotence des consommateurs Kafka (D)
- Date : 2026-12-08
- Outil : Claude
- Prompt : « Commence ma T39 du Sprint 08 par ce qui ne demande pas le cluster : vérifier, service par service, que chaque consommateur a son groupe, commite l'offset après le traitement et ignore un message reçu deux fois, l'un après l'autre ou en même temps sur deux pods. »
- Utilisation : docs/t39-kafka-resilience.md (tableau des 5 consommateurs, limites assumées) ; notification-service : verrou pg_try_advisory_lock sur l'event_id pour qu'un même message ne parte pas en double avec 2 réplicas, 2 tests (55 au total) et vérification sur un vrai PostgreSQL. Puis, sur la demande « écris le test de rafale de 200 photos » : scripts/kafka/t39_rafale.py (publication, mesure du lag des groupes, comptage par photo_id, CSV, mode --simulate pour le Kafka local), répété en local : 200/200, 0 perdue.

## Sprint 08 — T40 · Tests de charge (E)
- Date : 2026-12-08
- Outil : Claude Code
- Prompt : « voir le guide de sprint 8 alors commencer svp, je pense que j'ai terminé le sprint 7 » (énoncé du Sprint 08 collé).
- Utilisation : tests/load/t40_upload.js (k6 : scénarios fumee, montee 1→20 enseignants, rafale de 200 photos ; seuils de réussite), tests/load/t40_metrics.py (relevé en lecture seule des pods de reconnaissance, du CPU du HPA et du lag Kafka), tests/load/t40_graphs.py (graphiques PNG pour le rapport), 7 tests sans cluster dans le job CI charge-outils, docs/t40-tests-de-charge.md. Graphiques vérifiés sur des données fictives ; essais réels à faire sur le cluster après T38 (C) et T39 (D).
- Suite (8 déc.) : relecture de la #71 par D collée (« limite de 5 connexions par minute et par IP ; module de test au lieu de LN04 »). Claude a vérifié la limite dans auth-service (chaque tentative compte, avant Keystone), déplacé la connexion dans setup() avec un jeton partagé et un arrêt propre à 14 min ou au premier 401, et remplacé LN04 par un module de test dans docs/t40-tests-de-charge.md.

## T36 – Haute disponibilité (Sprint 08, A)
- Date : 2026-12-20
- Outil : Claude
- Prompt : « On passe à T36 : au moins 2 réplicas pour chaque service critique sur des nœuds différents, répartition de charge, test de panne (supprimer un pod, arrêter une VM worker dans Nova), noter la limite du control-plane unique. » Puis : « fix all, make it all work in good conditions ».
- Utilisation : inventaire du cluster (services à 1 pod, Traefik et CoreDNS à 1 pod), 2 réplicas + topologySpreadConstraints + anti-affinité + basculement en 30 s, PodDisruptionBudget (k8s/apps/base/ha), Traefik et CoreDNS à 2 pods (k8s/platform/traefik-ha.yaml, infra/k3s/t36-platform-ha.sh), test de panne (infra/k3s/t36-panne.sh), docs/t36-haute-disponibilite.md.

## Sprint 08 — T37 · PostgreSQL haute disponibilité (B)
- Date : 2026-12-20
- Outil : Claude Code
- Prompt : « d'accord alors finis le sprint 8 » (T37 du guide : primaire + réplica CloudNativePG, sauvegarde quotidienne dans Swift, restauration et bascule).
- Utilisation : k8s/postgres-ha (cluster à côté de l'ancienne base), CronJob postgres-backup et app/db_backup.py (Swift, SHA-256, expiration 14 jours), scripts de restauration et de test de bascule, composant Kustomize pour basculer les services, docs/t37-postgres-ha.md. Restauration et droits vérifiés sur deux PostgreSQL 17 jetables ; panne du primaire testée sur un mini-cluster kind (coupure 9,5 s, 0 écriture confirmée perdue) ; essais sur DevStack à faire.

## Sprint 08 — T24 (correctif) · Envoi de photos non bloquant (D)
- Date : 2026-12-20
- Outil : Claude (Claude Code)
- Prompt : résultat du test de charge T40 collé (pods attendance-service redémarrés par la sonde /health/live, 2 % d'erreurs 502/503), puis « go ».
- Utilisation : upload_photo appelait PostgreSQL et Kafka dans la boucle asyncio ; appels déplacés dans des threads (10 envois simultanés par pod), /health/live en async, attente de l'accusé Kafka de chaque message. 5 tests dans services/attendance-service/tests/test_upload_concurrent.py.

## Sprint 08 — T39 · `user-operator` Kafka en boucle (D)
- Date : 2026-12-20
- Outil : Claude (Claude Code)
- Prompt : « commence le Sprint 8 » (pod `attendance-entity-operator` en CrashLoopBackOff constaté sur le cluster).
- Utilisation : diagnostic en lecture seule (sonde liveness en échec, 76 redémarrages), vérification qu'aucun `KafkaUser` n'existe, retrait de `userOperator` dans k8s/kafka/10-kafka.yaml, section dans docs/t39-kafka-resilience.md. Validé avec `kubectl apply --dry-run=server`.

## Sprint 08 — T38 · Autoscaling de la reconnaissance (C)
- Date : 2026-12-20
- Outil : Claude (Claude Code)
- Prompt : « maintenant sprint 8 » (énoncé du Sprint 08 collé).
- Utilisation : mesure du pic mémoire par format de photo (scripts/t38_memory.py), réduction des photos à 2560 px dans le worker (limit_size, 1 test ajouté), HPA 2→5 pods à 70 % CPU (hpa.yaml, minimum 2 demandé pour T36), retrait de `replicas` du Deployment et requests mémoire ramenées à 640 Mi, docs/t38-autoscaling.md. Vérifications sur le cluster et test de charge à faire avec D et E.

## Sprint 06 (reste) — T18 · Relance avec le rôle embedding_sync (C)
- Date : 2026-12-20
- Outil : Claude (Claude Code)
- Prompt : mot de passe embedding_sync transmis par E, puis relance demandée.
- Utilisation : relance de scripts/sync_reference_embeddings.py sur la base du cluster (port-forward), comparaison des 27 vecteurs avant/après et test des droits du rôle (lectures et écritures refusées hors périmètre). Résultat ajouté à docs/t18-embeddings.md.

## Sprint 08 — T39 · Rafale de 200 photos sur le cluster (D)
- Date : 2026-12-20
- Outil : Claude (Claude Code)
- Prompt : « go » après les confirmations de A (tests de panne finis), B (module T39-TEST) et C (autoscaling actif).
- Utilisation : création des 10 séances de test (D tape le mot de passe), lancement de scripts/kafka/t39_rafale.py depuis un pod temporaire du namespace kafka, relevé de l'autoscaling, résultats dans docs/t39-kafka-resilience.md et docs/captures/sprint08/. Pod supprimé après le test.

## Sprint 08 — T40 · Essais de charge sur le cluster (E)
- Date : 2026-12-20
- Outil : Claude (Claude Code)
- Prompts : « prépare T40 », « lance T40 », « prépare la PR T40 ».
- Utilisation : installation de k6, conversion des photos en JPEG 2560 px (hors dépôt), attente du retour au calme après la rafale T39, scénarios fumee et montee sur le module T39-TEST avec le relevé t40_metrics.py, graphiques t40_graphs.py, diagnostic des erreurs (redémarrages d'attendance-service par la sonde liveness, pods sur k8s-cp) et de la limite du tunnel ; résultats au §5 de docs/t40-tests-de-charge.md.

## Sprint 08 — T36 (correctif) · Répartition des pods pendant les mises à jour (A)
- Date : 2026-12-21
- Outil : Claude (Claude Code)
- Prompt : sortie de `kubectl get pods -o wide` après la fusion de la #87 (2 pods de `web` et d'`attendance-service` sur le même worker), puis « whats next ».
- Utilisation : diagnostic (les anciens pods d'un rollout sont comptés par la répartition et l'anti-affinité), correction immédiate en supprimant un pod de chaque service, puis `matchLabelKeys: [pod-template-hash]` sur les 12 règles des 6 Deployments, note dans docs/t36-haute-disponibilite.md. Validé avec `kubectl kustomize` et `kubectl apply --dry-run=server`.
