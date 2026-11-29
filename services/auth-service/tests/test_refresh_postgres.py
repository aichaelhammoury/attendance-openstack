"""Mêmes règles avec la vraie table auth.refresh_tokens.

Ignoré par défaut (la CI n'a pas PostgreSQL). Pour le lancer en local, après Flyway (V1 + V2) :
    TEST_DATABASE_URL=postgresql://attendance:<mot de passe>@127.0.0.1:5432/attendance pytest -q
"""

import os

import pytest

from app.keystone import Identity
from app.refresh_store import InvalidRefreshToken, PostgresRefreshStore, RefreshTokenReused

URL = os.getenv("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini")

PROF = Identity(id="test-pg-u1", username="prof-test", email=None, keystone_roles=[], roles=["teacher"])


@pytest.fixture
def store():
    store = PostgresRefreshStore(URL)
    yield store
    with store._connect() as conn:  # nettoyage des lignes de test
        conn.execute("DELETE FROM auth.refresh_tokens WHERE user_id = %s", (PROF.id,))


def test_rotation_et_identite(store):
    token = store.create(PROF, ttl=60)
    identity, new_token = store.rotate(token, ttl=60)
    assert identity.id == PROF.id
    assert identity.roles == ["teacher"]
    assert new_token != token


def test_reutilisation_detectee(store):
    token = store.create(PROF, ttl=60)
    _, new_token = store.rotate(token, ttl=60)
    with pytest.raises(RefreshTokenReused):
        store.rotate(token, ttl=60)
    with pytest.raises(InvalidRefreshToken):
        store.rotate(new_token, ttl=60)


def test_expire_et_logout(store):
    expired = store.create(PROF, ttl=-1)
    with pytest.raises(InvalidRefreshToken):
        store.rotate(expired, ttl=60)
    token = store.create(PROF, ttl=60)
    store.revoke(token)
    with pytest.raises(InvalidRefreshToken):
        store.rotate(token, ttl=60)


def test_jeton_jamais_stocke_en_clair(store):
    token = store.create(PROF, ttl=60)
    with store._connect() as conn:
        sql = "SELECT token_hash FROM auth.refresh_tokens WHERE user_id = %s"
        rows = conn.execute(sql, (PROF.id,)).fetchall()
    assert all(token not in row[0] for row in rows)
