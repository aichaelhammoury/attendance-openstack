"""Limite des tentatives de connexion (contrat T04 : 5 par minute et par adresse IP -> 429).

Protège contre la force brute : essayer des milliers de mots de passe à la suite.
Fenêtre glissante : on garde l'heure des tentatives de la dernière minute pour chaque adresse.

Limite connue : le compteur est en mémoire, donc propre à chaque copie du service. Avec plusieurs
pods sur Kubernetes, il faudrait un compteur partagé (Redis), ou la limite de la passerelle (T26).
"""

import math
import time
from collections import deque
from collections.abc import Callable
from functools import lru_cache

from app.config import get_settings


class RateLimiter:
    def __init__(self, limit: int, window: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit, self.window, self._clock = limit, window, clock
        self._hits: dict[str, deque[float]] = {}

    def hit(self, key: str) -> int | None:
        """Compte une tentative. Renvoie None si elle est permise, sinon les secondes à attendre."""
        now = self._clock()
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - self.window:  # oublie les tentatives de plus d'une minute
            hits.popleft()
        if len(hits) >= self.limit:
            return max(1, math.ceil(hits[0] + self.window - now))
        hits.append(now)
        return None

    def reset(self) -> None:
        self._hits.clear()


@lru_cache
def get_login_limiter() -> RateLimiter:
    settings = get_settings()
    return RateLimiter(settings.login_rate_limit, settings.login_rate_window)
