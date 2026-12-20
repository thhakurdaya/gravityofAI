"""Contact waterfall: Hiring manager -> Recruiter -> Founder.

Sources (all optional except JD extraction & free email patterns):
  1. Personal emails found inside the job description (generic inboxes are always rejected).
  2. Optional Hunter.io domain search / email finder.
  3. Optional Serper.dev Google (LinkedIn) people search.
  4. Free email permutator guesses (clearly marked as unverified, low confidence).
"""

from __future__ import annotations

import re
import unicodedata
import urllib.parse
from typing import Any

from .config import Settings, get_settings
from .util import HttpError, domain_from_url, http_json, norm_ws, strip_html, truncate

# ---------------------------------------------------------------------------
# Generic inbox rejection
# ---------------------------------------------------------------------------
GENERIC_LOCALPARTS = {
    "careers", "career", "jobs", "job", "jobsearch", "hr", "humanresources", "humanresource",
    "recruiting", "recruitment", "recruit", "talent", "talentacquisition", "people", "info", "hello",
    "contact", "contacts", "support", "admin", "administrator", "office", "team", "press", "media",
    "sales", "marketing", "billing", "privacy", "legal", "noreply", "notifications", "notification",
    "alerts", "webmaster", "postmaster", "abuse", "security", "inquiries", "enquiries", "general",
    "apply", "applications", "application", "hiring", "resume", "resumes", "cv", "help", "helpdesk",
    "feedback", "partnerships", "partners", "investors", "ir", "community", "events", "newsletter",
    "mail", "email", "enquiry", "reception", "frontdesk", "accounts", "accounting", "finance", "payroll",
    "ops", "operations", "it", "devops", "engineering", "unsubscribe", "bounce", "bounces",
}
_GENERIC_PREFIXES = (
    "careers", "career", "jobs", "recruiting", "recruitment", "talent", "noreply", "donotreply",
    "notifications", "alerts", "webmaster", "postmaster", "support", "admin", "hrteam", "hrindia",
    "humanresources", "inquiries", "enquiries",
)

ATS_EMAIL_DOMAINS = {
    "greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "recruitee.com", "myworkdayjobs.com",
    "workday.com", "smartrecruiters.com", "jobvite.com", "icims.com", "bamboohr.com",
    "successfactors.com", "taleo.net", "example.com", "sentry.io", "wixpress.com", "email.example.com",
    "ashbyhq.com", "boards.greenhouse.io", "job-boards.greenhouse.io", "hire.lever.co",
}
_ATS_DOMAIN_MARKERS = ("greenhouse", "lever.co", "ashbyhq", "workable", "recruitee", "myworkday", "smartrecruiters", "jobvite", "icims", "bamboohr")

FREE_EMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "ymail.com", "outlook.com", "hotmail.com",
    "live.com", "msn.com", "icloud.com", "me.com", "mac.com", "protonmail.com", "proton.me", "aol.com",
    "zoho.com", "zohomail.com", "rediffmail.com", "gmx.com", "mail.com", "yandex.com",
}

