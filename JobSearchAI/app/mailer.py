"""Sending modes (approve / hybrid / autopilot), follow-up scheduling, digest email, Telegram and IMAP replies."""

from __future__ import annotations

import email as email_lib
import html as html_lib
import imaplib
import re
import smtplib
import sqlite3
import ssl
from datetime import date, datetime
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path
from typing import Any

from . import db
from .config import VALID_SENDING_MODES, Settings, get_settings
from .llm_router import LLMRouter
from .prefilter import normalize
from .resume_import import read_base_resume
from .tailorer import load_job_docs, merge_profile, tailor_for_job
from .util import (
    add_days, gmail_compose_url, http_json, html_escape, now_iso, strip_html, today_str, truncate,
)


class MailError(Exception):
    """User-actionable email / outreach error."""


# ---------------------------------------------------------------------------
# Runtime overrides (stored in meta) and secret redaction
# ---------------------------------------------------------------------------
def get_runtime(conn: sqlite3.Connection, settings: Settings) -> dict[str, Any]:
    mode = (db.get_meta(conn, "sending_mode", settings.sending_mode) or settings.sending_mode).lower()
    if mode not in VALID_SENDING_MODES:
        mode = "approve"
    cap_raw = db.get_meta(conn, "autopilot_daily_cap", "")
    try:
        cap = int(cap_raw) if cap_raw != "" else int(settings.autopilot_daily_cap)
    except ValueError:
        cap = int(settings.autopilot_daily_cap)
    return {"sending_mode": mode, "autopilot_daily_cap": max(0, cap)}


def set_runtime(conn: sqlite3.Connection, *, sending_mode: str | None = None,
                autopilot_daily_cap: int | None = None) -> dict[str, Any]:
    if sending_mode is not None:
        mode = str(sending_mode).strip().lower()
        if mode not in VALID_SENDING_MODES:
            raise ValueError(f"sending_mode must be one of {VALID_SENDING_MODES}")
        db.set_meta(conn, "sending_mode", mode)
    if autopilot_daily_cap is not None:
        cap = int(autopilot_daily_cap)
        if cap < 0 or cap > 100:
            raise ValueError("autopilot_daily_cap must be between 0 and 100")
        db.set_meta(conn, "autopilot_daily_cap", cap)
    return get_runtime(conn, get_settings())


def _secrets(settings: Settings) -> list[str]:
    return [v for v in (
        settings.smtp_pass, settings.imap_pass, settings.telegram_bot_token, settings.gemini_api_key,
        settings.openrouter_api_key, settings.hunter_api_key, settings.serper_api_key,
    ) if v and len(v) >= 4]


def redact(text: str, settings: Settings) -> str:
    out = str(text or "")
    for secret in _secrets(settings):
        out = out.replace(secret, "***")
    return out


# ---------------------------------------------------------------------------
# Message composition helpers
# ---------------------------------------------------------------------------
def _plain_md(text: str) -> str:
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", text or "")
    s = re.sub(r"__(.+?)__", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", s)
    s = re.sub(r"^#{1,6}\s*", "", s, flags=re.M)
    return s.strip()


def extract_cover_body(cover_md: str) -> str:
    """Return the letter body from the greeting through the sign-off (without letterhead/address/date)."""
    text = _plain_md(cover_md)
    m = re.search(r"(Dear\b.*?)(?:Sincerely|Best regards|Kind regards|Warm regards|Regards|Thank you)[, ]", text, flags=re.S | re.I)
    if m:
        return m.group(1).strip()
    m = re.search(r"(Dear\b.*)", text, flags=re.S | re.I)
    if m:
        return m.group(1).strip()
    # Fallback: drop the first 5 short letterhead lines.
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) > 6:
        return "\n".join(lines[5:]).strip()
    return text


def _contact_first_name(contact: dict[str, Any] | None, profile: dict[str, str]) -> str:
    name = ((contact or {}).get("name") or profile.get("name") or "").strip()
    first = name.split()[0] if name else ""
    return first if first and first.lower() not in ("hiring", "recruiter", "talent") else ""


def application_subject(job: dict[str, Any], profile: dict[str, str]) -> str:
    name = profile.get("name") or "Candidate"
    return f"Application: {job.get('title', 'Role')} at {job.get('company_name', 'Company')} — {name}"


def application_body(job: dict[str, Any], cover_md: str, profile: dict[str, str],
                     contact: dict[str, Any] | None = None) -> str:
    greeting = f"Hi {_contact_first_name(contact, profile)}," if _contact_first_name(contact, profile) else "Dear Hiring Team,"
    body = extract_cover_body(cover_md)
    # If the extracted body starts with its own greeting, don't duplicate it.
    if not body.lstrip().lower().startswith(("dear", "hi ", "hello")):
        body = f"{greeting}\n\n{body}"
    sig_lines = [profile.get("name") or "", " | ".join(p for p in (profile.get("phone"), profile.get("email"), profile.get("linkedin")) if p)]
    sig = "\n".join(p for p in sig_lines if p)
    # Include the job link so the recipient can match the application.
    link_line = f"Role: {job.get('url') or job.get('apply_url') or ''}".strip()
    tail = "\n\n" + (link_line + "\n\n" if job.get("url") or job.get("apply_url") else "") + f"Best regards,\n{sig}\n"
    return (body.rstrip() + tail).strip() + "\n"


def followup_copy(day: int, job: dict[str, Any], profile: dict[str, str],
                  contact: dict[str, Any] | None = None) -> tuple[str, str]:
    title = job.get("title") or "the role"
    company = job.get("company_name") or "your team"
    first = _contact_first_name(contact, profile)
    greeting = f"Hi {first}," if first else "Hello,"
    name = profile.get("name") or "Candidate"
    if day <= 3:
        opener = f"I wanted to follow up on my application for the {title} role at {company}."
        middle = "I remain very interested in the opportunity and would be glad to share more about how my experience aligns with the team's priorities."
    elif day <= 5:
        opener = f"I'm circling back on my application for the {title} role at {company}."
        middle = "I'd welcome the chance to discuss how I could contribute, and I'm happy to provide any additional information that would be helpful."
    else:
        opener = f"I'm writing one last time regarding the {title} role at {company}."
        middle = "If the timing isn't right or the role has moved forward with other candidates, no reply is needed — otherwise I'd still welcome a brief conversation."
    sig_lines = [name, " | ".join(p for p in (profile.get("phone"), profile.get("email")) if p)]
    sig = "\n".join(p for p in sig_lines if p)
    body = f"{greeting}\n\n{opener}\n\n{middle}\n\nThank you for your time and consideration.\n\nBest regards,\n{sig}\n"
    subject = f"Re: {application_subject(job, profile)}"
    return subject, body


