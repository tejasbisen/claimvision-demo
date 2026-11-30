"""Append-only records on local disk: one line per assessment, one line per
piece of adjuster feedback. In production this is the claims data platform;
here it is JSONL so the audit trail and the feedback loop are real and visible.

Images are NOT stored, only their SHA-256, so the prototype holds no claimant
photos at rest."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _append(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock, path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def log_assessment(audit_dir: Path, record: dict) -> None:
    _append(audit_dir / "assessments.jsonl", {"logged_at": _now(), **record})


def log_feedback(audit_dir: Path, record: dict) -> None:
    _append(audit_dir / "feedback.jsonl", {"logged_at": _now(), **record})


def last_assessment_for(audit_dir: Path, sha256: str, prompt_version: str, rate_card_version: str) -> Optional[dict]:
    """Most recent stored result for the same image under the same prompt and
    rate card. A changed prompt or rate card is a cache miss by design."""
    path = audit_dir / "assessments.jsonl"
    if not path.exists():
        return None
    found = None
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            meta = rec.get("meta", {})
            if (meta.get("image_sha256") == sha256 and meta.get("prompt_version") == prompt_version
                    and meta.get("rate_card_version") == rate_card_version and meta.get("served_from") == "model"):
                found = rec
    return found


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out
