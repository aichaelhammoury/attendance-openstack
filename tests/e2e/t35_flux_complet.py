"""T35 (Sprint 07, E) — Test d'intégration du flux complet réel, sur le cluster DevStack.

Chemin testé, uniquement par les API publiques (comme l'application web) :

  1. auth-service      POST /api/auth/login                       → jeton de l'enseignant
  2. attendance-service POST /api/attendance/sessions             → séance neuve (liste officielle copiée)
  3. attendance-service POST /sessions/{id}/photos                → photo.uploaded (Kafka)
     puis POST /sessions/{id}/close : l'enseignant a fini d'envoyer ses photos (comme la page d'upload)
  4. storage-worker (Swift, photo.stored) → reconnaissance (faces.recognized) → attendance-service (T27)
     attente : GET /sessions/{id}/photos jusqu'à RECOGNIZED ou FAILED
  5. T32 : GET /sessions/{id}/attendance (409 tant que la comparaison n'est pas faite)
  6. comparaison avec la liste attendue (fichier CSV « cne;statut »)
  7. T32 : GET /sessions/{id}/export?format=csv et format=xlsx

Code de sortie : 0 si tout correspond, 1 sinon. Aucune dépendance hors de la bibliothèque standard.

Exemple (depuis un poste qui atteint l'Ingress, ou avec kubectl port-forward, voir docs/t35-integration.md) :

    python tests/e2e/t35_flux_complet.py \
        --base-url https://attendance.local --cacert infra/tls/attendance-ca.crt \
        --username teacher-demo --module-id 89f14e4a-84f9-563c-acb8-043489b17bba \
        --photo LN04_IMG_9719.png --attendu tests/e2e/attendus/ln04_img9719.csv

Le mot de passe est demandé au clavier (jamais en argument) ou lu dans la variable T35_PASSWORD.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import getpass
import http.client
import io
import json
import mimetypes
import os
import pathlib
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from dataclasses import dataclass, field

FINAL_PHOTO = {"RECOGNIZED", "FAILED"}


# --------------------------------------------------------------------------- comparaison (testée en CI)


def read_expected(text: str) -> dict[str, str]:
    """Liste attendue « cne;statut » (en-tête facultatif, lignes vides et # ignorées) → {cne: P|A}."""
    expected: dict[str, str] = {}
    for n, row in enumerate(csv.reader(io.StringIO(text), delimiter=";"), start=1):
        if not row or not row[0].strip() or row[0].strip().startswith("#"):
            continue
        cne, status = row[0].strip(), (row[1].strip().upper() if len(row) > 1 else "")
        if cne.lower() == "cne":
            continue
        if status not in ("P", "A"):
            raise ValueError(f"ligne {n} : statut « {status} » invalide (P ou A attendu)")
        if cne in expected:
            raise ValueError(f"ligne {n} : CNE {cne} en double")
        expected[cne] = status
    if not expected:
        raise ValueError("liste attendue vide")
    return expected


@dataclass
class Comparison:
    matches: list[str] = field(default_factory=list)
    false_present: list[str] = field(default_factory=list)  # attendu A, obtenu P
    false_absent: list[str] = field(default_factory=list)  # attendu P, obtenu A
    missing: list[str] = field(default_factory=list)  # attendu, absent de la feuille
    unexpected: list[str] = field(default_factory=list)  # sur la feuille, pas dans l'attendu
    matches_present: list[str] = field(default_factory=list)  # attendu P, obtenu P

    @property
    def ok(self) -> bool:
        return not (self.false_present or self.false_absent or self.missing or self.unexpected)

    def metrics(self) -> dict[str, float | int]:
        """Précision et rappel sur la classe « présent » (même définition que T33)."""
        tp = len(self.matches_present)
        fp, fn = len(self.false_present), len(self.false_absent)
        precision = tp / (tp + fp) if tp + fp else 1.0
        recall = tp / (tp + fn) if tp + fn else 1.0
        return {
            "vrais_presents": tp,
            "faux_presents": fp,
            "faux_absents": fn,
            "precision": round(precision, 3),
            "rappel": round(recall, 3),
        }


def compare(expected: dict[str, str], records: list[dict]) -> Comparison:
    got = {r["cne"]: r["status"] for r in records}
    result = Comparison()
    for cne, want in sorted(expected.items()):
        have = got.get(cne)
        if have is None:
            result.missing.append(cne)
        elif have == want:
            result.matches.append(cne)
            if want == "P":
                result.matches_present.append(cne)
        elif have == "P":
            result.false_present.append(cne)
        else:
            result.false_absent.append(cne)
    result.unexpected = sorted(set(got) - set(expected))
    return result


def check_csv_export(body: bytes, expected: dict[str, str]) -> list[str]:
    """Export CSV de T32 : colonnes cne;nom;prenom;statut, une ligne par étudiant attendu."""
    text = body.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text), delimiter=";"))
    errors: list[str] = []
    if not rows or [c.strip().lower() for c in rows[0][:4]] != ["cne", "nom", "prenom", "statut"]:
        errors.append(f"en-tête CSV inattendu : {rows[0] if rows else 'vide'}")
        return errors
    got = {r[0]: r[3] for r in rows[1:] if len(r) >= 4}
    for cne, want in expected.items():
        if got.get(cne) != want:
            errors.append(f"CSV : {cne} = {got.get(cne)}, attendu {want}")
    return errors


