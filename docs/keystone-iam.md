# T07 – IAM Keystone (Sprint 02)

Responsable : B (Backend & Data Lead)

## Objectif
Préparer les identités du projet : un projet isolé, les utilisateurs de l'équipe,
un enseignant de test et des comptes de service, chacun avec le minimum de droits.

## Ce qui est créé
- Projet : `attendance` (domaine `Default`)
- Rôle personnalisé : `teacher`
- Utilisateurs : `user-a` … `user-e`, `prof-test`, `svc-storage`, `svc-recognition`

## Comment lancer
    source ~/devstack/openrc admin admin
    bash infra/keystone/setup-iam.sh   # crée tout (relançable sans risque)
    bash infra/keystone/test-iam.sh    # vérifie tout

Les mots de passe sont générés au hasard et gardés dans
`~/attendance-iam-credentials.txt` (droits 600, hors Git).

## Qui peut faire quoi
| Utilisateur | Rôle | Peut faire | Ne peut pas faire |
|---|---|---|---|
| admin (DevStack) | admin | Tout le cloud | — |
| user-a … user-e | member | Créer VM, réseaux, conteneurs Swift dans `attendance` | Gérer les utilisateurs, voir les autres projets |
| prof-test | teacher | Utiliser l'application (lancer l'appel, corriger) | Aucune action OpenStack |
| svc-storage | member | Écrire et lire les photos dans Swift | Gérer les utilisateurs |
| svc-recognition | reader | Lire seulement (accès aux photos par ACL Swift au Sprint 03) | Écrire, supprimer |

## Choix de sécurité (moindre privilège)
- Aucun membre n'a `admin` : dans OpenStack, ce rôle est **global**.
  Test réalisé : `admin` donné à `user-e` sur `attendance` uniquement →
 il pouvait lister **tous** les utilisateurs du cloud. Rôle retiré ensuite.
- `teacher` n'a aucun droit OpenStack : c'est l'application qui lit ce rôle dans le token.
- Le rôle `service` n'est pas utilisé : il est réservé aux échanges entre services OpenStack.
- Aucun mot de passe dans le code ni dans Git.

## Résultats des tests (21/11/2026)
- 8 utilisateurs × 2 tests = 16 OK, code de sortie 0.
- Test du test : avec `admin` sur `user-e`, le script affiche bien
  « ECHEC peut lister les users : user-e ».
-  Vérification Horizon : connecté en `user-b`, seul le projet `attendance` est visible
  et seul son propre compte apparaît dans Identity → Users (pas de panneau Admin)


## Limites et suite
- Testé sur le DevStack de B. À relancer sur le DevStack de l'équipe quand T06 sera fini.
- Heat n'est pas encore activé. Si `user-a` ne peut pas créer de stack, ajouter `heat_stack_owner`.
- `./stack.sh` efface Keystone : relancer `setup-iam.sh` après chaque réinstallation.
- Sprint 03 : ACL Swift pour `svc-storage` (écriture) et `svc-recognition` (lecture).

