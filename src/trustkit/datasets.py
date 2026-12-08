"""Normalised datasets: pull from declarative HTTP connectors or CSV, pseudonymise, snapshot as evidence.

Snapshots: <client>/datasets/<dataset>/<source>/<YYYY-MM-DD>.jsonl (one record per line).
Identity map (person_id -> email) and the HMAC salt stay local and git-ignored.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import jmespath

from .evidence import EvidenceStore
from .models import DATASET_SCHEMA, ConnectorSpec, DatasetSpec, Integration, Program
from .readonly import assert_http_read_only
from .redact import redact

Fetch = Callable[[str, str, dict, dict, Any], tuple[int, dict, Any]]
LOWER_FIELDS = {"status", "severity", "os", "result", "visibility", "employment_type"}
EMAIL_FIELDS = {"email": "person_id", "manager_email": "manager_id"}
_LINK_NEXT = re.compile(r'<([^>]+)>\s*;\s*rel="?next"?')


# ----------------------------------------------------------------------------- pseudonymisation
def _salt(client_dir: Path) -> bytes:
    d = Path(client_dir) / "datasets"
    d.mkdir(parents=True, exist_ok=True)
    gi = d / ".gitignore"
    if not gi.exists():
        gi.write_text(".salt\n_identities.jsonl\n", encoding="utf-8")
    f = d / ".salt"
    if not f.exists():
        f.write_text(secrets.token_hex(32), encoding="utf-8")
    return f.read_text(encoding="utf-8").strip().encode()


def person_id(salt: bytes, email: str) -> str:
    return hmac.new(salt, email.strip().lower().encode(), hashlib.sha256).hexdigest()[:16]


def _pseudonymise(rows: list[dict], client_dir: Path, enabled: bool) -> list[dict]:
    if not enabled:
        return rows
    salt = _salt(client_dir)
    ids_file = Path(client_dir) / "datasets" / "_identities.jsonl"
    known = set()
    if ids_file.exists():
        known = {json.loads(l)["person_id"] for l in ids_file.read_text(encoding="utf-8").splitlines() if l.strip()}
    new_ids = []
    out = []
    for r in rows:
        r = dict(r)
        for src, dst in EMAIL_FIELDS.items():
            val = r.pop(src, None)
            if isinstance(val, str) and val.strip():
                pid = person_id(salt, val)
                r[dst] = pid
                if pid not in known:
                    known.add(pid)
                    new_ids.append({"person_id": pid, "email": val.strip().lower()})
        out.append(r)
    if new_ids:
        with ids_file.open("a", encoding="utf-8", newline="\n") as f:
            for row in new_ids:
                f.write(json.dumps(row) + "\n")
    return out


def identities(client_dir: Path) -> dict[str, str]:
    """person_id -> email, for local re-identification only (auditor export). Never send to an LLM."""
    f = Path(client_dir) / "datasets" / "_identities.jsonl"
    if not f.exists():
        return {}
    rows = [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
    return {r["person_id"]: r["email"] for r in rows}


# ----------------------------------------------------------------------------- normalisation
def normalize(records: list[dict], fields: dict[str, str], constants: dict[str, Any], source: str) -> list[dict]:
    rows = []
    for rec in records:
        row: dict[str, Any] = {}
        for name, expr in fields.items():
            val = jmespath.search(expr, rec) if expr else None
            if name in LOWER_FIELDS and isinstance(val, str):
                val = val.strip().lower()
            row[name] = val
        for k, v in constants.items():
            row.setdefault(k, v)
        row["source"] = source
        rows.append(row)
    return rows


def write_snapshot(client_dir: Path, store: EvidenceStore, program: Program, dataset: str, source: str,
                   rows: list[dict], now: datetime | None = None, method: str = "") -> dict:
    now = now or datetime.now(timezone.utc)
    rows = _pseudonymise(rows, client_dir, program.pseudonymize)
    d = Path(client_dir) / "datasets" / dataset / source
    d.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r, sort_keys=True, default=str) + "\n" for r in rows)
    text = redact(text, mask_emails=program.redact_emails)
    path = d / f"{now:%Y-%m-%d}.jsonl"
    path.write_text(text, encoding="utf-8", newline="\n")
    return store.add_bytes(text.encode("utf-8"), name=f"dataset-{dataset}-{source}.jsonl", now=now, meta={
        "source": source, "dataset": dataset, "records": len(rows), "snapshot": path.relative_to(client_dir).as_posix(),
        "method": method or f"snapshot {dataset} from {source}"})


def latest_snapshots(client_dir: Path, dataset: str) -> list[Path]:
    root = Path(client_dir) / "datasets" / dataset
    if not root.exists():
        return []
    out = []
    for src in sorted(p for p in root.iterdir() if p.is_dir()):
        files = sorted(src.glob("*.jsonl"))
        if files:
            out.append(files[-1])
    return out


def read_snapshot(path: Path) -> list[dict]:
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


# ----------------------------------------------------------------------------- HTTP sync
def default_fetch(method: str, url: str, headers: dict, params: dict, json_body: Any) -> tuple[int, dict, Any]:
    import httpx

    with httpx.Client(timeout=30, follow_redirects=False) as client:
        r = client.request(method, url, headers=headers, params=params or None, json=json_body)
    try:
        body = r.json()
    except ValueError:
        body = None
    return r.status_code, {k.lower(): v for k, v in r.headers.items()}, body


def _fmt(template: str, settings: dict[str, str]) -> str:
    from types import SimpleNamespace
    return template.format(settings=SimpleNamespace(**settings))


def _auth_headers(conn: ConnectorSpec, secret: str) -> dict[str, str]:
    if conn.auth.type == "basic":
        token = base64.b64encode(secret.encode()).decode()     # secret is "user:password" or "token:"
        return {"Authorization": f"Basic {token}"}
    return {conn.auth.header: f"{conn.auth.prefix}{secret}"}


def _fetch_dataset(conn: ConnectorSpec, spec: DatasetSpec, settings: dict, headers: dict, fetch: Fetch) -> list[dict]:
    base = _fmt(conn.base_url, settings).rstrip("/")
    url = base + _fmt(spec.request.path, settings)
    params = {k: _fmt(v, settings) for k, v in spec.request.params.items()}
    body = {"query": spec.request.graphql} if spec.request.graphql else None
    records: list[dict] = []
    page = 1
    for _ in range(spec.paginate.max_pages):
        assert_http_read_only(conn.allowed_host_suffix, spec.request.method, url, spec.request.graphql)
        status, resp_headers, data = fetch(spec.request.method, url, headers, params, body)
        if not 200 <= status < 300:
            raise ValueError(f"{conn.id}/{spec.name}: HTTP {status}")    # never include body/headers
        batch = jmespath.search(spec.records, data) or []
        if not isinstance(batch, list):
            raise ValueError(f"{conn.id}/{spec.name}: 'records' did not select a list")
        records.extend(batch)
        pg = spec.paginate
        if pg.type == "none" or not batch:
            break
        if pg.type == "link_header":
            m = _LINK_NEXT.search(resp_headers.get("link", ""))
            if not m:
                break
            url, params = m.group(1), {}
        elif pg.type == "next_url":
            nxt = jmespath.search(pg.cursor_path or "", data)
            if not nxt:
                break
            url, params = str(nxt), {}
        elif pg.type == "cursor":
            cur = jmespath.search(pg.cursor_path or "", data)
            if not cur:
                break
            if spec.request.graphql:
                body = {"query": spec.request.graphql, "variables": {"cursor": cur}}
            else:
                params = {**params, (pg.cursor_param or "cursor"): str(cur)}
        elif pg.type == "page":
            page += 1
            params = {**params, (pg.page_param or "page"): str(page)}
    return records


def sync_connector(conn: ConnectorSpec, integration: Integration, client_dir: Path, store: EvidenceStore,
                   program: Program, fetch: Fetch = default_fetch, now: datetime | None = None) -> list[dict]:
    missing = [s for s in conn.settings_required if s not in integration.settings]
    if missing:
        raise ValueError(f"{conn.id}: missing settings {', '.join(missing)} in program.yaml integrations")
    secret = os.environ.get(integration.secret_env)
    if not secret:
        raise ValueError(f"env var {integration.secret_env} is not set (needed for connector {conn.id})")
    headers = {"Accept": "application/json", "User-Agent": "trustkit/0.1 (read-only)", **_auth_headers(conn, secret)}
    entries = []
    for spec in conn.datasets:
        records = _fetch_dataset(conn, spec, integration.settings, headers, fetch)
        rows = normalize(records, spec.fields, spec.constants, conn.id)
        entries.append(write_snapshot(client_dir, store, program, spec.name, conn.id, rows, now=now,
                                      method=f"GET {conn.id}:{spec.request.path} (read-only, {len(rows)} records)"))
    return entries


def sync_all(c) -> list[str]:
    """Sync every configured integration for a client context. Returns error lines."""
    errors = []
    for cid, integ in c.program.integrations.items():
        conn = c.catalog.connectors.get(cid)
        if conn is None:
            errors.append(f"SYNC-ERROR {cid}: no such connector in catalog")
            continue
        try:
            sync_connector(conn, integ, c.dir, c.store, c.program)
        except Exception as exc:  # report and continue with other connectors
            errors.append(f"SYNC-ERROR {cid}: {exc}")
    return errors


# ----------------------------------------------------------------------------- CSV import
_TRUE, _FALSE = {"true", "yes", "y", "1", "enabled", "on"}, {"false", "no", "n", "0", "disabled", "off"}


def _coerce(val: str, typ: str, field: str, line: int) -> Any:
    if val == "":
        return None
    if typ == "BOOLEAN":
        low = val.lower()
        if low in _TRUE:
            return True
        if low in _FALSE:
            return False
        raise ValueError(f"line {line}: {field}={val!r} is not a boolean (use true/false, yes/no)")
    if typ == "BIGINT":
        try:
            return int(float(val))
        except ValueError:
            raise ValueError(f"line {line}: {field}={val!r} is not a number") from None
    if typ == "VARCHAR[]":
        return [v.strip() for v in re.split(r"[;|]", val) if v.strip()]
    return val.lower() if field in LOWER_FIELDS else val

def import_csv(client_dir: Path, store: EvidenceStore, program: Program, dataset: str, file: Path,
               mapping: dict[str, str], source: str, now: datetime | None = None) -> dict:
    with Path(file).open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        header = reader.fieldnames or []
        missing = [col for col in mapping.values() if col not in header]
        if missing:
            raise ValueError(f"CSV is missing column(s): {', '.join(missing)}; found: {', '.join(header)}")
        types = DATASET_SCHEMA.get(dataset, {})
        rows = []
        for n, rec in enumerate(reader, start=2):
            row: dict[str, Any] = {}
            for field, col in mapping.items():
                row[field] = _coerce((rec.get(col) or "").strip(), types.get(field, "VARCHAR"), field, n)
            row["source"] = source
            rows.append(row)
    return write_snapshot(client_dir, store, program, dataset, source, rows, now=now,
                          method=f"CSV import of {Path(file).name} ({len(rows)} rows)")
