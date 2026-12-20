"""Contact waterfall (hiring manager -> recruiter -> founder) + free email permutator."""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from typing import Any

GENERIC_PREFIXES = {
    "careers", "career", "jobs", "job", "hr", "talent", "recruiting",
    "recruitment", "info", "hello", "support", "contact", "team", "noreply",
}


def is_generic_email(email: str) -> bool:
    if not email or "@" not in email:
        return True
    local = email.split("@", 1)[0].strip().lower()
    return local in GENERIC_PREFIXES


def permute_emails(full_name: str, domain: str) -> list[str]:
    """Free local email permutator (like Antijob's /tools permutator)."""
    clean_domain = re.sub(r"^https?://", "", (domain or "").strip().lower()).split("/")[0]
    clean_domain = clean_domain.removeprefix("www.")
    parts = [re.sub(r"[^a-z]", "", p.lower()) for p in (full_name or "").strip().split() if p.strip()]
    if not parts or not clean_domain or "." not in clean_domain:
        return []
    first = parts[0]
    last = parts[-1] if len(parts) > 1 else ""
    if not last:
        return [f"{first}@{clean_domain}"]
    candidates = [
        f"{first}.{last}@{clean_domain}",
        f"{first}@{clean_domain}",
        f"{first[0]}{last}@{clean_domain}",
        f"{first}{last}@{clean_domain}",
        f"{first}_{last}@{clean_domain}",
        f"{first}{last[0]}@{clean_domain}",
    ]
    return [c for c in dict.fromkeys(candidates) if not is_generic_email(c)]


def _extract_email_from_jd(jd_text: str) -> list[str]:
    found = re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", jd_text or "")
    return [e for e in dict.fromkeys(found) if not is_generic_email(e)]


def _serper_search(query: str, api_key: str) -> list[dict[str, Any]]:
    payload = json.dumps({"q": query, "num": 5}).encode("utf-8")
    req = urllib.request.Request(
        "https://google.serper.dev/search",
        data=payload,
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8")).get("organic", [])


def _hunter_domain_search(domain: str, api_key: str) -> list[dict[str, Any]]:
    q = urllib.parse.urlencode({"domain": domain, "api_key": api_key, "limit": 10})
    req = urllib.request.Request(f"https://api.hunter.io/v2/domain-search?{q}")
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return (data.get("data") or {}).get("emails") or []


def _classify_role(title: str) -> str:
    t = (title or "").lower()
    if any(k in t for k in ("head of product", "vp product", "vp of product", "chief product", "cpo", "director of product", "group product")):
        return "hiring_manager"
    if any(k in t for k in ("recruiter", "talent", "people", "hiring")):
        return "recruiter"
    if any(k in t for k in ("founder", "co-founder", "ceo")):
        return "founder"
    return "hiring_manager"


def find_contacts_for_job(job: dict[str, Any]) -> list[dict[str, Any]]:
    """Waterfall: JD direct emails -> Hunter.io (if key) -> Serper LinkedIn lookup (if key)."""
    results: list[dict[str, Any]] = []
    company = job.get("company", "")
    domain = job.get("domain", "")

    # 1. Non-generic emails directly inside JD
    for email in _extract_email_from_jd(job.get("jd_text", "")):
        results.append(
            {
                "job_id": job.get("id"),
                "company": company,
                "name": email.split("@")[0].replace(".", " ").title(),
                "role_title": "Listed in JD",
                "contact_type": "hiring_manager",
                "email": email,
                "email_status": "from_jd",
                "linkedin_url": "",
                "source": "jd_text",
            }
        )

    # 2. Optional Hunter.io enrichment
    hunter_key = os.getenv("HUNTER_API_KEY", "").strip()
    if hunter_key and domain:
        try:
            emails = _hunter_domain_search(domain, hunter_key)
            for e in emails:
                addr = e.get("value", "")
                if is_generic_email(addr):
                    continue
                pos = e.get("position") or ""
                name = f"{e.get('first_name') or ''} {e.get('last_name') or ''}".strip() or addr.split("@")[0]
                ctype = _classify_role(pos)
                if any(k in pos.lower() for k in ("product", "talent", "recruit", "people", "founder", "ceo")):
                    results.append(
                        {
                            "job_id": job.get("id"),
                            "company": company,
                            "name": name,
                            "role_title": pos,
                            "contact_type": ctype,
                            "email": addr,
                            "email_status": e.get("verification", {}).get("status") or "hunter_found",
                            "linkedin_url": e.get("linkedin") or "",
                            "source": "hunter",
                        }
                    )
        except Exception:
            pass

    # 3. Optional Serper lookup for hiring manager -> recruiter -> founder on LinkedIn
    serper_key = os.getenv("SERPER_API_KEY", "").strip()
    if serper_key and company:
        queries = [
            ("hiring_manager", f'site:linkedin.com/in "{company}" ("Head of Product" OR "VP Product" OR "Director of Product")'),
            ("recruiter", f'site:linkedin.com/in "{company}" ("Technical Recruiter" OR "Talent Acquisition")'),
            ("founder", f'site:linkedin.com/in "{company}" ("Founder" OR "CEO")'),
        ]
        for ctype, q in queries:
            try:
                hits = _serper_search(q, serper_key)
                for h in hits[:2]:
                    raw_title = (h.get("title") or "").split("|")[0].strip()
                    parts = [p.strip() for p in raw_title.split("-")]
                    name = parts[0] if parts else ""
                    role_title = parts[1] if len(parts) > 1 else ctype.replace("_", " ").title()
                    if not name:
                        continue
                    guessed = permute_emails(name, domain)
                    results.append(
                        {
                            "job_id": job.get("id"),
                            "company": company,
                            "name": name,
                            "role_title": role_title,
                            "contact_type": ctype,
                            "email": guessed[0] if guessed else "",
                            "email_status": "permuted" if guessed else "missing",
                            "linkedin_url": h.get("link", ""),
                            "source": "serper",
                        }
                    )
            except Exception:
                continue

    # Deduplicate by email or name
    dedup: dict[str, dict[str, Any]] = {}
    for c in results:
        key = (c.get("email") or c.get("name") or "").lower()
        if key and key not in dedup:
            dedup[key] = c

    order = {"hiring_manager": 0, "recruiter": 1, "founder": 2}
    return sorted(dedup.values(), key=lambda x: order.get(x.get("contact_type", "founder"), 3))
