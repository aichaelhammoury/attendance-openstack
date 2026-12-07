# T26 — Ingress, API gateway et TLS (Sprint 06, personne A)

## Résumé

- **Point d'entrée unique** : `https://attendance.local` (IP flottante du control-plane `172.24.4.202`).
- **Contrôleur** : Traefik v3.7, fourni par k3s (aucune installation en plus).
- **TLS** : certificat signé par une autorité de certification (CA) auto-signée propre au projet.
- **HTTP (port 80)** : aucune donnée servie en clair, uniquement une redirection vers HTTPS.

| Route publique | Service Kubernetes | Remarque |
|---|---|---|
| `/api/auth/...` | `auth-service:8000` | préfixe déjà dans le code (`APIRouter(prefix="/api/auth")`) |
| `/api/students/...` | `student-service:8000` | endpoints à venir (T22) |
| `/api/attendance/...` | `attendance-service:8000` | **upload** : `POST /api/attendance/sessions/{id}/photos` (T24) |

Il n'y a pas de route `/api/upload` : l'upload fait partie d'attendance-service, sous `/api/attendance`.
Les services gardent leur préfixe dans leur code, donc Traefik transmet le chemin **sans le modifier** (pas de `stripPrefix`).

## Fichiers

| Fichier | Rôle |
|---|---|
| `k8s/apps/base/ingress/ingress-https.yaml` | Ingress HTTPS (entrypoint `websecure`) : routes + certificat |
| `k8s/apps/base/ingress/ingress-http-redirect.yaml` | Ingress HTTP (entrypoint `web`) : redirection uniquement |
| `k8s/apps/base/ingress/middleware-redirect-https.yaml` | Middleware Traefik `redirectScheme` |
| `infra/tls/attendance-ca.crt` | Certificat **public** de la CA, à installer sur les postes |
| `k8s/tests/t26-backends.yaml` | Faux services (`whoami`) pour tester l'Ingress sans les vraies applications |
| `infra/network/setup.sh` | Règle `tcp/80` ajoutée au security group `attendance-sg` |

Pourquoi deux Ingress : Traefik attache un Ingress à tous ses entrypoints par défaut. Un seul Ingress
avec TLS essaierait de parler TLS sur le port 80. On sépare donc le 443 (routes) et le 80 (redirection).

## 1. Autorité de certification et certificat

Les clés restent hors du dépôt, dans `~/attendance-tls` sur l'hôte DevStack.

```bash
mkdir -p ~/attendance-tls && cd ~/attendance-tls
openssl req -x509 -new -nodes -newkey rsa:4096 -sha256 -days 3650 \
  -keyout ca.key -out ca.crt -subj "/CN=Attendance DevStack CA/O=ENSA Agadir"
openssl req -new -nodes -newkey rsa:2048 -keyout tls.key -out tls.csr -subj "/CN=attendance.local"
printf '%s\n' 'basicConstraints=CA:FALSE' 'keyUsage=digitalSignature,keyEncipherment' \
  'extendedKeyUsage=serverAuth' 'subjectAltName=DNS:attendance.local,IP:172.24.4.202' > san.ext
openssl x509 -req -in tls.csr -CA ca.crt -CAkey ca.key -CAcreateserial -out tls.crt -days 365 -sha256 -extfile san.ext
chmod 600 ca.key tls.key
openssl verify -CAfile ca.crt tls.crt          # tls.crt: OK
```

Le SAN (`subjectAltName`) est obligatoire : sans lui, curl et les navigateurs refusent le certificat.
Le certificat serveur expire le **5 décembre 2027**, la CA en 2036.

## 2. Déploiement

```bash
export KUBECONFIG=~/.kube/attendance-k3s.yaml
kubectl apply -f k8s/apps/base/namespace.yaml
kubectl -n attendance create secret tls attendance-tls \
  --cert="$HOME/attendance-tls/tls.crt" --key="$HOME/attendance-tls/tls.key" \
  --dry-run=client -o yaml | kubectl apply -f -     # relançable (renouvellement du certificat)
kubectl apply -k k8s/apps/base/ingress            # ou avec tout le reste : kubectl apply -k k8s/apps/overlays/devstack
```

Security group : `infra/network/setup.sh` ouvre maintenant le port 80 (à la main :
`openstack security group rule create attendance-sg --ingress --protocol tcp --dst-port 80`).

## 3. Tests

```bash
kubectl apply -f k8s/tests/t26-backends.yaml      # seulement si les vrais services ne sont pas déployés
CA=~/attendance-tls/ca.crt
R="--resolve attendance.local:443:172.24.4.202 --resolve attendance.local:80:172.24.4.202"
for p in /api/auth/me /api/students/modules /api/attendance/sessions/42/photos; do
  curl -s --cacert $CA $R "https://attendance.local$p" | grep -E '^(Name:|GET )'
done
curl -s -o /dev/null -w '%{http_code}\n' --cacert $CA $R https://attendance.local/inconnu
curl -s -o /dev/null -w '%{http_code} -> %{redirect_url}\n' $R http://attendance.local/api/auth/me
curl -s -o /dev/null -w '%{http_code} -> %{redirect_url}\n' -X POST $R http://attendance.local/api/attendance/sessions/42/photos
openssl s_client -connect 172.24.4.202:443 -servername attendance.local </dev/null 2>/dev/null | openssl x509 -noout -issuer
kubectl delete -f k8s/tests/t26-backends.yaml     # OBLIGATOIRE avant de déployer les vraies applications
```

