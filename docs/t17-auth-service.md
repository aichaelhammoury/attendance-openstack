# T17 – Service d'authentification (Sprint 04)

Responsable : B (Backend & Data Lead).
Code : `services/auth-service/` (FastAPI, Python 3.12), construit sur le squelette de T20 (E).
Contrat : `docs/T04-microservices/openapi/auth-service.yaml` (Hajar).

## Ce que demande le guide

| Exigence T17 | Où | État |
| --- | --- | --- |
| `POST /login` appelle Keystone et renvoie le token | `app/main.py`, `app/keystone.py` | Fait, testé avec le Keystone de DevStack |
| Middleware qui valide les tokens et lit le rôle pour les autres services | `app/guard.py` | Fait, réutilisable |
| Tests unitaires : token valide, expiré, mauvais rôle | `tests/test_guard.py` | Faits (+ 40 autres tests) |

## Fonctionnement

```
UI / service ──POST /api/auth/login {username, password}──► auth-service ──POST /v3/auth/tokens──► Keystone
             ◄── TokenPair {access_token (JWT 15 min), refresh_token (8 h), user} ──┘
Autres services : vérifient le JWT eux-mêmes avec la clé publique (/.well-known/jwks.json, cache 1 h)
```

- auth-service **ne stocke aucun mot de passe** : Keystone les vérifie.
- Il renvoie **son propre JWT signé RS256** (choix de T04, validé par B) : les autres services le
  vérifient localement, sans rappeler Keystone à chaque requête.
- Claims : `iss`, `sub` (ID Keystone), `name`, `email` (si connu), `roles`, `iat`, `exp`, `jti`.

### Routes (`/api/auth`, comme l'attendent l'UI T19 et la passerelle T26)

| Route | Rôle | Codes |
| --- | --- | --- |
| `POST /login` | Vérifie auprès de Keystone, renvoie le `TokenPair` | 200, 400, 401, 403, 429, 503 |
| `POST /refresh` | Nouveau JWT ; **rotation** : l'ancien refresh token est révoqué | 200, 400, 401 |
| `POST /logout` | Révoque le refresh token (JWT exigé) | 204, 401 |
| `GET /me` | Profil lu dans le JWT | 200, 401 |
| `GET /.well-known/jwks.json` | Clé publique pour vérifier les JWT | 200 |
| `GET /health/live`, `/health/ready` | Sondes (T20/T25) | 200 |

Toutes les erreurs sont au format RFC 7807 (`application/problem+json`).

### Traduction des rôles Keystone (T07) vers les rôles de l'application (T04)

| Rôle Keystone sur le projet `attendance` | Rôle dans le JWT |
| --- | --- |
| `teacher` | `teacher` |
| `attendance-admin` | `admin` |
| `swift-service` (comptes `svc-*`) | `service` |
| `member`, `reader` | aucun → 403 |

Réglable avec `ROLE_MAP`. Le rôle `admin` de Keystone n'est **jamais** utilisé : il donne des droits
sur tout le cloud. Le rôle dédié `attendance-admin` est limité au projet.

## Lancer

```bash
cd services/auth-service
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # puis adapter (aucun secret dans Git)
source ~/devstack/openrc admin admin
export KEYSTONE_URL=$OS_AUTH_URL   # « /v3 » est ajouté automatiquement
uvicorn app.main:app --port 8000
```

Variables principales (voir `.env.example`) : `KEYSTONE_URL`, `KEYSTONE_PROJECT`, `ROLE_MAP`,
`JWT_PRIVATE_KEY_FILE` (vide = clé temporaire, développement seulement), `ACCESS_TOKEN_TTL` (900),
`REFRESH_TOKEN_TTL` (28800), `DATABASE_URL` (vide = refresh tokens en mémoire),
`LOGIN_RATE_LIMIT` (5) et `LOGIN_RATE_WINDOW` (60).

Clé de production : `openssl genrsa -out jwt-private.pem 2048` (fichier hors Git, Secret Kubernetes).

### Utiliser le middleware dans un autre service

Copier `app/guard.py` (dépend seulement de PyJWT, httpx et FastAPI) :

```python
from app.guard import JwksKeySource, JwtGuard, Principal

guard = JwtGuard(JwksKeySource("http://auth-service:8000/api/auth/.well-known/jwks.json"))

@app.get("/sessions")
def list_sessions(user: Annotated[Principal, Depends(guard.require_roles("teacher", "admin"))]):
    ...  # user.id = ID Keystone, user.roles = ["teacher"]
```

401 si le jeton manque, est expiré, modifié, signé par une autre clé ou d'un autre émetteur ;
403 si le rôle ne convient pas. Seul RS256 est accepté.

## Base de données

