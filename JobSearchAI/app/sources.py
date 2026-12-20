"""Direct ATS job ingestion (Greenhouse, Ashby, Lever, Workable, Recruitee) + funding RSS signals."""

from __future__ import annotations

import html as html_lib
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

from .config import FUNDING_KEYWORDS, VALID_ATS
from .util import HttpError, domain_from_url, http_json, http_text, norm_ws, strip_html, truncate


# ---------------------------------------------------------------------------
# Normalisation helpers
# ---------------------------------------------------------------------------
def _normalize_job(*, company_name: str, company_domain: str, source: str, external_id: Any,
                   title: str, location: str = "", remote: bool = False, url: str = "",
                   apply_url: str = "", department: str = "", employment_type: str = "",
                   description: str = "", posted_at: str = "", company_id: int | None = None) -> dict[str, Any]:
    url = (url or "").strip()
    apply_url = (apply_url or url).strip()
    url = url or apply_url
    title = norm_ws(title)
    location = norm_ws(location)
    remote = bool(remote) or "remote" in title.lower() or "remote" in location.lower()
    desc = description or ""
    if "<" in desc and ">" in desc:
        desc = strip_html(desc)
    desc = desc.replace("\r\n", "\n").replace("\r", "\n").strip()
    return {
        "company_id": company_id,
        "company_name": company_name,
        "company_domain": company_domain or "",
        "source": source,
        "external_id": str(external_id or ""),
        "title": title,
        "location": location,
        "remote": remote,
        "url": url,
        "apply_url": apply_url,
        "department": norm_ws(department),
        "employment_type": norm_ws(employment_type),
        "description": desc,
        "posted_at": (posted_at or "").strip()[:40],
    }


def _q(slug: str) -> str:
    return urllib.parse.quote((slug or "").strip(), safe="")


# ---------------------------------------------------------------------------
# Greenhouse
# ---------------------------------------------------------------------------
def fetch_greenhouse(slug: str, timeout: float = 25) -> dict[str, Any]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{_q(slug)}/jobs?content=true"
    data = http_json(url, timeout=timeout, retries=1)
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if jobs is None:
        raise HttpError(f"Unexpected Greenhouse response for '{slug}'", url=url)
    out = []
    for j in jobs:
        if not isinstance(j, dict):
            continue
        loc = j.get("location") or {}
        location = loc.get("name", "") if isinstance(loc, dict) else str(loc)
        depts = j.get("departments") or []
        department = ", ".join(d.get("name", "") for d in depts if isinstance(d, dict) and d.get("name"))
        content = j.get("content") or ""
        if content and "<" not in content and "&lt;" in content:
            content = html_lib.unescape(content)
        out.append(_normalize_job(
            company_name="", company_domain="", source="greenhouse", external_id=j.get("id"),
            title=j.get("title", ""), location=location, remote="remote" in location.lower(),
            url=j.get("absolute_url", ""), apply_url=j.get("absolute_url", ""),
            department=department, description=strip_html(content),
            posted_at=(j.get("updated_at") or j.get("first_published") or "")[:40],
        ))
    return {"name": slug, "jobs": out}


def _gh_board_url(slug: str) -> str:
    return f"https://job-boards.greenhouse.io/{slug}"


# ---------------------------------------------------------------------------
# Ashby
# ---------------------------------------------------------------------------
def fetch_ashby(slug: str, timeout: float = 25) -> dict[str, Any]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{_q(slug)}?includeCompensation=true"
    data = http_json(url, timeout=timeout, retries=1)
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if jobs is None:
        raise HttpError(f"Unexpected Ashby response for '{slug}'", url=url)
    out = []
    for j in jobs:
        if not isinstance(j, dict) or j.get("isListed") is False:
            continue
        loc = j.get("location") or ""
        secondary = [s.get("location", "") for s in (j.get("secondaryLocations") or []) if isinstance(s, dict)]
        secondary = [s for s in secondary if s and s.lower() != str(loc).lower()]
        location = " | ".join([p for p in [loc, *secondary] if p])
        desc = j.get("descriptionPlain") or strip_html(j.get("descriptionHtml") or "")
        job_url = j.get("jobUrl") or j.get("applyUrl") or f"https://jobs.ashbyhq.com/{slug}/{j.get('id', '')}"
        apply_url = j.get("applyUrl") or job_url
        posted = j.get("publishedAt") or j.get("updatedAt") or ""
        out.append(_normalize_job(
            company_name="", company_domain="", source="ashby", external_id=j.get("id"),
            title=j.get("title", ""), location=location,
            remote=bool(j.get("isRemote")) or "remote" in str(loc).lower(),
            url=job_url, apply_url=apply_url,
            department=j.get("department") or j.get("team") or "",
            employment_type=j.get("employmentType") or "", description=desc,
            posted_at=str(posted)[:40],
        ))
    return {"name": slug, "jobs": out}


