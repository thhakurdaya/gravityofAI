"""Optional Playwright pre-fill helper.

Opens a VISIBLE browser, pre-fills common ATS fields, and STOPS for human review.
It never clicks submit or any apply/next button.
"""

from __future__ import annotations

import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from . import db
from .config import Settings, get_settings
from .mailer import extract_cover_body
from .resume_import import read_base_resume
from .tailorer import load_job_docs, merge_profile
from .util import truncate

_COLLECT_FIELDS_JS = r"""
() => {
  const labelFor = (el) => {
    let label = '';
    if (el.id) {
      try {
        const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
        if (l) label = l.innerText || l.textContent || '';
      } catch (e) {}
    }
    if (!label && el.closest) {
      const wrap = el.closest('label');
      if (wrap) label = wrap.innerText || wrap.textContent || '';
    }
    if (!label) {
      const lb = el.getAttribute('aria-labelledby');
      if (lb) {
        label = lb.split(/\s+/).map(id => { const n = document.getElementById(id); return n ? (n.innerText || n.textContent || '') : ''; }).join(' ');
      }
    }
    return (label || '').replace(/\s+/g, ' ').trim().slice(0, 200);
  };
  return Array.from(document.querySelectorAll('input, textarea, select')).map((el, i) => ({
    i,
    tag: el.tagName.toLowerCase(),
    type: (el.getAttribute('type') || (el.tagName === 'INPUT' ? 'text' : '')).toLowerCase(),
    name: el.getAttribute('name') || '',
    id: el.id || '',
    placeholder: el.getAttribute('placeholder') || '',
    aria: el.getAttribute('aria-label') || '',
    autocomplete: el.getAttribute('autocomplete') || '',
    label: labelFor(el),
    value: (el.value || '').toString(),
    disabled: !!el.disabled,
    readOnly: !!el.readOnly,
    visible: !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length),
  }));
}
"""


def _desc(f: dict[str, Any]) -> str:
    return " ".join(str(f.get(k) or "") for k in ("name", "id", "placeholder", "aria", "label")).lower()


def classify_field(f: dict[str, Any]) -> str:
    """Map a form field to a profile key using name/id/placeholder/label/autocomplete heuristics."""
    tag, ftype = f.get("tag"), (f.get("type") or "").lower()
    d = _desc(f)
    ident = " ".join(str(f.get(k) or "") for k in ("name", "id", "autocomplete")).lower()
    ac = (f.get("autocomplete") or "").lower()
    if tag == "input" and ftype not in ("text", "email", "tel", "url", "number", "") and ftype != "search":
        return ""
    if tag == "select":
        return ""
    if any(w in d for w in ("password", "captcha", "otp", "verification code", "security code", "card number", "credit card")):
        return ""
    if ftype == "email" or ac == "email" or "e-mail" in d or re.search(r"\bemail\b", d) or "email" in ident.split()[0:1] or "email" in ident:
        if not any(w in d for w in ("referral", "recruiter email", "manager email")):
            return "email"
    if ftype == "tel" or ac.startswith("tel") or any(w in d for w in ("phone", "mobile", "contact number", "telephone")):
        return "phone"
    if "linkedin" in d:
        return "linkedin"
    if any(w in d for w in ("github", "portfolio", "personal website", "website", "personal site", "blog", "twitter", "x.com")):
        return "website"
    if tag == "textarea":
        if any(w in d for w in ("cover letter", "coverletter", "cover-letter", "cover_letter", "letter of interest", "motivation letter")):
            return "cover_letter"
        return ""
    if ac == "given-name" or re.search(r"\b(first|given|forename)\s*name\b", d) or any(k in ident for k in ("first_name", "firstname", "first-name", "fname", "given_name", "givenname")):
        return "first_name"
    if ac == "family-name" or re.search(r"\b(last|family|sur|second)\s*name\b", d) or any(k in ident for k in ("last_name", "lastname", "last-name", "lname", "surname", "family_name")):
        return "last_name"
    if re.search(r"\b(full|your|legal|preferred)\s+name\b", d) or ident.strip() in ("name", "fullname", "full_name", "your_name", "candidate_name"):
        return "full_name"
    if any(w in d for w in ("middle name", "middle_name", "middlename")):
        return ""
    if "city" in d or "city" in ident or "town" in d:
        return "city"
    if "state" in d or "province" in d or "region" in d:
        return "state"
    if "country" in d:
        return "country"
    if re.search(r"\blocation\b", d) or ac in ("address-level2", "address-level1") or ident.strip() in ("location", "current_location", "location_city"):
        return "location"
    if any(w in d for w in ("current company", "employer", "organization", "organisation", "company name")):
        return "current_company"
    if any(w in d for w in ("current title", "job title", "current role", "designation")):
        return "current_title"
    return ""


