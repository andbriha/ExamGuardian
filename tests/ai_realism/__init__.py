"""Realistic, tag-driven AI evaluation framework for ExamGuardian."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile

# Redirect Inference SQLite bootstrap paths to OS temp before submodules import `core.outbox` or `core.verification`
_TMP_DIR = Path(tempfile.gettempdir())
os.environ.setdefault("OBSERVATION_STATE_PATH", str(_TMP_DIR / "examguardian_ai_realism_obs_boot.sqlite3"))
os.environ.setdefault("VERIFICATION_STATE_PATH", str(_TMP_DIR / "examguardian_ai_realism_ver_boot.sqlite3"))
