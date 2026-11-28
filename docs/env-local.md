# Environnement local (T10, Sprint 02)

Ce fichier explique comment lancer **PostgreSQL + pgvector**, **Kafka** et **Swift** sur votre PC en une seule commande. Vous pouvez ainsi développer et tester les services même quand DevStack n'est pas disponible.

| Outil | Image | Adresse depuis le PC | Adresse depuis un conteneur |
| --- | --- | --- | --- |
| PostgreSQL 17 + pgvector 0.8.7 | `pgvector/pgvector:0.8.7-pg17` | `localhost:5432` | `postgres:5432` |
| Kafka 4.2 (KRaft, 1 broker) | `apache/kafka:4.2.2` | `localhost:9092` | `kafka:29092` |
| Swift All In One | `openstackswift/saio:py3` | `http://localhost:8080/auth/v1.0` | `http://swift:8080/auth/v1.0` |

## 1. Installer (une seule fois)

1. Installez **Git** : <https://git-scm.com>. Il fournit aussi *Git Bash*, utilisé par le script de vérification.
2. Installez **Docker Desktop** : <https://www.docker.com/products/docker-desktop>.
   - Windows : laissez l'option **WSL 2** cochée et redémarrez si l'installateur le demande.
   - Dans *Settings → Resources*, donnez au moins **4 Go de RAM** à Docker.
3. Récupérez le dépôt :

   ```powershell
   git clone https://github.com/aichaelhammoury/attendance-openstack.git
   cd attendance-openstack
   ```

4. Créez votre fichier `.env` à partir du modèle, puis remplacez `change-me` par un mot de passe de votre choix :

   ```powershell
   Copy-Item .env.example .env      # PowerShell
   # ou : cp .env.example .env      # Git Bash / macOS / Linux
   ```

   Le fichier `.env` est ignoré par Git (`.gitignore`). Ne le commitez jamais. Seul `.env.example`, qui ne contient aucun vrai mot de passe, est versionné.

## 2. Lancer

```powershell
docker compose -f docker-compose.dev.yml up -d
```

Le premier lancement télécharge environ 1,5 Go d'images, ce qui prend quelques minutes. Les lancements suivants durent quelques secondes.

Ce qui se passe au démarrage :

- PostgreSQL exécute `infra/db/init.sql` : activation de pgvector et création des 5 schémas `auth`, `students`, `faces`, `attendance` et `notification`. Ce script ne s'exécute qu'au **premier** démarrage.
- Le conteneur `kafka-init` attend que Kafka soit prêt, crée les **7 topics** de T09 (`docs/kafka-topics.md`) avec `infra/kafka/create-topics.sh`, puis s'arrête. C'est normal qu'il apparaisse comme `Exited (0)`.

## 3. Vérifier

### En une commande (Git Bash)

```bash
bash scripts/check-env-local.sh
```

Le script vérifie la base, pgvector, les 5 schémas, le broker, les 7 topics (dont les 6 partitions de `photo.stored`) et l'envoi puis la lecture d'une photo de test dans Swift. Il doit se terminer par `0 KO`.

### À la main

```powershell
# État des conteneurs : postgres, kafka et swift doivent être "healthy"
docker compose -f docker-compose.dev.yml ps

# PostgreSQL
docker exec -it attendance-postgres psql -U attendance -d attendance -c "\dn"
docker exec -it attendance-postgres psql -U attendance -d attendance -c "\dx"

# Kafka : liste des topics, puis détail de photo.stored
docker exec attendance-kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:29092 --list
docker exec attendance-kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:29092 --describe --topic photo.stored

# Swift : obtenir un jeton (dans PowerShell, utiliser curl.exe et non curl)
curl.exe -i -H "X-Auth-User: test:tester" -H "X-Auth-Key: testing" http://localhost:8080/auth/v1.0
```

Swift renvoie `X-Auth-Token` et `X-Storage-Url` (`http://.../v1/AUTH_test`). Vous pouvez ensuite créer un conteneur et envoyer un fichier :

```powershell
$T = "<X-Auth-Token>"
curl.exe -X PUT -H "X-Auth-Token: $T" http://localhost:8080/v1/AUTH_test/test-local
curl.exe -X PUT -H "X-Auth-Token: $T" -H "X-Delete-After: 300" -T .\ma-photo.jpg http://localhost:8080/v1/AUTH_test/test-local/ma-photo.jpg
curl.exe -H "X-Auth-Token: $T" http://localhost:8080/v1/AUTH_test/test-local
```

Ne commitez jamais de photo : `*.jpg`, `*.png` et `data/` sont ignorés (RGPD).

### Tester Kafka avec un message

```powershell
# Terminal 1 : écouter
docker exec -it attendance-kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server kafka:29092 --topic notification.send --from-beginning
# Terminal 2 : envoyer (taper un message puis Entrée, Ctrl+C pour quitter)
docker exec -it attendance-kafka /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server kafka:29092 --topic notification.send
```

