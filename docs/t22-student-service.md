# T22 · Service de gestion des étudiants (Sprint 05, rôle B)

Contrat : [openapi/student-service.yaml](T04-microservices/openapi/student-service.yaml).
Derrière la passerelle, le préfixe `/api/students/` est retiré : le service répond sur `/students`, `/modules`…
Toutes les erreurs sortent au format RFC 7807 (`application/problem+json`, `app/problems.py`, repris de T17).

## Endpoints

| Endpoint | Rôles | Rôle de l'endpoint |
|---|---|---|
| `GET /students?q=&filiere=&page=&size=` | admin, teacher | Recherche (nom, prénom, CNE), filtre filière, pagination (`size` ≤ 100). Un enseignant ne voit que les étudiants inscrits à ses modules (ABAC). Renvoie `has_consent` et `photo_count`. |
| `POST/GET/PUT/DELETE /students/{id}` | admin | CRUD étudiants |
| `GET/POST/PUT/DELETE /modules[/{id}]` | lecture : admin, teacher, service | CRUD modules ; un enseignant ne voit que ses modules |
| `GET/POST/DELETE /modules/{id}/enrollments` | lecture : admin, teacher, service ; écriture : admin | Inscriptions d'un module (année du module) |
| `POST /official-lists/import` | admin | CSV de l'administration (`cne;nom;prenom;email`, UTF-8, 2 Mio max). Le fichier est gardé tel quel et versionné. `dry_run=true` valide sans rien écrire. Une ligne invalide → 422 avec le numéro de ligne, rien n'est importé. |
| `GET /modules/{id}/official-list` | admin, teacher, service | Dernière version de la liste officielle |
| `POST /students/{id}/consent` | admin | Enregistre le formulaire de consentement signé |
| `POST /students/{id}/photos` | admin | Photo de référence (JPEG/PNG, 8 Mio max, 5 au plus) dans Swift `reference-photos`. **Refusée (403) sans consentement en cours.** L'événement `reference.photo.uploaded` part dans Kafka par une table outbox, donc il n'est pas perdu si Kafka est coupé. |

Migration : `V4__student_catalog.sql` (filière, enseignant et année des modules, imports versionnés, outbox).

## Tests

- `tests/test_students.py` : pagination, ABAC enseignant, `size` hors limites → 400, sans jeton → 401, jokers SQL échappés, format RFC 7807.
- `tests/test_sprint05.py` (PostgreSQL jetable, lancé par la CI) : création de module, import CSV à blanc puis réel, CSV gardé en base, photo refusée sans consentement, recherche `GET /students`, et un enseignant qui ne voit l'étudiant qu'une fois inscrit.
- `tests/test_health.py` : sondes.
