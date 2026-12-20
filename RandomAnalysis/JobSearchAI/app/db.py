"""SQLite storage layer for jobs, signals, contacts, tailored drafts, feedback, and outreach."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from app.config import DATA_DIR, DB_PATH, load_companies


def parse_tc_min_lpa(tc_text: str) -> float:
    """Parse lower bound of Indian TC strings like '₹95 LPA – ₹1.85 Cr' or '₹1.1 Cr – ₹2.4 Cr+' into LPA."""
    s = (tc_text or "").replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(cr|crore|lpa|lakhs?|l)\b", s, re.IGNORECASE)
    if not m:
        return 0.0
    val = float(m.group(1))
    unit = m.group(2).lower()
    return val * 100.0 if unit.startswith("cr") else val


def parse_posted_datetime(raw: str) -> datetime | None:
    """Parse ISO strings or Unix epoch (s/ms) from ATS feeds into UTC datetime."""
    val = str(raw or "").strip()
    if not val:
        return None
    if val.isdigit():
        ts = int(val)
        if ts > 1_000_000_000_000:
            ts = ts / 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except Exception:
            return None
    try:
        iso = val.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                external_key TEXT UNIQUE NOT NULL,
                company TEXT NOT NULL,
                domain TEXT DEFAULT '',
                ats TEXT NOT NULL,
                title TEXT NOT NULL,
                location TEXT DEFAULT '',
                url TEXT NOT NULL,
                jd_text TEXT DEFAULT '',
                score INTEGER DEFAULT 0,
                match_reason TEXT DEFAULT '',
                key_skills TEXT DEFAULT '',
                worth_applying INTEGER DEFAULT 0,
                status TEXT DEFAULT 'new',
                posted_at TEXT DEFAULT '',
                scanned_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS funding_signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                url TEXT UNIQUE NOT NULL,
                source TEXT DEFAULT '',
                summary TEXT DEFAULT '',
                published_at TEXT DEFAULT '',
                fetched_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS contacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER REFERENCES jobs(id) ON DELETE CASCADE,
                company TEXT NOT NULL,
                name TEXT NOT NULL,
                role_title TEXT DEFAULT '',
                contact_type TEXT DEFAULT 'hiring_manager',
                email TEXT DEFAULT '',
                email_status TEXT DEFAULT 'permuted',
                linkedin_url TEXT DEFAULT '',
                source TEXT DEFAULT 'manual',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS drafts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                version INTEGER NOT NULL,
                tailored_resume TEXT NOT NULL,
                cover_letter TEXT NOT NULL,
                cold_email_subject TEXT DEFAULT '',
                cold_email_body TEXT DEFAULT '',
                diff_notes TEXT DEFAULT '',
                feedback_used TEXT DEFAULT '',
                provider_used TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS feedback_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                source TEXT DEFAULT 'web_ui',
                feedback_text TEXT NOT NULL,
                applied INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS outreach_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                contact_id INTEGER REFERENCES contacts(id) ON DELETE SET NULL,
                to_email TEXT NOT NULL,
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                mode TEXT DEFAULT 'approve',
                stage TEXT DEFAULT 'initial',
                status TEXT DEFAULT 'pending_approval',
                scheduled_for TEXT DEFAULT '',
                sent_at TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );
            """
        )


def upsert_job(job: dict[str, Any]) -> tuple[int, bool]:
    """Insert a job if not seen before; return (job_id, is_new)."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id FROM jobs WHERE external_key = ?", (job["external_key"],)
        ).fetchone()
        if row:
            if job.get("score"):
                conn.execute(
                    """
                    UPDATE jobs
                    SET score = ?, match_reason = ?, key_skills = ?, worth_applying = ?
                    WHERE id = ?
                    """,
                    (
                        int(job.get("score", 0)),
                        job.get("match_reason", ""),
                        job.get("key_skills", ""),
                        1 if job.get("worth_applying") else 0,
                        row["id"],
                    ),
                )
            return int(row["id"]), False

        cur = conn.execute(
            """
            INSERT INTO jobs (
                external_key, company, domain, ats, title, location, url, jd_text,
                score, match_reason, key_skills, worth_applying, status, posted_at, scanned_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job["external_key"],
                job.get("company", ""),
                job.get("domain", ""),
                job.get("ats", "manual"),
                job.get("title", ""),
                job.get("location", ""),
                job.get("url", ""),
                job.get("jd_text", ""),
                int(job.get("score", 0)),
                job.get("match_reason", ""),
                job.get("key_skills", ""),
                1 if job.get("worth_applying") else 0,
                job.get("status", "new"),
                job.get("posted_at", ""),
                _now(),
            ),
        )
        return int(cur.lastrowid), True