## 4. Se connecter depuis votre code

| Outil | Paramètres |
| --- | --- |
| PostgreSQL | `postgresql://attendance:<mot de passe du .env>@localhost:5432/attendance` |
| Kafka | `bootstrap_servers="localhost:9092"` |
| Swift (python-swiftclient) | `authurl="http://localhost:8080/auth/v1.0"`, `user="test:tester"`, `key="testing"`, `auth_version="1"` |

Pour publier sur `photo.uploaded` (jusqu'à 10 Mo), réglez aussi le client : `max.request.size` (producteur) et `max.partition.fetch.bytes` (consommateur) à `10485760`. Le broker local est déjà configuré.

**Différence avec DevStack** : en local, Swift utilise l'authentification de test *tempauth* (v1). Sur DevStack, il passe par Keystone (v3) avec les utilisateurs de service de T07 (`svc-storage`…). Lisez donc ces paramètres depuis des variables d'environnement, jamais en dur dans le code.

## 5. Arrêter

```powershell
docker compose -f docker-compose.dev.yml stop      # arrête, garde tout
docker compose -f docker-compose.dev.yml down      # supprime les conteneurs, garde la base et Kafka
```

Les objets Swift sont perdus au `down`, ce qui suffit pour le développement.

### Repartir de zéro

```powershell
docker compose -f docker-compose.dev.yml down -v   # supprime aussi les volumes (base, topics)
docker compose -f docker-compose.dev.yml up -d     # init.sql et les topics sont recréés
```

Utilisez cette commande après une modification de `infra/db/init.sql`.

## 6. Problèmes fréquents

| Symptôme | Cause | Solution |
| --- | --- | --- |
| `error during connect` / `Cannot connect to the Docker daemon` | Docker Desktop n'est pas lancé | Démarrer Docker Desktop et attendre « Engine running » |
| `required variable POSTGRES_PASSWORD is missing` | Pas de fichier `.env` | `Copy-Item .env.example .env` |
| `Bind for 0.0.0.0:5432 failed: port is already allocated` | Un PostgreSQL est déjà installé sur le PC (ou un autre conteneur) | Changer `POSTGRES_PORT=5433` dans `.env`, ou arrêter l'autre service. Même chose pour `KAFKA_PORT` et `SWIFT_PORT` |
| Trouver qui occupe un port | — | `netstat -ano \| findstr :5432` puis `tasklist /FI "PID eq <pid>"` |
| `password authentication failed` après un changement de `.env` | Le mot de passe est fixé au premier démarrage | `down -v` puis `up -d` (voir « Repartir de zéro ») |
| Les schémas n'existent pas | Le volume existait avant `init.sql` | `down -v` puis `up -d` |
| `kafka-init` en erreur ou topics manquants | Kafka a mis trop de temps à démarrer | `docker compose -f docker-compose.dev.yml up kafka-init` |
| `/create-topics.sh: not found` ou `$'\r': command not found` | Fins de ligne Windows (CRLF) dans le script | `.gitattributes` force LF. Sinon, supprimer le fichier puis `git checkout -- infra/kafka/create-topics.sh` |
| `docker exec` dans Git Bash : `stat C:/Program Files/Git/opt/kafka/...: no such file` | Git Bash convertit les chemins `/opt/...` en chemins Windows | Lancer la commande dans PowerShell, ou la préfixer par `MSYS_NO_PATHCONV=1` (le script de vérification le fait déjà) |
| `docker: command not found` juste après l'installation | Le terminal a été ouvert avant l'installation | Fermer et rouvrir le terminal (ou VS Code) |
| Swift : `curl` répond avec une erreur PowerShell | Dans PowerShell 5, `curl` est un alias d'`Invoke-WebRequest` | Utiliser `curl.exe` |
| Swift `401 Unauthorized` | Mauvais identifiants | `test:tester` / `testing` (fixés par l'image) |
| Conteneur `unhealthy` ou qui redémarre | Manque de RAM | Docker Desktop → *Resources* → 4 Go minimum. Voir aussi `docker logs attendance-kafka` |
| Tout est lent sous Windows | WSL 2 désactivé | Docker Desktop → *Settings → General* → « Use the WSL 2 based engine » |

## 7. Tests par l'équipe

Chaque membre suit ce guide sur son PC et lance `bash scripts/check-env-local.sh`.

| Membre | OS | Date | Résultat | Remarque |
| --- | --- | --- | --- | --- |
| A | | | | |
| B | | | | |
| C | | | | |
| D | | | | |
| E | Windows 11 Pro, Docker Desktop 29.9.3 | 22/11/2026 | ✅ 15 OK, 0 KO | 2 corrections Git Bash intégrées (voir ai-prompts.md) |
