"""SQLite storage layer (stdlib sqlite3)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable

from .config import get_settings
from .util import now_iso, stable_hash, today_str

JOB_STATUSES = [
    "new", "shortlisted", "tailored", "approved", "sent", "replied",
    "interview", "offer", "rejected", "skipped", "archived",
]
TERMINAL_STATUSES = {"replied", "interview", "offer", "rejected", "skipped", "archived"}
OUTREACH_STATUSES = ["pending", "approved", "sent", "skipped", "cancelled", "failed"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    ats TEXT NOT NULL,
    slug TEXT NOT NULL,
    domain TEXT NOT NULL DEFAULT '',
    careers_url TEXT NOT NULL DEFAULT '',
    tier TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    notes TEXT NOT NULL DEFAULT '',
    last_scan_at TEXT,
    last_scan_status TEXT NOT NULL DEFAULT '',
    last_scan_count INTEGER NOT NULL DEFAULT 0,
    last_scan_new INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(ats, slug)
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER REFERENCES companies(id) ON DELETE SET NULL,
    company_name TEXT NOT NULL,
    company_domain TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    location TEXT NOT NULL DEFAULT '',
    remote INTEGER NOT NULL DEFAULT 0,
    url TEXT NOT NULL DEFAULT '',
    apply_url TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    external_id TEXT NOT NULL DEFAULT '',
    department TEXT NOT NULL DEFAULT '',
    employment_type TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    posted_at TEXT NOT NULL DEFAULT '',
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    dedupe_hash TEXT NOT NULL UNIQUE,
    prefilter_score INTEGER NOT NULL DEFAULT 0,
    prefilter_reason TEXT NOT NULL DEFAULT '',
    matched_title TEXT NOT NULL DEFAULT '',
    seniority TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'new',
    score INTEGER,
    score_reason TEXT NOT NULL DEFAULT '',
    score_provider TEXT NOT NULL DEFAULT '',
    matched_keywords TEXT NOT NULL DEFAULT '[]',
    missing_keywords TEXT NOT NULL DEFAULT '[]',
    tailored_dir TEXT NOT NULL DEFAULT '',
    latest_version INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_company ON jobs(company_name);
CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs(score);

CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    company_name TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'other',
    email TEXT NOT NULL DEFAULT '',
    email_source TEXT NOT NULL DEFAULT '',
    email_confidence REAL NOT NULL DEFAULT 0,
    linkedin_url TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    is_primary INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_contacts_job ON contacts(job_id);

CREATE TABLE IF NOT EXISTS outreach (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    contact_id INTEGER REFERENCES contacts(id) ON DELETE SET NULL,
    parent_id INTEGER REFERENCES outreach(id) ON DELETE SET NULL,
    kind TEXT NOT NULL DEFAULT 'application',
    followup_day INTEGER,
    channel TEXT NOT NULL DEFAULT 'email',
    recipient TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    gmail_url TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    scheduled_for TEXT,
    approved_at TEXT,
    sent_at TEXT,
    message_id TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_outreach_job ON outreach(job_id);
CREATE INDEX IF NOT EXISTS idx_outreach_status ON outreach(status);
CREATE UNIQUE INDEX IF NOT EXISTS idx_outreach_followup_unique
    ON outreach(job_id, followup_day) WHERE kind = 'followup' AND status != 'cancelled';

CREATE TABLE IF NOT EXISTS funding_signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    link TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    company_guess TEXT NOT NULL DEFAULT '',
    matched_keywords TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    feedback TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'web',
    provider TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_revisions_job ON revisions(job_id);

CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL,
    job_id INTEGER
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS processed_emails (
    message_id TEXT PRIMARY KEY,
    uid TEXT NOT NULL DEFAULT '',
    processed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scan_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    companies_ok INTEGER NOT NULL DEFAULT 0,
    companies_failed INTEGER NOT NULL DEFAULT 0,
    new_jobs INTEGER NOT NULL DEFAULT 0,
    updated_jobs INTEGER NOT NULL DEFAULT 0,
    filtered_out INTEGER NOT NULL DEFAULT 0,
    new_signals INTEGER NOT NULL DEFAULT 0,
    detail TEXT NOT NULL DEFAULT '{}'
);
"""


