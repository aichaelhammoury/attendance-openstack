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

## T09 – Topics et événements Kafka
- Date : 2026-11-21
- Outil : Claude
- Prompt : « Fais la T09 : un schéma JSON par événement Kafka à partir des contrats T04 (asyncapi/events.yaml), la documentation des topics (partitions, clés, rétention) et un script pour valider les messages. »
- Utilisation : docs/events/*.schema.json, docs/events/examples/*.json, docs/kafka-topics.md, scripts/validate_events.py ; exemples validés contre les schémas.
