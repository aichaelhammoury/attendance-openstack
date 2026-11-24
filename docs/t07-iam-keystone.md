# T07 – IAM Keystone

Projet : `attendance` (domaine Default). Scripts : `infra/keystone/`.
Mots de passe : générés aléatoirement, stockés hors Git (`~/attendance-secrets/`, dossier 700,
fichier 600), transmis individuellement. Ils ne passent jamais dans une ligne de commande
(création via openstacksdk, tests via `OS_PASSWORD`) : ils ne sont donc pas visibles avec `ps`.

## Comment lancer

```bash
# Prérequis : cloud « devstack-admin » dans clouds.yaml, T11 lancé (svc-storage, svc-recognition)
bash infra/keystone/t07-keystone.sh              # crée / met à jour tout (relançable sans risque)
export SVC_PASSWORD='<mot de passe des comptes de service (T11)>'
bash infra/keystone/t07-tests.sh                 # code de sortie 0 = conforme, 1 = au moins un ÉCART
# Variables utiles : SWIFT_PROJECT (défaut attendance), SWIFT_CONTAINER (défaut class-photos), SKIP_SWIFT=1
```

## Qui peut faire quoi

| Compte | Type | Rôle sur `attendance` | Peut faire | Ne peut pas faire |
|---|---|---|---|---|
| admin (DevStack) | opérateur | admin | Tout le cloud : Keystone, quotas, services | — (réservé à l'administration) |
| user-a | humain (A, infra) | member | Créer/supprimer VM, réseaux, routeurs, stacks Heat | Gérer Keystone, agir hors du projet |
| user-e | humain (E, DevOps) | member | Idem A (déploiements) | Gérer Keystone |
| user-b, user-c, user-d | humain | reader | Lister VM, réseaux, images, stacks | Créer, modifier ou supprimer |
| teacher-demo | enseignant | teacher | Obtenir un jeton ; l'application l'autorise à envoyer une photo et à voir les présences | Aucune API OpenStack |
| svc-storage | service | swift-writer | Déposer et lire des objets dans les conteneurs dont l'ACL le permet | Créer des conteneurs, Nova, Neutron, Keystone |
| svc-recognition | service | swift-reader | Lire les objets de ces conteneurs | Écrire, créer des conteneurs, Nova, Neutron, Keystone |
| svc-cicd | service | member | Déployer (VM, Heat) dans `attendance` | Gérer Keystone |

## Choix de sécurité
- Aucun membre n'a `admin` : dans Keystone, `admin` sur un projet donne en pratique
  les droits sur tout le cloud (constaté : `admin` sur `attendance` permet de lister
  tous les utilisateurs du cloud).
- B, C et D ont `reader` : ils consultent l'infrastructure sans la modifier.
- `teacher`, `swift-writer` et `swift-reader` n'ont aucune permission OpenStack :
  `teacher` est lu par le service d'authentification de l'application ; les deux rôles
  Swift ne servent que dans les ACL des conteneurs. Lecture et écriture sont séparées :
  le service de reconnaissance ne peut pas modifier les photos.
- Un droit supplémentaire n'est accordé que sur demande justifiée.

## Prérequis côté OpenStack
- **Nouvelles règles de politique** : `[oslo_policy] enforce_new_defaults = True` dans
  `nova.conf` et `neutron.conf`. Avec les anciennes règles, tout rôle du projet (même
  `reader` ou `teacher`) peut lister les VM et créer des réseaux : les tests REFUS
  donneraient alors des ÉCART.
- **T11 à aligner** (ACL Swift) : lecture = `swift-reader,swift-writer`, écriture = `swift-writer`,
  et conteneurs dans le projet `attendance` (aujourd'hui : projet `admin`, rôle `swift-service`) :

```hcl
container_read  = "swift-reader,swift-writer"
container_write = "swift-writer"
```

## Vérifications
- `t07-tests.sh` : un jeton par compte, `user list` refusé pour tous, droits reader / member /
  teacher / services sur Nova et Neutron, et Swift (dépôt, lecture, écriture refusée au lecteur,
  création de conteneur refusée).
- **Test du test** : donner temporairement `admin` à `user-e`, relancer `t07-tests.sh` → il doit
  afficher `ECART !` sur `user-e user list` et finir avec le code 1. Retirer ensuite le rôle :
  `openstack role remove --project attendance --user user-e admin`.
- **Horizon** : connecté en `user-b`, seul le projet `attendance` est visible et le panneau Admin
  n'apparaît pas.

## Preuves (sortie de t07-tests.sh)
```text
$ export SVC_PASSWORD='***'
$ SKIP_SWIFT=1 bash infra/keystone/t07-tests.sh ; echo "code de sortie : $?"
== 1. Un jeton par utilisateur ==
user-a           token issue                                  attendu=OK    obtenu=OK    OK
user-b           token issue                                  attendu=OK    obtenu=OK    OK
user-c           token issue                                  attendu=OK    obtenu=OK    OK
user-d           token issue                                  attendu=OK    obtenu=OK    OK
user-e           token issue                                  attendu=OK    obtenu=OK    OK
teacher-demo     token issue                                  attendu=OK    obtenu=OK    OK
svc-storage      token issue                                  attendu=OK    obtenu=OK    OK
svc-recognition  token issue                                  attendu=OK    obtenu=OK    OK
svc-cicd         token issue                                  attendu=OK    obtenu=OK    OK
== 2. Keystone : seul admin gère les utilisateurs ==
user-a           user list                                    attendu=REFUS obtenu=REFUS OK
user-b           user list                                    attendu=REFUS obtenu=REFUS OK
user-c           user list                                    attendu=REFUS obtenu=REFUS OK
user-d           user list                                    attendu=REFUS obtenu=REFUS OK
user-e           user list                                    attendu=REFUS obtenu=REFUS OK
teacher-demo     user list                                    attendu=REFUS obtenu=REFUS OK
svc-storage      user list                                    attendu=REFUS obtenu=REFUS OK
svc-recognition  user list                                    attendu=REFUS obtenu=REFUS OK
svc-cicd         user list                                    attendu=REFUS obtenu=REFUS OK
== 3. Moindre privilège (Nova / Neutron) ==
user-a           network create t07-test-member               attendu=OK    obtenu=OK    OK
user-e           network create t07-test-member-e             attendu=OK    obtenu=OK    OK
svc-cicd         network create t07-test-cicd                 attendu=OK    obtenu=OK    OK
user-b           server list                                  attendu=OK    obtenu=OK    OK
user-c           server list                                  attendu=OK    obtenu=OK    OK
user-b           network create t07-test-reader-b             attendu=REFUS obtenu=REFUS OK
user-c           network create t07-test-reader-c             attendu=REFUS obtenu=REFUS OK
teacher-demo     server list                                  attendu=REFUS obtenu=REFUS OK
svc-storage      server list                                  attendu=REFUS obtenu=REFUS OK
svc-recognition  server list                                  attendu=REFUS obtenu=REFUS OK
== 4. Swift : ignoré (SKIP_SWIFT=1) ==

Résultat : tous les tests sont conformes.
code de sortie : 0
```

Partie Swift lancée avec SKIP_SWIFT=1 : en attente de l'alignement de T11 (conteneurs dans attendance, ACL swift-writer / swift-reader).

Test du test (`admin` donné temporairement à `user-e`, puis retiré) :

```text
user-e           user list                                    attendu=REFUS obtenu=OK    ECART !
code : 1
```

Contributions : version initiale Wassima ; améliorations reprises de la PR #6 (Salma) :
code de sortie, mots de passe hors ligne de commande, test du test, vérification Horizon.
