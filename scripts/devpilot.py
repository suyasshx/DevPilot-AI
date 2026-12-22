#!/usr/bin/env python3
"""Test an API against its OpenAPI contract. See backend/app/cli.py, or run with --help."""

import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
# Nothing here signs tokens or serves requests; this only keeps the server's start-up warning quiet.
os.environ.setdefault("SECRET_KEY", secrets.token_urlsafe(48))

from app.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