# ---------------------------------------------------------------------------
# SMTP
# ---------------------------------------------------------------------------
def smtp_send(settings: Settings, to: str, subject: str, body: str, *,
              in_reply_to: str = "", references: str = "") -> str:
    """Send a plain-text email. Returns the Message-ID. Raises MailError on failure."""
    if not settings.smtp_configured:
        raise MailError("SMTP is not configured (set SMTP_HOST, SMTP_USER, SMTP_PASS in .env).")
    to = (to or "").strip()
    if not to or "@" not in to:
        raise MailError("No valid recipient email address.")
    from_addr = settings.smtp_from or settings.smtp_user
    msg = EmailMessage()
    msg["From"] = formataddr((settings.user_name or "", from_addr))
    msg["To"] = to
    msg["Subject"] = subject
    domain = from_addr.split("@", 1)[1] if "@" in from_addr else None
    msg_id = make_msgid(domain=domain)
    msg["Message-ID"] = msg_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = references or in_reply_to
    msg.set_content(body)
    try:
        if settings.smtp_ssl or settings.smtp_port == 465:
            server: smtplib.SMTP = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=30,
                                                    context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30)
        try:
            if not settings.smtp_ssl and settings.smtp_tls and settings.smtp_port != 465:
                server.ehlo()
                if server.has_extn("starttls"):
                    server.starttls(context=ssl.create_default_context())
                    server.ehlo()
            server.login(settings.smtp_user, settings.smtp_pass)
            server.send_message(msg)
        finally:
            try:
                server.quit()
            except Exception:  # noqa: BLE001
                pass
    except MailError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise MailError(redact(f"SMTP send failed: {exc}", settings)) from exc
    return msg_id


# ---------------------------------------------------------------------------
# Outreach state helpers
# ---------------------------------------------------------------------------
def _is_verified_recipient(conn: sqlite3.Connection, job_id: int, recipient: str) -> bool:
    recipient = (recipient or "").strip().lower()
    if not recipient or "@" not in recipient:
        return False
    rows = conn.execute("SELECT email, email_source FROM contacts WHERE job_id = ?", (job_id,)).fetchall()
    for r in rows:
        if (r["email"] or "").strip().lower() == recipient:
            source = (r["email_source"] or "").strip().lower()
            if source in ("jd", "hunter", "hunter_finder", "manual") or (r["email_source"] == "" and r["source"] == "manual"):
                return True
    return False


def _append_note(existing: str, note: str) -> str:
    existing = (existing or "").strip()
    if not note or note in existing:
        return existing
    return (existing + " " + note).strip() if existing else note


def _set_job_status_if(conn: sqlite3.Connection, job_id: int, new_status: str, allowed_from: tuple[str, ...]) -> None:
    job = db.get_job(conn, job_id)
    if job and (job.get("status") or "new") in allowed_from:
        db.update_job(conn, job_id, status=new_status)


def _autopilot_count(conn: sqlite3.Connection, day: str) -> int:
    try:
        return int(db.get_meta(conn, f"autopilot_count_{day}", "0") or 0)
    except ValueError:
        return 0


def _bump_autopilot_count(conn: sqlite3.Connection, day: str) -> int:
    n = _autopilot_count(conn, day) + 1
    db.set_meta(conn, f"autopilot_count_{day}", n)
    return n


def approve_outreach(conn: sqlite3.Connection, outreach_id: int, settings: Settings | None = None,
                     *, auto: bool = False, note: str = "") -> dict[str, Any]:
    """Move a pending draft to approved (ready for 1-click Gmail or SMTP send)."""
    settings = settings or get_settings()
    o = db.get_outreach(conn, outreach_id)
    if not o:
        raise MailError(f"Outreach #{outreach_id} not found.")
    if o["status"] == "approved":
        return o
    if o["status"] != "pending":
        raise MailError(f"Cannot approve outreach #{outreach_id} from status '{o['status']}'.")
    updates: dict[str, Any] = {"status": "approved", "approved_at": now_iso()}
    if not o.get("gmail_url"):
        updates["gmail_url"] = gmail_compose_url(o.get("recipient") or "", o.get("subject") or "", o.get("body") or "")
    if note:
        updates["notes"] = _append_note(o.get("notes") or "", note)
    db.update_outreach(conn, outreach_id, **updates)
    if o["kind"] == "application":
        _set_job_status_if(conn, o["job_id"], "approved", ("new", "shortlisted", "tailored"))
    updated = db.get_outreach(conn, outreach_id)
    db.log_activity(conn, "outreach", f"{'Auto-approved' if auto else 'Approved'} {o['kind']} draft for {updated.get('company_name')} — {updated.get('job_title')}.", o["job_id"])
    return updated


def schedule_followups(conn: sqlite3.Connection, application: dict[str, Any], settings: Settings,
                       *, today: str | None = None) -> list[dict[str, Any]]:
    """Create pending follow-up rows at +3/+5/+7 days (FOLLOWUP_DAYS) after an application is sent."""
    if not application or application.get("kind") != "application":
        return []
    job = db.get_job(conn, application["job_id"])
    if not job:
        return []
    base_day = (application.get("sent_at") or "")[:10] or (today or today_str())
    contact = db.get_contact(conn, application["contact_id"]) if application.get("contact_id") else None
    profile = merge_profile(settings, read_base_resume(settings.resume_path))
    created: list[dict[str, Any]] = []
    for day in sorted(set(settings.followup_days)):
        existing = conn.execute(
            "SELECT id FROM outreach WHERE job_id = ? AND kind = 'followup' AND followup_day = ? AND status != 'cancelled'",
            (job["id"], day),
        ).fetchone()
        if existing:
            continue
        subject, body = followup_copy(day, job, profile, contact)
        oid = db.create_outreach(
            conn, job_id=job["id"], contact_id=application.get("contact_id"),
            parent_id=application["id"], kind="followup", followup_day=day, channel="email",
            recipient=application.get("recipient") or "", subject=subject, body=body,
            gmail_url=gmail_compose_url(application.get("recipient") or "", subject, body),
            status="pending", scheduled_for=add_days(base_day, day),
            notes=f"Follow-up #{day} day(s) after sending the application.",
        )
        created.append(db.get_outreach(conn, oid))  # type: ignore[arg-type]
    if created:
        db.log_activity(conn, "followup", f"Scheduled {len(created)} follow-up(s) for {job.get('company_name')} — {job.get('title')} on days {', '.join('+' + str(d) for d in settings.followup_days)}.", job["id"])
    return created


def cancel_followups(conn: sqlite3.Connection, job_id: int, reason: str = "") -> int:
    rows = conn.execute(
        "SELECT id, status FROM outreach WHERE job_id = ? AND kind = 'followup' AND status IN ('pending','approved','failed')",
        (job_id,),
    ).fetchall()
    for r in rows:
        db.update_outreach(conn, r["id"], status="cancelled", notes=_append_note("", reason or "Cancelled (application closed or no longer active)."))
    if rows:
        db.log_activity(conn, "followup", f"Cancelled {len(rows)} pending follow-up(s) for job #{job_id}.", job_id)
    return len(rows)


