"""Token-saving local pre-filter: title / seniority / location matching before any LLM call."""

from __future__ import annotations

import re
from typing import Any

from .config import Settings

JD_KEYWORDS = [
    "product strategy", "roadmap", "product management", "go-to-market", "gtm",
    "stakeholder", "cross-functional", "ai", "ml", "llm", "genai", "agentic", "agents",
    "data platform", "b2b", "saas", "enterprise", "0-1", "zero to one", "api",
    "analytics", "experimentation", "a/b", "platform", "monetization", "retention",
    "growth", "discovery", "prd", "prioritization", "customer", "launch", "metrics",
    "sql", "cloud", "developer", "product-led", "plg", "marketplace", "payments",
]

GENERIC_LOCATIONS = {"worldwide", "anywhere", "global", "flexible", "multiple locations", "various locations"}


def normalize(text: Any) -> str:
    s = str(text or "").lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9+#]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _phrase_regex(phrase: str) -> re.Pattern[str]:
    return re.compile(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])")


def _title_variants(target: str) -> list[str]:
    """Return normalized phrases that should match a target title (incl. common abbreviations)."""
    base = normalize(target)
    if not base:
        return []
    variants: set[str] = {base}

    # "senior" -> "sr"
    variants.add(re.sub(r"\bsenior\b", "sr", base))
    # Product Manager -> PM abbreviations
    if base.endswith("product manager"):
        prefix = base[: -len("product manager")].strip()
        variants.add((prefix + " pm").strip())
        if prefix in ("group", "gpm"):
            variants.add("gpm")
        if prefix in ("associate",):
            variants.add("apm")
        if prefix in ("technical",):
            variants.add("tpm")
        if prefix in ("program", "project"):
            variants.discard("pm")  # never treat Program/Project Manager as PM

    # "X of Y" -> "X Y" and "Y X"
    m = re.match(r"^(vp|vice president|head|director|lead) of (.+)$", base)
    if m:
        role, rest = m.group(1), m.group(2)
        variants.add(f"{role} {rest}")
        variants.add(f"{rest} {role}")
        if role == "vp":
            variants.add(f"vice president {rest}")
            variants.add(f"vice president of {rest}")
    if base == "head of product":
        variants.add("product head")
        variants.add("head product management")
    if base == "director of product":
        variants.add("director product management")
        variants.add("product management director")
    if base == "vp of product":
        variants.add("vp product management")
    if base == "product manager":
        variants.add("product management")  # e.g. "Product Management Lead"
    if base == "product lead":
        variants.add("lead product manager")
    return sorted(v for v in variants if v)


def match_title(title: str, target_titles: list[str]) -> tuple[str, str, int]:
    """Return (target, matched_phrase, match_quality 0-3) for the best target match."""
    norm = " " + normalize(title) + " "
    best = ("", "", 0)
    for target in target_titles:
        for phrase in _title_variants(target):
            padded = " " + phrase + " "
            if padded not in norm:
                continue
            # Guard against substring phrase matches inside larger words (already padded on both sides).
            if norm.strip() == phrase:
                quality = 3
            elif norm.startswith(padded) or norm.endswith(padded):
                quality = 2
            else:
                quality = 1
            if quality > best[2]:
                best = (target, phrase, quality)
            if quality == 3:
                break
        if best[2] == 3 and best[0] == target:
            break
    return best


def find_exclusion(title: str, exclude_titles: list[str]) -> str:
    norm = " " + normalize(title) + " "
    for ex in exclude_titles:
        ex_norm = normalize(ex)
        if ex_norm and (" " + ex_norm + " ") in norm:
            return ex
    return ""


def seniority_from_title(title: str) -> str:
    t = " " + normalize(title) + " "
    if any(w in t for w in (" intern ", " internship ", " co op ", " trainee ", " apprentice ")):
        return "intern"
    if any(w in t for w in (" associate ", " apm ", " junior ", " jr ", " entry ")):
        return "associate"
    if any(w in t for w in (" vice president ", " vp ", " head ", " director ", " chief ", " cpo ")):
        return "leadership"
    if any(w in t for w in (" group ", " gpm ")):
        return "group"
    if " principal " in t:
        return "principal"
    if " staff " in t:
        return "staff"
    if any(w in t for w in (" senior ", " sr ")):
        return "senior"
    return "mid"


REMOTE_WORDS = {"remote", "remote work", "work from home", "wfh", "work remotely"}
_REMOTE_FILLER = {
    "remote", "work", "from", "home", "wfh", "hybrid", "only", "friendly", "first", "based",
    "optional", "possible", "eligible", "or", "and", "in", "the", "a", "an", "with", "within",
    "role", "position", "job", "friendly", "ok", "okay", "accepted", "available", "open",
}


