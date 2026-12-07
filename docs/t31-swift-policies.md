# T31 — Politiques Swift : rétention, ACL par compte, chiffrement au repos (Sprint 07, A)

Objectif : prouver que les photos (de classe et de référence) sont stockées selon des règles vérifiables :
durée de conservation limitée, accès réservé aux comptes de service, contenu chiffré sur le disque.
La configuration de base vient de T11 (`infra/terraform/swift/`, `docs/t11-swift.md`) ; T31 la complète et la prouve.

| Fichier | Rôle |
|---|---|
| `infra/swift/t31-retention.sh` | Preuve 1 : `X-Delete-After`, 404 puis suppression du fichier par l'expirer |
| `services/storage-worker/app/purge_references.py` | Nettoyage des photos de référence orphelines (étudiant supprimé) |
| `k8s/apps/base/storage-worker/reference-janitor-cronjob.yaml` | CronJob horaire du nettoyage |
| `infra/db/migrations/V8__role_reference_janitor.sql` | Rôle PostgreSQL `reference_janitor` (lecture de 2 colonnes) |
| `infra/terraform/swift/main.tf` | ACL par compte (au lieu d'une ACL par rôle) |
| `infra/swift/t31-acl.sh` | Preuve 2 : matrice des droits, 32 contrôles |
| `infra/swift/t31-encryption.sh` | Preuve 3 : chiffrement au repos |

Les scripts écrivent leurs preuves dans `~/attendance-preuves/` ; les sorties du 6 déc. 2026 sont gardées dans
le dépôt (sans secret : codes HTTP, noms d'objets, identifiant de projet) pour la revue du Sprint 07 :

| Preuve | Fichier |
|---|---|
| Rétention (X-Delete-After, 404, suppression du `.data`) | [`docs/captures/sprint07/t31-retention.txt`](captures/sprint07/t31-retention.txt) |
| ACL par compte (32/32) | [`docs/captures/sprint07/t31-acl.txt`](captures/sprint07/t31-acl.txt) |
| Chiffrement au repos | [`docs/captures/sprint07/t31-chiffrement.txt`](captures/sprint07/t31-chiffrement.txt) |
| Nettoyage des portraits orphelins (simulation, réel, vérification) | [`docs/captures/sprint07/t31-nettoyage.txt`](captures/sprint07/t31-nettoyage.txt) |

## 1. Rétention

### Photos de classe : 30 jours, puis suppression réelle

Le storage-worker (T21) dépose chaque photo avec `X-Delete-After` = `retention-days` du conteneur × 86 400 s
(30 jours, relu avant chaque photo). Swift note la date dans `X-Delete-At`. Deux mécanismes :

- dès la date passée, le proxy répond **404** (l'objet n'est plus lisible) ;
- l'expirer (`swift-object-expirer`, passage toutes les 5 min, T11) **supprime le fichier du disque**.

Preuve (6 déc. 2026, objet de test avec `X-Delete-After: 120`, compte `svc-storage`) :

| Contrôle | Résultat |
|---|---|
| démons `swift-object-expirer` et `swift-container-updater` | `active` |
| dépôt | `PUT -> 201`, `X-Delete-At` = dépôt + 120 s |
| fichier `.data` sur le disque | présent |
| lecture après 125 s | **404** |
| fichier `.data` | **supprimé du disque** ~2 min après le 404 |

```bash
bash infra/swift/t31-retention.sh          # 3 à 12 min ; DELAY=60 pour un test plus court
```

### Photos de référence : supprimées quand l'étudiant est retiré

`reference-photos` n'a pas d'expiration (`keep-until-student-leaves`). Quand un étudiant est supprimé,
`ON DELETE CASCADE` efface ses lignes `faces.reference_photos`, **mais pas ses portraits dans Swift** :
des données biométriques resteraient stockées sans référence (RGPD, minimisation et droit à l'effacement).

Solution : le CronJob `reference-janitor` (toutes les heures, minute 17) compare les objets du conteneur à
la table et supprime les **orphelins**. Il ne dépend pas de la façon dont l'étudiant a été supprimé
(API, SQL, cascade). Garde-fous :

| Réglage | Défaut | Pourquoi |
|---|---|---|
| `GRACE_SECONDS` | 3600 | student-service dépose la photo dans Swift **avant** d'écrire la ligne en base : un objet récent sans ligne peut être un envoi en cours |
| `MAX_DELETIONS` | 25 | au-delà, **rien** n'est supprimé et le Job échoue (base vide, mauvaise base…) |
| `DRY_RUN` | **0** depuis le 7 déc. (livré à 1, en simulation) | à 1, affiche ce qui serait supprimé sans rien supprimer ; passé à 0 après vérification de la simulation (15 orphelins V01 à V05, confirmés inutiles par C) |
| base vide | — | aucun objet référencé alors que le conteneur en contient : **rien** n'est supprimé et le Job échoue |

Moindre privilège : le rôle PostgreSQL `reference_janitor` (V8) ne lit que `swift_container` et `swift_object`
(droit par colonne) : aucun accès aux étudiants, consentements ni embeddings. Côté Swift, le Job utilise
`svc-storage`, seul compte autorisé à supprimer. Les journaux ne contiennent que des noms d'objets (UUID).

Retrait du consentement : le service des étudiants (B) doit supprimer les lignes `faces.reference_photos`
de l'étudiant ; le nettoyage supprime ensuite ses portraits dans Swift.

**Prérequis avant la fusion** (sinon le Job de migration échoue et bloque les migrations de l'équipe) :

1. E (propriétaire de `postgres.env`) ajoute `REFERENCE_JANITOR_PASSWORD` (`openssl rand -hex 24`) à son
   `postgres.env` et au Secret du cluster :
   ```bash
   kubectl -n attendance patch secret postgres-secrets --type merge \
     -p "{\"stringData\":{\"REFERENCE_JANITOR_PASSWORD\":\"$REFERENCE_JANITOR_PASSWORD\"}}"
   ```
2. A crée `reference-janitor-secrets` (modèle `secrets/reference-janitor.env.example`) :
   ```bash
   read -rsp "Mot de passe svc-storage : " OS_PW; echo
   read -rsp "Mot de passe reference_janitor : " DB_PW; echo
   kubectl -n attendance create secret generic reference-janitor-secrets \
     --from-literal=OS_AUTH_URL=http://172.20.208.98/identity --from-literal=OS_PASSWORD="$OS_PW" \
     --from-literal=DATABASE_URL="host=postgres dbname=attendance user=reference_janitor password=$DB_PW"
   unset OS_PW DB_PW
   ```

Preuve après la fusion. Le CronJob est livré en simulation (relecture de D) : lancer un passage tout de
suite et lire ce qu'il **supprimerait** :

```bash
kubectl -n attendance create job --from=cronjob/reference-janitor t31-simulation
kubectl -n attendance logs -f job/t31-simulation      # « [simulation] serait supprimé : … » ou 0 orphelin
```

Si la liste est celle attendue, passer `DRY_RUN` à `"0"` dans une PR séparée ; Argo CD l'appliquera.

Résultat de la simulation (premier passage du CronJob, 7 déc. 2026 à 00:17, puis 18:22 identique) :

| Objets dans `reference-photos` | Référencés en base | Orphelins | Supprimés |
|---|---|---|---|
| 89 | 74 | **15** (`V01` à `V05`, 3 portraits chacun) | 0 (simulation) |

Les 15 portraits venaient du jeu de données de C : 5 personnes jamais importées en base (absentes de toutes
les séances). Livré en mode réel, le nettoyage les aurait supprimés dès le premier passage : la livraison en
simulation (remarque de D) a permis de faire confirmer par C, propriétaire du jeu de données, qu'ils ne
servent plus avant toute suppression (PR #62).

Passage en mode réel (#62 fusionnée, 7 déc. 2026 à 19:08, Job `t31-reel`) :

| Objets | Référencés | Orphelins | Supprimés | Passage suivant |
|---|---|---|---|---|
| 89 | 74 | 15 | **15** (`V01` à `V05`) | 74 objets, **0 orphelin** |

Journaux complets : [`docs/captures/sprint07/t31-nettoyage.txt`](captures/sprint07/t31-nettoyage.txt).

## 2. ACL par compte

Avant T31, l'ACL des deux conteneurs était le **rôle** `swift-service`, partagé par `svc-storage` et
`svc-recognition` : la reconnaissance pouvait donc écrire et **supprimer** des photos. T31 passe à une ACL
**par compte** (`<id projet>:<id utilisateur>`) dans Terraform :

| Conteneur | Lecture | Écriture / suppression |
|---|---|---|
| `class-photos` | svc-storage, svc-recognition | svc-storage |
| `reference-photos` | svc-storage, svc-recognition | svc-storage |

| Compte | Utilisé par |
|---|---|
| `svc-storage` | storage-worker (T21), student-service (portraits, T22), nettoyage (T31) |
| `svc-recognition` | reconnaissance (T28), embeddings de référence (T18) |

Aucun utilisateur humain n'a d'accès Swift : l'enseignant et l'administrateur de l'application passent
uniquement par les API, qui vérifient leurs droits (JWT de T17).

```bash
cd infra/terraform/swift && read -rsp "TF_VAR_svc_password : " TF_VAR_svc_password; echo
export TF_VAR_svc_password && terraform plan     # 0 to add, 2 to change (ACL seulement)
terraform apply && cd ../../.. && SVC_PASSWORD="$TF_VAR_svc_password" bash infra/swift/t31-acl.sh
unset TF_VAR_svc_password
```

Preuve (6 déc. 2026) : **32 contrôles sur 32** — pour chaque conteneur, `svc-storage` écrit (201), liste et lit
(200), supprime (204) ; `svc-recognition` liste et lit (200) mais **ne peut ni écrire ni supprimer (403)** ;
`teacher-demo` et `admin-demo` ne peuvent **ni lister, ni lire, ni écrire (403)**.

Exception de développement : `user-c` a le rôle `swift-viewer` (T11, lecture seule de tout le projet, pour
Horizon). **À retirer avant la soutenance** :
`openstack role remove --project admin --user user-c swift-viewer`.

## 3. Chiffrement au repos

Le proxy Swift chiffre le contenu des objets avant de les écrire (T11) : pipeline
`… keymaster encryption proxy-logging proxy-server`, clé racine dans `/etc/swift/keymaster.conf`
(propriétaire `stack`, droits 600, jamais dans Git).

```bash
bash infra/swift/t31-encryption.sh            # image PNG du dépôt, sans visage
```

Preuve (6 déc. 2026, image PNG de 97 965 octets) :

| Contrôle | Résultat |
|---|---|
| pipeline du proxy | `keymaster` et `encryption` présents |
| clé racine | propriétaire `stack`, droits `600` |
| type du fichier `.data` sur le disque | `data` (pas `PNG image`) |
| 8 premiers octets | original `89 50 4e 47 …` (signature PNG) ; disque `f8 7b b7 ad …` |
| empreinte SHA-256 | disque ≠ original ; en-tête PNG `IHDR` introuvable sur le disque |
| métadonnées système | `X-Object-Sysmeta-Crypto-Body-Meta`, `-Crypto-Etag`, `-Crypto-Etag-Mac` |
| relecture par l'API | SHA-256 **identique** à l'original (déchiffrement transparent) |

Limite connue : Swift chiffre le contenu, l'ETag et les métadonnées utilisateur, **pas le nom de l'objet ni
le `Content-Type`**. Les objets sont donc nommés par des UUID (`<session_id>/<photo_id>.jpg`, `<photo_id>`),
jamais avec un nom ou un CNE.

## Limites

- La clé racine est sur le même hôte que les données : elle protège contre la lecture directe des disques,
  pas contre un administrateur de l'hôte DevStack (en production : Barbican ou un KMS).
- `./stack.sh` réécrit `proxy-server.conf` : refaire la configuration de T11 (chiffrement, expirer).
- Le chiffrement ne s'applique qu'aux objets écrits après son activation (T11, avant toute vraie photo).