def check_xlsx_export(body: bytes) -> list[str]:
    """Un .xlsx est un zip qui contient au moins une feuille de calcul."""
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            names = z.namelist()
    except zipfile.BadZipFile:
        return ["Excel : le fichier n'est pas un .xlsx valide"]
    if not any(n.startswith("xl/worksheets/") for n in names):
        return ["Excel : aucune feuille dans le fichier"]
    return []


# --------------------------------------------------------------------------- client HTTP


class ApiError(Exception):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status} : {body[:300]}")
        self.status = status


class _ConnectTo(urllib.request.HTTPSHandler):
    """Ouvre la connexion TCP vers HOTE:PORT (ex. port-forward 127.0.0.1:8443) en gardant le nom du
    certificat (SNI et en-tête Host) de l'URL : même effet que curl --resolve, sans fichier hosts."""

    def __init__(self, target: str, context: ssl.SSLContext):
        super().__init__(context=context)
        host, _, port = target.rpartition(":")
        self.target = (host or "127.0.0.1", int(port))
        self.ctx = context

    def https_open(self, req):
        target, ctx = self.target, self.ctx

        class Conn(http.client.HTTPSConnection):
            def connect(self):
                sock = socket.create_connection(target, self.timeout)
                self.sock = ctx.wrap_socket(sock, server_hostname=self.host)

        return self.do_open(lambda host, **kw: Conn(host, timeout=kw.get("timeout")), req)


class Api:
    def __init__(self, base_url: str, cacert: str | None, insecure: bool, connect_to: str | None = None):
        self.base = base_url.rstrip("/")
        self.timeout = 30.0
        self.token: str | None = None
        if insecure:
            self.ctx = ssl._create_unverified_context()  # noqa: S323 — seulement avec --insecure
        else:
            self.ctx = ssl.create_default_context(cafile=cacert) if cacert else ssl.create_default_context()
            # Python ≥ 3.13 active VERIFY_X509_STRICT : il refuse la CA de T26, qui n'a pas l'extension
            # keyUsage. On retire seulement ce mode strict : la chaîne et le nom d'hôte restent vérifiés.
            self.ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
        handler = (
            _ConnectTo(connect_to, self.ctx) if connect_to else urllib.request.HTTPSHandler(context=self.ctx)
        )
        self.opener = urllib.request.build_opener(handler)

    def call(
        self,
        method: str,
        path: str,
        *,
        json_body=None,
        data: bytes | None = None,
        headers: dict | None = None,
    ) -> tuple[int, dict, bytes]:
        headers = dict(headers or {})
        if json_body is not None:
            data = json.dumps(json_body).encode()
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def json(self, method: str, path: str, expect: tuple[int, ...] = (200,), **kw):
        status, _, body = self.call(method, path, **kw)
        if status not in expect:
            raise ApiError(status, body.decode(errors="replace"))
        return json.loads(body) if body else None


def multipart(field_name: str, path: pathlib.Path) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="{field_name}"; '
        f'filename="{path.name}"\r\nContent-Type: {ctype}\r\n\r\n'
    ).encode()
    return head + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode(), boundary


# --------------------------------------------------------------------------- scénario


def step(msg: str) -> float:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)
    return time.monotonic()


