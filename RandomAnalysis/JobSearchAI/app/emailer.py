"""Email digest sender (SMTP), IMAP reply feedback listener, follow-up scheduler, and Telegram alerts."""

from __future__ import annotations

import email
import imaplib
import os
import re
import smtplib
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.header import decode_header
from email.mime.text import MIMEText
from typing import Any


def smtp_configured() -> bool:
    return bool(os.getenv("SMTP_USER") and os.getenv("SMTP_PASSWORD"))


def send_email(to_email: str, subject: str, body: str, html: bool = False) -> tuple[bool, str]:
    host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    port = int(os.getenv("SMTP_PORT", "587"))
    user = os.getenv("SMTP_USER", "")
    password = os.getenv("SMTP_PASSWORD", "")
    if not user or not password:
        return False, "SMTP_USER / SMTP_PASSWORD not set in .env"

    msg = MIMEText(body, "html" if html else "plain", "utf-8")
    msg["From"] = user
    msg["To"] = to_email
    msg["Subject"] = subject

    try:
        with smtplib.SMTP(host, port, timeout=20) as server:
            server.starttls()
            server.login(user, password)
            server.send_message(msg)
        return True, "sent"
    except Exception as e:
        return False, str(e)


def send_telegram(message: str) -> bool:
    token = os.getenv("TELEGRAM_TOKEN", "")
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": message, "parse_mode": "HTML"}).encode("utf-8")
    try:
        req = urllib.request.Request(url, data=data, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status == 200
    except Exception:
        return False


def build_digest_email(jobs: list[dict[str, Any]], date_str: str) -> tuple[str, str]:
    """Build daily JD digest email with reply instructions for feedback loop."""
    subject = f"[JobSearchAI] {len(jobs)} matched roles — {date_str}"
    lines = [
        f"Hi — here are your top {len(jobs)} matched roles for {date_str}:\n",
        "TIP: Reply directly to this email using `#JOB_ID your feedback` to revise that role's resume & cover letter.",
        "Example: `#42 emphasize my B2B SaaS pricing work and shorten cover letter`\n",
        "-" * 60,
    ]
    for j in jobs:
        jd_preview = (j.get("jd_text") or "")[:450].replace("\n", " ")
        lines.append(
            f"\n#{j['id']} | [{j.get('score', 0)}/100] {j['title']} @ {j['company']}\n"
            f"Location: {j.get('location', 'N/A')} | ATS: {j.get('ats', '')}\n"
            f"Skills: {j.get('key_skills', '')}\n"
            f"Why: {j.get('match_reason', '')}\n"
            f"JD Preview: {jd_preview}...\n"
            f"Apply URL: {j['url']}\n"
        )
    return subject, "\n".join(lines)


def gmail_compose_url(to_email: str, subject: str, body: str) -> str:
    params = urllib.parse.urlencode({"view": "cm", "fs": "1", "to": to_email, "su": subject, "body": body})
    return f"https://mail.google.com/mail/?{params}"


def build_follow_up_schedule(days: list[int] | None = None) -> list[tuple[str, str]]:
    """Create 3/5/7-day follow-up schedule ISO timestamps."""
    days = days or [3, 5, 7]
    now = datetime.now(timezone.utc)
    return [(f"followup_{d}d", (now + timedelta(days=d)).isoformat(timespec="seconds")) for d in days]


def _decode_hdr(val: str | None) -> str:
    if not val:
        return ""
    parts = decode_header(val)
    out = []
    for raw, enc in parts:
        if isinstance(raw, bytes):
            out.append(raw.decode(enc or "utf-8", errors="ignore"))
        else:
            out.append(raw)
    return "".join(out)


def poll_feedback_replies(max_messages: int = 10) -> list[dict[str, Any]]:
    """Poll IMAP inbox for replies to `[JobSearchAI]` emails containing `#ID feedback`."""
    host = os.getenv("IMAP_HOST", "imap.gmail.com")
    port = int(os.getenv("IMAP_PORT", "993"))
    user = os.getenv("SMTP_USER", "")
    password = os.getenv("SMTP_PASSWORD", "")
    if not user or not password:
        return []

    feedback_items: list[dict[str, Any]] = []
    try:
        mail = imaplib.IMAP4_SSL(host, port)
        mail.login(user, password)
        mail.select("INBOX")
        _, data = mail.search(None, '(UNSEEN SUBJECT "JobSearchAI")')
        msg_ids = (data[0] or b"").split()[-max_messages:]
        for mid in msg_ids:
            _, msg_data = mail.fetch(mid, "(RFC822)")
            if not msg_data or not isinstance(msg_data[0], tuple):
                continue
            msg = email.message_from_bytes(msg_data[0][1])
            body = ""
            if msg.is_multipart():
                for part in msg.walk():
                    if part.get_content_type() == "text/plain":
                        body = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore")
                        break
            else:
                body = (msg.get_payload(decode=True) or b"").decode("utf-8", errors="ignore")

            # Parse top reply line(s) before quoted email
            clean_reply = body.split("\nOn ")[0].strip()
            for match in re.finditer(r"#(\d+)\s+([^\n]+)", clean_reply):
                feedback_items.append(
                    {
                        "job_id": int(match.group(1)),
                        "feedback_text": match.group(2).strip(),
                        "subject": _decode_hdr(msg.get("Subject")),
                    }
                )
        mail.logout()
    except Exception:
        pass
    return feedback_items
