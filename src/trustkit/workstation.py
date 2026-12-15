"""Workstation reproducibility: `trust workstation snapshot|backup|check-dest`.

snapshot: copies the non-sensitive, reproducible parts of the Hermes `grc` profile (SOUL.md, profile/config, its own
compliance skills, monitor script, cron job definitions) into the platform repo, plus a pinned manifest of every
hub-installed and manually-installed skill. Nothing that can hold client data or secrets is copied (sessions, memories,
state.db, logs, .env, auth.json); every copied text file is scanned and the snapshot refuses on any hit.

backup: one encrypted archive (age, to a PUBLIC recipient; the private key never lives on this machine) with every client
repo under $TRUST_HOME/clients (git history, evidence, datasets incl. identity map and salt, portal app.db copied
WAL-safely), a fresh export of the Hermes profile and the skills manifest. The destination must be local storage: paths
inside a git work tree or a cloud-synced folder are refused, because client data must never reach GitHub or an outside
service. Unencrypted staging lives in a private temp dir that is always removed.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

PROFILE_FILES = ("SOUL.md", "profile.yaml", "config.yaml")
PROFILE_DIRS = ("skills/compliance", "scripts")
CRON_KEYS = ("name", "schedule", "script", "prompt", "skills", "deliver", "enabled", "no_agent", "timezone")
CLOUD_MARKERS = ("my drive", "google drive", "googledrive", "onedrive", "dropbox", "icloud", "icloud drive", "box sync")
TEXT_SUFFIXES = {".md", ".yaml", ".yml", ".json", ".sh", ".ps1", ".py", ".txt", ".toml", ".cfg", ".ini", ""}

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}")
_ALLOWED_EMAIL_DOMAIN = re.compile(r"@(example\.(com|org|net)|[a-z0-9.-]*\.invalid|localhost)$", re.I)
_SECRET = re.compile(r"(api[_-]?key|token|secret|password|passwd)\s*[:=]\s*['\"]?[A-Za-z0-9_\-/+]{16,}", re.I)
_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
# age public keys are Bech32: classic X25519 'age1' + 58 chars; age >= 1.4 hybrid post-quantum 'age1pq1' + a long payload.
_BECH32 = "[qpzry9x8gf2tvdw0s3jn54khce6mua7l]"
_AGE_PUBLIC = re.compile(rf"^(age1{_BECH32}{{58}}|age1pq1{_BECH32}{{100,}})$")


class SensitiveContent(Exception):
    pass


def hermes_home() -> Path:
    if os.environ.get("HERMES_HOME"):
        return Path(os.environ["HERMES_HOME"])
    if os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "hermes"
    return Path.home() / ".hermes"


# ------------------------------------------------------------------ guards
def find_sensitive(text: str) -> list[str]:
    """Reasons a text must not be committed: real-looking email addresses, secret assignments, private keys."""
    out = []
    for m in _EMAIL.finditer(text):
        if not _ALLOWED_EMAIL_DOMAIN.search(m.group(0)):
            out.append("email address")
            break
    if _SECRET.search(text):
        out.append("secret-like assignment")
    if _PEM.search(text):
        out.append("private key")
    return out


def _git_root(path: Path) -> Path | None:
    for p in [path, *path.parents]:
        if (p / ".git").exists():
            return p
    return None


def check_destination(dest: Path) -> list[str]:
    """Problems with a backup destination. Empty list = acceptable local storage."""
    dest = Path(dest)
    probs = []
    if not dest.is_dir():
        probs.append(f"destination does not exist or is not a folder: {dest}")
        return probs
    full = dest.resolve()
    root = _git_root(full)
    if root:
        probs.append(f"destination is inside a git work tree ({root}); backups must never be committable")
    parts = [x.lower() for x in full.parts]
    for env in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer"):
        v = os.environ.get(env)
        if v and (full == Path(v).resolve() or Path(v).resolve() in full.parents):
            probs.append("destination is inside a OneDrive-synced folder (outside service)")
    if any(m in parts or any(m in x for x in parts) for m in CLOUD_MARKERS):
        probs.append("destination looks cloud-synced (Google Drive/OneDrive/Dropbox/iCloud); client data must stay on "
                     "local storage")
    return sorted(set(probs))


def check_recipient(recipient: str) -> None:
    if not _AGE_PUBLIC.match(recipient or ""):
        raise ValueError("recipient must be an age PUBLIC key (age1...); never pass a private key (AGE-SECRET-KEY-...)")


# ------------------------------------------------------------------ snapshot
def skills_manifest(home: Path) -> dict:
    """Everything needed to reinstall skills: hub installs pinned to their source revision, manual copies from the
    skill-exceptions log, and the grc profile's own skills (kept in this repo)."""
    out: dict = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "profiles": {}}
    profiles = {"default": home} | {p.name: p for p in sorted((home / "profiles").glob("*"))
                                    if p.is_dir() and not p.name.startswith(".")}
    for name, root in profiles.items():
        bundled_file = root / "skills" / ".bundled_manifest"
        bundled = {ln.split(":", 1)[0].strip() for ln in bundled_file.read_text(encoding="utf-8").splitlines()
                   if ln.strip()} if bundled_file.exists() else set()
        lock = root / "skills" / ".hub" / "lock.json"
        hub = []
        if lock.exists():
            data = json.loads(lock.read_text(encoding="utf-8"))
            for skill, v in sorted((data.get("installed") or {}).items()):
                meta = v.get("metadata") or {}
                hub.append({"name": skill, "identifier": v.get("identifier"), "install_path": v.get("install_path"),
                            "source_url": meta.get("source_url"), "source_revision": meta.get("source_revision"),
                            "scan_verdict": v.get("scan_verdict")})
        local = sorted(str(p.parent.relative_to(root / "skills")).replace("\\", "/")
                       for p in (root / "skills").glob("*/*/SKILL.md")) if (root / "skills").is_dir() else []
        hub_paths = {h["install_path"] for h in hub}
        out["profiles"][name] = {"hub": hub, "bundled_with_hermes": len(bundled),
                                 "other_local": [p for p in local if p not in hub_paths and p.split("/")[-1] not in bundled]}
    exc = home / "skill-exceptions.md"
    manual = []
    if exc.exists():
        for line in exc.read_text(encoding="utf-8").splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 5 and re.match(r"\d{4}-\d{2}-\d{2}$", cells[0]):
                manual.append({"date": cells[0], "skill": cells[1], "source": cells[2], "why": cells[3],
                               "approved_by": cells[4]})
    out["manual_copies"] = manual
    return out


