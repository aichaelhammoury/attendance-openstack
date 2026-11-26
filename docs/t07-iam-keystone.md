# T07 – IAM Keystone

Projet : `attendance` (domaine Default). Scripts : `infra/keystone/`.
Mots de passe : générés aléatoirement, stockés hors Git (`~/attendance-secrets/`, droits 600),
transmis individuellement.

## Qui peut faire quoi

| Compte | Type | Rôle sur `attendance` | Peut faire | Ne peut pas faire |
|---|---|---|---|---|
| admin (DevStack) | opérateur | admin | Tout le cloud : Keystone, quotas, services | — (réservé à l'administration) |
| user-a | humain (A, infra) | member | Créer/supprimer VM, réseaux, routeurs, stacks Heat | Gérer Keystone, agir hors du projet |
| user-e | humain (E, DevOps) | member | Idem A (déploiements) | Gérer Keystone |
| user-b, user-c, user-d | humain | reader | Lister VM, réseaux, images, stacks | Créer, modifier ou supprimer |
| teacher-demo | enseignant | teacher | Obtenir un jeton ; l'application l'autorise à envoyer une photo et à voir les présences | Aucune API OpenStack |
| svc-storage | service | swift-service | Écrire dans les conteneurs Swift dont l'ACL contient `swift-service` | Créer des conteneurs, Nova, Neutron |
| svc-recognition | service | swift-service | Lire ces conteneurs (peut aussi écrire : même rôle, à séparer) | Créer des conteneurs, Nova, Neutron |
| svc-cicd | service | member | Déployer (VM, Heat) dans `attendance` | Gérer Keystone |

## Choix de sécurité
- Aucun membre n'a `admin` : dans Keystone, `admin` sur un projet donne en pratique
  les droits sur tout le cloud.
- `teacher` n'a aucune permission OpenStack : c'est le service d'authentification de
  l'application qui vérifie ce rôle dans le jeton.
- Un droit supplémentaire n'est accordé que sur demande justifiée.

## Preuves (sortie de t07-tests.sh)
```text
(colle ici la sortie complète du script de test)
```