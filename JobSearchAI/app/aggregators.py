"""Public job-board scans: LinkedIn (guest search), Wellfound, Indeed (best-effort).

These sources only read public, unauthenticated pages. Requests are polite and low
volume (a couple of search pages + detail pages only for roles that pass the local
pre-filter). Sites may rate-limit or block automated access at any time; failures are
reported per source and never stop the rest of the scan.

No login, CAPTCHA bypass or cookie extraction is performed. Optional INDEED_COOKIE /
AGGREGATOR_USER_AGENT exist only for users who want to supply their own browser session.
"""

from __future__ import annotations

import gzip
import html as html_lib
import http.cookiejar
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable

from . import prefilter
from .config import Settings
from .util import HttpError, norm_ws, strip_html, truncate

AGGREGATOR_LABELS = {"linkedin": "LinkedIn", "wellfound": "Wellfound", "indeed": "Indeed"}
VALID_AGGREGATORS = ("linkedin", "wellfound", "indeed")

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_BASE_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9",
    "Cache-Control": "no-cache",
}

_REL_AGE_RE = re.compile(
    r"\b(?:(?P<n>\d+)\s*(?P<unit>minute|hour|day|week|month|year)s?\s+ago|(?P<word>just now|today|yesterday))\b",
    re.I,
)


class AggregatorError(Exception):
    """A job-board source could not be scanned (blocked, rate-limited, bad response)."""


# ---------------------------------------------------------------------------
# Small HTTP session (cookie jar + polite retry on 429/5xx)
# ---------------------------------------------------------------------------
class _Session:
    def __init__(self, timeout: float = 20, user_agent: str = "", cookie: str = "") -> None:
        self.timeout = timeout
        self.user_agent = user_agent or BROWSER_UA
        self.cookie = cookie.strip()
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def get(self, url: str, *, referer: str = "", headers: dict[str, str] | None = None,
            retries: int = 2, delays: tuple[float, ...] = (1.4, 3.0)) -> tuple[int, str, str]:
        hdrs = {"User-Agent": self.user_agent, **_BASE_HEADERS}
        if referer:
            hdrs["Referer"] = referer
        if self.cookie:
            hdrs["Cookie"] = self.cookie
        if headers:
            hdrs.update(headers)
        last: HttpError | None = None
        for attempt in range(retries + 1):
            req = urllib.request.Request(url, headers=hdrs)
            try:
                with self.opener.open(req, timeout=self.timeout) as resp:
                    raw = resp.read()
                    if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
                        try:
                            raw = gzip.decompress(raw)
                        except OSError:
                            pass
                    return int(getattr(resp, "status", 200) or 200), raw.decode("utf-8", errors="replace"), resp.geturl()
            except urllib.error.HTTPError as exc:
                body = ""
                try:
                    body = exc.read().decode("utf-8", errors="replace")
                except Exception:  # noqa: BLE001
                    pass
                last = HttpError(f"HTTP {exc.code} from {url}: {truncate(body, 240)}",
                                 status=int(exc.code), url=url, body=body)
                if exc.code in (429, 500, 502, 503, 504) and attempt < retries:
                    time.sleep(delays[min(attempt, len(delays) - 1)])
                    continue
                raise last from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                reason = getattr(exc, "reason", exc)
                last = HttpError(f"Network error for {url}: {reason}", status=None, url=url)
                if attempt < retries:
                    time.sleep(delays[min(attempt, len(delays) - 1)])
                    continue
                raise last from exc
        raise last or HttpError(f"Request failed: {url}", url=url)


def _session(settings: Settings, *, cookie: str = "") -> _Session:
    return _Session(timeout=min(float(settings.scan_timeout), 20.0),
                    user_agent=getattr(settings, "aggregator_user_agent", ""), cookie=cookie)


# ---------------------------------------------------------------------------
# Shared parsing helpers
# ---------------------------------------------------------------------------
def _clean(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment or "")
    return norm_ws(html_lib.unescape(text))