def send_outreach(conn: sqlite3.Connection, outreach_id: int, settings: Settings | None = None) -> dict[str, Any]:
    """Send an approved outreach via SMTP. Records failure on the row and raises MailError."""
    settings = settings or get_settings()
    o = db.get_outreach(conn, outreach_id)
    if not o:
        raise MailError(f"Outreach #{outreach_id} not found.")
    if o["status"] == "sent":
        return o
    if o["status"] not in ("approved", "failed"):
        raise MailError(f"Approve this draft before sending (current status: {o['status']}).")
    if o["kind"] == "followup" and (o.get("job_status") in db.TERMINAL_STATUSES):
        db.update_outreach(conn, outreach_id, status="cancelled", notes=_append_note(o.get("notes") or "", "Cancelled: job is already closed/replied."))
        raise MailError("Follow-up cancelled because the job is already replied/interview/closed.")
    parent = db.get_outreach(conn, o["parent_id"]) if o.get("parent_id") else None
    try:
        msg_id = smtp_send(
            settings, o.get("recipient") or "", o.get("subject") or "", o.get("body") or "",
            in_reply_to=(parent or {}).get("message_id") or "", references=(parent or {}).get("message_id") or "",
        )
    except MailError as exc:
        db.update_outreach(conn, outreach_id, status="failed", error=str(exc)[:500])
        db.log_activity(conn, "error", f"Send failed for {o.get('company_name')} — {o.get('job_title')}: {truncate(str(exc), 200)}", o["job_id"])
        raise
    sent_at = now_iso()
    db.update_outreach(conn, outreach_id, status="sent", sent_at=sent_at, message_id=msg_id, error="",
                       channel="smtp" if o["kind"] == "application" else o.get("channel", "email"))
    updated = db.get_outreach(conn, outreach_id)
    if o["kind"] == "application":
        _set_job_status_if(conn, o["job_id"], "sent", ("new", "shortlisted", "tailored", "approved"))
        app_row = db.get_outreach(conn, outreach_id)
        schedule_followups(conn, app_row, settings)  # type: ignore[arg-type]
        db.log_activity(conn, "sent", f"Application sent to {o.get('recipient')} for {o.get('company_name')} — {o.get('job_title')}.", o["job_id"])
    else:
        db.log_activity(conn, "sent", f"Follow-up (day {o.get('followup_day')}) sent to {o.get('recipient')} for {o.get('company_name')} — {o.get('job_title')}.", o["job_id"])
    return updated  # type: ignore[return-value]


def mark_sent_manual(conn: sqlite3.Connection, outreach_id: int, settings: Settings | None = None) -> dict[str, Any]:
    """Mark an approved draft as sent manually (e.g. after using the 1-click Open in Gmail link)."""
    settings = settings or get_settings()
    o = db.get_outreach(conn, outreach_id)
    if not o:
        raise MailError(f"Outreach #{outreach_id} not found.")
    if o["status"] == "sent":
        return o
    if o["status"] not in ("approved", "failed"):
        raise MailError("Approve the draft first, then use Open in Gmail and mark it as sent.")
    sent_at = now_iso()
    db.update_outreach(conn, outreach_id, status="sent", sent_at=sent_at, channel="gmail", error="",
                       notes=_append_note(o.get("notes") or "", "Marked sent manually after Gmail compose."))
    updated = db.get_outreach(conn, outreach_id)
    if o["kind"] == "application":
        _set_job_status_if(conn, o["job_id"], "sent", ("new", "shortlisted", "tailored", "approved"))
        app_row = db.get_outreach(conn, outreach_id)
        schedule_followups(conn, app_row, settings)  # type: ignore[arg-type]
        db.log_activity(conn, "sent", f"Application marked sent (Gmail/manual) for {o.get('company_name')} — {o.get('job_title')}; follow-ups scheduled.", o["job_id"])
    else:
        db.log_activity(conn, "sent", f"Follow-up (day {o.get('followup_day')}) marked sent for {o.get('company_name')} — {o.get('job_title')}.", o["job_id"])
    return updated  # type: ignore[return-value]


def skip_outreach(conn: sqlite3.Connection, outreach_id: int, reason: str = "") -> dict[str, Any]:
    o = db.get_outreach(conn, outreach_id)
    if not o:
        raise MailError(f"Outreach #{outreach_id} not found.")
    if o["status"] == "sent":
        raise MailError("Already sent — cannot skip.")
    db.update_outreach(conn, outreach_id, status="skipped", notes=_append_note(o.get("notes") or "", reason or "Skipped by user."))
    if o["kind"] == "application":
        _set_job_status_if(conn, o["job_id"], "tailored", ("approved",))
        cancel_followups(conn, o["job_id"], "Cancelled because the application draft was skipped.")
    db.log_activity(conn, "outreach", f"Skipped {o['kind']} draft for {o.get('company_name')} — {o.get('job_title')}.", o["job_id"])
    return db.get_outreach(conn, outreach_id)  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Sending policy: approve / hybrid / autopilot
# ---------------------------------------------------------------------------
def prepare_application(conn: sqlite3.Connection, job_id: int, settings: Settings | None = None, *,
                        refresh: bool = False, router: LLMRouter | None = None) -> dict[str, Any] | None:
    """Create (or refresh) the application draft for a tailored job and enforce the sending policy."""
    settings = settings or get_settings()
    job = db.get_job(conn, job_id)
    if not job:
        raise ValueError(f"Job #{job_id} not found")
    docs = load_job_docs(job, settings)
    if not docs.get("version") or not docs.get("cover"):
        return None  # not tailored yet
    existing = db.get_application(conn, job_id)
    # Once an application has actually been sent, never overwrite or duplicate it (revisions keep v+1 docs on disk).
    if existing and existing["status"] == "sent":
        return existing
    contact = db.primary_contact(conn, job_id)
    recipient = (contact or {}).get("email") or (job.get("contact_email") or "")
    contact_id = (contact or {}).get("id")
    profile = merge_profile(settings, read_base_resume(settings.resume_path))
    subject = application_subject(job, profile)
    body = application_body(job, docs.get("cover") or "", profile, contact)
    gmail = gmail_compose_url(recipient, subject, body)
    notes = ""
    if not recipient:
        notes = "No contact email found — add a contact or apply via the job link, then mark as applied."
    elif (contact or {}).get("email_source") == "pattern":
        notes = "Recipient is an unverified pattern-guess email — verify it before sending."
    if existing and existing["status"] in ("pending", "approved", "failed") and existing["kind"] == "application":
        if not refresh and existing.get("body") == body and existing.get("recipient") == recipient and existing.get("subject") == subject:
            return existing
        db.update_outreach(conn, existing["id"], contact_id=contact_id, recipient=recipient, subject=subject,
                           body=body, gmail_url=gmail, status="pending", error="",
                           notes=(notes or ("Refreshed with v%s documents." % docs["version"])))
        oid = existing["id"]
        if existing["status"] == "approved":
            _set_job_status_if(conn, job_id, "tailored", ("approved",))
    elif existing and existing["status"] in ("pending", "approved", "failed"):
        return existing
    else:
        oid = db.create_outreach(
            conn, job_id=job_id, contact_id=contact_id, kind="application", channel="email",
            recipient=recipient, subject=subject, body=body, gmail_url=gmail, status="pending",
            scheduled_for=today_str(), notes=notes or f"Prepared from tailored v{docs['version']}.",
        )
    db.log_activity(conn, "outreach", f"Prepared application draft for {job.get('company_name')} — {job.get('title')} (recipient: {recipient or 'none'}).", job_id)
    enforce_policy(conn, job_id, settings)
    return db.get_outreach(conn, oid)