- Table `auth.refresh_tokens` (V1, T12) : seul le **hash SHA-256** du refresh token est stocké.
- Migration **`V2__refresh_tokens_identite.sql`** : ajoute `username`, `email` et `roles`. Au `/refresh`,
  l'utilisateur ne redonne pas son mot de passe ; redemander ses rôles à Keystone exigerait un compte
  de service aux droits élevés (contraire au moindre privilège). Les rôles notés au login restent donc
  valables au plus 8 h, ou jusqu'au logout.
- **Réutilisation détectée** : si un refresh token déjà utilisé revient (vol probable), toutes les
  sessions de l'utilisateur sont fermées.

## Sécurité

| Mesure | Pourquoi |
| --- | --- |
| Aucun mot de passe stocké, vérification par Keystone | Un seul endroit gère les identités (T07) |
| JWT RS256 : clé privée dans auth-service seulement | Les autres services vérifient mais ne peuvent pas fabriquer de jeton |
| JWT court (15 min) + refresh token révocable (8 h) | Un jeton volé sert peu de temps |
| Rotation et détection de réutilisation | Un refresh token volé ne sert qu'une fois |
| Hash SHA-256 des refresh tokens | Une fuite de la base ne donne aucun jeton utilisable |
| 5 tentatives de connexion par minute et par IP (429, `Retry-After`) | Force brute |
| 403 sans détail des rôles, logout toujours 204 | Rien à apprendre pour un attaquant |
| Requêtes SQL paramétrées (`%s`) | Injection SQL |

## Tests

```bash
pytest -q                                   # 39 tests, sans Keystone ni PostgreSQL (comme la CI)
TEST_DATABASE_URL="host=127.0.0.1 port=5432 dbname=attendance user=attendance password=…" pytest -q
                                            # + 4 tests sur la vraie table auth.refresh_tokens
```

| Fichier | Vérifie |
| --- | --- |
| `test_keystone.py` | Faux Keystone : identifiants valides, faux, aucun rôle, Keystone en panne, traduction des rôles |
| `test_login.py` | `TokenPair` du contrat, JWT vérifié avec la clé publique, 400/401/403/503, compte de service |
| `test_refresh.py` | Rotation, réutilisation, logout, jeton inconnu ou expiré |
| `test_guard.py` | **Valide, expiré, mauvais rôle**, sans jeton, autre clé, jeton modifié, mal formé, émetteur, cache |
| `test_me.py`, `test_rate_limit.py` | `/me`, limite de 5 par minute (horloge simulée) |
| `test_refresh_postgres.py` | Mêmes règles sur la vraie table (ignoré sans `TEST_DATABASE_URL`) |

Vérifié aussi à la main sur le DevStack de B : login `prof-test` (teacher) → 200 ; `user-b` (member)
→ 403 ; mauvais mot de passe → 401 ; Keystone injoignable → 503 ; 6e tentative → 429 ; JWT vérifié
avec la clé publique, jeton modifié refusé.

### Démo avec l'interface web (T19)

Dans `services/web/.env.local` : `VITE_API_MODE=api` et `VITE_PROXY_TARGET=http://<IP de la VM>:8000`,
puis `npm ci && npm run dev`, et lancer auth-service avec `--host 0.0.0.0`. Résultat : connexion avec
`prof-test`, en-tête « prof-test · Enseignant », session gardée après rechargement (refresh),
déconnexion, message d'erreur du 401. La liste des modules affiche « Not Found » : student-service
(T22) n'existe pas encore.

## Pièges rencontrés

- **Mot de passe PostgreSQL contenant `@`** : il casse les adresses `postgresql://user:mdp@hôte/base`.
  Utiliser le format `host=… user=… password=…`, ou encoder le mot de passe (`@` → `%40`).
- **Connexion à PostgreSQL coupée depuis la VM alors que Flyway marche** : le pont Docker a perdu son
  adresse (redémarrage du réseau par une mise à jour automatique). Vérifier `ip route | grep 172.` ;
  sans route, `docker compose -f docker-compose.dev.yml down` puis `up -d flyway` (données gardées).

## À faire avec l'équipe / limites

- **Keystone (Wassima)** : créer le rôle `attendance-admin` dans le script T07 et l'attribuer à
  l'administrateur de l'application.
- **Contrat T04 (Hajar)** : `TokenPair.refresh_token` est marqué obligatoire alors qu'il est absent
  pour les comptes de service ; à corriger dans le contrat.
- **`GET /users`** (admin) non fait : il faut un compte Keystone autorisé à lister les rôles du
  projet. Utile pour T22 (choix de l'enseignant d'un module), à décider avec Wassima.
- Limite de tentatives en mémoire (propre à chaque pod) ; derrière la passerelle T26, lancer uvicorn
  avec `--proxy-headers` pour lire la vraie adresse du client.
- Une connexion PostgreSQL par opération ; un pool de connexions viendra si la charge l'exige.