def location_matches(location: str, remote: bool, target_locations: list[str]) -> bool:
    """Match a job location against the target list.

    Generic locations ("Worldwide", "Anywhere") always pass. A bare "Remote" passes when
    "Remote" is a target. A region-restricted remote role such as "Remote - US" or
    "Remote, United Kingdom" only passes when that region is itself a target (e.g. "India"),
    so US-only remote roles are filtered out for an India-based search.
    """
    if not target_locations:
        return True
    loc = normalize(location)
    if not loc:
        return True  # unknown location: don't throw away a great role
    if any(tok in loc for tok in GENERIC_LOCATIONS):
        return True
    norm_targets = [normalize(t) for t in target_locations if normalize(t)]
    remote_targeted = any(t in REMOTE_WORDS for t in norm_targets)
    non_remote_targets = [t for t in norm_targets if t not in REMOTE_WORDS]
    for t in non_remote_targets:
        if t in loc:
            return True
    if not remote_targeted:
        return False
    if "remote" not in loc.split():
        return False
    # Remote + region: only an unqualified remote (or a target region, handled above) passes.
    remainder = loc
    for w in _REMOTE_FILLER:
        remainder = re.sub(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", " ", remainder)
    remainder = re.sub(r"\s+", " ", remainder).strip(" -/,;()")
    if not remainder:
        return True
    return any(tok in remainder for tok in GENERIC_LOCATIONS)


def keyword_hits(text: str) -> list[str]:
    norm = " " + normalize(text) + " "
    hits = []
    for kw in JD_KEYWORDS:
        k = normalize(kw)
        if (" " + k + " ") in norm:
            hits.append(kw)
    return hits


def filter_job(job: dict[str, Any], settings: Settings | None = None, *,
               target_titles: list[str] | None = None, exclude_titles: list[str] | None = None,
               target_locations: list[str] | None = None, title_filter_enabled: bool | None = None) -> dict[str, Any]:
    """Run the local pre-filter on a job dict (title, location, remote, description)."""
    if settings is None:
        from .config import get_settings
        settings = get_settings()
    titles = settings.target_titles if target_titles is None else target_titles
    excludes = settings.exclude_titles if exclude_titles is None else exclude_titles
    locations = settings.target_locations if target_locations is None else target_locations
    enabled = settings.title_filter_enabled if title_filter_enabled is None else title_filter_enabled

    title = job.get("title") or ""
    location = job.get("location") or ""
    description = job.get("description") or ""
    remote = bool(job.get("remote"))
    seniority = seniority_from_title(title)

    if not location_matches(location, remote, locations):
        return {
            "passed": False, "score": 0, "matched_title": "", "matched_phrase": "", "seniority": seniority,
            "reason": f"location '{location}' outside target locations", "location_ok": False,
        }

    if not enabled:
        hits = keyword_hits(description + " " + title)
        score = min(100, 50 + min(20, 2 * len(hits)))
        return {
            "passed": True, "score": score, "matched_title": "", "matched_phrase": "", "seniority": seniority,
            "reason": f"title filter disabled; {len(hits)} JD keyword hits", "location_ok": True,
        }

    excluded = find_exclusion(title, excludes)
    if excluded:
        return {
            "passed": False, "score": 0, "matched_title": "", "matched_phrase": "", "seniority": seniority,
            "reason": f"excluded title term '{excluded}'", "location_ok": True,
        }

    target, phrase, quality = match_title(title, titles)
    if not target:
        return {
            "passed": False, "score": 0, "matched_title": "", "matched_phrase": "", "seniority": seniority,
            "reason": "title does not match target PM titles", "location_ok": True,
        }

    base = {3: 90, 2: 84, 1: 78}.get(quality, 78)
    hits = keyword_hits(description + " " + title)
    score = max(1, min(100, base + min(10, len(hits))))
    reason = f"title matched '{phrase}' for target '{target}'; {len(hits)} JD keyword hits"
    return {
        "passed": True, "score": score, "matched_title": target, "matched_phrase": phrase,
        "seniority": seniority, "reason": reason, "location_ok": True, "keyword_hits": hits[:12],
    }


def filter_jobs(jobs: list[dict[str, Any]], settings: Settings) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    passed, rejected = [], []
    for job in jobs:
        res = filter_job(job, settings)
        merged = {**job, **{
            "prefilter_score": res["score"], "prefilter_reason": res["reason"],
            "matched_title": res["matched_title"], "seniority": res["seniority"],
        }}
        (passed if res["passed"] else rejected).append(merged)
    return passed, rejected