def _split_location(location: str) -> dict[str, str]:
    parts = [p.strip() for p in (location or "").split(",") if p.strip()]
    city = parts[0] if parts else ""
    state = parts[1] if len(parts) > 2 else ""
    country = parts[-1] if len(parts) > 1 else ""
    return {"city": city, "state": state, "country": country}


def _find_upload_resume(job: dict[str, Any], settings: Settings) -> Path | None:
    """Prefer tailored resume PDF, then RESUME_UPLOAD_PATH, then resume/upload_resume.*"""
    raw_dir = (job.get("tailored_dir") or "").strip()
    if raw_dir:
        d = Path(raw_dir)
        if not d.is_absolute():
            d = settings.root / d
        version = int(job.get("latest_version") or 0)
        candidates = []
        if version:
            candidates.append(d / f"resume_v{version}.pdf")
        if d.exists():
            candidates.extend(sorted(d.glob("resume_v*.pdf"), reverse=True))
        for c in candidates:
            if c.exists():
                return c
    if settings.resume_upload_path:
        p = Path(settings.resume_upload_path).expanduser()
        if not p.is_absolute():
            p = settings.root / p
        if p.exists():
            return p
    upload_dir = settings.resume_path.parent
    for pattern in ("*resume*.pdf", "*resume*.docx", "*Resume*.pdf", "*Resume*.docx", "*.pdf", "*.docx"):
        matches = sorted(upload_dir.glob(pattern), key=lambda x: x.stat().st_mtime, reverse=True)
        for m in matches:
            if not m.name.startswith("base_resume"):
                return m
    return None