def _make_job(*, source: str, external_id: str, title: str, company_name: str, location: str = "",
              remote: bool = False, url: str = "", apply_url: str = "", description: str = "",
              posted_at: str = "", employment_type: str = "", department: str = "") -> dict[str, Any]:
    url = (url or "").strip()
    apply_url = (apply_url or url).strip()
    url = url or apply_url
    location = norm_ws(location)
    title = norm_ws(title)
    if description and "<" in description and ">" in description:
        description = strip_html(description)
    return {
        "company_id": None,
        "company_name": norm_ws(company_name) or "Unknown company",
        "company_domain": "",
        "source": source,
        "external_id": str(external_id or ""),
        "title": title,
        "location": location,
        "remote": bool(remote) or "remote" in title.lower() or "remote" in location.lower(),
        "url": url,
        "apply_url": apply_url,
        "department": norm_ws(department),
        "employment_type": norm_ws(employment_type),
        "description": (description or "").strip(),
        "posted_at": (posted_at or "").strip()[:40],
    }


def _relative_age_to_date(text: str, now: datetime | None = None) -> str:
    """Convert '3 days ago' / 'yesterday' into an ISO date (YYYY-MM-DD); '' if not found."""
    m = _REL_AGE_RE.search(text or "")
    if not m:
        return ""
    now = now or datetime.now(timezone.utc)
    if m.group("word"):
        word = m.group("word").lower()
        if word == "yesterday":
            return (now - timedelta(days=1)).strftime("%Y-%m-%d")
        return now.strftime("%Y-%m-%d")
    n = int(m.group("n"))
    unit = m.group("unit").lower()
    delta = {
        "minute": timedelta(minutes=n), "hour": timedelta(hours=n), "day": timedelta(days=n),
        "week": timedelta(weeks=n), "month": timedelta(days=30 * n), "year": timedelta(days=365 * n),
    }.get(unit, timedelta(days=n))
    return (now - delta).strftime("%Y-%m-%d")


def _http_date_to_iso(value: str) -> str:
    try:
        dt = parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.date().isoformat()
    except Exception:  # noqa: BLE001
        return ""


def _strip_url_query(url: str) -> str:
    url = html_lib.unescape((url or "").strip())
    if url.startswith("//"):
        url = "https:" + url
    try:
        parts = urllib.parse.urlsplit(url)
        return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    except ValueError:
        return url


# ---------------------------------------------------------------------------
# LinkedIn — public guest job search
# ---------------------------------------------------------------------------
_LI_LIST_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
_LI_DETAIL_URL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{jid}"
_LI_TITLE_RE = re.compile(r'class="[^"]*base-search-card__title[^"]*"[^>]*>(.*?)</h3>', re.S)
_LI_COMPANY_RE = re.compile(r'class="[^"]*base-search-card__subtitle[^"]*"[^>]*>(.*?)</h4>', re.S)
_LI_LOC_RE = re.compile(r'class="[^"]*job-search-card__location[^"]*"[^>]*>(.*?)</span>', re.S)
_LI_TIME_RE = re.compile(r'<time[^>]*datetime="([^"]+)"', re.S)
_LI_LINK_RE = re.compile(r'class="[^"]*base-card__full-link[^"]*"[^>]*href="([^"]+)"', re.S)


def parse_linkedin_cards(html: str) -> list[dict[str, Any]]:
    """Parse the public LinkedIn guest search HTML fragment into brief jobs."""
    jobs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for card in re.findall(r"<li\b[^>]*>(.*?)</li>", html or "", re.S):
        m_id = re.search(r'data-entity-urn="urn:li:jobPosting:(\d+)"', card) or re.search(r"/jobs/view/[^\"']*?-(\d{6,})", card)
        if not m_id:
            continue
        jid = m_id.group(1)
        if jid in seen:
            continue
        m_title = _LI_TITLE_RE.search(card)
        title = _clean(m_title.group(1)) if m_title else ""
        if not title:
            continue
        m_comp = _LI_COMPANY_RE.search(card)
        company = _clean(m_comp.group(1)) if m_comp else ""
        m_loc = _LI_LOC_RE.search(card)
        location = _clean(m_loc.group(1)) if m_loc else ""
        m_link = _LI_LINK_RE.search(card)
        url = _strip_url_query(m_link.group(1)) if m_link else f"https://www.linkedin.com/jobs/view/{jid}"
        m_time = _LI_TIME_RE.search(card)
        posted = (m_time.group(1).strip()[:10] if m_time else "")
        seen.add(jid)
        jobs.append(_make_job(
            source="linkedin", external_id=jid, title=title, company_name=company,
            location=location, remote=("remote" in (location + " " + title).lower()),
            url=url, posted_at=posted,
        ))
    return jobs