def list_jobs(
    role_filter: str = "",
    location_filter: str = "",
    min_score: int = 0,
    min_tc_lpa: float = 0.0,
    max_age_days: int = 0,
    status: str = "",
    limit: int = 200,
) -> list[dict]:
    query = "SELECT * FROM jobs WHERE score >= ?"
    params: list[Any] = [min_score]
    if status:
        query += " AND status = ?"
        params.append(status)
    query += " ORDER BY score DESC, scanned_at DESC LIMIT ?"
    params.append(max(limit, 300))

    # Map company name -> Excel TC benchmark / tier from companies.json
    company_meta = {
        (c.get("name") or "").strip().lower(): c
        for c in load_companies()
    }
    now_utc = datetime.now(timezone.utc)
    role_terms = [t.strip().lower() for t in role_filter.split(",") if t.strip()]
    loc_low = (location_filter or "").strip().lower()
    india_kw = ("india", "bengaluru", "bangalore", "hyderabad", "gurugram", "gurgaon", "mumbai", "pune", "chennai", "noida", "karnataka", "telangana")
    us_remote_kw = ("us - remote", "remote-us", "us-remote", "united states", "virginia", "california", "new york", "seattle", "san francisco", "texas", "east coast", "canada")

    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
        results = []
        for r in rows:
            d = dict(r)
            meta = company_meta.get((d.get("company") or "").strip().lower(), {})
            tc_text = meta.get("estimated_tc") or ""
            tc_min = parse_tc_min_lpa(tc_text)
            d["estimated_tc"] = tc_text
            d["tc_min_lpa"] = tc_min
            d["tier"] = meta.get("tier") or ""

            dt = parse_posted_datetime(d.get("posted_at", ""))
            if dt:
                age_days = max(0, (now_utc - dt).days)
                d["posted_date"] = dt.strftime("%Y-%m-%d")
                d["age_days"] = age_days
            else:
                d["posted_date"] = ""
                d["age_days"] = None

            # Role filter (supports comma-separated multiple role names!)
            if role_terms:
                hay = f"{d.get('title', '')} {d.get('company', '')} {d.get('key_skills', '')}".lower()
                if not any(term in hay for term in role_terms):
                    continue

            # Location filter (smart presets + free text)
            job_loc = (d.get("location") or "").lower()
            if loc_low == "india":
                if not any(k in job_loc for k in india_kw):
                    continue
            elif loc_low == "remote_india":
                is_global_remote = "remote, global" in job_loc or ("remote" in job_loc and not any(u in job_loc for u in us_remote_kw))
                is_india = any(k in job_loc for k in india_kw)
                if not (is_global_remote or (is_india and "remote" in job_loc)):
                    continue
            elif loc_low == "bengaluru":
                if "bengaluru" not in job_loc and "bangalore" not in job_loc:
                    continue
            elif loc_low and loc_low not in ("all", "any"):
                if loc_low not in job_loc:
                    continue

            # Package / TC filter (₹ LPA lower bound from Excel benchmark)
            if min_tc_lpa > 0 and tc_min < min_tc_lpa:
                continue

            # Freshness filter
            if max_age_days > 0:
                if d["age_days"] is None or d["age_days"] > max_age_days:
                    continue

            c_count = conn.execute("SELECT COUNT(*) AS n FROM contacts WHERE job_id = ?", (d["id"],)).fetchone()["n"]
            d_count = conn.execute("SELECT COUNT(*) AS n FROM drafts WHERE job_id = ?", (d["id"],)).fetchone()["n"]
            d["contacts_count"] = c_count
            d["drafts_count"] = d_count
            results.append(d)

        results.sort(key=lambda x: (x["age_days"] if x["age_days"] is not None else 9999, -x["score"]))
        return results[:limit]


def get_job(job_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["contacts"] = [
            dict(c) for c in conn.execute("SELECT * FROM contacts WHERE job_id = ? ORDER BY id DESC", (job_id,)).fetchall()
        ]
        d["drafts"] = [
            dict(dr) for dr in conn.execute("SELECT * FROM drafts WHERE job_id = ? ORDER BY version DESC", (job_id,)).fetchall()
        ]
        d["feedback"] = [
            dict(f) for f in conn.execute("SELECT * FROM feedback_log WHERE job_id = ? ORDER BY id DESC", (job_id,)).fetchall()
        ]
        d["outreach"] = [
            dict(o) for o in conn.execute("SELECT * FROM outreach_queue WHERE job_id = ? ORDER BY id DESC", (job_id,)).fetchall()
        ]
        return d


def update_job_status(job_id: int, status: str) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE jobs SET status = ? WHERE id = ?", (status, job_id))


def save_contact(contact: dict[str, Any]) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO contacts (
                job_id, company, name, role_title, contact_type, email, email_status, linkedin_url, source, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                contact.get("job_id"),
                contact.get("company", ""),
                contact.get("name", ""),
                contact.get("role_title", ""),
                contact.get("contact_type", "hiring_manager"),
                contact.get("email", ""),
                contact.get("email_status", "permuted"),
                contact.get("linkedin_url", ""),
                contact.get("source", "manual"),
                _now(),
            ),
        )
        return int(cur.lastrowid)


