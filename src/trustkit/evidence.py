"""Append-only, hash-chained evidence store: evidence/files/* + evidence/manifest.jsonl."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

GENESIS = "0" * 64


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canon(d: dict) -> str:
    return json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class EvidenceStore:
    def __init__(self, client_dir: Path):
        self.root = Path(client_dir) / "evidence"
        self.manifest = self.root / "manifest.jsonl"

    def entries(self) -> list[dict]:
        if not self.manifest.exists():
            return []
        lines = self.manifest.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]

    def head(self) -> str:
        e = self.entries()
        return e[-1]["entry_hash"] if e else GENESIS

    def add_bytes(self, data: bytes, *, name: str, meta: dict, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        existing = self.entries()
        seq = len(existing) + 1
        prev = existing[-1]["entry_hash"] if existing else GENESIS
        safe = re.sub(r"[^A-Za-z0-9._-]+", "-", name)[:80]
        rel = f"files/{now:%Y-%m-%d}_{seq:06d}_{safe}"
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        entry = {"seq": seq, "id": f"EV-{seq:06d}", "path": rel, "sha256": sha256(data),
                 "collected_at": now.isoformat(timespec="seconds"), **meta, "prev_hash": prev}
        entry["entry_hash"] = sha256(_canon(entry).encode("utf-8"))
        with self.manifest.open("a", encoding="utf-8", newline="\n") as f:
            f.write(_canon(entry) + "\n")
        return entry

    def verify(self) -> list[str]:
        problems, prev = [], GENESIS
        for i, e in enumerate(self.entries(), start=1):
            body = {k: v for k, v in e.items() if k != "entry_hash"}
            if e.get("seq") != i:
                problems.append(f"{e.get('id')}: seq gap (expected {i})")
            if e.get("prev_hash") != prev:
                problems.append(f"{e.get('id')}: chain broken")
            if sha256(_canon(body).encode("utf-8")) != e.get("entry_hash"):
                problems.append(f"{e.get('id')}: entry modified")
            p = self.root / e["path"]
            if not p.exists():
                problems.append(f"{e['id']}: file missing {e['path']}")
            elif sha256(p.read_bytes()) != e["sha256"]:
                problems.append(f"{e['id']}: file hash mismatch")
            prev = e.get("entry_hash")
        return problems