EMAIL_RE = re.compile(r"(?<![\w.+-])([A-Za-z0-9][A-Za-z0-9._%+-]{0,63})@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
_NAME_RE = re.compile(r"\b([A-Z][a-z][a-z'’-]+(?:\s+[A-Z][a-z][a-z'’-]+){1,2})\b")
_NAME_STOPWORDS = {
    "product", "manager", "director", "head", "team", "talent", "hiring", "recruiter", "recruiting",
    "acquisition", "human", "resources", "founder", "officer", "chief", "vice", "president", "engineer",
    "engineering", "company", "group", "please", "contact", "apply", "email", "careers", "senior", "staff",
    "principal", "associate", "lead", "leader", "leadership", "data", "platform", "technology", "technical",
    "people", "operations", "customer", "success", "sales", "marketing", "business", "the", "our", "your",
    "this", "that", "about", "role", "position", "job", "description", "responsibilities", "requirements",
    "equal", "opportunity", "employer", "benefits", "salary", "office", "remote", "hybrid", "location",
    "united", "states", "india", "global", "worldwide", "north", "america", "europe", "asia", "read",
    "more", "apply", "now", "new", "york", "san", "francisco", "london", "bengaluru", "bangalore",
    "us", "we", "you", "who", "will", "be", "is", "are", "as", "an", "a", "on", "in", "to", "for",
    "of", "with", "by", "from", "and", "or", "at", "your", "their", "his", "her", "they", "them",
}

ROLE_LABELS = {
    "hiring_manager": "Hiring manager",
    "recruiter": "Recruiter",
    "founder": "Founder",
    "other": "Other",
}
ROLE_PRIORITY = {"hiring_manager": 0, "recruiter": 1, "founder": 2, "other": 3}
ROLE_QUERIES = [
    ("hiring_manager", '("Head of Product" OR "VP Product" OR "VP of Product" OR "Director of Product" OR "Group Product Manager" OR "Principal Product Manager" OR "Staff Product Manager" OR "Chief Product Officer")'),
    ("recruiter", '("Technical Recruiter" OR "Talent Acquisition" OR "Recruiting" OR "Talent Partner" OR "Sourcer" OR "People Partner")'),
    ("founder", '("Founder" OR "Co-Founder" OR "CEO" OR "Chief Executive Officer")'),
]


# ---------------------------------------------------------------------------
# Email helpers
# ---------------------------------------------------------------------------
def is_valid_email(email: str) -> bool:
    email = (email or "").strip()
    if email.count("@") != 1 or " " in email:
        return False
    local, _, domain = email.partition("@")
    if not local or not domain or "." not in domain or domain.startswith(".") or domain.endswith("."):
        return False
    if not re.match(r"^[A-Za-z0-9._%+-]+$", local):
        return False
    if not re.match(r"^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$", domain):
        return False
    if domain.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".css", ".js")):
        return False
    return True


def is_generic_email(email: str) -> bool:
    """True for role inboxes like careers@, hr@, jobs@, noreply@ etc."""
    email = (email or "").strip().lower()
    if "@" not in email:
        return True
    local = email.split("@", 1)[0].split("+", 1)[0]
    parts = [p for p in re.split(r"[._-]+", local) if p]
    if any(p in GENERIC_LOCALPARTS for p in parts):
        return True
    compact = re.sub(r"[^a-z0-9]", "", local)
    if compact in GENERIC_LOCALPARTS:
        return True
    if any(compact.startswith(pref) for pref in _GENERIC_PREFIXES):
        return True
    if any(compact.startswith(pref) for pref in ("hr", "jobs", "career")):
        # hr@, hr.team@, jobs@, jobs-india@ (but not "hrithik@" which does not match the prefix list above)
        if compact in GENERIC_LOCALPARTS or re.match(r"^(hr|jobs|careers?)(team|india|us|uk|global|in|support|admin)?$", compact):
            return True
    return False


def is_blocked_email_domain(domain: str) -> bool:
    d = (domain or "").lower().strip(".")
    if not d:
        return True
    if d in ATS_EMAIL_DOMAINS:
        return True
    return any(marker in d for marker in _ATS_DOMAIN_MARKERS)


def clean_email(email: str) -> str:
    return (email or "").strip().strip(".,;:()[]<>\"'").lower()


def extract_emails_from_text(text: str) -> list[dict[str, str]]:
    """Extract valid, non-generic, non-ATS emails with surrounding context."""
    text = text or ""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for m in EMAIL_RE.finditer(text):
        email = clean_email(m.group(0))
        if email in seen or not is_valid_email(email):
            continue
        local, _, domain = email.partition("@")
        if is_blocked_email_domain(domain) or is_generic_email(email):
            continue
        seen.add(email)
        start, end = max(0, m.start() - 140), min(len(text), m.end() + 140)
        out.append({"email": email, "before": text[start:m.start()], "after": text[m.end():end],
                    "context": text[start:end].replace("\n", " ")})
    return out