# ---------------------------------------------------------------------------
# Connection / schema
# ---------------------------------------------------------------------------
def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else get_settings().db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def init_db(settings: Any = None, conn: sqlite3.Connection | None = None) -> sqlite3.Connection:
    if settings is not None:
        settings.ensure_dirs()
        path = settings.db_path
    else:
        path = None
    own = conn is None
    if own:
        conn = connect(path)
    conn.executescript(SCHEMA)
    _migrate(conn)
    conn.commit()
    if own:
        return conn
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Forward-only, additive migrations for databases created by older builds."""
    wanted = {
        "outreach": [("approved_at", "TEXT")],
    }
    for table, columns in wanted.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for name, ddl in columns:
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")


def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _rows(rows: Iterable[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Meta
# ---------------------------------------------------------------------------
def get_meta(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, "" if value is None else str(value)),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Activity
# ---------------------------------------------------------------------------
def log_activity(conn: sqlite3.Connection, kind: str, message: str, job_id: int | None = None) -> None:
    conn.execute(
        "INSERT INTO activity(ts, kind, message, job_id) VALUES(?, ?, ?, ?)",
        (now_iso(), kind, message[:2000], job_id),
    )
    conn.commit()


def recent_activity(conn: sqlite3.Connection, limit: int = 30) -> list[dict[str, Any]]:
    return _rows(conn.execute("SELECT * FROM activity ORDER BY id DESC LIMIT ?", (limit,)).fetchall())


# ---------------------------------------------------------------------------
# Companies
# ---------------------------------------------------------------------------
COMPANY_FIELDS = [
    "name", "ats", "slug", "domain", "careers_url", "tier", "active", "notes",
    "last_scan_at", "last_scan_status", "last_scan_count", "last_scan_new", "last_error",
]


def add_company(conn: sqlite3.Connection, name: str, ats: str, slug: str, domain: str = "",
                careers_url: str = "", tier: str = "", active: int = 1, notes: str = "",
                ignore_existing: bool = True) -> int | None:
    """Insert a company. Returns new id, existing id (ignore_existing), or None."""
    ats = (ats or "").strip().lower()
    slug = (slug or "").strip().strip("/")
    existing = conn.execute("SELECT id FROM companies WHERE ats = ? AND lower(slug) = lower(?)", (ats, slug)).fetchone()
    if existing:
        if ignore_existing:
            return int(existing["id"])
        conn.execute(
            """UPDATE companies SET name = COALESCE(NULLIF(?, ''), name),
                   domain = COALESCE(NULLIF(?, ''), domain),
                   careers_url = COALESCE(NULLIF(?, ''), careers_url),
                   tier = COALESCE(NULLIF(?, ''), tier),
                   active = ?, notes = COALESCE(NULLIF(?, ''), notes)
               WHERE id = ?""",
            (name, domain, careers_url, tier, int(active), notes, existing["id"]),
        )
        conn.commit()
        return int(existing["id"])
    cur = conn.execute(
        """INSERT INTO companies(name, ats, slug, domain, careers_url, tier, active, notes, created_at)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (name or slug, ats, slug, domain or "", careers_url or "", tier or "", int(active), notes or "", now_iso()),
    )
    conn.commit()
    return int(cur.lastrowid)


def seed_companies(conn: sqlite3.Connection, companies: list[dict[str, Any]]) -> int:
    added = 0
    for c in companies:
        ats, slug = (c.get("ats") or "").lower(), c.get("slug") or ""
        if not ats or not slug:
            continue
        exists = conn.execute("SELECT 1 FROM companies WHERE ats = ? AND lower(slug) = lower(?)", (ats, slug)).fetchone()
        if exists:
            continue
        add_company(
            conn, name=c.get("name") or slug, ats=ats, slug=slug, domain=c.get("domain", ""),
            careers_url=c.get("careers_url", ""), tier=c.get("tier", ""), active=int(c.get("active", 1)),
            notes=c.get("notes", ""), ignore_existing=True,
        )
        added += 1
    return added