def _copy_checked(src: Path, dst: Path, problems: list[str], rel: str) -> None:
    if src.suffix.lower() in TEXT_SUFFIXES:
        hits = find_sensitive(src.read_text(encoding="utf-8", errors="replace"))
        if hits:
            problems.append(f"{rel}: {', '.join(hits)}")
            return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def _copy_tree_checked(src: Path, dst: Path, problems: list[str], rel_base: Path) -> None:
    for f in sorted(src.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts:
            rel = f.relative_to(rel_base).as_posix()
            _copy_checked(f, dst / f.relative_to(src), problems, rel)


def snapshot(home: Path, repo: Path, profile: str = "grc") -> dict:
    """Write <repo>/hermes/<profile>/ (profile config, its skills, scripts, cron definitions), <repo>/hermes/default/skills/
    (self-authored skills of the default profile: local, not hub-installed, not bundled, not a pinned third-party manual
    copy) and <repo>/hermes/skills-manifest.json. Raises SensitiveContent if any copied text looks like client data or a
    secret; then nothing is replaced."""
    src = home / "profiles" / profile
    if not src.is_dir():
        raise FileNotFoundError(f"no Hermes profile '{profile}' at {src}")
    man = skills_manifest(home)
    manual = {m["skill"] for m in man["manual_copies"]}
    own_default = [x for x in man["profiles"]["default"]["other_local"] if x not in manual]
    stage = Path(tempfile.mkdtemp(prefix="hermes-snap-"))
    problems: list[str] = []
    try:
        sp = stage / profile
        for f in PROFILE_FILES:
            if (src / f).is_file():
                _copy_checked(src / f, sp / f, problems, f)
        for d in PROFILE_DIRS:
            if (src / d).is_dir():
                _copy_tree_checked(src / d, sp / d, problems, src)
        jobs_file = src / "cron" / "jobs.json"
        if jobs_file.exists():
            data = json.loads(jobs_file.read_text(encoding="utf-8"))
            jobs = data.get("jobs", data) if isinstance(data, dict) else data
            jobs = jobs if isinstance(jobs, list) else list(jobs.values())
            slim = [{k: j.get(k) for k in CRON_KEYS if k in j} for j in jobs]
            text = json.dumps(slim, indent=2) + "\n"
            hits = find_sensitive(text)
            if hits:
                problems.append(f"cron/jobs.json: {', '.join(hits)}")
            sp.mkdir(parents=True, exist_ok=True)
            (sp / "cron-jobs.json").write_text(text, encoding="utf-8", newline="\n")
        for skill in own_default:
            _copy_tree_checked(home / "skills" / skill, stage / "default" / "skills" / skill, problems, home)
        if problems:
            raise SensitiveContent("; ".join(problems))
        for part in (profile, "default"):
            out = repo / "hermes" / part
            if out.exists():
                shutil.rmtree(out)
            if (stage / part).exists():
                shutil.copytree(stage / part, out)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    (repo / "hermes" / "skills-manifest.json").write_text(json.dumps(man, indent=2) + "\n", encoding="utf-8",
                                                          newline="\n")
    files = sorted(p.relative_to(repo / "hermes" / profile).as_posix()
                   for p in (repo / "hermes" / profile).rglob("*") if p.is_file())
    return {"profile": profile, "files": files, "default_skills": own_default, "manifest": man}


# ------------------------------------------------------------------ backup
def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy_client(src: Path, dst: Path) -> None:
    """Copy a client repo; SQLite databases via the online-backup API so a live portal (WAL) is captured consistently."""
    def ignore(d, names):
        return [n for n in names if n.endswith(("-wal", "-shm", ".db-journal"))]
    shutil.copytree(src, dst, ignore=ignore)
    for db in src.rglob("*.db"):
        target = dst / db.relative_to(src)
        target.unlink(missing_ok=True)
        s = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        d = sqlite3.connect(str(target))
        try:
            s.backup(d)
        finally:
            d.close()
            s.close()


def export_profile(profile: str, out_file: Path) -> None:
    subprocess.run(["hermes", "profile", "export", profile, "-o", str(out_file)], check=True, capture_output=True,
                   text=True, timeout=600)


def encrypt(age_bin: str, recipient: str, src: Path, dst: Path) -> None:
    subprocess.run([age_bin, "-r", recipient, "-o", str(dst), str(src)], check=True, capture_output=True, timeout=1800)


def backup(dest: Path, recipient: str, *, trust_home: Path, home: Path, profile: str = "grc", age_bin: str = "age",
           exporter: Callable[[str, Path], None] = export_profile,
           encryptor: Callable[[str, str, Path, Path], None] = encrypt, now: datetime | None = None) -> dict:
    check_recipient(recipient)
    probs = check_destination(dest)
    if probs:
        raise ValueError("; ".join(probs))
    now = now or datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    stage = Path(tempfile.mkdtemp(prefix="trust-backup-"))
    try:
        os.chmod(stage, 0o700)
        root = stage / f"trustkit-workstation-{stamp}"
        # Every folder under clients/ is backed up, not only ones with program.yaml: an older or half-initialised
        # client folder still holds client data, and a backup must never skip data silently.
        clients = sorted(p for p in (trust_home / "clients").iterdir() if p.is_dir() and not p.name.startswith(".")) \
            if (trust_home / "clients").is_dir() else []
        for c in clients:
            _copy_client(c, root / "clients" / c.name)
        (root / "hermes").mkdir(parents=True)
        exporter(profile, root / "hermes" / f"{profile}-profile.tar.gz")
        (root / "hermes" / "skills-manifest.json").write_text(json.dumps(skills_manifest(home), indent=2),
                                                              encoding="utf-8")
        files = sorted(p for p in root.rglob("*") if p.is_file())
        manifest = {"created_at": now.isoformat(timespec="seconds"), "clients": [c.name for c in clients],
                    "profile": profile, "files": len(files),
                    "sha256": {p.relative_to(root).as_posix(): _sha256(p) for p in files}}
        (root / "MANIFEST.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        tar_path = stage / f"{root.name}.tar"
        with tarfile.open(tar_path, "w") as tf:
            tf.add(root, arcname=root.name)
        out = Path(dest) / f"{root.name}.tar.age"
        encryptor(age_bin, recipient, tar_path, out)
        return {"archive": str(out), "bytes": out.stat().st_size, "clients": manifest["clients"],
                "files": manifest["files"]}
    finally:
        shutil.rmtree(stage, ignore_errors=True)