# ---------------------------------------------------------------------------
# Roles & names
# ---------------------------------------------------------------------------
def classify_role(text: str) -> str:
    t = " " + re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip() + " "
    if not t.strip():
        return "other"
    if " hiring manager " in t:
        return "hiring_manager"
    if any(w in t for w in (" founder ", " cofounder ", " co founder ", " ceo ", " chief executive ", " owner ", " managing director ", " entrepreneur ")):
        return "founder"
    if any(w in t for w in (" recruiter ", " recruiting ", " recruitment ", " talent acquisition ", " talent partner ",
                            " talent sourcer ", " sourcer ", " staffing ", " people partner ", " people operations ",
                            " hr business partner ", " human resources ", " head of talent ", " chief people ",
                            " talent lead ", " hr manager ", " hr lead ", " hiring lead ")):
        return "recruiter"
    # Product leadership = likely hiring manager for PM roles.
    if any(w in t for w in (" chief product officer ", " cpo ", " vp product ", " vp of product ", " vice president product ",
                            " vice president of product ", " svp product ", " evp product ", " head of product ",
                            " product head ", " director of product ", " product director ", " director product ",
                            " group product manager ", " gpm ", " principal product manager ", " staff product manager ",
                            " senior product manager ", " sr product manager ", " product manager ", " product lead ",
                            " lead product manager ", " head of data ", " vp data ", " vp of data ", " vp ai ",
                            " head of ai ", " head of analytics ", " director of data ", " director of ai ",
                            " director of engineering ", " vp engineering ", " vp of engineering ", " head of engineering ")):
        return "hiring_manager"
    if " product " in t and any(w in t for w in (" lead ", " leader ", " principal ", " staff ", " director ", " vp ", " head ")):
        return "hiring_manager"
    return "other"


def clean_name(name: str) -> str:
    s = re.sub(r"[^A-Za-z\u00C0-\u024F' .-]", " ", name or "")
    s = norm_ws(s).strip(" .-")
    parts = [p for p in s.split(" ") if p]
    # Keep at most 4 tokens; drop obvious non-name words.
    return " ".join(parts[:4])


def looks_like_person_name(name: str) -> bool:
    tokens = [t.strip(".,").lower() for t in re.split(r"\s+", name or "") if t.strip(".,")]
    if not (2 <= len(tokens) <= 4):
        return False
    if any(t in _NAME_STOPWORDS for t in tokens):
        return False
    if any(len(t) < 2 for t in tokens):
        return False
    return all(re.match(r"^[a-z\u00C0-\u024F'’.-]+$", t) for t in tokens)


def _titlecase_local(local: str) -> str:
    parts = [p for p in re.split(r"[._+-]+", local) if p and not any(c.isdigit() for c in p)]
    if not parts or any(len(p) > 20 for p in parts):
        return ""
    name = " ".join(p.capitalize() for p in parts[:3])
    return name if looks_like_person_name(name) else ""


def _role_from_context(context: str) -> str:
    role = classify_role(context)
    return role if role != "other" else "other"


def extract_jd_contacts(description: str) -> list[dict[str, Any]]:
    """Personal (non-generic) emails from the JD with guessed name/title from context."""
    contacts: list[dict[str, Any]] = []
    for item in extract_emails_from_text(description or ""):
        email, before, after, context = item["email"], item["before"], item["after"], item["context"]
        # Name: closest capitalised 2-3 word phrase before the email, else from the address.
        name = ""
        candidates = _NAME_RE.findall(before[-100:])
        for cand in reversed(candidates):
            cand_clean = clean_name(cand)
            if looks_like_person_name(cand_clean):
                name = cand_clean
                break
        if not name:
            name = _titlecase_local(email.split("@", 1)[0])
        # Prefer the wording closest to the address; fall back to the wider context.
        near = before[-70:] + " " + after[:70]
        role = _role_from_context(near)
        if role == "other":
            role = _role_from_context(context)
        # Position: try to find a role phrase near the email.
        pos_re = re.compile(
            r"(?:hiring manager|recruiter|talent acquisition|head of product|vp of product|vp product|"
            r"director of product|group product manager|principal product manager|staff product manager|"
            r"senior product manager|product manager|founder|co-founder|ceo|chief product officer)[^.\n]{0,40}",
            re.I)
        pos_m = pos_re.search(near) or pos_re.search(context)
        title = norm_ws(pos_m.group(0))[:80] if pos_m else ""
        contacts.append({
            "name": name, "title": title, "role": role, "email": email, "email_source": "jd",
            "email_confidence": 0.9, "linkedin_url": "", "phone": "", "source": "jd",
            "notes": "Personal email found in the job description.",
        })
    return contacts