def prefill_application(job_id: int, settings: Settings | None = None, *, keep_open_seconds: int = 0,
                        pause_on_enter: bool = True, headless: bool = False,
                        conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """Open the job's apply page in a visible browser and pre-fill known fields. Never submits."""
    settings = settings or get_settings()
    own_conn = conn is None
    conn = conn or db.connect(settings.db_path)
    try:
        job = db.get_job(conn, job_id)
        if not job:
            raise ValueError(f"Job #{job_id} not found")
        target_url = (job.get("apply_url") or job.get("url") or "").strip()
        if not target_url:
            raise ValueError("This job has no application URL.")
        profile = merge_profile(settings, read_base_resume(settings.resume_path))
        profile["current_company"] = _current_company(settings, profile)
        profile["current_title"] = _current_title(settings, profile)
        docs = load_job_docs(job, settings)
        cover_text = extract_cover_body(docs.get("cover") or "") if docs.get("cover") else ""
        resume_upload = _find_upload_resume(job, settings)
    finally:
        if own_conn:
            conn.close()

    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError as exc:
        raise RuntimeError("Playwright is not installed. Run: pip install playwright && playwright install chromium") from exc

    filled: list[str] = []
    notes: list[str] = []
    result: dict[str, Any] = {"job_id": job_id, "url": target_url, "filled": filled, "notes": notes,
                              "resume_upload": str(resume_upload) if resume_upload else "", "submitted": False}
    loc = _split_location(profile.get("location") or "")
    values = {
        "first_name": (profile.get("name") or "").split(" ")[0] if profile.get("name") else "",
        "last_name": " ".join((profile.get("name") or "").split(" ")[1:]) if profile.get("name") else "",
        "full_name": profile.get("name") or "",
        "email": profile.get("email") or "",
        "phone": profile.get("phone") or "",
        "linkedin": profile.get("linkedin") or "",
        "website": profile.get("website") or "",
        "location": profile.get("location") or "",
        "city": loc["city"], "state": loc["state"], "country": loc["country"],
        "current_company": profile.get("current_company") or "",
        "current_title": profile.get("current_title") or "",
        "cover_letter": cover_text or "",
    }

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=headless)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"Could not launch Chromium ({exc}). Run: playwright install chromium") from exc
        try:
            context = browser.new_context(viewport={"width": 1366, "height": 900})
            page = context.new_page()
            page.goto(target_url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(1800)

            # Upload resume first (file inputs are not filled by JS text filling).
            if resume_upload:
                file_inputs = page.locator('input[type="file"]')
                if file_inputs.count() > 0:
                    try:
                        file_inputs.first.set_input_files(str(resume_upload))
                        filled.append(f"resume upload ({resume_upload.name})")
                    except Exception as exc:  # noqa: BLE001
                        notes.append(f"Resume upload field could not be filled automatically: {truncate(str(exc), 120)}")
                else:
                    notes.append("No file-upload field found on this page.")
            else:
                notes.append("No uploadable resume file found (export a tailored PDF or set RESUME_UPLOAD_PATH).")

            fields = page.evaluate(_COLLECT_FIELDS_JS) or []
            seen_for_kind: dict[str, int] = {}
            for f in fields:
                if not f.get("visible") or f.get("disabled") or f.get("readOnly"):
                    continue
                if f.get("tag") == "input" and (f.get("type") or "") in ("file", "hidden", "submit", "button", "checkbox", "radio", "search"):
                    continue
                kind = classify_field(f)
                if not kind:
                    continue
                value = values.get(kind) or ""
                if not value.strip():
                    continue
                if (f.get("value") or "").strip():
                    continue  # never overwrite what the user/ATS already put there
                # Do not fill every "email" field twice except explicit confirm-email is fine; cap at 2.
                if seen_for_kind.get(kind, 0) >= (2 if kind == "email" else 1):
                    continue
                try:
                    locator = page.locator("input, textarea, select").nth(int(f["i"]))
                    locator.fill(str(value), timeout=3000)
                    seen_for_kind[kind] = seen_for_kind.get(kind, 0) + 1
                    filled.append(kind)
                except Exception:  # noqa: BLE001 - page-specific widgets are left for the human
                    continue

            notes.append("Review everything carefully. Nothing was submitted — complete remaining fields and click submit yourself.")
            if not headless:
                if keep_open_seconds > 0:
                    notes.append(f"Browser stays open for {keep_open_seconds}s for your review.")
                    try:
                        page.wait_for_timeout(int(keep_open_seconds * 1000))
                    except Exception:  # noqa: BLE001
                        pass
                elif pause_on_enter:
                    try:
                        print("\nPre-fill complete. Review the browser window; nothing has been submitted.")
                        input("Press Enter here to close the browser... ")
                    except (EOFError, KeyboardInterrupt):
                        pass
        finally:
            try:
                browser.close()
            except Exception:  # noqa: BLE001
                pass
    return result


def _current_company(settings: Settings, profile: dict[str, str]) -> str:
    import os
    return (os.environ.get("USER_CURRENT_COMPANY") or "").strip()


def _current_title(settings: Settings, profile: dict[str, str]) -> str:
    """Best-effort: use the resume headline (text after the first '|' in the line after the name)."""
    md = read_base_resume(settings.resume_path)
    lines = [ln.strip() for ln in md.splitlines() if ln.strip()]
    for ln in lines[1:5]:
        if "@" in ln or "linkedin" in ln.lower():
            continue
        if "|" in ln:
            first = ln.split("|", 1)[0].strip().strip("*")
            if 2 <= len(first.split()) <= 8:
                return first
    return ""
