"""Objets partagés par les routes : réglages, contrôle JWT (guard.py de T17) et rôles requis."""

from app.config import get_settings
from app.guard import JwksKeySource, JwtGuard

settings = get_settings()
# Clé publique lue sur auth-service au premier jeton reçu, puis gardée en cache 1 h.
guard = JwtGuard(JwksKeySource(settings.jwks_url), issuer=settings.jwt_issuer)
# Contrat T04 : la consultation des étudiants est réservée aux admins et aux enseignants.
require_staff = guard.require_roles("admin", "teacher")
