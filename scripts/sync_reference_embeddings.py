"""Compute SFace reference embeddings from Swift and synchronize them to pgvector."""

import argparse
from collections import defaultdict
import hashlib
import itertools
import os
from pathlib import Path
import re
import sys
import time
from uuid import UUID

import numpy as np

from face_features import decode_image, embeddings, load_models, normalize


MODEL_VERSION = "yunet-2023mar+sface-2021dec"
MODELS = Path(__file__).resolve().parents[1] / "data" / "models"


def reference_vector(contents, models, label):
    try:
        vectors = embeddings(decode_image(contents), *models)
    except ValueError as error:
        print(f"Photo ignorée {label}: {error}", file=sys.stderr)
        return None
    if len(vectors) != 1:
        print(f"Photo ignorée {label}: {len(vectors)} visage(s)", file=sys.stderr)
        return None
    return vectors[0]


def prototype(vectors, dimensions=None):
    if not vectors:
        return None
    if len({vector.size for vector in vectors}) != 1:
        raise ValueError("Dimensions incohérentes dans les sorties SFace")
    result = normalize(np.mean(vectors, axis=0))
    if dimensions is not None and result.size != dimensions:
        raise ValueError(f"SFace produit {result.size} dimensions, pgvector en attend {dimensions}")
    return result


def validate_local(root, models):
    groups = {}
    for directory in sorted(root.iterdir()):
        if not directory.is_dir():
            continue
        vectors = []
        for photo in sorted(directory.iterdir()):
            if photo.suffix.lower() in {".png", ".jpeg", ".jpg"}:
                vector = reference_vector(photo.read_bytes(), models, photo.name)
                if vector is not None:
                    vectors.append(vector)
        if vectors:
            groups[directory.name] = vectors
            mean = prototype(vectors)
            print(f"{directory.name}: {len(vectors)} portrait(s), {mean.size} dimensions, norme {np.linalg.norm(mean):.6f}")

    same = [float(left @ right) for vectors in groups.values()
            for left, right in itertools.combinations(vectors, 2)]
    different = [float(left @ right)
                 for first, second in itertools.combinations(groups.values(), 2)
                 for left in first for right in second]
    for label, scores in (("même étudiant", same), ("étudiants différents", different)):
        if not scores:
            raise ValueError(f"Il manque des paires pour la validation : {label}")
        print(f"Cosinus {label}: n={len(scores)}, moyenne={np.mean(scores):.4f}, min={min(scores):.4f}, max={max(scores):.4f}")


def snapshots(db, student):
    rows = db.execute(
        """
        SELECT candidates.student_id, p.swift_container, p.swift_object, p.checksum
        FROM (
            SELECT student_id FROM faces.reference_photos
            UNION
            SELECT student_id FROM faces.embeddings
            WHERE reference_photo_id IS NULL AND model_version = %(version)s
        ) AS candidates
        LEFT JOIN faces.reference_photos AS p
            ON p.student_id = candidates.student_id
            AND EXISTS (
                SELECT 1 FROM faces.consents AS c
                WHERE c.student_id = candidates.student_id
                    AND c.consented_at <= now() AND c.revoked_at IS NULL
            )
        WHERE (%(student)s::uuid IS NULL OR candidates.student_id = %(student)s::uuid)
        ORDER BY candidates.student_id, p.swift_container, p.swift_object
        """,
        {"student": student, "version": MODEL_VERSION},
    )
    result = defaultdict(list)
    for student_id, container, name, checksum in rows:
        references = result[student_id]
        if name is not None:
            references.append((container, name, checksum))
    return result


def synchronize(db, swift, student, references, dimensions, models):
    vectors = []
    for container, name, checksum in references:
        contents = swift.download_object(name, container=container)
        if hashlib.sha256(contents).hexdigest() != checksum:
            raise ValueError(f"Le SHA-256 de {container}/{name} diffère de PostgreSQL")
        vector = reference_vector(contents, models, name)
        if vector is not None:
            vectors.append(vector)
    result = prototype(vectors, dimensions)

    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                   (f"reference-embedding:{student}:{MODEL_VERSION}",))
        current = snapshots(db, student).get(student, [])
        if references != current:
            return False
        db.execute(
            """DELETE FROM faces.embeddings
               WHERE student_id = %s AND model_version = %s AND reference_photo_id IS NULL""",
            (student, MODEL_VERSION),
        )
        if result is not None:
            vector = "[" + ",".join(map(str, result.tolist())) + "]"
            stored = db.execute(
                """INSERT INTO faces.embeddings (student_id, vector, model_version)
                   VALUES (%s, %s::vector, %s)
                   RETURNING vector_dims(vector), vector::text""",
                (student, vector, MODEL_VERSION),
            ).fetchone()
            restored = np.fromstring(stored[1].strip("[]"), sep=",", dtype=np.float32)
            if stored[0] != result.size or not np.array_equal(restored, result):
                raise ValueError("Le vecteur relu depuis pgvector diffère du résultat SFace")
    print(f"{student}: {len(vectors)}/{len(references)} portrait(s) valide(s), "
          + ("vecteur enregistré et relu" if result is not None else "aucun vecteur"))
    return True


def sync_batch(db, swift, models, student, interval):
    column_type = db.execute(
        """SELECT format_type(atttypid, atttypmod) FROM pg_attribute
           WHERE attrelid = 'faces.embeddings'::regclass
             AND attname = 'vector' AND NOT attisdropped"""
    ).fetchone()
    match = re.fullmatch(r"(?:\w+\.)?vector\((\d+)\)", column_type[0] if column_type else "")
    if not match:
        raise ValueError("La migration T12 doit définir faces.embeddings.vector avec pgvector")
    dimensions = int(match[1])
    processed = {}
    while True:
        batch = snapshots(db, student)
        failed = False
        for student_id, references in batch.items():
            if processed.get(student_id) == references:
                continue
            try:
                if synchronize(db, swift, student_id, references, dimensions, models):
                    processed[student_id] = references
                else:
                    failed = True
                    print(f"{student_id}: références modifiées pendant le calcul", file=sys.stderr)
            except Exception as error:
                failed = True
                print(f"{student_id}: {error}", file=sys.stderr)
        processed = {key: value for key, value in processed.items() if key in batch}
        if interval is None:
            if not batch:
                print("Aucune référence ou agrégation à synchroniser")
            return int(failed)
        time.sleep(interval)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=MODELS)
    parser.add_argument("--validate-local", type=Path, metavar="DOSSIER")
    parser.add_argument("--cloud", default=os.getenv("OS_CLOUD", "attendance-swift"))
    parser.add_argument("--student", type=UUID)
    parser.add_argument("--watch", type=int, metavar="SECONDES")
    args = parser.parse_args()
    if args.watch is not None and args.watch < 1:
        parser.error("--watch doit être supérieur à zéro")
    models = load_models(args.models)
    if args.validate_local is not None:
        validate_local(args.validate_local, models)
        return 0

    if not os.getenv("ATTENDANCE_DATABASE_URL"):
        parser.error("Définir ATTENDANCE_DATABASE_URL avec l'accès PostgreSQL du projet")
    import openstack
    import psycopg

    with (openstack.connect(cloud=args.cloud) as cloud,
          psycopg.connect(os.environ["ATTENDANCE_DATABASE_URL"], autocommit=True) as db):
        return sync_batch(db, cloud.object_store, models, args.student, args.watch)


if __name__ == "__main__":
    sys.exit(main())
