# T19 – Squelette de l'interface web (Sprint 04)

Responsable : D (Events & Frontend Lead).
Code : `services/web/` (React 18 + Vite + TypeScript).

## Ce qui est livré

| Élément | Fichier |
| --- | --- |
| Page de connexion (appelle `POST /api/auth/login`) | `src/pages/LoginPage.tsx` |
| Stockage sûr des jetons, renouvellement, déconnexion | `src/api/tokens.ts`, `src/api/client.ts`, `src/auth/AuthContext.tsx` |
| Choix du module puis liste des séances (données simulées) | `src/pages/SessionsPage.tsx` |
| En-tête (utilisateur, rôle, déconnexion) et garde des pages protégées | `src/components/Layout.tsx` |
| API simulée conforme aux contrats T04 | `src/api/mock.ts` |
| Tests automatiques (8) | `src/app.test.tsx` |

L'interface est pensée pour le mobile d'abord : une colonne, boutons de 44 px minimum, mise en page élargie au-delà de 640 px, thème sombre automatique.

## Lancer

```powershell
cd services/web
npm install
npm run dev
```

Ouvrir <http://localhost:5173>. Comptes de démonstration (API simulée) :

| Utilisateur | Mot de passe | Rôle | Ce qu'il voit |
| --- | --- | --- | --- |
| `prof.demo` | `demo` | teacher | Ses 2 modules seulement |
| `admin.demo` | `demo` | admin | Les 3 modules |

Autres commandes : `npm test` (tests), `npm run lint` (vérification des types), `npm run build` (version de production dans `dist/`).

## API simulée ou vrais services

Le mode se choisit dans `services/web/.env.local` (copier `.env.example`) :

| `VITE_API_MODE` | Comportement |
| --- | --- |
| `mock` (défaut) | `fetch` est remplacé pour les URL `/api/*` : l'interface marche sans aucun backend |
| `api` | Appels réels vers `/api/*` : proxy Vite vers `VITE_PROXY_TARGET` en dev, passerelle T26 en production |

L'API simulée respecte les contrats T04 : mêmes chemins (`/api/auth/login`, `/api/students/modules`, `/api/attendance/sessions?module_id=`), mêmes corps JSON, mêmes codes HTTP et erreurs RFC 7807. Quand auth-service (T17, B) sera prêt, il suffit de passer en `VITE_API_MODE=api` : aucune page ne change.

Pour l'image de production (T20), construire avec `VITE_API_MODE=api npm run build`.

## Sécurité des jetons

| Choix | Pourquoi |
| --- | --- |
| JWT d'accès (15 min) **en mémoire uniquement** | Jamais dans `localStorage` : un script injecté ne peut pas le relire plus tard, et il disparaît au rechargement |
| Refresh token (8 h) dans `sessionStorage` | La session survit à un rechargement mais disparaît à la fermeture de l'onglet |
| Sur 401 : un seul refresh, puis la requête est rejouée | Le JWT expire toutes les 15 min sans déconnecter l'utilisateur ; plusieurs requêtes simultanées ne lancent qu'un refresh |
| Rotation : chaque refresh donne un nouveau refresh token | Un refresh token volé ne sert qu'une fois (contrat T04 : l'ancien est révoqué) |
| Déconnexion : `POST /api/auth/logout` puis effacement local | Le refresh token est révoqué côté serveur ; les jetons locaux sont effacés même si le serveur ne répond pas |
| Pas de `dangerouslySetInnerHTML`, React échappe tout le texte | Limite les risques de XSS |

À ajouter avec la passerelle (T26, T41) : en-tête `Content-Security-Policy`, HTTPS, et éventuellement refresh token en cookie `HttpOnly; Secure; SameSite=Strict`.

## Tests

`npm test` lance 8 tests contre l'API simulée :

| Test | Vérifie |
| --- | --- |
| Accès sans session | Redirection vers la page de connexion |
| Mauvais mot de passe | Message d'erreur, aucun jeton gardé |
| Connexion enseignant | Page des séances, seulement ses 2 modules, statuts affichés |
| Connexion admin | Les 3 modules |
| JWT hors du stockage | Le JWT d'accès n'est ni dans `localStorage` ni dans `sessionStorage` |
| JWT expiré | Refresh automatique, nouveaux jetons (rotation), données chargées |
| Déconnexion | Retour à la connexion, jetons effacés, refresh token refusé ensuite (401) |
| Rechargement de la page | Session restaurée grâce au refresh token |

## Limites et suite

- Le bouton « Nouvelle séance » est désactivé : création de séance et upload de photo au Sprint 05 (T24).
- En mode simulé, recharger la page remet l'API simulée à zéro : il faut se reconnecter (normal, ce n'est pas un vrai serveur).
- Le Dockerfile de l'interface (nginx non-root) fait partie de T20 (E).
