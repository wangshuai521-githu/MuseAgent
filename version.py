"""Portable run fingerprints for comparing program behavior and instruction changes."""

from __future__ import annotations

import hashlib
from pathlib import Path

VERSION = "1.2.0"


def fingerprint(files):
    h = hashlib.sha256()
    root = Path(__file__).resolve().parent
    for filename in files:
        h.update(filename.encode("utf8") + b"\0")
        h.update((root / filename).read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()[:16]


POLICY_HASH = fingerprint(
    (
        "actions.py",
        "budgets.py",
        "checks.py",
        "delivery.py",
        "evaluator.py",
        "evidence.py",
        "exhibitors.py",
        "file_checks.py",
        "harness.py",
        "models.py",
        "prompts.py",
        "purchasing.py",
        "server.py",
        "storage.py",
        "terms.py",
        "version.py",
    )
)
PROMPT_HASH = fingerprint(("delivery.py", "harness.py", "prompts.py"))