def _ashby_board_url(slug: str) -> str:
    return f"https://jobs.ashbyhq.com/{slug}"


# ---------------------------------------------------------------------------
# Lever
# ---------------------------------------------------------------------------
def _lever_ts(value: Any) -> str:
    try:
        ms = int(value)
        if ms > 10_000_000_000:
            ms = ms // 1000
        return datetime.fromtimestamp(ms, tz=timezone.utc).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return ""


def fetch_lever(slug: str, timeout: float = 25) -> dict[str, Any]:
    url = f"https://api.lever.co/v0/postings/{_q(slug)}?mode=json"
    data = http_json(url, timeout=timeout, retries=1)
    if not isinstance(data, list):
        raise HttpError(f"Unexpected Lever response for '{slug}'", url=url)
    out = []
    for j in data:
        if not isinstance(j, dict):
            continue
        cats = j.get("categories") or {}
        location = cats.get("location") or ""
        parts: list[str] = []
        if j.get("descriptionPlain"):
            parts.append(str(j["descriptionPlain"]).strip())
        elif j.get("description"):
            parts.append(strip_html(j["description"]))
        for lst in j.get("lists") or []:
            if isinstance(lst, dict):
                body = strip_html(lst.get("content") or "")
                parts.append(f"{norm_ws(lst.get('text', ''))}\n{body}".strip())
        if j.get("additionalPlain"):
            parts.append(str(j["additionalPlain"]).strip())
        elif j.get("additional"):
            parts.append(strip_html(j["additional"]))
        hosted = j.get("hostedUrl") or ""
        apply_url = j.get("applyUrl") or (hosted.rstrip("/") + "/apply" if hosted else "")
        out.append(_normalize_job(
            company_name="", company_domain="", source="lever", external_id=j.get("id"),
            title=j.get("text", ""), location=location,
            remote=(j.get("workplaceType") == "remote") or "remote" in location.lower(),
            url=hosted, apply_url=apply_url, department=cats.get("team") or "",
            employment_type=cats.get("commitment") or "",
            description="\n\n".join(p for p in parts if p), posted_at=_lever_ts(j.get("createdAt")),
        ))
    return {"name": slug, "jobs": out}


def _lever_board_url(slug: str) -> str:
    return f"https://jobs.lever.co/{slug}"


# ---------------------------------------------------------------------------
# Workable
# ---------------------------------------------------------------------------
def fetch_workable(slug: str, timeout: float = 25) -> dict[str, Any]:
    url = f"https://apply.workable.com/api/v1/widget/accounts/{_q(slug)}?details=true"
    try:
        data = http_json(url, timeout=timeout, retries=1)
    except HttpError as exc:
        if exc.status == 404:
            alt = f"https://www.workable.com/api/accounts/{_q(slug)}?details=true"
            data = http_json(alt, timeout=timeout, retries=1)
            url = alt
        else:
            raise
    if not isinstance(data, dict) or "jobs" not in data:
        raise HttpError(f"Unexpected Workable response for '{slug}'", url=url)
    out = []
    for j in data.get("jobs") or []:
        if not isinstance(j, dict):
            continue
        loc = j.get("location") or {}
        if isinstance(loc, dict):
            location = ", ".join(str(loc.get(k)) for k in ("city", "region", "country") if loc.get(k))
        else:
            location = str(loc)
        desc_parts = []
        for key in ("description", "requirements", "benefits"):
            raw = j.get(key)
            if raw:
                piece = strip_html(raw) if ("<" in str(raw) or "&lt;" in str(raw)) else str(raw)
                if piece.strip():
                    desc_parts.append(piece.strip())
        dept = j.get("department")
        if isinstance(dept, list):
            dept = ", ".join(str(d) for d in dept)
        job_url = j.get("url") or j.get("shortlink") or ""
        shortcode = j.get("shortcode") or j.get("id") or ""
        if not job_url and shortcode:
            job_url = f"https://apply.workable.com/{slug}/j/{shortcode}/"
        out.append(_normalize_job(
            company_name="", company_domain="", source="workable", external_id=j.get("id") or shortcode,
            title=j.get("title", ""), location=location,
            remote=bool(j.get("remote")) or "remote" in location.lower(),
            url=job_url, apply_url=job_url, department=dept or "",
            employment_type=j.get("employment_type") or j.get("type") or "",
            description="\n\n".join(desc_parts), posted_at=str(j.get("published_on") or j.get("created_at") or "")[:40],
        ))
    return {"name": data.get("name") or slug, "jobs": out}