def extract_people_from_jd(description: str) -> list[dict[str, Any]]:
    """Conservative extraction of named people with hiring roles mentioned in the JD text."""
    text = description or ""
    people: list[dict[str, Any]] = []
    seen: set[str] = set()
    lead = (r"(?:reports? to|reporting to|hiring manager(?:\s+is)?|contact|reach out to|speak (?:with|to)|"
            r"point of contact|led by|managed by|recruiter|talent partner|interview with|coordinated by)")
    role_alt = (r"(?:VP of Product|VP Product|Vice President of Product|Head of Product|Director of Product|"
                r"Group Product Manager|Principal Product Manager|Staff Product Manager|Senior Product Manager|"
                r"Product Manager|Chief Product Officer|CPO|Technical Recruiter|Talent Acquisition[^,.\n]{0,25}|"
                r"Recruiter|Talent Partner|Co[- ]Founder|Founder|CEO)")
    # Lead-in words and role words are case-insensitive, but the person's name must be Capitalised Words.
    pattern = re.compile(
        r"(?i:" + lead + r")\s*[:\-–—]?\s*"
        r"([A-Z][a-z][a-z'’-]+(?:\s+[A-Z][a-z][a-z'’-]+){1,2})"
        r"(?:\s*[,(\-–—]\s*((?i:" + role_alt + r")))?",
    )
    for m in pattern.finditer(text):
        name = clean_name(m.group(1))
        if not looks_like_person_name(name):
            continue
        role_text = m.group(2) or ""
        # Look at the following 12 chars for a role if not captured.
        if not role_text:
            tail = text[m.end():m.end() + 24]
            rm = re.match(r"(?i)\s*(?:[,(\-–—]|\s+is\s+|\s+who is\s+)?\s*(" + role_alt + r")", tail)
            role_text = rm.group(1) if rm else ""
        role = classify_role(role_text) if role_text else "hiring_manager"
        if role == "other":
            role = "hiring_manager"
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        people.append({
            "name": name, "title": norm_ws(role_text), "role": role, "email": "", "email_source": "",
            "email_confidence": 0.0, "linkedin_url": "", "phone": "", "source": "jd_text",
            "notes": "Name mentioned in the job description.",
        })
    return people


# ---------------------------------------------------------------------------
# Domain + email permutator
# ---------------------------------------------------------------------------
def resolve_domain(job: dict[str, Any], company: dict[str, Any] | None = None,
                   jd_contacts: list[dict[str, Any]] | None = None) -> str:
    for raw in ((job.get("company_domain") or ""), ((company or {}).get("domain") or "")):
        d = raw.lower().strip()
        if d.startswith("http"):
            d = domain_from_url(d)
        if d and not is_blocked_email_domain(d) and d not in FREE_EMAIL_DOMAINS and "." in d:
            return d
    # Try careers page / job URL if it is on the company's own domain (not an ATS).
    for raw in ((job.get("url") or ""), ((company or {}).get("careers_url") or "")):
        d = domain_from_url(raw)
        if d and not is_blocked_email_domain(d) and d not in FREE_EMAIL_DOMAINS and "." in d:
            return d
    for c in jd_contacts or []:
        email = c.get("email") or ""
        d = email.split("@", 1)[1] if "@" in email else ""
        if d and not is_blocked_email_domain(d) and d not in FREE_EMAIL_DOMAINS:
            return d
    return ""


def _ascii_lower(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text or "")
    return re.sub(r"[^a-z]", "", norm.encode("ascii", "ignore").decode("ascii").lower())


def split_name(name: str) -> tuple[str, str]:
    tokens = [t for t in re.split(r"\s+", clean_name(name)) if t]
    if len(tokens) < 2:
        return "", ""
    return _ascii_lower(tokens[0]), _ascii_lower(tokens[-1])


