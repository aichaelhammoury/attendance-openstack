"""Réglages communs à tous les tests."""

import pytest

from app.rate_limit import get_login_limiter


@pytest.fixture(autouse=True)
def compteur_de_tentatives_a_zero():
    """Chaque test repart avec un compteur vide : sinon les connexions des tests précédents
    (même adresse « testclient ») déclencheraient la limite de 5 par minute."""
    get_login_limiter().reset()
    yield
    get_login_limiter().reset()
