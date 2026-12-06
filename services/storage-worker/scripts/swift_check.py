"""T21 — Vérification du storage-worker contre le Swift de DevStack (à lancer depuis l'hôte DevStack).

Utilise le vrai SwiftStore avec le compte svc-storage, puis vérifie avec un lecteur
(par défaut user-c, rôle swift-viewer sur le projet admin : docs/t11-swift.md ; VERIFY_USER pour changer).
  export OS_AUTH_URL=http://<hôte>/identity
  read -rsp "Mot de passe svc-storage : " OS_PASSWORD; export OS_PASSWORD
  python scripts/swift_check.py
L'objet de test est créé avec X-Delete-After: 60 ; il disparaît tout seul.
"""

import hashlib
import os
import pathlib
import sys
import time
import uuid

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from swiftclient.client import Connection  # noqa: E402
from swiftclient.exceptions import ClientException  # noqa: E402

from app.config import load_settings  # noqa: E402
from app.swift_store import SwiftStore  # noqa: E402

SECRETS = pathlib.Path.home() / "attendance-secrets" / "keystone-passwords.txt"
DELAY = 60
VERIFY_USER = os.environ.get("VERIFY_USER", "user-c")


def check(label: str, ok: bool, detail: str = "") -> bool:
    print(f"{'OK ' if ok else 'KO '} {label}{' : ' + detail if detail else ''}")
    return ok


def password_of(user: str) -> str:
    for line in SECRETS.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{user}:"):
            return line.split(":", 1)[1]
    sys.exit(f"mot de passe de {user} absent de {SECRETS}")


def main() -> int:
    settings = load_settings({**os.environ, "DATABASE_URL": "inutile-ici"})
    store = SwiftStore.from_settings(settings)
    results = []

    retention = store.retention_seconds(0)
    results.append(check("1. rétention lue sur le conteneur", retention == 30 * 86400, f"{retention} s"))

    data = b"\xff\xd8\xff\xe0" + os.urandom(2048)
    sha = hashlib.sha256(data).hexdigest()
    name = f"t21-check/{uuid.uuid4()}.jpg"
    store.put(name, data, "image/jpeg", sha, DELAY)
    results.append(check("2. écriture par svc-storage", True, f"{settings.swift_container}/{name}"))

    try:
        store.conn.head_object(settings.swift_container, name)
        check("3. svc-storage peut aussi relire les photos", True, "lecture autorisée par l'ACL")
    except ClientException as exc:
        check(
            "3. svc-storage ne peut pas relire les photos", exc.http_status == 403, f"HTTP {exc.http_status}"
        )

    verifier = Connection(
        authurl=settings.os_auth_url,
        user=VERIFY_USER,
        key=password_of(VERIFY_USER),
        auth_version="3",
        os_options={
            "project_name": settings.os_project_name,
            "user_domain_name": settings.os_user_domain_name,
            "project_domain_name": settings.os_project_domain_name,
        },
    )
    head = verifier.head_object(settings.swift_container, name)
    remaining = int(head.get("x-delete-at", "0")) - int(time.time())
    results.append(check("4a. X-Delete-At posé", 0 < remaining <= DELAY, f"expire dans {remaining} s"))
    results.append(check("4b. métadonnée SHA-256", head.get("x-object-meta-sha256") == sha))
    results.append(
        check("4c. ETag (MD5) vérifié par Swift", head.get("etag") == hashlib.md5(data).hexdigest())
    )

    print(f"... attente de {DELAY + 10} s pour l'expiration")
    time.sleep(DELAY + 10)
    try:
        verifier.head_object(settings.swift_container, name)
        results.append(check("5. objet expiré", False, "encore accessible"))
    except ClientException as exc:
        results.append(
            check("5. objet expiré (inaccessible)", exc.http_status == 404, f"HTTP {exc.http_status}")
        )

    print("Résultat :", "tout est conforme" if all(results) else "au moins un KO")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