def list_companies(conn: sqlite3.Connection, active_only: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT * FROM companies"
    if active_only:
        sql += " WHERE active = 1"
    sql += " ORDER BY lower(name)"
    return _rows(conn.execute(sql).fetchall())


def get_company(conn: sqlite3.Connection, company_id: int) -> dict[str, Any] | None:
    return _row(conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone())


def update_company(conn: sqlite3.Connection, company_id: int, **fields: Any) -> None:
    fields = {k: v for k, v in fields.items() if k in COMPANY_FIELDS}
    if not fields:
        return
    sets = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE companies SET {sets} WHERE id = ?", [*fields.values(), company_id])
    conn.commit()


def delete_company(conn: sqlite3.Connection, company_id: int) -> None:
    conn.execute("UPDATE jobs SET company_id = NULL WHERE company_id = ?", (company_id,))
    conn.execute("DELETE FROM companies WHERE id = ?", (company_id,))
    conn.commit()


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------
def job_dedupe_hash(source: str, company_name: str, external_id: str = "", apply_url: str = "",
                    title: str = "", location: str = "") -> str:
    key = apply_url or (f"{external_id}" if external_id else f"{title}|{location}")
    return stable_hash(source, company_name, key)


JOB_FIELDS = [
    "company_id", "company_name", "company_domain", "title", "location", "remote", "url",
    "apply_url", "source", "external_id", "department", "employment_type", "description",
    "posted_at", "first_seen", "last_seen", "active", "dedupe_hash", "prefilter_score",
    "prefilter_reason", "matched_title", "seniority", "status", "score", "score_reason",
    "score_provider", "matched_keywords", "missing_keywords", "tailored_dir", "latest_version",
    "updated_at",
]


def upsert_job(conn: sqlite3.Connection, job: dict[str, Any]) -> tuple[int, bool]:
    """Insert a job or refresh it if the same dedupe_hash exists. Returns (id, created)."""
    now = now_iso()
    dedupe = job.get("dedupe_hash") or job_dedupe_hash(
        job.get("source", ""), job.get("company_name", ""), job.get("external_id", ""),
        job.get("apply_url") or job.get("url") or "", job.get("title", ""), job.get("location", ""),
    )
    existing = conn.execute("SELECT id FROM jobs WHERE dedupe_hash = ?", (dedupe,)).fetchone()
    if existing:
        job_id = int(existing["id"])
        conn.execute(
            """UPDATE jobs SET company_id = COALESCE(?, company_id), company_name = ?, company_domain = ?,
                   title = ?, location = ?, remote = ?, url = ?, apply_url = ?, department = ?,
                   employment_type = ?, description = CASE WHEN ? != '' THEN ? ELSE description END,
                   posted_at = CASE WHEN ? != '' THEN ? ELSE posted_at END,
                   last_seen = ?, active = 1, prefilter_score = ?, prefilter_reason = ?,
                   matched_title = ?, seniority = ?, updated_at = ?
               WHERE id = ?""",
            (
                job.get("company_id"), job.get("company_name", ""), job.get("company_domain", ""),
                job.get("title", ""), job.get("location", ""), int(bool(job.get("remote"))),
                job.get("url", ""), job.get("apply_url", ""), job.get("department", ""),
                job.get("employment_type", ""), job.get("description", ""), job.get("description", ""),
                job.get("posted_at", ""), job.get("posted_at", ""), now,
                int(job.get("prefilter_score") or 0), job.get("prefilter_reason", ""),
                job.get("matched_title", ""), job.get("seniority", ""), now, job_id,
            ),
        )
        conn.commit()
        return job_id, False

    cur = conn.execute(
        """INSERT INTO jobs(
               company_id, company_name, company_domain, title, location, remote, url, apply_url,
               source, external_id, department, employment_type, description, posted_at,
               first_seen, last_seen, active, dedupe_hash, prefilter_score, prefilter_reason,
               matched_title, seniority, status, matched_keywords, missing_keywords,
               tailored_dir, latest_version, created_at, updated_at
           ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, '[]', '[]', '', 0, ?, ?)""",
        (
            job.get("company_id"), job.get("company_name", ""), job.get("company_domain", ""),
            job.get("title", ""), job.get("location", ""), int(bool(job.get("remote"))),
            job.get("url", ""), job.get("apply_url", ""), job.get("source", ""), job.get("external_id", ""),
            job.get("department", ""), job.get("employment_type", ""), job.get("description", ""),
            job.get("posted_at", ""), now, now, dedupe, int(job.get("prefilter_score") or 0),
            job.get("prefilter_reason", ""), job.get("matched_title", ""), job.get("seniority", ""),
            job.get("status", "new"), now, now,
        ),
    )
    conn.commit()
    return int(cur.lastrowid), True


_JOB_SELECT = """
SELECT j.*,
    COALESCE(pc.name, '') AS contact_name,
    COALESCE(pc.email, '') AS contact_email,
    COALESCE(pc.role, '') AS contact_role,
    COALESCE(pc.email_source, '') AS contact_source,
    COALESCE(pc.email_confidence, 0) AS contact_confidence,
    COALESCE(app.id, 0) AS application_id,
    COALESCE(app.status, '') AS application_status,
    COALESCE(app.recipient, '') AS application_recipient,
    COALESCE(app.scheduled_for, '') AS application_scheduled_for
FROM jobs j
LEFT JOIN contacts pc ON pc.id = (
    SELECT c.id FROM contacts c WHERE c.job_id = j.id
    ORDER BY c.is_primary DESC, (c.email != '') DESC, c.email_confidence DESC, c.id ASC LIMIT 1
)
LEFT JOIN outreach app ON app.id = (
    SELECT o.id FROM outreach o WHERE o.job_id = j.id AND o.kind = 'application'
    ORDER BY o.id DESC LIMIT 1
)
"""


def _parse_job(job: dict[str, Any] | None) -> dict[str, Any] | None:
    if job is None:
        return None
    for key in ("matched_keywords", "missing_keywords"):
        raw = job.get(key)
        if isinstance(raw, str):
            try:
                job[key] = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                job[key] = []
    return job


def get_job(conn: sqlite3.Connection, job_id: int) -> dict[str, Any] | None:
    row = conn.execute(_JOB_SELECT + " WHERE j.id = ?", (job_id,)).fetchone()
    return _parse_job(_row(row))


def list_jobs(conn: sqlite3.Connection, *, status: str | None = None, q: str = "",
              company: str | None = None, source: str | None = None, limit: int = 200, offset: int = 0,
              sort: str = "score") -> dict[str, Any]:
    where: list[str] = []
    params: list[Any] = []
    if status and status != "all":
        if status == "active":
            where.append("j.status NOT IN ('skipped','archived','rejected','offer')")
        else:
            parts = [p.strip() for p in status.split(",") if p.strip()]
            where.append("j.status IN (" + ",".join("?" for _ in parts) + ")")
            params.extend(parts)
    if source and source != "all":
        src = source.strip().lower()
        if src == "ats":
            where.append("j.source NOT IN ('linkedin','wellfound','indeed')")
        elif src == "jobboards":
            where.append("j.source IN ('linkedin','wellfound','indeed')")
        else:
            where.append("j.source = ?")
            params.append(src)
    if q:
        like = f"%{q.lower()}%"
        where.append("(lower(j.title) LIKE ? OR lower(j.company_name) LIKE ? OR lower(j.location) LIKE ?)")
        params.extend([like, like, like])
    if company:
        where.append("lower(j.company_name) = lower(?)")
        params.append(company)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute("SELECT COUNT(*) AS n FROM jobs j" + where_sql, params).fetchone()["n"]
    order = {
        "score": "ORDER BY (j.score IS NULL) ASC, j.score DESC, j.prefilter_score DESC, j.id DESC",
        "newest": "ORDER BY j.id DESC",
        "oldest": "ORDER BY j.id ASC",
        "company": "ORDER BY lower(j.company_name) ASC, (j.score IS NULL) ASC, j.score DESC",
        "updated": "ORDER BY j.updated_at DESC",
    }.get(sort, "ORDER BY (j.score IS NULL) ASC, j.score DESC, j.prefilter_score DESC, j.id DESC")
    rows = conn.execute(
        _JOB_SELECT + where_sql + f" {order} LIMIT ? OFFSET ?",
        [*params, max(1, min(limit, 500)), max(0, offset)],
    ).fetchall()
    jobs = [_parse_job(dict(r)) for r in rows]
    return {"jobs": jobs, "total": int(total), "limit": limit, "offset": offset}


def update_job(conn: sqlite3.Connection, job_id: int, **fields: Any) -> None:
    fields = {k: v for k, v in fields.items() if k in JOB_FIELDS}
    if not fields:
        return
    if "remote" in fields:
        fields["remote"] = int(bool(fields["remote"]))
    if "status" in fields and fields["status"] not in JOB_STATUSES:
        raise ValueError(f"invalid job status: {fields['status']}")
    sets = ", ".join(f"{k} = ?" for k in fields)
    params = []
    for k, v in fields.items():
        if k in ("matched_keywords", "missing_keywords") and not isinstance(v, str):
            v = json.dumps(v)
        params.append(v)
    conn.execute(f"UPDATE jobs SET {sets}, updated_at = ? WHERE id = ?", [*params, now_iso(), job_id])
    conn.commit()


def source_counts(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute("SELECT source, COUNT(*) AS n FROM jobs GROUP BY source ORDER BY n DESC").fetchall()
    return {str(r["source"] or ""): int(r["n"]) for r in rows}


def status_counts(conn: sqlite3.Connection) -> dict[str, int]:
    counts = {s: 0 for s in JOB_STATUSES}
    for row in conn.execute("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status").fetchall():
        counts[row["status"]] = int(row["n"])
    return counts


# ---------------------------------------------------------------------------
# Contacts
# ---------------------------------------------------------------------------
def _clean_contact(c: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": (c.get("name") or "").strip(),
        "title": (c.get("title") or "").strip(),
        "role": c.get("role") or "other",
        "email": (c.get("email") or "").strip().lower(),
        "email_source": c.get("email_source") or "",
        "email_confidence": float(c.get("email_confidence") or 0),
        "linkedin_url": c.get("linkedin_url") or "",
        "phone": c.get("phone") or "",
        "source": c.get("source") or "",
        "is_primary": int(bool(c.get("is_primary"))),
        "notes": c.get("notes") or "",
    }


def replace_contacts(conn: sqlite3.Connection, job_id: int, company_name: str,
                     contacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Replace auto-discovered contacts for a job (manual contacts are preserved)."""
    now = now_iso()
    conn.execute("DELETE FROM contacts WHERE job_id = ? AND source != 'manual'", (job_id,))
    remaining = conn.execute("SELECT * FROM contacts WHERE job_id = ?", (job_id,)).fetchall()
    have_manual = bool(remaining)
    seen: set[tuple[str, str, str]] = {
        ((r["email"] or "").lower(), (r["name"] or "").lower(), (r["linkedin_url"] or "").lower())
        for r in remaining
    }
    candidates = sorted(contacts, key=lambda c: (-int(bool(c.get("is_primary"))), -float(c.get("email_confidence") or 0)))
    for c in candidates:
        cc = _clean_contact(c)
        if cc["source"] == "manual":
            cc["source"] = "auto"
        key = (cc["email"], cc["name"].lower(), (cc["linkedin_url"] or "").lower())
        if not (cc["name"] or cc["email"] or cc["linkedin_url"]):
            continue
        if key in seen:
            continue
        seen.add(key)
        conn.execute(
            """INSERT INTO contacts(job_id, company_name, name, title, role, email, email_source,
                   email_confidence, linkedin_url, phone, source, is_primary, notes, created_at, updated_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                job_id, company_name, cc["name"], cc["title"], cc["role"], cc["email"], cc["email_source"],
                cc["email_confidence"], cc["linkedin_url"], cc["phone"], cc["source"],
                int(bool(cc["is_primary"]) and not have_manual), cc["notes"], now, now,
            ),
        )
    conn.commit()
    return list_contacts(conn, job_id)


def add_manual_contact(conn: sqlite3.Connection, job_id: int, company_name: str, **fields: Any) -> int:
    now = now_iso()
    cc = _clean_contact({**fields, "source": "manual"})
    has_primary = conn.execute(
        "SELECT 1 FROM contacts WHERE job_id = ? AND is_primary = 1", (job_id,)
    ).fetchone()
    is_primary = 1 if (fields.get("is_primary") or not has_primary) else 0
    if is_primary:
        conn.execute("UPDATE contacts SET is_primary = 0 WHERE job_id = ?", (job_id,))
    cur = conn.execute(
        """INSERT INTO contacts(job_id, company_name, name, title, role, email, email_source,
               email_confidence, linkedin_url, phone, source, is_primary, notes, created_at, updated_at)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'manual', ?, ?, ?, ?)""",
        (
            job_id, company_name, cc["name"], cc["title"], cc["role"], cc["email"], "manual", 1.0,
            cc["linkedin_url"], cc["phone"], is_primary, cc["notes"], now, now,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_contacts(conn: sqlite3.Connection, job_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM contacts WHERE job_id = ? ORDER BY is_primary DESC, email_confidence DESC, id ASC",
        (job_id,),
    ).fetchall()
    return _rows(rows)


def get_contact(conn: sqlite3.Connection, contact_id: int) -> dict[str, Any] | None:
    return _row(conn.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone())


def primary_contact(conn: sqlite3.Connection, job_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        """SELECT * FROM contacts WHERE job_id = ?
           ORDER BY is_primary DESC, (email != '') DESC, email_confidence DESC, id ASC LIMIT 1""",
        (job_id,),
    ).fetchone()
    return _row(row)


def contact_summary(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) AS n FROM contacts").fetchone()["n"])


# ---------------------------------------------------------------------------
# Outreach
# ---------------------------------------------------------------------------
OUTREACH_FIELDS = [
    "job_id", "contact_id", "parent_id", "kind", "followup_day", "channel", "recipient",
    "subject", "body", "gmail_url", "status", "scheduled_for", "approved_at", "sent_at",
    "message_id", "error", "notes", "updated_at",
]


def create_outreach(conn: sqlite3.Connection, **fields: Any) -> int:
    now = now_iso()
    data = {
        "job_id": fields["job_id"],
        "contact_id": fields.get("contact_id"),
        "parent_id": fields.get("parent_id"),
        "kind": fields.get("kind", "application"),
        "followup_day": fields.get("followup_day"),
        "channel": fields.get("channel", "email"),
        "recipient": fields.get("recipient", "") or "",
        "subject": fields.get("subject", "") or "",
        "body": fields.get("body", "") or "",
        "gmail_url": fields.get("gmail_url", "") or "",
        "status": fields.get("status", "pending"),
        "scheduled_for": fields.get("scheduled_for"),
        "approved_at": fields.get("approved_at"),
        "sent_at": fields.get("sent_at"),
        "message_id": fields.get("message_id", "") or "",
        "error": fields.get("error", "") or "",
        "notes": fields.get("notes", "") or "",
        "created_at": now,
        "updated_at": now,
    }
    cols = ", ".join(data.keys())
    marks = ", ".join("?" for _ in data)
    cur = conn.execute(f"INSERT INTO outreach({cols}) VALUES({marks})", list(data.values()))
    conn.commit()
    return int(cur.lastrowid)


def get_outreach(conn: sqlite3.Connection, outreach_id: int) -> dict[str, Any] | None:
    return _row(conn.execute("SELECT * FROM outreach WHERE id = ?", (outreach_id,)).fetchone())


def update_outreach(conn: sqlite3.Connection, outreach_id: int, **fields: Any) -> None:
    fields = {k: v for k, v in fields.items() if k in OUTREACH_FIELDS}
    if not fields:
        return
    sets = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE outreach SET {sets}, updated_at = ? WHERE id = ?", [*fields.values(), now_iso(), outreach_id])
    conn.commit()


_OUTREACH_SELECT = """
SELECT o.*, j.title AS job_title, j.company_name AS company_name, j.status AS job_status,
       j.tailored_dir AS tailored_dir, j.latest_version AS latest_version, j.score AS job_score
FROM outreach o JOIN jobs j ON j.id = o.job_id
"""


def list_outreach(conn: sqlite3.Connection, *, kind: str | None = None, status: str | None = None,
                  job_id: int | None = None, due_on: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    where: list[str] = []
    params: list[Any] = []
    if kind:
        where.append("o.kind = ?")
        params.append(kind)
    if status and status != "all":
        parts = [p.strip() for p in status.split(",") if p.strip()]
        where.append("o.status IN (" + ",".join("?" for _ in parts) + ")")
        params.extend(parts)
    if job_id is not None:
        where.append("o.job_id = ?")
        params.append(job_id)
    if due_on is not None:
        where.append("o.scheduled_for IS NOT NULL AND date(o.scheduled_for) <= date(?)")
        params.append(due_on)
    wsql = (" WHERE " + " AND ".join(where)) if where else ""
    order = "ORDER BY CASE o.status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 WHEN 'failed' THEN 2 ELSE 3 END, o.id DESC"
    rows = conn.execute(_OUTREACH_SELECT + wsql + f" {order} LIMIT ?", [*params, limit]).fetchall()
    return _rows(rows)


def get_application(conn: sqlite3.Connection, job_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        _OUTREACH_SELECT + " WHERE o.job_id = ? AND o.kind = 'application' ORDER BY o.id DESC LIMIT 1",
        (job_id,),
    ).fetchone()
    return _row(row)


# ---------------------------------------------------------------------------
# Funding signals
# ---------------------------------------------------------------------------
def upsert_signal(conn: sqlite3.Connection, signal: dict[str, Any]) -> bool:
    link = (signal.get("link") or "").strip()
    if not link:
        return False
    exists = conn.execute("SELECT 1 FROM funding_signals WHERE link = ?", (link,)).fetchone()
    if exists:
        return False
    conn.execute(
        """INSERT INTO funding_signals(title, link, source, published_at, summary, company_guess, matched_keywords, created_at)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            signal.get("title", ""), link, signal.get("source", ""), signal.get("published_at", ""),
            signal.get("summary", ""), signal.get("company_guess", ""),
            signal.get("matched_keywords", ""), now_iso(),
        ),
    )
    conn.commit()
    return True


def list_signals(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    return _rows(conn.execute("SELECT * FROM funding_signals ORDER BY id DESC LIMIT ?", (limit,)).fetchall())


# ---------------------------------------------------------------------------
# Revisions
# ---------------------------------------------------------------------------
def add_revision(conn: sqlite3.Connection, job_id: int, version: int, feedback: str,
                 summary: str, source: str = "web", provider: str = "") -> int:
    cur = conn.execute(
        "INSERT INTO revisions(job_id, version, feedback, summary, source, provider, created_at) VALUES(?, ?, ?, ?, ?, ?, ?)",
        (job_id, version, feedback or "", summary or "", source or "web", provider or "", now_iso()),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_revisions(conn: sqlite3.Connection, job_id: int) -> list[dict[str, Any]]:
    return _rows(conn.execute("SELECT * FROM revisions WHERE job_id = ? ORDER BY version ASC, id ASC", (job_id,)).fetchall())


# ---------------------------------------------------------------------------
# Scan runs
# ---------------------------------------------------------------------------
def add_scan_run(conn: sqlite3.Connection, stats: dict[str, Any]) -> int:
    import json as _json
    detail = {k: v for k, v in stats.items() if k not in {
        "started_at", "finished_at", "companies_ok", "companies_failed", "new_jobs",
        "updated_jobs", "filtered_out", "new_signals",
    }}
    cur = conn.execute(
        """INSERT INTO scan_runs(started_at, finished_at, companies_ok, companies_failed, new_jobs,
               updated_jobs, filtered_out, new_signals, detail)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            stats.get("started_at") or now_iso(), stats.get("finished_at") or now_iso(),
            int(stats.get("companies_ok") or 0), int(stats.get("companies_failed") or 0),
            int(stats.get("new_jobs") or 0), int(stats.get("updated_jobs") or 0),
            int(stats.get("filtered_out") or 0), int(stats.get("new_signals") or 0),
            _json.dumps(detail, default=str),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def last_scan_run(conn: sqlite3.Connection) -> dict[str, Any] | None:
    return _row(conn.execute("SELECT * FROM scan_runs ORDER BY id DESC LIMIT 1").fetchone())