def _search_linkedin(settings: Settings, say: Callable[[str], None]) -> tuple[list[dict[str, Any]], _Session, list[str]]:
    session = _session(settings)
    location = settings.aggregator_location or "India"
    pages = max(1, int(settings.aggregator_pages))
    recent_days = max(0, int(settings.aggregator_recent_days))
    all_jobs: list[dict[str, Any]] = []
    seen: set[str] = set()
    warnings: list[str] = []
    for keyword in settings.aggregator_keywords or ["Product Manager"]:
        for page in range(pages):
            params = {"keywords": keyword, "location": location, "start": str(page * 10), "sortBy": "DD"}
            if recent_days:
                params["f_TPR"] = f"r{recent_days * 86400}"
            url = f"{_LI_LIST_URL}?{urllib.parse.urlencode(params)}"
            try:
                _, html, _ = session.get(
                    url, referer="https://www.linkedin.com/jobs/search", retries=3, delays=(1.6, 3.2, 5.0),
                )
            except HttpError as exc:
                msg = f"LinkedIn search '{keyword}' page {page + 1}: {truncate(str(exc), 160)}"
                if exc.status in (429, 999):
                    msg = f"LinkedIn rate-limited the guest search (HTTP {exc.status}). Try again later or lower AGGREGATOR_PAGES."
                warnings.append(msg)
                break
            found = parse_linkedin_cards(html)
            if not found:
                break
            fresh = [j for j in found if j["external_id"] not in seen]
            for j in fresh:
                seen.add(j["external_id"])
            all_jobs.extend(fresh)
            say(f"LinkedIn '{keyword}' page {page + 1}: {len(fresh)} listing(s).")
            if len(found) < 10:
                break
            time.sleep(0.7)
    if not all_jobs and warnings:
        raise AggregatorError("; ".join(warnings[:2]))
    return all_jobs, session, warnings


def parse_linkedin_detail(html: str) -> dict[str, str]:
    out: dict[str, str] = {}
    m = re.search(r'class="[^"]*show-more-less-html__markup[^"]*"[^>]*>(.*?)</div>', html or "", re.S)
    if m:
        out["description"] = strip_html(m.group(1))
    m = re.search(r'topcard__org-name-link[^>]*>(.*?)</a>', html or "", re.S)
    if m:
        out["company_name"] = _clean(m.group(1))
    m = re.search(r'topcard__flavor--bullet[^>]*>(.*?)</span>', html or "", re.S)
    if m:
        out["location"] = _clean(m.group(1))
    m = re.search(r'posted-time-ago__text[^>]*>(.*?)</span>', html or "", re.S)
    if m:
        out["posted_age"] = _clean(m.group(1))
    criteria = re.findall(r'description__job-criteria-text[^>]*>(.*?)</span>', html or "", re.S)
    labels = re.findall(r'description__job-criteria-subheader[^>]*>(.*?)</h3>', html or "", re.S)
    for label, value in zip(labels, criteria):
        key = _clean(label).lower()
        val = _clean(value)
        if "employment" in key and val:
            out["employment_type"] = val
        elif "seniority" in key and val:
            out["seniority_level"] = val
    return out


