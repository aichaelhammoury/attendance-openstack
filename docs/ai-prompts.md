# Prompts IA utilises (deploiement, Terraform, Swift) 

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