def email_permutator(first: str, last: str, domain: str, limit: int = 5) -> list[dict[str, Any]]:
    """Free email-permutator guesses (ordered by likelihood). Never verified."""
    f = _ascii_lower(first)
    l = _ascii_lower(last)
    d = (domain or "").lower().strip().strip(".")
    if not f or not l or not d or "." not in d or is_blocked_email_domain(d) or d in FREE_EMAIL_DOMAINS:
        return []
    candidates = [
        (f"{f}.{l}", 0.50, "first.last"),
        (f"{f}{l}", 0.42, "firstlast"),
        (f"{f}", 0.38, "first"),
        (f"{f}_{l}", 0.36, "first_last"),
        (f"{f[0]}{l}", 0.36, "flast"),
        (f"{f[0]}.{l}", 0.30, "f.last"),
        (f"{f}-{l}", 0.28, "first-last"),
        (f"{f}.{l[0]}", 0.24, "first.l"),
        (f"{l}.{f}", 0.22, "last.first"),
        (f"{l}{f}", 0.18, "lastfirst"),
    ]
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for pattern, conf, label in candidates:
        if pattern in seen:
            continue
        seen.add(pattern)
        email = f"{pattern}@{d}"
        if not is_generic_email(email) and is_valid_email(email):
            out.append({"email": email, "confidence": conf, "pattern": label})
        if len(out) >= max(1, limit):
            break
    return out


# ---------------------------------------------------------------------------
# Hunter.io (optional)
# ---------------------------------------------------------------------------
def hunter_domain_search(domain: str, api_key: str, *, timeout: float = 15, limit: int = 10) -> tuple[list[dict[str, Any]], str]:
    params = urllib.parse.urlencode({"domain": domain, "api_key": api_key, "limit": limit})
    url = f"https://api.hunter.io/v2/domain-search?{params}"
    try:
        data = http_json(url, timeout=timeout, retries=0)
    except Exception as exc:  # noqa: BLE001 - enrichment is optional
        return [], f"Hunter domain-search failed: {truncate(str(exc), 180)}"
    emails = ((data or {}).get("data") or {}).get("emails") or []
    contacts: list[dict[str, Any]] = []
    for e in emails:
        if not isinstance(e, dict):
            continue
        email = clean_email(e.get("value") or "")
        if not is_valid_email(email) or is_generic_email(email) or is_blocked_email_domain(email.split("@", 1)[1]):
            continue
        confidence = float(e.get("confidence") or 0)
        position = norm_ws(e.get("position") or "")
        dept = norm_ws(e.get("department") or "").lower()
        seniority = norm_ws(e.get("seniority") or "").lower()
        name = clean_name(f"{e.get('first_name') or ''} {e.get('last_name') or ''}") or _titlecase_local(email.split("@", 1)[0])
        role = classify_role(position)
        if role == "other":
            # Keep senior product / management / HR people even if the title is unusual.
            if "product" in dept or "product" in position.lower() or "management" in dept or "founder" in seniority or "executive" in seniority or "human_resources" in dept:
                role = "hiring_manager" if ("product" in dept or "product" in position.lower() or "management" in dept or "executive" in seniority) else "recruiter"
            else:
                continue
        contacts.append({
            "name": name, "title": position, "role": role, "email": email, "email_source": "hunter",
            "email_confidence": max(0.3, min(0.97, confidence / 100.0)), "linkedin_url": e.get("linkedin") or "",
            "phone": e.get("phone_number") or "", "source": "hunter",
            "notes": "Hunter.io domain search" + (f" (confidence {int(confidence)}%)" if confidence else ""),
        })
    return contacts, ""


def hunter_email_finder(first: str, last: str, domain: str, api_key: str, *, timeout: float = 15) -> tuple[dict[str, Any] | None, str]:
    if not first or not last or not domain:
        return None, ""
    params = urllib.parse.urlencode({"domain": domain, "first_name": first, "last_name": last, "api_key": api_key})
    url = f"https://api.hunter.io/v2/email-finder?{params}"
    try:
        data = http_json(url, timeout=timeout, retries=0)
    except Exception as exc:  # noqa: BLE001
        return None, f"Hunter email-finder failed: {truncate(str(exc), 160)}"
    d = (data or {}).get("data") or {}
    email = clean_email(d.get("email") or "")
    if not email or not is_valid_email(email) or is_generic_email(email):
        return None, ""
    conf = float(d.get("confidence") or 0)
    return {"email": email, "confidence": max(0.4, min(0.97, conf / 100.0)) if conf else 0.6}, ""


