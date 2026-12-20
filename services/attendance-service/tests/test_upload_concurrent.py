"""Envois simultanés (défaut trouvé par le test de charge T40) : un envoi lent ne bloque pas le service."""

import asyncio
import threading
import time

import httpx
import pytest

from app import main
from app.events import KafkaPublisher, PublishError
from tests.conftest import SESSION, auth, jpeg

URL = f"/api/attendance/sessions/{SESSION}/photos"


def test_health_live_repond_pendant_un_envoi_lent(client, publisher):
    """Sans cela, Kubernetes croit le pod bloqué et le redémarre (sonde liveness)."""
    started, release = threading.Event(), threading.Event()

    def slow_publish(*_args):
        started.set()
        release.wait(3)  # Kafka tarde à confirmer

    publisher.publish_photo = slow_publish

    async def scenario():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            files = {"file": ("classe.jpg", jpeg(), "image/jpeg")}
            upload = asyncio.create_task(http.post(URL, files=files, headers=auth()))
            while not started.is_set() and not upload.done():
                await asyncio.sleep(0.01)
            live = await http.get("/health/live")
            pending = not upload.done()
            release.set()
            return live, pending, await upload

    live, pending, upload = asyncio.run(scenario())
    assert live.status_code == 200
    assert pending, "l'envoi s'est terminé avant la réponse de /health/live : il bloquait le service"
    assert upload.status_code == 202


def test_envois_simultanes_limites(client, publisher):
    """Chaque envoi tient une connexion PostgreSQL : jamais plus de MAX_PARALLEL_UPLOADS à la fois."""
    lock, running, peak = threading.Lock(), 0, 0

    def publish(*_args):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with lock:
            running -= 1

    publisher.publish_photo = publish

    async def scenario():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            return await asyncio.gather(
                *(
                    http.post(URL, files={"file": ("c.jpg", jpeg(), "image/jpeg")}, headers=auth())
                    for _ in range(main.MAX_PARALLEL_UPLOADS * 3)
                )
            )

    codes = [r.status_code for r in asyncio.run(scenario())]
    assert set(codes) <= {202, 409}
    assert 1 < peak <= main.MAX_PARALLEL_UPLOADS


# --- Accusé de réception Kafka ------------------------------------------------------------------
class FakeProducer:
    """Comme confluent_kafka : l'accusé d'un message peut être servi par le poll() d'un AUTRE envoi."""

    def __init__(self, delay: float | None, error=None) -> None:
        self.delay, self.error = delay, error

    def produce(self, _topic, key, value, headers, on_delivery):
        if self.delay is not None:
            threading.Timer(self.delay, on_delivery, (self.error, None)).start()

    def poll(self, timeout):
        time.sleep(min(timeout, 0.01))
        return 0

    def flush(self, _timeout):
        return 0  # file vue comme vide, alors que l'accusé est encore en cours dans l'autre envoi


def kafka(delay, error=None, timeout=1.0) -> KafkaPublisher:
    publisher = KafkaPublisher.__new__(KafkaPublisher)  # sans broker ni bibliothèque Kafka
    publisher._timeout_s, publisher._producer = timeout, FakeProducer(delay, error)
    return publisher


def test_accuse_recu_par_un_autre_envoi():
    kafka(0.1).publish_photo(SESSION, b"x", {})  # ne doit pas lever d'erreur


def test_accuse_en_erreur():
    with pytest.raises(PublishError, match="refus"):
        kafka(0.05, error="refus").publish_photo(SESSION, b"x", {})


def test_accuse_jamais_recu():
    with pytest.raises(PublishError, match="à temps"):
        kafka(None, timeout=0.1).publish_photo(SESSION, b"x", {})