def enforce_policy(conn: sqlite3.Connection, job_id: int, settings: Settings | None = None,
                   *, today: str | None = None) -> dict[str, Any]:
    """Apply approve / hybrid / autopilot rules to a job's pending application draft."""
    settings = settings or get_settings()
    rt = get_runtime(conn, settings)
    mode, cap = rt["sending_mode"], int(rt["autopilot_daily_cap"])
    app = db.get_application(conn, job_id)
    if not app or app["kind"] != "application":
        return {"action": "no-draft", "status": ""}
    if app["status"] != "pending":
        return {"action": "none", "status": app["status"]}
    job = db.get_job(conn, job_id)
    if not job:
        return {"action": "none", "status": app["status"]}
    if mode == "approve":
        return {"action": "awaiting-approval", "status": "pending"}

    # Never auto-send to an unverified pattern-guess address (or to nobody).
    verified = _is_verified_recipient(conn, job_id, app.get("recipient") or "")
    if not verified:
        db.update_outreach(conn, app["id"], notes=_append_note(app.get("notes") or "", "Held for manual approval: no verified recipient email."))
        return {"action": "held-no-verified-recipient", "status": "pending"}

    day = today or today_str()
    if mode == "hybrid":
        score = job.get("score")
        if score is None or int(score) < int(settings.hybrid_min_score):
            return {"action": f"awaiting-approval-hybrid-score-{score}", "status": "pending"}
        why = f"Hybrid auto-approval: fit score {score} ≥ {settings.hybrid_min_score}."
    else:  # autopilot
        weekday = date.fromisoformat(day).weekday()
        if weekday not in settings.autopilot_weekdays:
            db.update_outreach(conn, app["id"], notes=_append_note(app.get("notes") or "", "Autopilot paused today (weekday not allowed)."))
            return {"action": "held-weekend-or-disallowed-day", "status": "pending"}
        if _autopilot_count(conn, day) >= cap:
            db.update_outreach(conn, app["id"], notes=_append_note(app.get("notes") or "", f"Autopilot weekday cap reached ({cap}/day); queued for the next run."))
            return {"action": "held-daily-cap", "status": "pending"}
        why = f"Autopilot auto-approval ({_autopilot_count(conn, day) + 1}/{cap} today)."

    approved = approve_outreach(conn, app["id"], settings, auto=True, note=why)
    if mode == "autopilot":
        _bump_autopilot_count(conn, day)
    if settings.smtp_configured:
        try:
            sent = send_outreach(conn, app["id"], settings)
            return {"action": "auto-sent", "status": sent["status"], "id": app["id"]}
        except MailError as exc:
            # Status is now 'failed' with the error saved; it can be retried or sent via Gmail link.
            return {"action": "auto-send-failed", "status": "failed", "error": str(exc), "id": app["id"]}
    # No SMTP: approved and ready for 1-click Gmail; never claim it was sent.
    db.update_outreach(conn, app["id"], notes=_append_note(approved.get("notes") or "", "SMTP not configured: open in Gmail, send, then click Mark sent."))
    return {"action": "auto-approved-gmail-ready", "status": "approved", "id": app["id"]}