# ---------------------------------------------------------------------------
# Serper.dev Google search (optional)
# ---------------------------------------------------------------------------
def serper_search(query: str, api_key: str, *, num: int = 8, timeout: float = 15) -> tuple[list[dict[str, Any]], str]:
    try:
        data = http_json(
            "https://google.serper.dev/search", method="POST",
            headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
            json_body={"q": query, "num": num}, timeout=timeout, retries=0,
        )
    except Exception as exc:  # noqa: BLE001
        return [], f"Serper search failed: {truncate(str(exc), 180)}"
    organic = (data or {}).get("organic") or []
    return [o for o in organic if isinstance(o, dict)], ""


def parse_linkedin_person(result: dict[str, Any], hint_role: str = "") -> dict[str, Any] | None:
    """Parse a Serper organic result into a person dict if it is a LinkedIn profile."""
    link = (result.get("link") or "").strip()
    if "linkedin.com/in/" not in link.lower():
        return None
    raw_title = norm_ws(result.get("title") or "")
    snippet = norm_ws(result.get("snippet") or "")
    raw = re.sub(r"\s*[\|\-–—]\s*LinkedIn.*$", "", raw_title, flags=re.I).strip()
    parts = [p.strip() for p in re.split(r"\s+[-–—|]\s+", raw) if p.strip()]
    if not parts:
        return None
    name = clean_name(parts[0])
    if not looks_like_person_name(name):
        return None
    position = ""
    if len(parts) > 1:
        seg = parts[1]
        seg = re.split(r"\s+(?:at|@)\s+", seg, maxsplit=1, flags=re.I)[0].strip()
        # Only treat the second segment as a job title when it actually reads like a role
        # (otherwise it is usually just the company name).
        if len(seg) <= 90 and classify_role(seg) != "other":
            position = seg
    role = classify_role(" ".join([position, raw_title, snippet]))
    if role == "other" and hint_role:
        role = hint_role if hint_role in ROLE_PRIORITY else "other"
    if role == "other":
        return None
    if not position:
        first_sentence = re.split(r"[.!?\n]", snippet)[0].strip()
        position = first_sentence[:90] if first_sentence and classify_role(first_sentence) != "other" else ""
    url = link.split("?", 1)[0]
    return {
        "name": name, "title": position, "role": role, "email": "", "email_source": "",
        "email_confidence": 0.0, "linkedin_url": url, "phone": "", "source": "serper",
        "notes": "Public LinkedIn profile found via Serper search. No email is shown on LinkedIn; any email below is an unverified guess." if True else "",
        "snippet": snippet[:240],
    }


def parse_serper_people(results: list[dict[str, Any]], hint_role: str = "") -> list[dict[str, Any]]:
    people: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in results or []:
        p = parse_linkedin_person(r, hint_role=hint_role)
        if not p:
            continue
        key = p["linkedin_url"].lower() or p["name"].lower()
        if key in seen:
            continue
        seen.add(key)
        people.append(p)
    return people


# ---------------------------------------------------------------------------
# Merge / ranking
# ---------------------------------------------------------------------------
def _email_rank(c: dict[str, Any]) -> tuple[int, float]:
    conf = float(c.get("email_confidence") or 0)
    source = (c.get("email_source") or "").lower()
    if not c.get("email"):
        return 0, 0.0
    if source in ("jd", "hunter", "hunter_finder", "manual"):
        return 2, conf
    if source == "pattern":
        return 1, conf
    return 2, conf