def _enrich_linkedin(jobs: list[dict[str, Any]], settings: Settings, session: _Session | None,
                     say: Callable[[str], None]) -> dict[str, Any]:
    session = session or _session(settings)
    enriched = 0
    errors: list[str] = []
    consecutive_fail = 0
    deadline = time.time() + max(5, int(getattr(settings, "aggregator_detail_budget_sec", 40)))
    for idx, job in enumerate(jobs):
        jid = job.get("external_id") or ""
        if not jid:
            continue
        if time.time() > deadline:
            errors.append("LinkedIn detail budget reached; remaining listings kept without descriptions.")
            break
        try:
            _, html, _ = session.get(
                _LI_DETAIL_URL.format(jid=jid), referer="https://www.linkedin.com/jobs/search",
                retries=3, delays=(1.6, 3.2, 5.0),
            )
            detail = parse_linkedin_detail(html)
            if not detail.get("description"):
                raise AggregatorError("LinkedIn returned no job description")
            job["description"] = detail["description"]
            if detail.get("company_name") and (not job.get("company_name") or job["company_name"] == "Unknown company"):
                job["company_name"] = detail["company_name"]
            if detail.get("location") and not job.get("location"):
                job["location"] = detail["location"]
            if detail.get("employment_type") and not job.get("employment_type"):
                job["employment_type"] = detail["employment_type"]
            if not job.get("posted_at") and detail.get("posted_age"):
                job["posted_at"] = _relative_age_to_date(detail["posted_age"])
            enriched += 1
            consecutive_fail = 0
        except Exception as exc:  # noqa: BLE001 - one failed detail page must not drop the role
            consecutive_fail += 1
            errors.append(f"LinkedIn detail #{jid}: {truncate(str(exc), 140)}")
            if consecutive_fail >= 4:
                errors.append("LinkedIn detail fetches stopped after repeated rate-limit/errors; brief listings kept without descriptions.")
                break
        if idx < len(jobs) - 1:
            time.sleep(0.9)
    if enriched:
        say(f"LinkedIn: fetched {enriched} job description(s).")
    return {"enriched": enriched, "errors": errors}


# ---------------------------------------------------------------------------
# Wellfound — public role pages + JobPosting JSON-LD on detail pages
# ---------------------------------------------------------------------------
_WF_COMPANY_RE = re.compile(r'<a[^>]+href="/company/([^"]+)"[^>]*>\s*<h2[^>]*>(.*?)</h2>', re.S)
_WF_JOB_RE = re.compile(r'<a[^>]+href="/jobs/(\d+)-([^"#?]+)"[^>]*>(.*?)</a>', re.S)
_WF_REMOTE_RE = re.compile(
    r"(Remote(?:\s+only)?(?:\s*[•·]\s*[^•·$]{1,60}?)?)"
    r"(?=\s+(?:\d+\s*(?:years?|yrs?)\b|\d+\s+(?:minute|hour|day|week|month|year)s?\s+ago|yesterday|just now|today)|\s*$)",
    re.I,
)


