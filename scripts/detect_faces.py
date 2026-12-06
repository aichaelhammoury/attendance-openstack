"""Entry point for the shared recognition code used by local sprint scripts."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services/face-recognition-service"))
from app.detect_faces import detect_faces  # noqa: E402,F401
