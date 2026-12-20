"""Direct public ATS JSON scrapers (no paid scraping API needed) + funding RSS tracker."""

from __future__ import annotations

import hashlib
import html
import json
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

USER_AGENT = "JobSearchAI/0.1 (local personal job search tool)"
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
FUNDING_RE = re.compile(
    r"\b(raises?|raised|funding|series [a-d]|pre-seed|seed round|secures?|closes? \$\d+|backed by)\b",
    re.IGNORECASE,
)


def _strip_html(raw: str) -> str:
    text = html.unescape(raw or "")
    text = TAG_RE.sub(" ", text)
    return WS_RE.sub(" ", text).strip()


def _http_get(url: str, timeout: int = 18) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json,text/xml,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _make_key(ats: str, company: str, url: str) -> str:
    digest = hashlib.sha1(f"{ats}|{company}|{url}".encode("utf-8")).hexdigest()[:16]
    return f"{ats}:{digest}"


def scrape_greenhouse(company: dict[str, Any]) -> list[dict[str, Any]]:
    slug = company["slug"]
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    data = json.loads(_http_get(url).decode("utf-8"))
    jobs: list[dict[str, Any]] = []
    for item in data.get("jobs", []):
        job_url = item.get("absolute_url", "")
        loc = (item.get("location") or {}).get("name", "") or company.get("location", "")
        jd = _strip_html(item.get("content", ""))
        jobs.append(
            {
                "external_key": _make_key("greenhouse", company["name"], job_url),
                "company": company["name"],
                "domain": company.get("domain", ""),
                "ats": "greenhouse",
                "title": item.get("title", ""),
                "location": loc,
                "url": job_url,
                "jd_text": jd[:8000],
                "posted_at": item.get("updated_at", ""),
            }
        )
    return jobs


def scrape_ashby(company: dict[str, Any]) -> list[dict[str, Any]]:
    slug = company["slug"]
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    data = json.loads(_http_get(url).decode("utf-8"))
    jobs: list[dict[str, Any]] = []
    for item in data.get("jobs", []):
        job_url = item.get("jobUrl", "")
        loc = item.get("location", "") or company.get("location", "")
        jd = _strip_html(item.get("descriptionPlain") or item.get("descriptionHtml") or "")
        jobs.append(
            {
                "external_key": _make_key("ashby", company["name"], job_url),
                "company": company["name"],
                "domain": company.get("domain", ""),
                "ats": "ashby",
                "title": item.get("title", ""),
                "location": loc,
                "url": job_url,
                "jd_text": jd[:8000],
                "posted_at": item.get("publishedAt", ""),
            }
        )
    return jobs


def scrape_lever(company: dict[str, Any]) -> list[dict[str, Any]]:
    slug = company["slug"]
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    items = json.loads(_http_get(url).decode("utf-8"))
    jobs: list[dict[str, Any]] = []
    if not isinstance(items, list):
        return jobs
    for item in items:
        job_url = item.get("hostedUrl", "")
        cats = item.get("categories") or {}
        loc = cats.get("location") or company.get("location", "")
        jd = _strip_html(item.get("descriptionPlain") or item.get("description") or "")
        jobs.append(
            {
                "external_key": _make_key("lever", company["name"], job_url),
                "company": company["name"],
                "domain": company.get("domain", ""),
                "ats": "lever",
                "title": item.get("text", ""),
                "location": loc,
                "url": job_url,
                "jd_text": jd[:8000],
                "posted_at": str(item.get("createdAt", "")),
            }
        )
    return jobs