def _wf_meta(tail_html: str) -> str:
    """Return visible metadata text that follows a Wellfound job link."""
    text = re.sub(r"<svg\b.*?</svg>", " ", tail_html or "", flags=re.S | re.I)
    text = re.sub(r"<script\b.*?</script>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return norm_ws(html_lib.unescape(text))


def parse_wellfound_listing(html: str) -> list[dict[str, Any]]:
    """Parse a Wellfound role page (e.g. /role/r/product-manager) into brief jobs."""
    html = html or ""
    events: list[tuple[int, str, re.Match[str]]] = []
    for m in _WF_COMPANY_RE.finditer(html):
        events.append((m.start(), "company", m))
    for m in _WF_JOB_RE.finditer(html):
        events.append((m.start(), "job", m))
    events.sort(key=lambda e: e[0])
    jobs: list[dict[str, Any]] = []
    seen: set[str] = set()
    company = ""
    for i, (pos, kind, m) in enumerate(events):
        if kind == "company":
            company = _clean(m.group(2))
            continue
        jid, slug, title_html = m.group(1), m.group(2), m.group(3)
        if jid in seen:
            continue
        title = _clean(title_html)
        if not title:
            continue
        # Segment ends at the next job link or company header.
        end = events[i + 1][0] if i + 1 < len(events) else min(len(html), m.end() + 2600)
        tail = html[m.end(): min(end, m.end() + 2600)]
        meta = _wf_meta(tail).split("Save")[0].strip()
        m_remote = _WF_REMOTE_RE.search(meta)
        location = norm_ws(m_remote.group(1)) if m_remote else ""
        posted = _relative_age_to_date(meta)
        m_type = re.search(r"\b(Full-time|Part-time|Contract|Internship|Temporary|Freelance)\b", meta, re.I)
        m_salary = re.search(r"(\$[^ ]+\s*[–-]\s*\$[^•]+)", meta)
        url = f"https://wellfound.com/jobs/{jid}-{slug}"
        seen.add(jid)
        jobs.append(_make_job(
            source="wellfound", external_id=jid, title=title, company_name=company or "Unknown company",
            location=location or ("Remote" if "remote" in meta.lower() else ""),
            remote=("remote" in meta.lower() or bool(location.lower().startswith("remote"))),
            url=url, posted_at=posted, employment_type=(m_type.group(1) if m_type else ""),
        ))
        if m_salary and not jobs[-1].get("department"):
            jobs[-1]["department"] = ""  # salary kept out of structured fields; visible on Wellfound
    return jobs


def _parse_wellfound_detail(html: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for block in re.findall(r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', html or "", re.S):
        try:
            data = json.loads(html_lib.unescape(block.strip()))
        except Exception:  # noqa: BLE001
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict) or item.get("@type") != "JobPosting":
                continue
            if item.get("description"):
                out["description"] = strip_html(str(item["description"]))
            if item.get("title"):
                out["title"] = norm_ws(str(item["title"]))
            if item.get("datePosted"):
                out["posted_at"] = str(item["datePosted"])[:10]
            org = item.get("hiringOrganization")
            if isinstance(org, dict) and org.get("name"):
                out["company_name"] = norm_ws(str(org["name"]))
            etype = item.get("employmentType")
            if isinstance(etype, list) and etype:
                etype = etype[0]
            if etype:
                mapping = {"FULL_TIME": "Full-time", "PART_TIME": "Part-time", "CONTRACTOR": "Contract",
                           "INTERN": "Internship", "TEMPORARY": "Temporary"}
                out["employment_type"] = mapping.get(str(etype).upper(), str(etype).replace("_", " ").title())
            locs = item.get("jobLocation")
            locs = locs if isinstance(locs, list) else ([locs] if isinstance(locs, dict) else [])
            parts: list[str] = []
            for loc in locs:
                if not isinstance(loc, dict):
                    continue
                addr = loc.get("address") if isinstance(loc.get("address"), dict) else {}
                bits = [str(addr.get(k) or "").strip() for k in ("addressLocality", "addressRegion", "addressCountry")]
                bits = [b for b in bits if b]
                if bits:
                    parts.append(", ".join(bits))
            loc_text = parts[0] if parts else ""
            if str(item.get("jobLocationType") or "").upper() == "TELECOMMUTE":
                loc_text = f"Remote • {loc_text}".strip(" •")
            if loc_text:
                out["location"] = loc_text
            break
        if out.get("description"):
            break
    return out


def _enrich_wellfound(jobs: list[dict[str, Any]], settings: Settings, session: _Session | None,
                      say: Callable[[str], None]) -> dict[str, Any]:
    session = session or _session(settings)
    enriched = 0
    errors: list[str] = []
    deadline = time.time() + max(5, int(getattr(settings, "aggregator_detail_budget_sec", 40)))
    for idx, job in enumerate(jobs):
        url = job.get("url") or ""
        if not url:
            continue
        if time.time() > deadline:
            errors.append("Wellfound detail budget reached; remaining listings kept without descriptions.")
            break
        try:
            _, html, _ = session.get(url, retries=1, delays=(1.2,))
            detail = _parse_wellfound_detail(html)
            if not detail.get("description"):
                raise AggregatorError("Wellfound returned no JobPosting description")
            job["description"] = detail["description"]
            if detail.get("company_name") and (not job.get("company_name") or job["company_name"] == "Unknown company"):
                job["company_name"] = detail["company_name"]
            if detail.get("location") and not job.get("location"):
                job["location"] = detail["location"]
            if detail.get("employment_type") and not job.get("employment_type"):
                job["employment_type"] = detail["employment_type"]
            if detail.get("posted_at") and not job.get("posted_at"):
                job["posted_at"] = detail["posted_at"]
            enriched += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Wellfound detail {job.get('external_id')}: {truncate(str(exc), 140)}")
        if idx < len(jobs) - 1:
            time.sleep(0.55)
    if enriched:
        say(f"Wellfound: fetched {enriched} job description(s).")
    return {"enriched": enriched, "errors": errors}


def _search_wellfound(settings: Settings, say: Callable[[str], None]) -> tuple[list[dict[str, Any]], _Session, list[str]]:
    session = _session(settings)
    pages = max(1, int(settings.aggregator_pages))
    all_jobs: list[dict[str, Any]] = []
    seen: set[str] = set()
    warnings: list[str] = []
    slugs: list[str] = []
    for kw in settings.aggregator_keywords or ["Product Manager"]:
        slug = re.sub(r"[^a-z0-9]+", "-", kw.lower()).strip("-")
        if slug and slug not in slugs:
            slugs.append(slug)
    for slug in slugs:
        for page in range(1, pages + 1):
            url = f"https://wellfound.com/role/r/{slug}" + (f"?page={page}" if page > 1 else "")
            try:
                _, html, _ = session.get(url, retries=2, delays=(1.2, 2.5))
            except HttpError as exc:
                msg = f"Wellfound role '{slug}' page {page}: {truncate(str(exc), 160)}"
                if exc.status == 404:
                    msg = f"Wellfound role '{slug}' was not found (try AGGREGATOR_KEYWORDS=Product Manager)."
                warnings.append(msg)
                break
            found = parse_wellfound_listing(html)
            fresh = [j for j in found if j["external_id"] not in seen]
            for j in fresh:
                seen.add(j["external_id"])
            all_jobs.extend(fresh)
            say(f"Wellfound '{slug}' page {page}: {len(fresh)} listing(s).")
            if not found:
                break
            time.sleep(0.5)
    if not all_jobs and warnings:
        raise AggregatorError("; ".join(warnings[:2]))
    return all_jobs, session, warnings


# ---------------------------------------------------------------------------
# Indeed — RSS + embedded mosaic JSON (best-effort; Cloudflare may block)
# ---------------------------------------------------------------------------
_INDEED_BLOCK_MSG = (
    "Indeed blocked automated requests (HTTP {status}, Cloudflare/verification challenge). "
    "Public guest scanning is unavailable from this network. Options: set INDEED_COOKIE to a "
    "browser session cookie from indeed.com in .env, or use LinkedIn/Wellfound/ATS boards."
)


def parse_indeed_rss(xml_text: str) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    try:
        root = ET.fromstring((xml_text or "").strip())
    except ET.ParseError:
        return jobs
    for item in root.iter("item"):
        def txt(tag: str) -> str:
            el = item.find(tag)
            return (el.text or "").strip() if el is not None and el.text else ""
        raw_title = txt("title")
        link = txt("link")
        if not raw_title and not link:
            continue
        company = txt("company") or txt("source") or ""
        title = raw_title
        if " - " in raw_title:
            head, tail = raw_title.rsplit(" - ", 1)
            if not company:
                company = tail.strip()
                title = head.strip()
        guid = txt("guid") or link
        jid = re.search(r"[?&]jk=([0-9a-zA-Z]+)", link)
        external_id = jid.group(1) if jid else re.sub(r"\W+", "", guid)[-40:]
        posted = _http_date_to_iso(txt("pubDate")) or txt("pubDate")[:10]
        jobs.append(_make_job(
            source="indeed", external_id=external_id, title=title, company_name=company or "Unknown company",
            location=txt("location") or txt("jobLocation"), url=link, description=txt("description"),
            posted_at=posted,
        ))
    return jobs


def parse_indeed_html(html: str) -> list[dict[str, Any]]:
    """Best-effort parse of Indeed's embedded `window.mosaic` job map."""
    jobs: list[dict[str, Any]] = []
    m = re.search(r"window\.mosaic\s*=\s*(\{.*?\})\s*;?\s*</script>", html or "", re.S)
    if not m:
        return jobs
    try:
        mosaic = json.loads(m.group(1))
    except Exception:  # noqa: BLE001
        return jobs
    jobmap = (mosaic.get("jobmap") if isinstance(mosaic, dict) else None) or {}
    if not isinstance(jobmap, dict):
        return jobs
    for jk, info in jobmap.items():
        if not isinstance(info, dict):
            continue
        title = norm_ws(str(info.get("title") or info.get("jobTitle") or ""))
        if not title:
            continue
        company = norm_ws(str(info.get("company") or info.get("companyName") or ""))
        location = norm_ws(str(info.get("formattedLocation") or info.get("jobLocation") or ""))
        link = str(info.get("viewJobLink") or info.get("url") or "")
        if link.startswith("/"):
            link = "https://in.indeed.com" + link
        if not link:
            link = f"https://in.indeed.com/viewjob?jk={jk}"
        posted = str(info.get("pubDate") or info.get("date") or "")[:10]
        jobs.append(_make_job(
            source="indeed", external_id=str(jk), title=title, company_name=company or "Unknown company",
            location=location, url=link, description=str(info.get("snippet") or info.get("jobSnippet") or ""),
            posted_at=posted,
        ))
    return jobs


def parse_indeed_job_page(html: str, url: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    m = re.search(r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', html or "", re.S)
    if m:
        try:
            data = json.loads(m.group(1).strip())
            for item in (data if isinstance(data, list) else [data]):
                if isinstance(item, dict) and item.get("@type") == "JobPosting":
                    if item.get("description"):
                        out["description"] = strip_html(str(item["description"]))
                    if item.get("title"):
                        out["title"] = norm_ws(str(item["title"]))
                    org = item.get("hiringOrganization")
                    if isinstance(org, dict) and org.get("name"):
                        out["company_name"] = norm_ws(str(org["name"]))
                    if item.get("datePosted"):
                        out["posted_at"] = str(item["datePosted"])[:10]
                    break
        except Exception:  # noqa: BLE001
            pass
    if not out.get("description"):
        mm = re.search(r'id="jobDescriptionText"[^>]*>(.*?)</div>', html or "", re.S)
        if mm:
            out["description"] = strip_html(mm.group(1))
    return out


def _enrich_indeed(jobs: list[dict[str, Any]], settings: Settings, session: _Session | None,
                   say: Callable[[str], None]) -> dict[str, Any]:
    enriched = 0
    errors: list[str] = []
    for job in jobs:
        if job.get("description"):
            enriched += 1
            continue
        url = job.get("url") or ""
        if not url:
            continue
        try:
            s = session or _session(settings, cookie=getattr(settings, "indeed_cookie", ""))
            _, html, _ = s.get(url, retries=1, delays=(1.2,))
            detail = parse_indeed_job_page(html, url)
            if detail.get("description"):
                job["description"] = detail["description"]
                enriched += 1
            else:
                errors.append(f"Indeed detail {job.get('external_id')}: no description found")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Indeed detail {job.get('external_id')}: {truncate(str(exc), 140)}")
    return {"enriched": enriched, "errors": errors}


def _search_indeed(settings: Settings, say: Callable[[str], None]) -> tuple[list[dict[str, Any]], _Session, list[str]]:
    session = _session(settings, cookie=getattr(settings, "indeed_cookie", ""))
    location = settings.aggregator_location or "India"
    recent_days = max(1, int(settings.aggregator_recent_days or 14))
    jobs: list[dict[str, Any]] = []
    seen: set[str] = set()
    warnings: list[str] = []
    blocked_status: int | None = None
    for keyword in settings.aggregator_keywords or ["Product Manager"]:
        params = {"q": keyword, "l": location, "fromage": str(recent_days)}
        rss_url = "https://in.indeed.com/rss?" + urllib.parse.urlencode(params)
        html_url = "https://in.indeed.com/jobs?" + urllib.parse.urlencode(params)
        found: list[dict[str, Any]] = []
        try:
            _, rss, _ = session.get(rss_url, retries=1, delays=(1.5,))
            found = parse_indeed_rss(rss)
        except HttpError as exc:
            blocked_status = exc.status
            if exc.status not in (401, 403, 429):
                warnings.append(f"Indeed RSS: {truncate(str(exc), 140)}")
        if not found:
            try:
                _, html, _ = session.get(html_url, retries=1, delays=(1.5,))
                found = parse_indeed_html(html)
                if not found:
                    warnings.append("Indeed returned a page without parseable job data")
            except HttpError as exc:
                blocked_status = exc.status or blocked_status
                if exc.status not in (401, 403, 429):
                    warnings.append(f"Indeed search: {truncate(str(exc), 140)}")
        fresh = [j for j in found if j["external_id"] not in seen]
        for j in fresh:
            seen.add(j["external_id"])
        jobs.extend(fresh)
        if fresh:
            say(f"Indeed '{keyword}': {len(fresh)} listing(s).")
            break
    if not jobs and blocked_status in (401, 403, 429):
        raise AggregatorError(_INDEED_BLOCK_MSG.format(status=blocked_status))
    if not jobs and warnings:
        raise AggregatorError("; ".join(warnings[:2]))
    return jobs, session, warnings


# ---------------------------------------------------------------------------
# Public entry point used by the pipeline
# ---------------------------------------------------------------------------
_SOURCE_SEARCH = {
    "linkedin": _search_linkedin,
    "wellfound": _search_wellfound,
    "indeed": _search_indeed,
}
_SOURCE_ENRICH = {
    "linkedin": _enrich_linkedin,
    "wellfound": _enrich_wellfound,
    "indeed": _enrich_indeed,
}


def collect_source(source: str, settings: Settings, *, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Search one job board, pre-filter locally, enrich passing roles, and return storable jobs.

    Never raises for network/site failures: returns {"ok": False, "error": ...} instead.
    """
    source = (source or "").strip().lower()
    name = AGGREGATOR_LABELS.get(source, source)
    zeros = {"source": source, "name": name, "jobs": [], "fetched": 0, "passed": 0,
             "filtered_out": 0, "details_fetched": 0, "warnings": []}

    def say(msg: str) -> None:
        if progress:
            try:
                progress(msg)
            except Exception:  # noqa: BLE001
                pass

    if source not in _SOURCE_SEARCH:
        return {**zeros, "ok": False, "error": f"Unknown job board '{source}'"}

    try:
        say(f"Searching {name}…")
        raw_jobs, session, warnings = _SOURCE_SEARCH[source](settings, say)
    except Exception as exc:  # noqa: BLE001 - one board must not break the scan
        return {**zeros, "ok": False, "error": truncate(str(exc), 400)}

    fetched_all = len(raw_jobs)
    cap = max(1, int(settings.aggregator_max_jobs))
    raw_jobs = raw_jobs[:cap]
    verdicts = [prefilter.filter_job(job, settings) for job in raw_jobs]

    details_fetched = 0
    if settings.aggregator_fetch_details and int(settings.aggregator_max_details) > 0:
        to_enrich = [job for job, v in zip(raw_jobs, verdicts) if v["passed"] and not job.get("description")]
        to_enrich = to_enrich[: max(1, int(settings.aggregator_max_details))]
        if to_enrich:
            try:
                eres = _SOURCE_ENRICH[source](to_enrich, settings, session, say)
                details_fetched = int(eres.get("enriched") or 0)
                warnings.extend(eres.get("errors") or [])
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"{name} detail fetch failed: {truncate(str(exc), 140)}")
            verdicts = [prefilter.filter_job(job, settings) for job in raw_jobs]

    stored: list[dict[str, Any]] = []
    passed = filtered = 0
    for job, verdict in zip(raw_jobs, verdicts):
        if not verdict["passed"] and not settings.scan_store_skipped:
            filtered += 1
            continue
        item = dict(job)
        item.update({
            "source": source,
            "company_id": None,
            "prefilter_score": verdict["score"],
            "prefilter_reason": verdict["reason"],
            "matched_title": verdict.get("matched_title", ""),
            "seniority": verdict["seniority"],
            "status": "new" if verdict["passed"] else "skipped",
        })
        if verdict["passed"]:
            passed += 1
        else:
            filtered += 1
        stored.append(item)
    say(f"{name}: {len(raw_jobs)} listing(s) checked, {passed} passed the local pre-filter.")
    return {
        "source": source,
        "name": name,
        "ok": True,
        "jobs": stored,
        "fetched": min(fetched_all, len(raw_jobs)),
        "passed": passed,
        "filtered_out": filtered,
        "details_fetched": details_fetched,
        "warnings": warnings[:12],
        "error": "",
    }
