"""Appels à Keystone (T07) : vérifier un mot de passe et lire les rôles sur le projet « attendance ».

auth-service ne stocke aucun mot de passe : il demande à Keystone (POST /v3/auth/tokens),
puis traduit les rôles Keystone en rôles de l'application (teacher, admin, service).
"""

from dataclasses import dataclass

import httpx

from app.config import Settings


class KeystoneError(Exception):
    """Base des erreurs liées à Keystone."""


class InvalidCredentials(KeystoneError):
    """Nom d'utilisateur ou mot de passe incorrect (-> 401)."""


class NoProjectRole(KeystoneError):
    """Identifiants corrects, mais aucun rôle utile sur le projet (-> 403)."""


class KeystoneUnavailable(KeystoneError):
    """Keystone ne répond pas ou répond mal (-> 503)."""


@dataclass(frozen=True)
class Identity:
    """Ce que Keystone nous apprend sur l'utilisateur."""

    id: str  # ID utilisateur Keystone (devient « sub » dans le JWT)
    username: str
    email: str | None
    keystone_roles: list[str]  # rôles bruts sur le projet, ex. ["member", "teacher"]
    roles: list[str]  # rôles de l'application, ex. ["teacher"]


def map_roles(keystone_roles: list[str], role_map: dict[str, str]) -> list[str]:
    """Traduit les rôles Keystone ; les rôles sans équivalent (member, reader…) sont ignorés."""
    return sorted({role_map[role] for role in keystone_roles if role in role_map})


def _password_body(username: str, password: str, settings: Settings, scoped: bool) -> dict:
    """Corps de POST /v3/auth/tokens (méthode « password »)."""
    user = {"name": username, "domain": {"name": settings.keystone_user_domain}, "password": password}
    body: dict = {"auth": {"identity": {"methods": ["password"], "password": {"user": user}}}}
    if scoped:
        # Jeton limité au projet : Keystone renvoie alors les rôles sur ce projet.
        project = {"name": settings.keystone_project, "domain": {"name": settings.keystone_project_domain}}
        body["auth"]["scope"] = {"project": project}
    return body


async def _read_email(
    client: httpx.AsyncClient, settings: Settings, user_id: str, token: str
) -> str | None:
    """L'e-mail n'est pas dans le jeton : on lit le profil (un utilisateur peut lire le sien)."""
    try:
        url = f"{settings.keystone_url}/users/{user_id}"
        response = await client.get(url, headers={"X-Auth-Token": token})
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    return response.json().get("user", {}).get("email")


async def authenticate(
    username: str, password: str, settings: Settings, client: httpx.AsyncClient
) -> Identity:
    """Vérifie les identifiants auprès de Keystone et renvoie l'identité avec les rôles traduits."""
    url = f"{settings.keystone_url}/auth/tokens"
    try:
        response = await client.post(url, json=_password_body(username, password, settings, scoped=True))
        if response.status_code in (400, 401):
            # 401 veut dire « mauvais mot de passe » OU « aucun rôle sur le projet ».
            # Un second essai sans projet fait la différence.
            unscoped = await client.post(url, json=_password_body(username, password, settings, scoped=False))
            if unscoped.status_code == 201:
                raise NoProjectRole(f"{username} n'a aucun rôle sur le projet {settings.keystone_project}")
            raise InvalidCredentials("identifiants invalides")
        if response.status_code != 201:
            raise KeystoneUnavailable(f"réponse inattendue de Keystone : HTTP {response.status_code}")

        token = response.json()["token"]
        user = token["user"]
        email = await _read_email(client, settings, user["id"], response.headers.get("X-Subject-Token", ""))
    except httpx.HTTPError as exc:  # connexion refusée, délai dépassé…
        raise KeystoneUnavailable(f"Keystone injoignable : {exc}") from exc

    keystone_roles = sorted(role["name"] for role in token.get("roles", []))
    roles = map_roles(keystone_roles, settings.role_map)
    if not roles:
        raise NoProjectRole(f"{username} a seulement {keystone_roles} : aucun rôle de l'application")
    return Identity(
        id=user["id"], username=user["name"], email=email, keystone_roles=keystone_roles, roles=roles
    )


if __name__ == "__main__":
    # Test manuel contre le vrai Keystone :  python -m app.keystone prof-test
    # Le mot de passe est demandé sans être affiché ; il n'apparaît pas dans l'historique.
    import asyncio
    import getpass
    import sys

    from app.config import get_settings

    async def _check(username: str) -> None:
        settings = get_settings()
        password = getpass.getpass(f"Mot de passe de {username} : ")
        async with httpx.AsyncClient(timeout=settings.keystone_timeout) as client:
            try:
                identity = await authenticate(username, password, settings, client)
            except KeystoneError as exc:
                print(f"{type(exc).__name__} : {exc}")
                return
        print(f"OK  id={identity.id}  username={identity.username}  email={identity.email}")
        print(f"    rôles Keystone={identity.keystone_roles}  ->  rôles appli={identity.roles}")

    asyncio.run(_check(sys.argv[1] if len(sys.argv) > 1 else "prof-test"))
