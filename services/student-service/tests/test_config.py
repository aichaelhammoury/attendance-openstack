from app.config import Settings, get_settings


def test_valeurs_par_defaut(monkeypatch):
    for name in ("DATABASE_URL", "JWKS_URL", "JWT_ISSUER"):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    s = get_settings()
    assert s.jwks_url.endswith("/api/auth/.well-known/jwks.json")
    assert s.jwt_issuer == "attendance-auth-service"


def test_mot_de_passe_jamais_affiche():
    s = Settings(database_url="host=db user=students password=secret")
    assert "secret" not in repr(s)
