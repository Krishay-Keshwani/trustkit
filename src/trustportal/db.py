"""SQLite app state (<client>/portal/app.db). Schema changes only via MIGRATIONS (append, never edit)."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

ROLES = ("admin", "owner", "employee", "auditor", "vendor", "guest")

MIGRATIONS: list[str] = [
    # 1: initial schema
    """
    CREATE TABLE users(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL DEFAULT '',
        role TEXT NOT NULL CHECK(role IN ('admin','owner','employee','auditor','vendor','guest')),
        owner_roles TEXT NOT NULL DEFAULT '[]',
        person_id TEXT NOT NULL,
        vendor_name TEXT,
        expires_at TEXT,
        revoked_at TEXT,
        totp_secret TEXT,
        totp_confirmed INTEGER NOT NULL DEFAULT 0,
        totp_last_step INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        last_login_at TEXT
    );
    CREATE TABLE sessions(
        sid_hash TEXT PRIMARY KEY,
        user_id INTEGER REFERENCES users(id),
        pending_user_id INTEGER,
        stage TEXT NOT NULL,
        csrf TEXT NOT NULL,
        flash TEXT,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        last_seen TEXT NOT NULL
    );
    CREATE TABLE oidc_flows(
        state_hash TEXT PRIMARY KEY,
        nonce TEXT NOT NULL,
        verifier TEXT NOT NULL,
        binding_hash TEXT NOT NULL,
        expires_at TEXT NOT NULL
    );
    CREATE TABLE login_codes(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        salt TEXT NOT NULL,
        code_hash TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0,
        consumed_at TEXT
    );
    CREATE TABLE rate_events(key TEXT NOT NULL, ts REAL NOT NULL);
    CREATE INDEX rate_events_key ON rate_events(key, ts);
    CREATE TABLE audit_log(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT NOT NULL,
        actor_user_id INTEGER,
        action TEXT NOT NULL,
        object_id TEXT NOT NULL DEFAULT '',
        prev_hash TEXT NOT NULL,
        entry_hash TEXT NOT NULL
    );
    CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log
        BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
    CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log
        BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
    CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE policy_acks(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        policy_id TEXT NOT NULL,
        version TEXT NOT NULL,
        ts TEXT NOT NULL,
        UNIQUE(user_id, policy_id, version)
    );
    CREATE TABLE training_attempts(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        module_id TEXT NOT NULL,
        score INTEGER NOT NULL,
        passed INTEGER NOT NULL,
        ts TEXT NOT NULL
    );
    CREATE TABLE training_completions(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        module_id TEXT NOT NULL,
        score INTEGER NOT NULL,
        completed_at TEXT NOT NULL,
        UNIQUE(user_id, module_id)
    );
    CREATE TABLE campaigns(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        system TEXT NOT NULL,
        source_snapshot TEXT NOT NULL,
        created_by INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open',
        completed_at TEXT,
        evidence_id TEXT
    );
    CREATE TABLE campaign_items(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
        person_id TEXT NOT NULL,
        username TEXT NOT NULL DEFAULT '',
        account_status TEXT NOT NULL DEFAULT '',
        is_admin INTEGER,
        mfa INTEGER,
        last_login TEXT,
        decision TEXT CHECK(decision IN ('keep','revoke')),
        note TEXT NOT NULL DEFAULT '',
        decided_by INTEGER,
        decided_at TEXT
    );
    CREATE TABLE vendor_invites(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        vendor_name TEXT NOT NULL,
        questionnaire_id TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'draft',
        created_by INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        submitted_at TEXT,
        evidence_id TEXT
    );
    CREATE TABLE vendor_answers(
        invite_id INTEGER NOT NULL REFERENCES vendor_invites(id),
        question_id TEXT NOT NULL,
        answer TEXT NOT NULL,
        PRIMARY KEY(invite_id, question_id)
    );
    CREATE TABLE access_requests(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        company TEXT NOT NULL,
        email TEXT NOT NULL,
        doc_id TEXT NOT NULL,
        nda_sha256 TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        requested_at TEXT NOT NULL,
        decided_by INTEGER,
        decided_at TEXT,
        expires_at TEXT
    );
    """,
    # 2: access review campaigns now live in the client repo (trustkit.accessreview); drop the unused app tables
    """
    DROP TABLE campaign_items;
    DROP TABLE campaigns;
    """,
]


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")      # WAL + NORMAL: durable across app crashes, far fewer fsyncs
    return conn


class DB:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.migrate()

    def migrate(self) -> None:
        conn = _connect(self.path)
        try:
            conn.execute("PRAGMA journal_mode=WAL")          # persistent in the db file
            conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY)")
            done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
            for i, script in enumerate(MIGRATIONS, start=1):
                if i in done:
                    continue
                conn.execute("BEGIN")
                try:
                    for stmt in _split(script):
                        conn.execute(stmt)
                    conn.execute("INSERT INTO schema_migrations(version) VALUES (?)", (i,))
                    conn.execute("COMMIT")
                except Exception:
                    conn.execute("ROLLBACK")
                    raise
        finally:
            conn.close()

    @contextmanager
    def tx(self):
        """One connection per unit of work; BEGIN IMMEDIATE ... COMMIT (rolled back on error)."""
        conn = _connect(self.path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()

    def q(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        conn = _connect(self.path)
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def one(self, sql: str, params: tuple = ()) -> sqlite3.Row | None:
        rows = self.q(sql, params)
        return rows[0] if rows else None

    def run(self, sql: str, params: tuple = ()) -> int:
        with self.tx() as c:
            return c.execute(sql, params).lastrowid or 0


def _split(script: str) -> list[str]:
    """Split a migration script into statements (triggers contain ';' inside BEGIN..END)."""
    out, buf, depth = [], [], 0
    for line in script.splitlines():
        s = line.strip()
        if not s:
            continue
        buf.append(line)
        up = s.upper()
        if up.startswith("CREATE TRIGGER"):
            depth = 1
        if depth and up.endswith("END;"):
            depth = 0
            out.append("\n".join(buf))
            buf = []
        elif not depth and s.endswith(";"):
            out.append("\n".join(buf))
            buf = []
    if buf:
        out.append("\n".join(buf))
    return out
