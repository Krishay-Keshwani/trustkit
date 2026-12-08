"""Machine APIs: signed ingest (POST /api/ingest/{source}/{dataset}) and read-only status (GET /api/v1/status)."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
from datetime import datetime

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from trustkit import datasets, endpoint
from trustkit.status import compute

from .web import client_ip, portal_of

log = logging.getLogger("trustportal.api")
router = APIRouter()
SOURCE_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,40}$")
MAX_RECORDS = 20000

STR, BOOL, INT = "str", "bool", "int"
ISO = "iso"
LST = "list"


def _e(*vals: str):
    return ("enum", vals)


# Field contract per dataset (docs/CONTRACTS.md). `email`/`manager_email` are accepted wherever a person_id is
# and are pseudonymised by write_snapshot.
SCHEMAS: dict[str, dict] = {
    "people": {"required": ("person_id", "email"), "fields": {
        "person_id": STR, "email": STR, "manager_email": STR, "status": _e("active", "terminated", "leave"),
        "start_date": ISO, "end_date": ISO, "department": STR, "manager_id": STR, "employment_type": STR,
        "location": STR, "source": STR}},
    "accounts": {"required": ("system",), "fields": {
        "system": STR, "person_id": STR, "email": STR, "username": STR,
        "status": _e("active", "suspended", "deprovisioned"), "is_admin": BOOL, "mfa": BOOL, "last_login": ISO, "source": STR}},
    "devices": {"required": ("device_id",), "fields": {
        "device_id": STR, "person_id": STR, "email": STR, "os": _e("windows", "macos", "linux"), "os_version": STR,
        "encrypted": BOOL, "screen_lock": BOOL, "antimalware": BOOL, "firewall": BOOL, "auto_update": BOOL,
        "last_seen": ISO, "source": STR}},
    "repos": {"required": ("system",), "fields": {
        "system": STR, "repo": STR, "default_branch": STR, "protected": BOOL, "required_reviews": INT,
        "visibility": STR, "source": STR}},
    "changes": {"required": ("system",), "fields": {
        "system": STR, "repo": STR, "change_id": STR, "author": STR, "approvers": LST, "approvals": INT,
        "merged_at": ISO, "ticket_ref": STR, "source": STR}},
    "findings": {"required": ("finding_id",), "fields": {
        "finding_id": STR, "source": STR, "severity": _e("critical", "high", "medium", "low"), "title": STR, "asset": STR,
        "status": _e("open", "closed"), "opened_at": ISO, "closed_at": ISO}},
    "incidents": {"required": ("incident_id",), "fields": {
        "incident_id": STR, "severity": STR, "title": STR, "status": STR, "detected_at": ISO, "resolved_at": ISO,
        "reported_to_regulator_at": ISO, "source": STR}},
    "apps": {"required": ("app",), "fields": {
        "app": STR, "vendor": STR, "users": INT, "category": STR, "is_ai": BOOL, "first_seen": ISO, "source": STR}},
    "training": {"required": ("person_id", "email"), "fields": {
        "person_id": STR, "email": STR, "module": STR, "completed_at": ISO, "score": INT, "source": STR}},
    "bgv": {"required": ("person_id", "email"), "fields": {
        "person_id": STR, "email": STR, "provider": STR, "completed_at": ISO, "result": _e("clear", "consider", "pending"),
        "source": STR}},
    "vendors_discovered": {"required": ("vendor",), "fields": {
        "vendor": STR, "app": STR, "evidence": STR, "users": INT, "first_seen": ISO, "source": STR}},
}


def _check_value(kind, value) -> bool:
    if value is None:
        return True
    if kind == STR:
        return isinstance(value, str) and len(value) <= 2000
    if kind == BOOL:
        return isinstance(value, bool)
    if kind == INT:
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == ISO:
        try:
            return isinstance(value, str) and bool(datetime.fromisoformat(value.replace("Z", "+00:00")))
        except ValueError:
            return False
    if kind == LST:
        return isinstance(value, list) and all(isinstance(x, str) for x in value) and len(value) <= 500
    if isinstance(kind, tuple):
        return isinstance(value, str) and value.strip().lower() in kind[1]
    return False


def validate_records(dataset: str, records) -> tuple[list[dict], list[str]]:
    """Returns (normalised rows, errors). Errors name positions and fields only, never values."""
    schema = SCHEMAS[dataset]
    if not isinstance(records, list):
        return [], ["body must be a JSON list of records"]
    if len(records) > MAX_RECORDS:
        return [], [f"too many records (max {MAX_RECORDS})"]
    rows, errors = [], []
    for i, rec in enumerate(records):
        if not isinstance(rec, dict):
            errors.append(f"record {i}: not an object")
            continue
        row = {}
        for k, v in rec.items():
            kind = schema["fields"].get(k)
            if kind is None:
                errors.append(f"record {i}: unknown field {k!r}")
            elif not _check_value(kind, v):
                errors.append(f"record {i}: invalid value for {k!r}")
            else:
                row[k] = v.strip().lower() if isinstance(kind, tuple) and isinstance(v, str) else v
        if not any(rec.get(r) not in (None, "") for r in schema["required"]):
            errors.append(f"record {i}: missing {' or '.join(schema['required'])}")
        if dataset == "training" and isinstance(rec.get("score"), int) and not 0 <= rec["score"] <= 100:
            errors.append(f"record {i}: score out of range")
        rows.append(row)
        if len(errors) >= 20:
            errors.append("further errors omitted")
            break
    return rows, errors


def _fail(code: int, detail: str, **kw) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=code, **kw)


async def _read_limited(request: Request, limit: int) -> bytes | None:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        return None
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            return None
    return bytes(body)


def _endpoint_devices(records) -> tuple[list[dict], list[str]]:
    """Endpoint-agent reports are validated with the strict trustkit.endpoint.DeviceRecord contract."""
    if not isinstance(records, list):
        records = [records]
    if len(records) > MAX_RECORDS:
        return [], [f"too many records (max {MAX_RECORDS})"]
    good, errors = endpoint.validate_records(records)
    return [r.row() for r in good], errors[:20]


def _write(p, dataset: str, source: str, rows: list[dict]) -> dict:
    """Write a complete snapshot. Endpoint-agent devices are merged with the previous snapshot (newest last_seen wins,
    devices not in this batch are kept) so one device posting never shrinks the dataset."""
    method = f"ingest API: {dataset} from {source} ({len(rows)} records)"
    if dataset == "devices" and source == endpoint.SOURCE:
        with p.lock:
            prev: list[dict] = []
            for snap in datasets.latest_snapshots(p.dir, "devices"):
                if snap.parent.name == endpoint.SOURCE:
                    prev = datasets.read_snapshot(snap)
            merged = endpoint.merge_devices(prev, rows)
            return p.write_dataset(dataset, source, merged,
                                   f"{method}, merged with {len(prev)} previous = {len(merged)} devices")
    return p.write_dataset(dataset, source, rows, method)


@router.post("/api/ingest/{source}/{dataset}")
async def ingest(source: str, dataset: str, request: Request):
    p = portal_of(request)
    limit = p.cfg.ingest_max_bytes
    body = await _read_limited(request, limit)
    if body is None:
        log.info("ingest rejected status=413")
        return _fail(413, "request body too large")
    ip = client_ip(request)
    if p.rate_blocked("api-fail", ip, p.cfg.limits.api_failures_per_ip):
        return _fail(429, "too many failed requests")
    secret = os.environ.get(p.cfg.ingest_secret_env or "")
    if not secret:
        log.warning("ingest not configured (secret env var missing)")
        return _fail(503, "ingest is not configured")
    header = request.headers.get("x-trust-signature", "")
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    given = header[7:] if header.lower().startswith("sha256=") else ""
    if not hmac.compare_digest(given.lower(), expected):
        p.rate_record("api-fail", ip)
        p.audit(None, "ingest.rejected", "bad-signature")
        log.info("ingest rejected status=401")
        return _fail(401, "invalid signature")
    if dataset not in SCHEMAS or not SOURCE_RE.match(source):
        return _fail(422, "unknown dataset or invalid source")
    try:
        records = json.loads(body)
    except ValueError:
        return _fail(422, "body is not valid JSON")
    if dataset == "devices" and source == endpoint.SOURCE:
        rows, errors = _endpoint_devices(records)
    else:
        rows, errors = validate_records(dataset, records)
        for r in rows:
            r["source"] = source
    if errors:
        log.info("ingest rejected status=422 errors=%d", len(errors))
        return _fail(422, "; ".join(errors))
    incoming = len(rows)
    e = await run_in_threadpool(_write, p, dataset, source, rows)
    p.audit(None, "ingest.accepted", e["id"])
    log.info("ingest accepted status=200 dataset=%s records=%d bytes=%d", dataset, incoming, len(body))
    return JSONResponse({"evidence": e["id"], "records": incoming})


def _token_hashes(p) -> list[str]:
    out = []
    if p.cfg.api.token_sha256:
        out.append(p.cfg.api.token_sha256.strip().lower())
    if p.cfg.api.token_env and os.environ.get(p.cfg.api.token_env):
        out.append(hashlib.sha256(os.environ[p.cfg.api.token_env].encode()).hexdigest())
    return out


@router.get("/api/v1/status")
def api_status(request: Request):
    p = portal_of(request)
    ip = client_ip(request)
    hashes = _token_hashes(p)
    if not hashes:
        return _fail(503, "api is not configured")
    if p.rate_blocked("api-fail", ip, p.cfg.limits.api_failures_per_ip):
        return _fail(429, "too many failed requests")
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    digest = hashlib.sha256(token.encode()).hexdigest()
    ok = False
    for h in hashes:                 # no early exit: constant-time compare against every configured hash
        ok = hmac.compare_digest(digest, h) or ok
    if not ok:
        p.rate_record("api-fail", ip)
        return _fail(401, "invalid token", headers={"WWW-Authenticate": "Bearer"})
    c = p.ctx()
    p.audit(None, "api.status", "")
    return JSONResponse(compute(c.catalog, c.program, c.store.entries(), now=p.now()))
