# T07 – IAM Keystone (Sprint 02)

Projet : `attendance` (domaine Default). Scripts : `infra/keystone/`.
Mots de passe : générés aléatoirement, stockés hors Git (`~/attendance-secrets/`, dossier 700,
fichier 600), transmis individuellement. Ils ne passent jamais dans une ligne de commande
(création via openstacksdk, tests via `OS_PASSWORD`) : ils ne sont donc pas visibles avec `ps`.

## Comment lancer

```bash
# Prérequis : cloud « devstack-admin » dans clouds.yaml
bash infra/keystone/t07-keystone.sh   # crée / met à jour tout (relançable sans risque)
bash infra/keystone/t07-tests.sh      # code de sortie 0 = conforme, 1 = au moins un ÉCART
# Si svc-storage / svc-recognition existent déjà (créés ailleurs) : export SVC_PASSWORD='...' avant les tests
```

## Qui peut faire quoi

| Compte | Type | Rôle sur `attendance` | Peut faire | Ne peut pas faire |
|---|---|---|---|---|
| admin (DevStack) | opérateur | admin | Tout le cloud : Keystone, quotas, services | — (réservé à l'administration) |
| user-a | humain (A, infra) | member | Créer/supprimer VM, réseaux, routeurs, stacks Heat | Gérer Keystone, agir hors du projet |
| user-e | humain (E, DevOps) | member | Idem A (déploiements) | Gérer Keystone |
| user-b, user-c, user-d | humain | reader | Lister VM, réseaux, images, stacks | Créer, modifier ou supprimer |
| teacher-demo | enseignant | teacher | Obtenir un jeton ; l'application l'autorise à envoyer une photo et à voir les présences | Aucune API OpenStack |
| svc-storage | service | swift-service | Obtenir un jeton ; accès aux conteneurs Swift via ACL au Sprint 03 (T11) | Nova, Neutron, Keystone |
| svc-recognition | service | swift-service | Obtenir un jeton ; accès aux conteneurs Swift via ACL au Sprint 03 (T11) | Nova, Neutron, Keystone |
| svc-cicd | service | member | Déployer (VM, Heat) dans `attendance` | Gérer Keystone |

## Choix de sécurité
- Aucun membre n'a `admin` : dans Keystone, `admin` sur un projet donne en pratique
  les droits sur tout le cloud (constaté : `admin` sur `attendance` permet de lister
  tous les utilisateurs du cloud).
- B, C et D ont `reader` : ils consultent l'infrastructure sans la modifier.
- `teacher` et `swift-service` n'ont aucune permission OpenStack : `teacher` est lu par le
  service d'authentification de l'application ; `swift-service` servira seulement dans les
  ACL des conteneurs Swift (Sprint 03).
- Un droit supplémentaire n'est accordé que sur demande justifiée.

## Prérequis côté OpenStack
- **Nouvelles règles de politique** : `[oslo_policy] enforce_new_defaults = True` dans
  `nova.conf` et `neutron.conf`. Avec les anciennes règles, tout rôle du projet (même
  `reader` ou `teacher`) peut lister les VM et créer des réseaux : les tests REFUS
  donneraient alors des ÉCART.
- **Heat** : si `user-a` ne peut pas créer de stack, ajouter le rôle `heat_stack_owner`.
- `./stack.sh` efface Keystone : relancer `t07-keystone.sh` après chaque réinstallation.

## Vérifications
- `t07-tests.sh` : un jeton par compte (`openstack token issue`), `user list` refusé pour tous,
  droits reader / member / teacher / services sur Nova et Neutron.
- **Test du test** : donner temporairement `admin` à `user-e`, relancer `t07-tests.sh` → il doit
  afficher `ECART !` sur `user-e user list` et finir avec le code 1. Retirer ensuite le rôle :
  `openstack role remove --project attendance --user user-e admin`.
- **Horizon** : connecté en `user-b`, seul le projet `attendance` est visible et le panneau Admin
  n'apparaît pas.

## Preuves (sortie de t07-tests.sh)
```text
(colle ici la sortie complète du script de test, lancé sur le DevStack de l'équipe)
```

## Suite – Sprint 03 (T11, hors T07)
- Séparer lecture et écriture : `svc-storage` = écriture, `svc-recognition` = lecture seule
  (par exemple rôles `swift-writer` / `swift-reader` dans les ACL des conteneurs).
- Tests Swift : dépôt OK pour `svc-storage`, lecture OK et écriture refusée pour `svc-recognition`,
  création de conteneur refusée.
- Conteneurs dans le projet `attendance`.

Contributions : version initiale Wassima ; améliorations reprises de la PR #6 (Salma) :
code de sortie, mots de passe hors ligne de commande, test du test, vérification Horizon.