def _workable_board_url(slug: str) -> str:
    return f"https://apply.workable.com/{slug}/"


# ---------------------------------------------------------------------------
# Recruitee
# ---------------------------------------------------------------------------
def fetch_recruitee(slug: str, timeout: float = 25, careers_url: str = "") -> dict[str, Any]:
    base = f"https://{slug}.recruitee.com"
    if careers_url:
        host = domain_from_url(careers_url)
        if host.endswith(".recruitee.com"):
            base = f"https://{host}"
    url = f"{base}/api/offers/"
    data = http_json(url, timeout=timeout, retries=1)
    offers = data.get("offers") if isinstance(data, dict) else None
    if offers is None:
        raise HttpError(f"Unexpected Recruitee response for '{slug}'", url=url)
    out = []
    for j in offers:
        if not isinstance(j, dict):
            continue
        location = j.get("location") or ", ".join(
            str(x) for x in (j.get("city"), j.get("state"), j.get("country")) if x
        )
        parts = []
        for key in ("description", "requirements"):
            raw = j.get(key)
            if raw:
                parts.append(strip_html(raw))
        job_url = j.get("careers_url") or j.get("url") or f"{base}/o/{j.get('id', '')}"
        apply_url = j.get("careers_apply_url") or job_url
        salary = j.get("salary")
        if isinstance(salary, dict) and (salary.get("min") or salary.get("max")):
            parts.append(f"Compensation: {salary.get('min', '')} - {salary.get('max', '')} {salary.get('currency', '')} {salary.get('period', '')}".strip())
        out.append(_normalize_job(
            company_name="", company_domain="", source="recruitee", external_id=j.get("id"),
            title=j.get("title", ""), location=location, remote=bool(j.get("remote")),
            url=job_url, apply_url=apply_url, department=j.get("department") or "",
            employment_type=j.get("employment_type") or j.get("type") or "",
            description="\n\n".join(p for p in parts if p), posted_at=str(j.get("published_at") or "")[:40],
        ))
    return {"name": data.get("company_name") or slug, "jobs": out}


def _recruitee_board_url(slug: str) -> str:
    return f"https://{slug}.recruitee.com/"


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------
def board_url(ats: str, slug: str) -> str:
    return {
        "greenhouse": _gh_board_url, "ashby": _ashby_board_url, "lever": _lever_board_url,
        "workable": _workable_board_url, "recruitee": _recruitee_board_url,
    }.get(ats, lambda s: "")(slug)


def fetch_ats_company(company: dict[str, Any], timeout: float = 25) -> dict[str, Any]:
    """Fetch and normalise all jobs for one company row/dict."""
    ats = (company.get("ats") or "").lower().strip()
    slug = (company.get("slug") or "").strip()
    if ats not in VALID_ATS:
        raise ValueError(f"Unsupported ATS: {ats}")
    if ats == "greenhouse":
        result = fetch_greenhouse(slug, timeout=timeout)
    elif ats == "ashby":
        result = fetch_ashby(slug, timeout=timeout)
    elif ats == "lever":
        result = fetch_lever(slug, timeout=timeout)
    elif ats == "workable":
        result = fetch_workable(slug, timeout=timeout)
    else:
        result = fetch_recruitee(slug, timeout=timeout, careers_url=company.get("careers_url") or "")
    name = company.get("name") or result.get("name") or slug
    domain = company.get("domain") or ""
    careers_url = company.get("careers_url") or board_url(ats, slug)
    jobs = []
    for job in result["jobs"]:
        if not job.get("title"):
            continue
        job.update({
            "company_id": company.get("id"),
            "company_name": name,
            "company_domain": domain,
            "company_careers_url": careers_url,
            "source": ats,
        })
        jobs.append(job)
    return {"name": name, "ats": ats, "slug": slug, "jobs": jobs}