def merge_contacts(contacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for c in contacts:
        c = dict(c)
        c["email"] = clean_email(c.get("email") or "")
        if c["email"] and (not is_valid_email(c["email"]) or is_generic_email(c["email"]) or is_blocked_email_domain(c["email"].split("@", 1)[1])):
            c["email"] = ""
        target = None
        for m in merged:
            if c.get("linkedin_url") and m.get("linkedin_url") and c["linkedin_url"].lower().rstrip("/") == m["linkedin_url"].lower().rstrip("/"):
                target = m
                break
            if c.get("email") and m.get("email") and c["email"] == m["email"]:
                target = m
                break
            if c.get("name") and m.get("name") and c["name"].lower() == m["name"].lower() and (
                (c.get("source") == "jd_text" or m.get("source") == "jd_text") or
                (not c.get("linkedin_url") or not m.get("linkedin_url"))
            ):
                target = m
                break
        if target is None:
            merged.append(c)
            continue
        # Merge: prefer stronger email, fill gaps, prefer richer title.
        if _email_rank(c) > _email_rank(target):
            target["email"] = c["email"]
            target["email_source"] = c.get("email_source", "")
            target["email_confidence"] = c.get("email_confidence", 0)
        for key in ("name", "title", "linkedin_url", "phone", "role"):
            if not target.get(key) and c.get(key):
                target[key] = c[key]
        if c.get("title") and len(c["title"]) > len(target.get("title") or "") and not target.get("email_source") == "manual":
            target["title"] = c["title"]
        # Prefer the more specific role classification (hiring_manager/recruiter/founder over other).
        if target.get("role") == "other" and c.get("role") != "other":
            target["role"] = c["role"]
        # Upgrade source label if the new source is an API/verified source.
        if target.get("source") in ("jd_text", "pattern", "") and c.get("source") in ("hunter", "serper"):
            target["source"] = c["source"]
        if c.get("linkedin_url") and not target.get("linkedin_url"):
            target["linkedin_url"] = c["linkedin_url"]
        if c.get("notes") and c["notes"] not in (target.get("notes") or ""):
            target["notes"] = ((target.get("notes") or "").strip() + " " + c["notes"].strip()).strip()
    return merged


def rank_and_limit(contacts: list[dict[str, Any]], limit: int = 8) -> list[dict[str, Any]]:
    def key(c: dict[str, Any]) -> tuple[int, int, int, float]:
        role = c.get("role") if c.get("role") in ROLE_PRIORITY else "other"
        has_verified = 0 if (c.get("email") and (c.get("email_source") or "") != "pattern") else 1
        has_any_email = 0 if c.get("email") else 1
        return (ROLE_PRIORITY[role], has_any_email, has_verified, -float(c.get("email_confidence") or 0))

    ranked = sorted(contacts, key=key)[: max(1, limit)]
    for c in ranked:
        c["is_primary"] = 0
    if ranked:
        # Prefer the best contact that has a verified email; otherwise the top-ranked one.
        pick = next((c for c in ranked if c.get("email") and (c.get("email_source") or "") != "pattern"), ranked[0])
        pick["is_primary"] = 1
    return ranked


def search_links(company_name: str, domain: str = "", job_title: str = "") -> list[dict[str, str]]:
    """Manual lookup links shown when paid APIs are not configured or no contact was found."""
    c = (company_name or "").strip()
    if not c:
        return []
    q = urllib.parse.quote
    links = [
        {"role": "hiring_manager", "label": "LinkedIn: product hiring managers",
         "url": f"https://www.linkedin.com/search/results/people/?keywords={q(c + ' head of product OR director of product OR group product manager')}"},
        {"role": "hiring_manager", "label": "Google: product leaders on LinkedIn",
         "url": f"https://www.google.com/search?q={q('site:linkedin.com/in \"' + c + '\" (\"Head of Product\" OR \"Director of Product\" OR \"Group Product Manager\" OR \"VP Product\")')}"},
        {"role": "recruiter", "label": "LinkedIn: recruiters / talent acquisition",
         "url": f"https://www.linkedin.com/search/results/people/?keywords={q(c + ' technical recruiter OR talent acquisition')}"},
        {"role": "founder", "label": "LinkedIn: founders / CEO",
         "url": f"https://www.linkedin.com/search/results/people/?keywords={q(c + ' founder OR co-founder OR CEO')}"},
    ]
    if domain:
        links.append({"role": "email", "label": f"Hunter.io: emails for {domain}", "url": f"https://hunter.io/search/{urllib.parse.quote(domain)}"})
    return links


# ---------------------------------------------------------------------------
# Main waterfall
# ---------------------------------------------------------------------------
def find_contacts(job: dict[str, Any], company: dict[str, Any] | None = None,
                  settings: Settings | None = None, *, timeout: float = 15) -> dict[str, Any]:
    """Run the full contact waterfall for one job. Never raises on enrichment failures."""
    settings = settings or get_settings()
    company_name = norm_ws(job.get("company_name") or (company or {}).get("name") or "")
    description = strip_html(job.get("description") or "")
    errors: list[str] = []
    steps: list[str] = []
    collected: list[dict[str, Any]] = []

    # 1) Personal emails + named people inside the JD.
    jd_email_contacts = extract_jd_contacts(description)
    collected.extend(jd_email_contacts)
    steps.append(f"JD email extraction: {len(jd_email_contacts)} personal email(s) kept (generic inboxes rejected).")

    jd_people = extract_people_from_jd(description)
    # People mentioned in the JD with an email already present: merge by name.
    for person in jd_people:
        for c in jd_email_contacts:
            if c.get("name") and person.get("name") and c["name"].lower() == person["name"].lower():
                if not c.get("title") and person.get("title"):
                    c["title"] = person["title"]
    if jd_people:
        steps.append(f"JD text: {len(jd_people)} named contact(s) with hiring roles found.")

    domain = resolve_domain(job, company, jd_email_contacts)
    steps.append(f"Company domain: {domain or 'unknown (email lookup limited)'}.")

    # 2) Hunter.io domain search (optional).
    if settings.hunter_api_key:
        if domain:
            hc, err = hunter_domain_search(domain, settings.hunter_api_key, timeout=timeout)
            collected.extend(hc)
            if err:
                errors.append(err)
            steps.append(f"Hunter.io domain search: {len(hc)} relevant contact(s).")
        else:
            steps.append("Hunter.io skipped: company domain unknown.")
    else:
        steps.append("Hunter.io skipped: HUNTER_API_KEY not set.")

    # 3) Serper.dev LinkedIn people search (optional).
    people_from_search: list[dict[str, Any]] = []
    if settings.serper_api_key:
        for hint_role, role_filter in ROLE_QUERIES:
            query = f'site:linkedin.com/in "{company_name}" {role_filter}'
            results, err = serper_search(query, settings.serper_api_key, num=8, timeout=timeout)
            if err:
                errors.append(err)
                continue
            people_from_search.extend(parse_serper_people(results, hint_role=hint_role))
        # Dedupe by LinkedIn URL / name, cap per role.
        deduped: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        role_counts: dict[str, int] = {}
        for p in people_from_search:
            key = (p.get("linkedin_url") or p.get("name") or "").lower().rstrip("/")
            if not key or key in seen_keys:
                continue
            if role_counts.get(p["role"], 0) >= 4:
                continue
            seen_keys.add(key)
            role_counts[p["role"]] = role_counts.get(p["role"], 0) + 1
            deduped.append(p)
        steps.append(f"Serper LinkedIn search: {len(deduped)} relevant profile(s).")
    else:
        deduped = []
        steps.append("Serper skipped: SERPER_API_KEY not set.")

    # 4) Resolve emails for people without one: Hunter email-finder first, then free permutator.
    finder_budget = 3 if settings.hunter_api_key else 0
    for person in deduped + jd_people:
        if person.get("email"):
            collected.append(person)
            continue
        first, last = split_name(person.get("name") or "")
        found = None
        if settings.hunter_api_key and domain and first and last and finder_budget > 0 and person.get("source") != "jd_text":
            finder_budget -= 1
            found, err = hunter_email_finder(first, last, domain, settings.hunter_api_key, timeout=timeout)
            if err:
                errors.append(err)
            if found:
                person.update({
                    "email": found["email"], "email_source": "hunter_finder",
                    "email_confidence": found["confidence"],
                    "notes": (person.get("notes") or "") + " Email via Hunter email-finder (verify deliverability).",
                })
        if not found and settings.enable_email_patterns and domain and first and last:
            guesses = email_permutator(first, last, domain, limit=settings.pattern_count)
            if guesses:
                top = guesses[0]
                alts = ", ".join(g["email"] for g in guesses[1:4])
                person.update({
                    "email": top["email"], "email_source": "pattern", "email_confidence": top["confidence"],
                    "notes": (person.get("notes") or "").strip() + f" Unverified pattern guess ({top['pattern']}); alternatives: {alts}.",
                })
        collected.append(person)

    merged = merge_contacts(collected)
    final = rank_and_limit(merged, limit=settings.max_contacts_per_job)
    verified = sum(1 for c in final if c.get("email") and c.get("email_source") != "pattern")
    guessed = sum(1 for c in final if c.get("email_source") == "pattern")
    steps.append(f"Final: {len(final)} contact(s) — {verified} with verified/public email, {guessed} with pattern-guess email.")
    return {
        "contacts": final, "domain": domain, "errors": errors, "steps": steps,
        "search_links": search_links(company_name, domain, job.get("title") or ""),
    }