def run(args) -> int:
    expected = read_expected(pathlib.Path(args.attendu).read_text(encoding="utf-8"))
    photos = [pathlib.Path(p) for p in args.photo]
    password = os.environ.get("T35_PASSWORD") or getpass.getpass(f"Mot de passe de {args.username} : ")
    api = Api(args.base_url, args.cacert, args.insecure, args.connect_to)
    t_start = step(
        f"Liste attendue : {len(expected)} étudiants, {sum(v == 'P' for v in expected.values())} présents"
    )

    # 1. Connexion
    pair = api.json("POST", "/api/auth/login", json_body={"username": args.username, "password": password})
    api.token = pair["access_token"]
    step(f"1. Connecté (auth-service) en tant que {args.username}")

    # 2. Séance neuve (ou existante avec --session-id)
    if args.session_id:
        session_id = args.session_id
    else:
        today = dt.date.today().isoformat()
        session = api.json(
            "POST",
            "/api/attendance/sessions",
            expect=(201,),
            json_body={
                "module_id": args.module_id,
                "date": today,
                "start_time": "08:30",
                "end_time": "10:30",
                "room": "T35",
            },
        )
        session_id = session["id"]
    step(f"2. Séance {session_id}")

    # 3. Upload des photos
    t_upload = time.monotonic()
    for p in photos:
        body, boundary = multipart("file", p)
        photo = api.json(
            "POST",
            f"/api/attendance/sessions/{session_id}/photos",
            expect=(202,),
            data=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Idempotency-Key": str(uuid.uuid4()),
            },
        )
        step(f"3. Photo {p.name} envoyée : {photo.get('id')} ({photo.get('status')})")
    closed = api.json("POST", f"/api/attendance/sessions/{session_id}/close")
    step(f"3. Séance terminée (plus de photo) : {closed.get('status')}")

    # 4. Attente du traitement (Swift → reconnaissance → T27)
    deadline = time.monotonic() + args.timeout
    states: list[str] = []
    while time.monotonic() < deadline:
        items = api.json("GET", f"/api/attendance/sessions/{session_id}/photos")
        states = [i["status"] for i in items]
        if len(states) >= len(photos) and all(s in FINAL_PHOTO for s in states):
            break
        time.sleep(3)
    else:
        print(f"ÉCHEC : photos non traitées après {args.timeout} s (états : {states})")
        return 1
    t_recognized = step(f"4. Photos traitées en {time.monotonic() - t_upload:.0f} s : {states}")
    if "FAILED" in states:
        print("ÉCHEC : une photo est en FAILED (voir les journaux de la reconnaissance)")
        return 1

    # 5. Liste P/A (T32) : 409 tant que la comparaison n'est pas faite
    sheet = None
    while time.monotonic() < deadline:
        status, _, body = api.call("GET", f"/api/attendance/sessions/{session_id}/attendance")
        if status == 200:
            sheet = json.loads(body)
            break
        if status == 404:
            print("ÉCHEC : GET /attendance renvoie 404 (T32 pas encore déployée ?)")
            return 1
        if status != 409:
            raise ApiError(status, body.decode(errors="replace"))
        time.sleep(3)
    if sheet is None:
        print(f"ÉCHEC : liste P/A non produite après {args.timeout} s")
        return 1
    step(
        f"5. Liste P/A produite {time.monotonic() - t_recognized:.0f} s après la reconnaissance : "
        f"{sheet.get('counts')}"
    )

    # 6. Comparaison
    result = compare(expected, sheet["records"])
    m = result.metrics()
    print(
        f"6. Comparaison : {len(result.matches)}/{len(expected)} statuts corrects ; "
        f"précision {m['precision']}, rappel {m['rappel']}"
    )
    for label, items in (
        ("Faux présents (attendu A, obtenu P)", result.false_present),
        ("Faux absents (attendu P, obtenu A)", result.false_absent),
        ("Absents de la feuille", result.missing),
        ("Sur la feuille mais pas dans l'attendu", result.unexpected),
    ):
        if items:
            print(f"   {label} : {', '.join(items)}")
    if sheet.get("flagged"):
        print(f"   Signalés (reconnus mais pas sur la liste officielle) : {len(sheet['flagged'])}")

    # 7. Exports
    errors: list[str] = []
    for fmt in ("csv", "xlsx"):
        status, headers, body = api.call("GET", f"/api/attendance/sessions/{session_id}/export?format={fmt}")
        if status != 200:
            errors.append(f"export {fmt} : HTTP {status}")
            continue
        errors += check_csv_export(body, expected) if fmt == "csv" else check_xlsx_export(body)
        name = headers.get("Content-Disposition", "")
        step(f"7. Export {fmt} : {len(body)} octets {name}")
        if args.save_dir:
            out = pathlib.Path(args.save_dir)
            out.mkdir(parents=True, exist_ok=True)
            (out / f"t35-{session_id}.{fmt}").write_bytes(body)
    for e in errors:
        print(f"   ÉCHEC {e}")

    ok = result.ok and not errors
    verdict = "RÉUSSI" if ok else "ÉCHEC"
    print(f"\n{verdict} : flux complet en {time.monotonic() - t_start:.0f} s, séance {session_id}")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base-url", default=os.getenv("T35_BASE_URL", "https://attendance.local"))
    p.add_argument("--cacert", default="infra/tls/attendance-ca.crt", help="CA de l'Ingress (T26)")
    p.add_argument("--insecure", action="store_true", help="ne pas vérifier le certificat (déconseillé)")
    p.add_argument(
        "--connect-to",
        metavar="HOTE:PORT",
        help="se connecter ici en gardant le nom du certificat (ex. 127.0.0.1:8443 avec un port-forward)",
    )
    p.add_argument("--username", required=True, help="compte Keystone de l'enseignant du module")
    p.add_argument("--module-id", help="module dont l'enseignant est responsable (nouvelle séance)")
    p.add_argument("--session-id", help="séance existante au lieu d'en créer une")
    p.add_argument("--photo", action="append", required=True, help="photo de groupe (répétable, 5 au plus)")
    p.add_argument("--attendu", required=True, help="CSV « cne;statut » de la liste attendue")
    p.add_argument("--timeout", type=float, default=300, help="attente maximale en secondes")
    p.add_argument("--save-dir", help="dossier où garder les exports CSV et Excel")
    args = p.parse_args(argv)
    if not args.module_id and not args.session_id:
        p.error("--module-id ou --session-id est obligatoire")
    if args.cacert and not pathlib.Path(args.cacert).exists():
        args.cacert = None
    try:
        return run(args)
    except (ApiError, ValueError, urllib.error.URLError) as exc:
        print(f"ÉCHEC : {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