def save_draft(draft: dict[str, Any]) -> int:
    with get_conn() as conn:
        job_id = int(draft["job_id"])
        row = conn.execute("SELECT COALESCE(MAX(version), 0) AS v FROM drafts WHERE job_id = ?", (job_id,)).fetchone()
        version = int(row["v"]) + 1
        cur = conn.execute(
            """
            INSERT INTO drafts (
                job_id, version, tailored_resume, cover_letter,
                cold_email_subject, cold_email_body, diff_notes, feedback_used, provider_used, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                version,
                draft["tailored_resume"],
                draft["cover_letter"],
                draft.get("cold_email_subject", ""),
                draft.get("cold_email_body", ""),
                draft.get("diff_notes", ""),
                draft.get("feedback_used", ""),
                draft.get("provider_used", ""),
                _now(),
            ),
        )
        return version


def add_feedback(job_id: int, feedback_text: str, source: str = "web_ui", applied: bool = False) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO feedback_log (job_id, source, feedback_text, applied, created_at) VALUES (?, ?, ?, ?, ?)",
            (job_id, source, feedback_text, 1 if applied else 0, _now()),
        )
        return int(cur.lastrowid)


def enqueue_outreach(item: dict[str, Any]) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO outreach_queue (
                job_id, contact_id, to_email, subject, body, mode, stage, status, scheduled_for, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item["job_id"],
                item.get("contact_id"),
                item["to_email"],
                item["subject"],
                item["body"],
                item.get("mode", "approve"),
                item.get("stage", "initial"),
                item.get("status", "pending_approval"),
                item.get("scheduled_for", ""),
                _now(),
            ),
        )
        return int(cur.lastrowid)


def list_outreach(status: str = "") -> list[dict]:
    query = """
        SELECT o.*, j.company, j.title AS job_title, j.url AS job_url
        FROM outreach_queue o
        JOIN jobs j ON j.id = o.job_id
    """
    params: list[Any] = []
    if status:
        query += " WHERE o.status = ?"
        params.append(status)
    query += " ORDER BY o.id DESC LIMIT 200"
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(query, params).fetchall()]


def mark_outreach_status(outreach_id: int, status: str) -> None:
    with get_conn() as conn:
        sent_at = _now() if status == "sent" else ""
        if sent_at:
            conn.execute(
                "UPDATE outreach_queue SET status = ?, sent_at = ? WHERE id = ?",
                (status, sent_at, outreach_id),
            )
        else:
            conn.execute("UPDATE outreach_queue SET status = ? WHERE id = ?", (status, outreach_id))


def save_funding_signal(signal: dict[str, Any]) -> bool:
    with get_conn() as conn:
        try:
            conn.execute(
                """
                INSERT INTO funding_signals (title, url, source, summary, published_at, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    signal.get("title", ""),
                    signal["url"],
                    signal.get("source", ""),
                    signal.get("summary", ""),
                    signal.get("published_at", ""),
                    _now(),
                ),
            )
            return True
        except sqlite3.IntegrityError:
            return False


def list_funding_signals(limit: int = 30) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM funding_signals ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_stats() -> dict[str, Any]:
    with get_conn() as conn:
        return {
            "total_jobs": conn.execute("SELECT COUNT(*) AS n FROM jobs").fetchone()["n"],
            "strong_matches": conn.execute("SELECT COUNT(*) AS n FROM jobs WHERE worth_applying = 1").fetchone()["n"],
            "contacts_found": conn.execute("SELECT COUNT(*) AS n FROM contacts").fetchone()["n"],
            "drafts_generated": conn.execute("SELECT COUNT(*) AS n FROM drafts").fetchone()["n"],
            "pending_outreach": conn.execute("SELECT COUNT(*) AS n FROM outreach_queue WHERE status = 'pending_approval'").fetchone()["n"],
            "sent_outreach": conn.execute("SELECT COUNT(*) AS n FROM outreach_queue WHERE status = 'sent'").fetchone()["n"],
            "funding_signals": conn.execute("SELECT COUNT(*) AS n FROM funding_signals").fetchone()["n"],
        }