### Résultats (5 décembre 2026, faux services whoami)

| Test | Résultat |
|---|---|
| `https://…/api/auth/me` | `auth-service`, chemin `/api/auth/me` intact ✅ |
| `https://…/api/students/modules` | `student-service`, chemin intact ✅ |
| `https://…/api/attendance/sessions/42/photos` | `attendance-service`, chemin intact ✅ |
| Route inconnue | `404` ✅ |
| `GET http://…` | `301` vers `https://…` ✅ |
| `POST http://…` (upload) | `308` vers `https://…` ✅ |
| Certificat présenté | émis par `Attendance DevStack CA` ✅ |
| curl sans la CA | refus, code `60` ✅ (CA privée, comportement attendu) |

**301 ou 308 ?** Traefik renvoie 301 pour un `GET` et 308 pour les autres méthodes. Avec un 301, un
navigateur transforme le `POST` en `GET` et perd le corps de la requête. Le 308 garde la méthode et
le corps : une photo envoyée par erreur en HTTP arrive quand même, en HTTPS, à attendance-service.

## 4. Accès depuis un poste de l'équipe

1. Résolution du nom : ajouter `172.24.4.202 attendance.local` dans
   `C:\Windows\System32\drivers\etc\hosts` (Windows, en administrateur) ou `/etc/hosts` (Linux).
2. Faire confiance à la CA (une seule fois) :
   - Windows : `certutil -user -addstore Root infra\tls\attendance-ca.crt`
   - Linux : `sudo cp infra/tls/attendance-ca.crt /usr/local/share/ca-certificates/ && sudo update-ca-certificates`
   - curl : `--cacert infra/tls/attendance-ca.crt`
3. Ouvrir le site :
   - sur le PC qui héberge DevStack : https://attendance.local/api/auth/me (aucun avertissement de certificat) ;
   - depuis un autre poste de l'équipe : `172.24.4.202` n'est joignable que depuis le PC DevStack
     (Tailscale ne fait passer que le port 6443). Passer par l'API Kubernetes :
     `kubectl -n kube-system port-forward svc/traefik 8443:443`, mettre `127.0.0.1 attendance.local`
     dans le fichier hosts (au lieu de 172.24.4.202), puis ouvrir https://attendance.local:8443/api/auth/me.
     Le certificat reste valable : le nom `attendance.local` ne change pas, seul le port change.

## 5. Correctif (Sprint 07) : `/api/students` et page web en HTTPS

**Bug trouvé le 7 déc. 2026** en relisant la #66 : student-service n'a pas de préfixe dans son code (routes
`/students`, `/modules/...`). L'Ingress transmettait `/api/students/modules` tel quel : **404**. Les tests de la
section 3 ne l'avaient pas vu, car les faux services `whoami` acceptent n'importe quel chemin.

| Test sans jeton (route existante = 401, route absente = 404) | Avant | Après |
|---|---|---|
| `/api/auth/me` | 401 | 401 |
| `/api/students/modules` | **404** | 401 |
| `/api/attendance/sessions` | 401 | 401 |
| `/` (page web) | 404 | 200 |

Correctif :
- `middleware-strip-students.yaml` : middleware Traefik `stripPrefix` (`/api/students`), comme le fait déjà le
  nginx de la page web ;
- `ingress-students-https.yaml` : Ingress séparé pour `/api/students`, car l'annotation de middleware
  s'applique à tout un Ingress, et auth-service et attendance-service attendent le préfixe complet ;
- `ingress-https.yaml` : la page web sur `/`. La démo se fait sur `https://attendance.local`, au lieu d'un
  `kubectl port-forward --address 0.0.0.0` (HTTP en clair, ouvert sur toutes les interfaces du PC).

```bash
CA=~/attendance-tls/ca.crt; R="--resolve attendance.local:443:172.24.4.202"
for p in /api/auth/me /api/students/modules /api/attendance/sessions /; do
  printf '%-28s %s\n' "$p" "$(curl -s -o /dev/null -w '%{http_code}' --cacert $CA $R https://attendance.local$p)"
done
```

## Limites et suite

- Le Secret `attendance-tls` est créé à la main, comme `storage-worker-secrets` : il n'est pas dans Git.
- Renouvellement manuel avant le 5 décembre 2027 : refaire l'étape 1 (sans recréer la CA) puis le `create secret`.
  Le bonus cert-manager automatise ce renouvellement.
- Le front (`services/web`) est servi sur `/` depuis le correctif du Sprint 07 (section 5).