def scrape_workable(company: dict[str, Any]) -> list[dict[str, Any]]:
    slug = company["slug"]
    url = f"https://apply.workable.com/api/v1/widget/accounts/{slug}"
    data = json.loads(_http_get(url).decode("utf-8"))
    jobs: list[dict[str, Any]] = []
    for item in data.get("jobs", []):
        job_url = item.get("url") or f"https://apply.workable.com/{slug}/j/{item.get('shortcode', '')}/"
        loc_parts = [item.get("city"), item.get("country")]
        loc = ", ".join([p for p in loc_parts if p]) or company.get("location", "")
        jobs.append(
            {
                "external_key": _make_key("workable", company["name"], job_url),
                "company": company["name"],
                "domain": company.get("domain", ""),
                "ats": "workable",
                "title": item.get("title", ""),
                "location": loc,
                "url": job_url,
                "jd_text": _strip_html(item.get("department", ""))[:8000],
                "posted_at": item.get("published_on", ""),
            }
        )
    return jobs


def scrape_recruitee(company: dict[str, Any]) -> list[dict[str, Any]]:
    slug = company["slug"]
    url = f"https://{slug}.recruitee.com/api/offers"
    data = json.loads(_http_get(url).decode("utf-8"))
    jobs: list[dict[str, Any]] = []
    for item in data.get("offers", []):
        job_url = item.get("careers_url", "")
        loc = item.get("location") or company.get("location", "")
        jd = _strip_html(item.get("description", ""))
        jobs.append(
            {
                "external_key": _make_key("recruitee", company["name"], job_url),
                "company": company["name"],
                "domain": company.get("domain", ""),
                "ats": "recruitee",
                "title": item.get("title", ""),
                "location": loc,
                "url": job_url,
                "jd_text": jd[:8000],
                "posted_at": item.get("published_at", ""),
            }
        )
    return jobs


SCRAPERS = {
    "greenhouse": scrape_greenhouse,
    "ashby": scrape_ashby,
    "lever": scrape_lever,
    "workable": scrape_workable,
    "recruitee": scrape_recruitee,
}


def scrape_company(company: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    ats = (company.get("ats") or "").lower()
    if ats in ("manual", "ats", ""):
        return [], None
    fn = SCRAPERS.get(ats)
    if not fn:
        return [], None
    try:
        return fn(company), None
    except urllib.error.HTTPError as e:
        return [], f"{company.get('name')} ({ats}) HTTP {e.code}"
    except Exception as e:
        return [], f"{company.get('name')} ({ats}) error: {e}"


def matches_location(job: dict[str, Any], preferred_locations: list[str]) -> bool:
    if not preferred_locations:
        return True
    loc = (job.get("location") or "").lower()
    if not loc:
        return True
    return any(p.lower() in loc for p in preferred_locations if p.strip())


def matches_target_role(job: dict[str, Any], target_roles: list[str], exclude_keywords: list[str]) -> bool:
    """Fast local pre-filter before calling any LLM — cuts token usage dramatically."""
    title_low = (job.get("title") or "").lower()
    if any(ex.lower() in title_low for ex in exclude_keywords if ex.strip()):
        return False
    if not target_roles:
        return True
    if any(role.lower() in title_low for role in target_roles if role.strip()):
        return True
    # Common shorthand variants for PM / requested roles
    short_patterns = [r"\bgroup pm\b", r"\bprincipal pm\b", r"\bstaff pm\b", r"\bsenior pm\b", r"\bai pm\b"]
    return any(re.search(pat, title_low) for pat in short_patterns)


def fetch_funding_signals(feed_urls: list[str], max_per_feed: int = 12) -> list[dict[str, Any]]:
    """Fetch public startup funding RSS feeds (Antijob-style hidden-job signal tracker)."""
    signals: list[dict[str, Any]] = []
    for feed_url in feed_urls:
        try:
            raw = _http_get(feed_url, timeout=12)
            root = ET.fromstring(raw)
        except Exception:
            continue
        count = 0
        for item in root.iter("item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            desc = _strip_html(item.findtext("description") or "")[:300]
            pub = (item.findtext("pubDate") or "").strip()
            if not link or not title:
                continue
            if FUNDING_RE.search(f"{title} {desc}"):
                signals.append(
                    {
                        "title": title,
                        "url": link,
                        "source": feed_url,
                        "summary": desc,
                        "published_at": pub,
                    }
                )
                count += 1
                if count >= max_per_feed:
                    break
    return signals