# ---------------------------------------------------------------------------
# Funding RSS
# ---------------------------------------------------------------------------
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _parse_date(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    try:
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(value)
        if dt is not None:
            return dt.strftime("%Y-%m-%d")
    except Exception:
        pass
    m = re.match(r"(\d{4}-\d{2}-\d{2})", value)
    if m:
        return m.group(1)
    return value[:30]


def _xml_text(el: ET.Element | None) -> str:
    if el is None:
        return ""
    return norm_ws("".join(el.itertext()))


def parse_feed(xml_text: str, source: str = "", limit: int = 60) -> list[dict[str, Any]]:
    """Parse RSS 2.0 / RDF / Atom feed into raw items."""
    text = (xml_text or "").lstrip("\ufeff \t\r\n")
    if not text:
        return []
    # Be tolerant of leading junk before the first '<'.
    if not text.startswith("<"):
        idx = text.find("<")
        if idx < 0:
            return []
        text = text[idx:]
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        # Try to strip invalid control characters.
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
        root = ET.fromstring(cleaned)

    items: list[dict[str, Any]] = []
    root_name = _local(root.tag)
    if root_name == "feed":
        entries = [el for el in root if _local(el.tag) == "entry"]
        for entry in entries:
            title = _xml_text(next((c for c in entry if _local(c.tag) == "title"), None))
            link = ""
            for c in entry:
                if _local(c.tag) == "link":
                    rel = (c.attrib.get("rel") or "alternate").lower()
                    if c.attrib.get("href") and rel == "alternate":
                        link = c.attrib["href"]
                        break
                    if c.attrib.get("href") and not link:
                        link = c.attrib["href"]
            if not link:
                link = _xml_text(next((c for c in entry if _local(c.tag) == "id" and (c.text or "").startswith("http")), None))
            summary = ""
            for name in ("summary", "content", "description"):
                el = next((c for c in entry if _local(c.tag) == name), None)
                if el is not None and _xml_text(el):
                    summary = _xml_text(el)
                    break
            published = ""
            for name in ("published", "updated", "pubdate"):
                el = next((c for c in entry if _local(c.tag) == name), None)
                if el is not None and _xml_text(el):
                    published = _xml_text(el)
                    break
            items.append({
                "title": title, "link": (link or "").strip(), "summary": truncate(strip_html(summary), 500),
                "published_at": _parse_date(published), "source": source,
            })
    else:
        # RSS: channel/item, or RDF root/item.
        nodes = [el for el in root.iter() if _local(el.tag) == "item"]
        for item in nodes:
            title = ""
            link = ""
            summary = ""
            published = ""
            for child in item:
                tag = _local(child.tag)
                if tag == "title" and not title:
                    title = _xml_text(child)
                elif tag == "link" and not link:
                    link = _xml_text(child) or child.attrib.get("href", "")
                elif tag in ("description", "summary", "encoded") and not summary:
                    summary = _xml_text(child)
                elif tag in ("pubdate", "published", "updated", "date") and not published:
                    published = _xml_text(child)
            items.append({
                "title": title, "link": link.strip(), "summary": truncate(strip_html(summary), 500),
                "published_at": _parse_date(published), "source": source,
            })
    return [it for it in items if it["title"] and it["link"]][:limit]


_GUESS_PATTERNS = [
    re.compile(r"^(.{2,70}?)\s+(?:raises?|raised|secures?|secured|closes?|closed|bags?|bagged|lands?|landed|scores?|scored|nabs?|netted|gets?|garner(?:s|ed)?|sweeps?)\s+(?:an?\s+|over\s+|around\s+|about\s+|nearly\s+|~\s*)?(?:US\$|\$|€|£|₹|Rs\.?|INR|EUR|USD|\d)", re.I),
    re.compile(r"^(.{2,70}?)\s+(?:announces?|announced|closes?)\s+(?:an?\s+)?(?:US\$|\$|€|£|₹|Rs\.?)\s*[\d.,]+\s*(?:m|b|million|billion|crore)", re.I),
]
_TITLE_PREFIX = re.compile(r"^(?:exclusive|breaking|report|update|startup|funding|featured)\s*[:\-–—]\s*", re.I)


def guess_company(title: str) -> str:
    t = _TITLE_PREFIX.sub("", norm_ws(title))
    for pat in _GUESS_PATTERNS:
        m = pat.match(t)
        if m:
            guess = m.group(1).strip(" '\"“”:-–—")
            # Drop leading descriptors like "Indian startup" / "AI startup".
            guess = re.sub(r"^(?:indian|us|uk|global|ai|fintech|saas|health|climate|b2b|startup|the)\s+", "", guess, flags=re.I)
            guess = re.sub(r"^(?:startup|company|firm|platform)\s+", "", guess, flags=re.I)
            return guess.strip()[:60]
    return ""


def match_funding(title: str, summary: str, keywords: list[str] | None = None) -> list[str]:
    kws = keywords or FUNDING_KEYWORDS
    hay = " " + re.sub(r"\s+", " ", f"{title} {summary}".lower()) + " "
    hits = []
    for kw in kws:
        k = kw.lower().strip()
        if not k:
            continue
        if re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", hay):
            hits.append(kw)
    return hits


def fetch_funding_feed(url: str, timeout: float = 20, limit: int = 60) -> list[dict[str, Any]]:
    text = http_text(url, timeout=timeout, retries=1)
    return parse_feed(text, source=domain_from_url(url) or url, limit=limit)


def collect_funding_signals(feeds: list[str], timeout: float = 20,
                            keywords: list[str] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Fetch all feeds. Returns (new_signal_dicts, errors)."""
    signals: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    seen_links: set[str] = set()
    for feed in feeds:
        try:
            items = fetch_funding_feed(feed, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - one broken feed must not stop the scan
            errors.append({"feed": feed, "error": str(exc)[:300]})
            continue
        for item in items:
            link = item["link"]
            if link in seen_links:
                continue
            hits = match_funding(item["title"], item["summary"], keywords)
            if not hits:
                continue
            seen_links.add(link)
            signals.append({
                **item,
                "matched_keywords": ", ".join(hits[:6]),
                "company_guess": guess_company(item["title"]),
            })
    return signals, errors


# ---------------------------------------------------------------------------
# ATS detection (from a URL or a careers page's HTML)
# ---------------------------------------------------------------------------
_ATS_PATTERNS: list[tuple[str, list[re.Pattern[str]]]] = [
    ("greenhouse", [
        re.compile(r"https?://(?:job-boards|boards)\.greenhouse\.io/([A-Za-z0-9_.-]+)", re.I),
        re.compile(r"https?://boards-api\.greenhouse\.io/v1/boards/([A-Za-z0-9_.-]+)", re.I),
        re.compile(r"greenhouse\.io/embed/job_board\?(?:[^\"'<>\s]*&)?for=([A-Za-z0-9_.-]+)", re.I),
    ]),
    ("ashby", [
        re.compile(r"https?://jobs\.ashbyhq\.com/([A-Za-z0-9_.-]+)", re.I),
        re.compile(r"https?://api\.ashbyhq\.com/posting-api/job-board/([A-Za-z0-9_.-]+)", re.I),
    ]),
    ("lever", [
        re.compile(r"https?://jobs\.(?:eu\.)?lever\.co/([A-Za-z0-9_.-]+)", re.I),
    ]),
    ("workable", [
        re.compile(r"https?://apply\.workable\.com/([A-Za-z0-9_-]+)", re.I),
        re.compile(r"https?://([A-Za-z0-9-]+)\.workable\.com", re.I),
    ]),
    ("recruitee", [
        re.compile(r"https?://([A-Za-z0-9-]+)\.recruitee\.com", re.I),
    ]),
]
_ATS_SKIP_SLUGS = {"www", "api", "jobs", "boards", "job-boards", "apply", "resources", "help", "support", "status", "blog"}


def detect_ats(text: str) -> tuple[str, str] | None:
    """Find an ATS provider + board slug inside a URL or an HTML page."""
    if not text:
        return None
    for ats, patterns in _ATS_PATTERNS:
        for pat in patterns:
            for m in pat.finditer(text):
                slug = (m.group(1) or "").strip().strip("/")
                if slug and slug.lower() not in _ATS_SKIP_SLUGS and not slug.lower().endswith(".com"):
                    return ats, slug
    return None


def discover_ats_from_page(careers_url: str, timeout: float = 15) -> tuple[str, str] | None:
    direct = detect_ats(careers_url)
    if direct:
        return direct
    try:
        page = http_text(careers_url, timeout=timeout, retries=0)
    except Exception:
        return None
    return detect_ats(page)