def apply_policy_to_pending(conn: sqlite3.Connection, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Re-run the sending policy for every pending application (call after changing sending mode)."""
    settings = settings or get_settings()
    rows = conn.execute("SELECT id, job_id FROM outreach WHERE kind = 'application' AND status = 'pending' ORDER BY id").fetchall()
    results = []
    for r in rows:
        res = enforce_policy(conn, int(r["job_id"]), settings)
        results.append({"job_id": int(r["job_id"]), "outreach_id": int(r["id"]), **res})
    return results


def process_due_followups(conn: sqlite3.Connection, settings: Settings | None = None, *,
                          today: str | None = None) -> list[dict[str, Any]]:
    """Make due follow-ups ready (approve mode) or send them automatically (hybrid/autopilot)."""
    settings = settings or get_settings()
    day = today or today_str()
    rt = get_runtime(conn, settings)
    mode = rt["sending_mode"]
    due = db.list_outreach(conn, kind="followup", status="pending", due_on=day, limit=200)
    results: list[dict[str, Any]] = []
    for o in due:
        job = db.get_job(conn, o["job_id"])
        parent = db.get_outreach(conn, o["parent_id"]) if o.get("parent_id") else None
        if not job or (job.get("status") in db.TERMINAL_STATUSES) or not parent or parent["status"] != "sent":
            db.update_outreach(conn, o["id"], status="cancelled",
                               notes=_append_note(o.get("notes") or "", "Cancelled: application not sent or job already closed/replied."))
            results.append({"id": o["id"], "job_id": o["job_id"], "action": "cancelled", "day": o["followup_day"]})
            continue
        verified = _is_verified_recipient(conn, o["job_id"], o.get("recipient") or "")
        auto_send = mode in ("hybrid", "autopilot") and verified and settings.smtp_configured
        try:
            approve_outreach(conn, o["id"], settings, auto=False, note=f"Follow-up day {o['followup_day']} is due.")
        except MailError:
            continue
        action = "ready-gmail"
        error = ""
        if auto_send:
            try:
                send_outreach(conn, o["id"], settings)
                action = "auto-sent"
            except MailError as exc:
                action = "send-failed"
                error = str(exc)
        else:
            note = "SMTP not configured: open in Gmail, send, then Mark sent." if not settings.smtp_configured else (
                "Held for manual send: no verified recipient email." if not verified else "Approve mode: send via Gmail or SMTP.")
            cur = db.get_outreach(conn, o["id"]) or o
            db.update_outreach(conn, o["id"], notes=_append_note(cur.get("notes") or "", note))
            db.log_activity(conn, "followup", f"Follow-up day {o['followup_day']} due for {o.get('company_name')} — {o.get('job_title')} (ready for 1-click Gmail).", o["job_id"])
        results.append({"id": o["id"], "job_id": o["job_id"], "action": action, "day": o["followup_day"], "error": error})
    return results


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------
def send_telegram(settings: Settings, text: str) -> tuple[bool, str]:
    if not settings.telegram_configured:
        return False, "Telegram not configured (set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)."
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    try:
        data = http_json(url, method="POST", json_body={
            "chat_id": settings.telegram_chat_id, "text": truncate(text, 3900),
            "disable_web_page_preview": True,
        }, timeout=20, retries=0)
        if isinstance(data, dict) and data.get("ok"):
            return True, ""
        return False, redact(f"Telegram API error: {truncate(str(data), 200)}", settings)
    except Exception as exc:  # noqa: BLE001
        return False, redact(f"Telegram send failed: {truncate(str(exc), 200)}", settings)


# ---------------------------------------------------------------------------
# Daily digest
# ---------------------------------------------------------------------------
def _contact_line(c: dict[str, Any]) -> str:
    if not c:
        return "—"
    bits = [c.get("name") or "", c.get("title") or ""]
    who = " · ".join(b for b in bits if b) or (c.get("role_label") or "")
    email = c.get("email") or ""
    src = c.get("email_source") or ""
    if email:
        tag = "guess" if src == "pattern" else src or "email"
        who = (who + f" <{email}>" if who else email) + f" [{tag}]"
    elif c.get("linkedin_url"):
        who = (who or "Contact") + " [LinkedIn only]"
    return who or "—"


STATUS_BADGE = {
    "new": "🆕 new", "shortlisted": "⭐ shortlisted", "tailored": "📝 tailored", "approved": "✅ approved",
    "sent": "📤 sent", "replied": "💬 replied", "interview": "🎯 interview", "offer": "🏆 offer",
    "rejected": "❌ rejected", "skipped": "⏭ skipped", "archived": "🗄 archived",
}


def build_digest(conn: sqlite3.Connection, settings: Settings, *, today: str | None = None) -> dict[str, Any]:
    day = today or today_str()
    rt = get_runtime(conn, settings)
    base = settings.web_base_url.rstrip("/")
    counts = db.status_counts(conn)
    list_res = db.list_jobs(conn, status="new,shortlisted,tailored,approved", limit=25, sort="score")
    jobs = list_res["jobs"]
    signals = db.list_signals(conn, limit=8)
    followups = [o for o in db.list_outreach(conn, kind="followup", limit=100)
                 if o["status"] in ("pending", "approved") and (o.get("scheduled_for") or "")[:10] <= day]
    applications = db.list_outreach(conn, kind="application", status="pending,approved,failed", limit=100)
    pending_approvals = [a for a in applications if a["status"] in ("pending", "approved")]
    due_count = len(followups)
    pending_count = len([a for a in applications if a["status"] == "pending"])

    subject = f"JobSearchAI Daily Digest — {day} — {len(jobs)} open role(s), {due_count} follow-up(s) due"

    # ---- plain text ----
    t: list[str] = [f"JOBSEARCHAI DAILY DIGEST — {day}", "=" * 48,
                    f"Open roles shown: {len(jobs)} | Tailored: {counts.get('tailored', 0)} | Approved: {counts.get('approved', 0)} | Sent: {counts.get('sent', 0)}",
                    f"Pending approvals: {pending_count} | Follow-ups due: {due_count} | New funding signals: {len(signals)}",
                    f"Sending mode: {rt['sending_mode']} (daily cap {rt['autopilot_daily_cap']})", ""]
    t.append("TOP ROLES (apply / tailor from the dashboard)")
    t.append("-" * 48)
    if not jobs:
        t.append("No open roles yet. Run `python run.py scan` to pull jobs from your company boards.")
    for j in jobs:
        score = f"{j['score']}/100" if j.get("score") is not None else "not scored"
        t.append(f"[#{j['id']}] {j['title']} — {j['company_name']} ({j.get('location') or 'location N/A'})")
        t.append(f"     status: {STATUS_BADGE.get(j['status'], j['status'])} | fit: {score} | prefilter: {j.get('prefilter_score', 0)} | {j.get('apply_url') or j.get('url') or ''}")
        t.append(f"     contact: {_contact_line({'name': j.get('contact_name'), 'email': j.get('contact_email'), 'email_source': j.get('contact_source'), 'role_label': j.get('contact_role')}) if j.get('contact_name') or j.get('contact_email') else '—'}")
        t.append(f"     dashboard: {base}/#job-{j['id']}")
    t.append("")
    t.append("APPROVALS & OUTREACH READY")
    t.append("-" * 48)
    if not pending_approvals:
        t.append("Nothing waiting for approval.")
    for a in pending_approvals:
        state = "READY — needs approval" if a["status"] == "pending" else "APPROVED — open in Gmail / send, then mark sent"
        t.append(f"[#{a['job_id']}] {a['job_title']} — {a['company_name']} | {a['kind']} | {state} | to: {a.get('recipient') or '(no recipient)'}")
        if a.get("gmail_url"):
            t.append(f"     Open in Gmail: {a['gmail_url']}")
        t.append(f"     dashboard: {base}/#job-{a['job_id']}")
    for f in followups:
        t.append(f"[#{f['job_id']}] FOLLOW-UP day {f.get('followup_day')} — {f['job_title']} at {f['company_name']} | {f['status']} | due {f.get('scheduled_for')} | to: {f.get('recipient') or '(none)'}")
        if f.get("gmail_url") and f["status"] == "approved":
            t.append(f"     Open in Gmail: {f['gmail_url']}")
    t.append("")
    t.append("FUNDING SIGNALS (hidden-job radar)")
    t.append("-" * 48)
    if not signals:
        t.append("No funding signals stored yet (run scan; configure FUNDING_FEEDS).")
    for s in signals:
        guess = f" [{s['company_guess']}]" if s.get("company_guess") else ""
        t.append(f"• {s['title']}{guess} ({s.get('source') or 'rss'}, {s.get('published_at') or 'date n/a'}) {s['link']}")
    t += ["", "REVISE BY EMAIL", "-" * 48,
          "Reply to this digest with:  #<JOB_ID> your feedback",
          "Example:  #12 emphasize platform strategy, shorten the cover letter, remove blockchain",
          "Your reply is picked up by `python run.py check-replies` (IMAP) and creates the next changes_vN.md version.", "",
          f"Dashboard: {base}/"]

    # ---- HTML ----
    css = ("body{font-family:Segoe UI,Arial,sans-serif;background:#f3f5f8;margin:0;padding:18px;color:#1c2430}"
           ".wrap{max-width:820px;margin:0 auto}.card{background:#fff;border-radius:10px;padding:18px 22px;margin:0 0 16px;box-shadow:0 1px 4px rgba(0,0,0,.07)}"
           "h1{font-size:20px;margin:0 0 4px}h2{font-size:15px;text-transform:uppercase;letter-spacing:.05em;color:#1f3a5f;margin:0 0 10px;border-bottom:1px solid #e2e7ee;padding-bottom:6px}"
           ".muted{color:#667085;font-size:13px}.job{border:1px solid #e6eaf0;border-radius:8px;padding:12px 14px;margin:10px 0}"
           ".job h3{margin:0 0 4px;font-size:15px}.pill{display:inline-block;background:#eef2f7;border-radius:99px;padding:2px 9px;font-size:12px;margin-right:5px}"
           ".btn{display:inline-block;background:#1f3a5f;color:#fff !important;text-decoration:none;padding:6px 12px;border-radius:6px;font-size:13px;margin:6px 6px 0 0}"
           ".btn.alt{background:#e8eef5;color:#1f3a5f !important}.score{font-weight:700;color:#1f3a5f}"
           "a{color:#1f3a5f}code{background:#eef2f7;padding:1px 5px;border-radius:4px}li{margin:4px 0}"
           ".warn{background:#fff7e6;border:1px solid #f5d48a;border-radius:7px;padding:8px 10px;font-size:13px}")
    h: list[str] = [f"<!doctype html><html><body style=\"margin:0;background:#f3f5f8\"><div class=\"wrap\">"
                    f"<div class=\"card\"><h1>JobSearchAI Daily Digest</h1><div class=\"muted\">{html_escape(day)} · sending mode: <b>{html_escape(rt['sending_mode'])}</b> (daily cap {rt['autopilot_daily_cap']})</div>"
                    f"<p style=\"margin:10px 0 0\"><span class=\"pill\">{len(jobs)} open roles</span><span class=\"pill\">{counts.get('tailored',0)} tailored</span>"
                    f"<span class=\"pill\">{counts.get('approved',0)} approved</span><span class=\"pill\">{counts.get('sent',0)} sent</span>"
                    f"<span class=\"pill\">{pending_count} awaiting approval</span><span class=\"pill\">{due_count} follow-ups due</span></p>"
                    f"<p style=\"margin:8px 0 0\"><a class=\"btn\" href=\"{html_escape(base)}/\">Open dashboard</a></p></div>"]
    h.append("<div class=\"card\"><h2>Top roles</h2>")
    if not jobs:
        h.append("<p class=\"muted\">No open roles yet. Run <code>python run.py scan</code> to pull jobs from your company boards.</p>")
    for j in jobs:
        score_txt = f"{j['score']}/100" if j.get("score") is not None else "not scored"
        contact = _contact_line({"name": j.get("contact_name"), "title": "", "email": j.get("contact_email"), "email_source": j.get("contact_source")}) if (j.get("contact_name") or j.get("contact_email")) else "—"
        link = j.get("apply_url") or j.get("url") or ""
        h.append(f"<div class=\"job\"><h3><a href=\"{html_escape(link)}\">#{j['id']} · {html_escape(j['title'])}</a></h3>"
                 f"<div><b>{html_escape(j['company_name'])}</b> · {html_escape(j.get('location') or 'Location N/A')}</div>"
                 f"<div style=\"margin:6px 0\"><span class=\"pill\">{html_escape(STATUS_BADGE.get(j['status'], j['status']))}</span>"
                 f"<span class=\"pill\">fit <span class=\"score\">{html_escape(score_txt)}</span></span><span class=\"pill\">prefilter {j.get('prefilter_score', 0)}</span></div>"
                 f"<div class=\"muted\">Contact: {html_escape(contact)}</div>"
                 f"<div><a class=\"btn\" href=\"{html_escape(base)}/#job-{j['id']}\">Review &amp; tailor</a>"
                 + (f"<a class=\"btn alt\" href=\"{html_escape(link)}\">Job posting</a>" if link else "")
                 + "</div></div>")
    h.append("</div>")

    h.append("<div class=\"card\"><h2>Approvals &amp; outreach</h2>")
    if not pending_approvals and not followups:
        h.append("<p class=\"muted\">Nothing waiting for approval or due right now.</p>")
    for a in pending_approvals:
        state = "Needs approval" if a["status"] == "pending" else "Approved — send, then mark sent"
        gmail = a.get("gmail_url") or ""
        h.append(f"<div class=\"job\"><b>#{a['job_id']} · {html_escape(a['job_title'])}</b> at {html_escape(a['company_name'])}"
                 f"<div><span class=\"pill\">{html_escape(a['kind'])}</span><span class=\"pill\">{html_escape(state)}</span>"
                 f"<span class=\"pill\">to: {html_escape(a.get('recipient') or '(no recipient)')}</span></div>"
                 + (f"<div class=\"muted\">Note: {html_escape(a.get('notes') or '')}</div>" if a.get("notes") else "")
                 + "<div>"
                 + (f"<a class=\"btn alt\" href=\"{html_escape(gmail)}\">Open in Gmail</a>" if gmail else "")
                 + f"<a class=\"btn\" href=\"{html_escape(base)}/#job-{a['job_id']}\">Approve / manage in dashboard</a></div></div>")
    for f in followups:
        gmail = f.get("gmail_url") or ""
        h.append(f"<div class=\"job\"><b>Follow-up day {f.get('followup_day')} · #{f['job_id']} {html_escape(f['job_title'])}</b> at {html_escape(f['company_name'])}"
                 f"<div><span class=\"pill\">{html_escape(f['status'])}</span><span class=\"pill\">due {html_escape(str(f.get('scheduled_for') or ''))}</span></div>"
                 + (f"<div><a class=\"btn alt\" href=\"{html_escape(gmail)}\">Open follow-up in Gmail</a><a class=\"btn\" href=\"{html_escape(base)}/#job-{f['job_id']}\">Manage</a></div>" if (gmail and f["status"] == "approved") else f"<div><a class=\"btn\" href=\"{html_escape(base)}/#job-{f['job_id']}\">Manage in dashboard</a></div>")
                 + "</div>")
    h.append("</div>")

    h.append("<div class=\"card\"><h2>Funding signals — hidden-job radar</h2>")
    if not signals:
        h.append("<p class=\"muted\">No funding signals stored yet.</p>")
    else:
        h.append("<ul>")
        for s in signals:
            guess = f" <b>[{html_escape(s['company_guess'])}]</b>" if s.get("company_guess") else ""
            h.append(f"<li><a href=\"{html_escape(s['link'])}\">{html_escape(s['title'])}</a>{guess} <span class=\"muted\">— {html_escape(s.get('source') or 'rss')}, {html_escape(s.get('published_at') or '')}</span></li>")
        h.append("</ul>")
    h.append("</div>")

    h.append("<div class=\"card\"><h2>Revise by replying to this email</h2>"
             "<p>Reply with <code>#&lt;JOB_ID&gt; your feedback</code>. Example:</p>"
             "<p><code>#12 emphasize platform strategy, shorten the cover letter, remove blockchain</code></p>"
             "<p class=\"muted\">Replies are read from your IMAP inbox by <code>python run.py check-replies</code> and create the next "
             "<code>changes_vN.md</code> version with your base resume still untouched. You can also revise directly from the dashboard.</p></div>"
             f"<p class=\"muted\" style=\"text-align:center\"><a href=\"{html_escape(base)}/\">Open JobSearchAI dashboard</a></p></div></body></html>")

    return {
        "subject": subject, "text": "\n".join(t), "html": "\n".join(h), "today": day,
        "counts": {"open_jobs": len(jobs), "pending_approvals": pending_count, "followups_due": due_count,
                   "signals": len(signals), **counts},
        "sending_mode": rt["sending_mode"],
    }


def send_digest(conn: sqlite3.Connection, settings: Settings | None = None, *, today: str | None = None,
                send_email: bool = True, send_telegram_msg: bool = True) -> dict[str, Any]:
    """Process due follow-ups, build the digest, save a preview, send via SMTP + Telegram when configured."""
    settings = settings or get_settings()
    settings.ensure_dirs()
    followups = process_due_followups(conn, settings, today=today)
    digest = build_digest(conn, settings, today=today)
    preview_path = settings.data_dir / "digest_preview.html"
    preview_path.write_text(digest["html"], encoding="utf-8")
    (settings.data_dir / "digest_preview.txt").write_text(digest["text"], encoding="utf-8")
    result: dict[str, Any] = {
        "subject": digest["subject"], "counts": digest["counts"], "followups_processed": followups,
        "preview_path": str(preview_path), "email_sent": False, "email_error": "", "telegram_sent": False,
        "telegram_error": "", "recipients": [], "sending_mode": digest["sending_mode"],
    }
    if send_email and settings.smtp_configured:
        recipients = settings.digest_recipients()
        errors = []
        for rcpt in recipients:
            try:
                smtp_send(settings, rcpt, digest["subject"], digest["text"])
                result["recipients"].append(rcpt)
            except MailError as exc:
                errors.append(str(exc))
        result["email_sent"] = bool(result["recipients"])
        result["email_error"] = "; ".join(errors)[:500]
    elif send_email:
        result["email_error"] = "SMTP not configured — digest saved as a preview instead."
    if send_telegram_msg and settings.telegram_configured:
        top = [f"#{j['id']} {j['title']} @ {j['company_name']}" for j in db.list_jobs(conn, status="new,shortlisted,tailored,approved", limit=5, sort="score")["jobs"]]
        msg = "\n".join([
            f"📬 JobSearchAI Digest — {digest['today']}",
            f"{digest['counts'].get('open_jobs', 0)} open roles · {digest['counts'].get('pending_approvals', 0)} awaiting approval · {digest['counts'].get('followups_due', 0)} follow-ups due",
            "", *top, "", f"Dashboard: {settings.web_base_url}/",
        ])
        ok, err = send_telegram(settings, msg)
        result["telegram_sent"], result["telegram_error"] = ok, err
    db.set_meta(conn, "last_digest_date", digest["today"])
    db.set_meta(conn, "last_digest_at", now_iso())
    status_bits = []
    status_bits.append("email sent to " + ", ".join(result["recipients"]) if result["email_sent"] else "email not sent (" + (result["email_error"] or "disabled") + ")")
    if settings.telegram_configured:
        status_bits.append("telegram sent" if result["telegram_sent"] else "telegram failed")
    db.log_activity(conn, "digest", f"Daily digest for {digest['today']}: {len(result['followups_processed'])} follow-up(s) processed; " + "; ".join(status_bits) + ".")
    return result


# ---------------------------------------------------------------------------
# IMAP reply polling: "#JOB_ID feedback"
# ---------------------------------------------------------------------------
def _decode_mime_header(value: Any) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(str(value))))
    except Exception:  # noqa: BLE001
        return str(value)


def strip_quoted_reply(body: str) -> str:
    """Keep only the freshly written part of an email reply (drop quoted digest text)."""
    text = (body or "").replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith(">"):
            continue
        if re.match(r"^On .+ wrote:\s*$", stripped):
            break
        if re.match(r"^-{2,}\s*(Original Message|Forwarded message)\s*-{2,}$", stripped, re.I):
            break
        if re.match(r"^_{5,}\s*$", stripped) and out:
            break
        if re.match(r"^(From|Sent|To|Subject):\s", stripped) and out and any("jobsearchai daily digest" in ln.lower() or "digest" in ln.lower() for ln in out):
            break
        out.append(line)
    return "\n".join(out).strip()


def parse_feedback_email(body: str) -> list[tuple[int, str]]:
    """Extract (job_id, feedback) pairs from `#123 feedback text` in an email reply."""
    cleaned = strip_quoted_reply(body)
    matches = list(re.finditer(r"(?:(?<=^)|(?<=\s))#\s*(\d{1,7})\b", cleaned, flags=re.M))
    results: list[tuple[int, str]] = []
    for i, m in enumerate(matches):
        job_id = int(m.group(1))
        end = matches[i + 1].start() if i + 1 < len(matches) else len(cleaned)
        feedback = cleaned[m.end():end]
        feedback = re.sub(r"^\s*(?:feedback|revision|changes?|note)\s*[:\-–—]\s*", "", feedback, flags=re.I)
        feedback = re.sub(r"\s+", " ", feedback).strip(" \t\n-–—:,;")
        results.append((job_id, feedback))
    # Merge duplicate ids in the same email by concatenating their feedback.
    merged: dict[int, list[str]] = {}
    order: list[int] = []
    for jid, fb in results:
        if jid not in merged:
            merged[jid] = []
            order.append(jid)
        if fb:
            merged[jid].append(fb)
    return [(jid, " ".join(merged[jid]).strip()) for jid in order]


def _extract_email_body(msg: email_lib.message.Message) -> str:
    """Plain-text body from an email.message.Message (falls back to stripped HTML)."""
    plain_parts: list[str] = []
    html_parts: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            if part.is_multipart():
                continue
            disposition = (part.get("Content-Disposition") or "").lower()
            if "attachment" in disposition:
                continue
            ctype = part.get_content_type()
            if ctype not in ("text/plain", "text/html"):
                continue
            try:
                payload = part.get_payload(decode=True) or b""
                charset = part.get_content_charset() or "utf-8"
                text = payload.decode(charset, errors="replace")
            except Exception:  # noqa: BLE001
                text = str(part.get_payload() or "")
            (plain_parts if ctype == "text/plain" else html_parts).append(text)
    else:
        try:
            payload = msg.get_payload(decode=True) or b""
            charset = msg.get_content_charset() or "utf-8"
            raw = payload.decode(charset, errors="replace") if payload else str(msg.get_payload() or "")
        except Exception:  # noqa: BLE001
            raw = str(msg.get_payload() or "")
        if msg.get_content_type() == "text/html":
            html_parts.append(raw)
        else:
            plain_parts.append(raw)
    if plain_parts:
        return "\n".join(plain_parts)
    if html_parts:
        return strip_html("\n".join(html_parts))
    return ""


def _imap_connect(settings: Settings):
    if settings.imap_ssl:
        conn = imaplib.IMAP4_SSL(settings.imap_host, settings.imap_port, timeout=30)
    else:
        conn = imaplib.IMAP4(settings.imap_host, settings.imap_port)
    conn.login(settings.imap_user, settings.imap_pass)
    return conn


def check_replies(conn: sqlite3.Connection, settings: Settings | None = None, *,
                  router: LLMRouter | None = None, limit: int = 20) -> dict[str, Any]:
    """Poll the IMAP inbox for `#JOB_ID feedback` replies and revise those jobs."""
    settings = settings or get_settings()
    result: dict[str, Any] = {"ok": False, "error": "", "processed": [], "emails": 0, "feedback_sent": 0}
    if not settings.imap_configured:
        result["error"] = "IMAP is not configured (set IMAP_HOST, IMAP_USER, IMAP_PASS / SMTP creds in .env)."
        return result
    imap = None
    try:
        imap = _imap_connect(settings)
        typ, _ = imap.select(settings.imap_folder or "INBOX", readonly=False)
        if typ != "OK":
            raise MailError(f"Could not select IMAP folder '{settings.imap_folder}'.")
        last_uid = 0
        try:
            last_uid = int(db.get_meta(conn, "imap_last_uid", "0") or 0)
        except ValueError:
            last_uid = 0
        criteria = "ALL" if last_uid > 0 else "UNSEEN"
        typ, data = imap.uid("search", None, criteria)
        uids: list[int] = []
        if typ == "OK" and data:
            for chunk in data:
                if chunk:
                    for tok in str(chunk, errors="ignore").split():
                        if tok.isdigit():
                            uids.append(int(tok))
        uids = sorted(u for u in uids if u > last_uid)
        if len(uids) > limit:
            uids = uids[-limit:]
        result["ok"] = True
        if not uids:
            return result

        for uid in uids:
            typ, fetched = imap.uid("fetch", str(uid), "(RFC822)")
            raw_msg = None
            if typ == "OK" and fetched:
                for part in fetched:
                    if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], (bytes, bytearray)):
                        raw_msg = bytes(part[1])
                        break
            if not raw_msg:
                if uid > last_uid:
                    last_uid = uid
                continue
            msg = email_lib.message_from_bytes(raw_msg)
            message_id = (msg.get("Message-ID") or f"<uid-{uid}@imap.local>").strip()
            subject = _decode_mime_header(msg.get("Subject"))
            from_addr = email_lib.utils.parseaddr(_decode_mime_header(msg.get("From")))[1]
            seen = conn.execute("SELECT 1 FROM processed_emails WHERE message_id = ?", (message_id,)).fetchone()
            if seen:
                if uid > last_uid:
                    last_uid = uid
                continue
            result["emails"] += 1
            body = _extract_email_body(msg)
            pairs = parse_feedback_email(body)
            acknowledgements: list[str] = []
            for job_id, feedback in pairs:
                job = db.get_job(conn, job_id)
                if not job:
                    result["processed"].append({"job_id": job_id, "ok": False, "error": f"Job #{job_id} not found"})
                    acknowledgements.append(f"#{job_id}: job not found — feedback ignored.")
                    continue
                if not feedback:
                    result["processed"].append({"job_id": job_id, "ok": False, "error": "Empty feedback"})
                    acknowledgements.append(f"#{job_id}: no feedback text found after the job id — nothing changed.")
                    continue
                try:
                    tailored = tailor_for_job(conn, job_id, settings, feedback=feedback, source="email", router=router)
                    try:
                        prepare_application(conn, job_id, settings, refresh=True, router=router)
                    except Exception as exc2:  # noqa: BLE001
                        db.log_activity(conn, "error", f"Could not refresh outreach draft for job #{job_id}: {truncate(str(exc2), 160)}", job_id)
                    result["processed"].append({
                        "job_id": job_id, "ok": True, "version": tailored["version"],
                        "summary": tailored["summary"], "provider": tailored["provider"],
                        "dir": tailored["dir"], "feedback": feedback, "audit_flags": tailored["audit_flags"],
                    })
                    acknowledgements.append(
                        f"#{job_id} ({job.get('company_name')} — {job.get('title')}): revised to v{tailored['version']}. "
                        f"{tailored['summary']}"
                    )
                except Exception as exc:  # noqa: BLE001
                    err = redact(str(exc), settings)
                    result["processed"].append({"job_id": job_id, "ok": False, "error": err, "feedback": feedback})
                    acknowledgements.append(f"#{job_id}: revision failed — {truncate(err, 200)}")
            # Acknowledge by email when SMTP is configured.
            if acknowledgements and from_addr and settings.smtp_configured:
                ack_subject = subject if subject.lower().startswith("re:") else f"Re: {subject or 'Your JobSearchAI feedback'}"
                ack_body = (
                    "Your feedback was received and processed by JobSearchAI.\n\n" + "\n".join(acknowledgements) +
                    f"\n\nDashboard: {settings.web_base_url}/#job-{pairs[0][0]}\n"
                )
                try:
                    smtp_send(settings, from_addr, ack_subject, ack_body, in_reply_to=message_id)
                    result["feedback_sent"] += 1
                except MailError as exc:
                    db.log_activity(conn, "error", f"Could not send revision acknowledgement: {truncate(str(exc), 160)}")
            conn.execute(
                "INSERT OR REPLACE INTO processed_emails(message_id, uid, processed_at) VALUES(?, ?, ?)",
                (message_id, str(uid), now_iso()),
            )
            conn.commit()
            try:
                imap.uid("store", str(uid), "+FLAGS", "\\Seen")
            except Exception:  # noqa: BLE001
                pass
            if uid > last_uid:
                last_uid = uid
                db.set_meta(conn, "imap_last_uid", last_uid)

        db.set_meta(conn, "imap_last_uid", last_uid)
        if result["processed"]:
            ok_n = sum(1 for p in result["processed"] if p["ok"])
            db.log_activity(conn, "reply", f"IMAP replies: {result['emails']} email(s), {ok_n}/{len(result['processed'])} feedback item(s) revised.")
        return result
    except Exception as exc:  # noqa: BLE001
        result["error"] = redact(f"IMAP check failed: {exc}", settings)
        return result
    finally:
        if imap is not None:
            try:
                imap.logout()
            except Exception:  # noqa: BLE001
                pass
