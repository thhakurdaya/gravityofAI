"""Shared stdlib-only helpers (HTTP, HTML/text cleanup, JSON extraction, dates)."""

from __future__ import annotations

import gzip
import hashlib
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Any, Iterable

USER_AGENT = "JobSearchAI/1.0 (local-first job search; python-urllib)"


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class HttpError(Exception):
    """Raised when an HTTP request fails (non-2xx or transport error)."""

    def __init__(self, message: str, status: int | None = None, url: str = "", body: str = ""):
        super().__init__(message)
        self.status = status
        self.url = url
        self.body = body or ""


# ---------------------------------------------------------------------------
# Dates / strings
# ---------------------------------------------------------------------------
def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def today_str() -> str:
    return date.today().isoformat()


def add_days(day_str: str, days: int) -> str:
    d = date.fromisoformat(day_str[:10])
    return (d + timedelta(days=days)).isoformat()


def norm_ws(text: Any) -> str:
    if text is None:
        return ""
    return re.sub(r"\s+", " ", str(text)).strip()


def slugify(text: str, max_len: int = 40) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (s[:max_len].strip("-")) or "item"


def sha256_text(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8", errors="replace")).hexdigest()


def stable_hash(*parts: Any, length: int = 40) -> str:
    raw = "||".join(norm_ws(p).lower() for p in parts)
    return sha256_text(raw)[:length]


def truncate(text: str, limit: int) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def unique_preserve(items: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = (item or "").strip().lower()
        if key and key not in seen:
            seen.add(key)
            out.append(item.strip())
    return out


def split_csv(value: str, default: list[str] | None = None) -> list[str]:
    if value is None or str(value).strip() == "":
        return list(default or [])
    return [p.strip() for p in str(value).split(",") if p.strip()]


def parse_bool(value: Any, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on", "y"}


def parse_int(value: Any, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# HTML -> text
# ---------------------------------------------------------------------------
class _TextExtractor(HTMLParser):
    BLOCK_TAGS = {
        "p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6",
        "tr", "table", "section", "article", "header", "footer", "blockquote", "pre", "hr",
    }
    SKIP_TAGS = {"script", "style", "noscript", "svg", "template"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
        elif tag in self.BLOCK_TAGS:
            self._chunks.append("\n")
        if tag == "li":
            self._chunks.append("• ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag in self.BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._chunks.append(data)

    def text(self) -> str:
        raw = "".join(self._chunks).replace("\xa0", " ")
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.split("\n")]
        out: list[str] = []
        blank = False
        for ln in lines:
            if not ln:
                if out and not blank:
                    out.append("")
                blank = True
            else:
                out.append(ln)
                blank = False
        return "\n".join(out).strip()


def strip_html(value: Any) -> str:
    """Convert HTML (or HTML-escaped HTML, as Greenhouse returns) to readable text."""
    if not value:
        return ""
    text = str(value)
    if "&lt;" in text and "<" not in text:
        text = html.unescape(text)
    parser = _TextExtractor()
    try:
        parser.feed(text)
        parser.close()
        return parser.text()
    except Exception:
        return norm_ws(re.sub(r"<[^>]+>", " ", text))


def html_escape(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
def http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    json_body: Any = None,
    data: bytes | None = None,
    timeout: float = 20,
    retries: int = 1,
    retry_delay: float = 0.7,
) -> tuple[int, bytes, dict[str, str]]:
    """Perform an HTTP request with urllib. Returns (status, body, headers)."""
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json, text/plain, */*"}
    if headers:
        hdrs.update(headers)
    payload = data
    if json_body is not None:
        payload = json.dumps(json_body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    if payload is not None and isinstance(payload, str):
        payload = payload.encode("utf-8")

    last_err: HttpError | None = None
    attempts = max(1, int(retries) + 1)
    for attempt in range(attempts):
        req = urllib.request.Request(url, data=payload, headers=hdrs, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
                    try:
                        raw = gzip.decompress(raw)
                    except OSError:
                        pass
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                return int(getattr(resp, "status", 200) or 200), raw, resp_headers
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            last_err = HttpError(
                f"HTTP {exc.code} from {url}: {truncate(body, 300)}",
                status=int(exc.code), url=url, body=body,
            )
            if exc.code in (429, 500, 502, 503, 504) and attempt < attempts - 1:
                time.sleep(retry_delay * (attempt + 1))
                continue
            raise last_err from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            last_err = HttpError(f"Network error for {url}: {reason}", status=None, url=url)
            if attempt < attempts - 1:
                time.sleep(retry_delay * (attempt + 1))
                continue
            raise last_err from exc
    raise last_err or HttpError(f"Request failed: {url}", url=url)


def http_json(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    json_body: Any = None,
    timeout: float = 20,
    retries: int = 1,
) -> Any:
    hdrs = {"Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    _, raw, _ = http_request(
        url, method=method, headers=hdrs, json_body=json_body, timeout=timeout, retries=retries
    )
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise HttpError(f"Invalid JSON from {url}: {exc}", url=url,
                        body=raw[:300].decode("utf-8", errors="replace")) from exc


def http_text(url: str, *, headers: dict[str, str] | None = None, timeout: float = 20,
              retries: int = 1) -> str:
    hdrs = {"Accept": "text/html, application/xml, application/rss+xml, */*"}
    if headers:
        hdrs.update(headers)
    _, raw, _ = http_request(url, headers=hdrs, timeout=timeout, retries=retries)
    return raw.decode("utf-8", errors="replace")


def domain_from_url(url: str) -> str:
    """Return a bare host (no www.) for a URL, or ''."""
    if not url:
        return ""
    try:
        parsed = urllib.parse.urlparse(url if "://" in url else "https://" + url)
        host = (parsed.hostname or "").lower().strip(".")
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# LLM JSON extraction
# ---------------------------------------------------------------------------
def extract_json(text: str) -> Any:
    """Extract the first JSON object/array from LLM output (handles code fences)."""
    if text is None:
        raise ValueError("empty LLM output")
    s = str(text).strip()
    if not s:
        raise ValueError("empty LLM output")
    # Strip code fences.
    fence = re.search(r"```(?:json|JSON)?\s*(.*?)```", s, flags=re.S)
    if fence:
        s = fence.group(1).strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass

    # Find the first balanced {...} or [...] block.
    start = None
    for i, ch in enumerate(s):
        if ch in "{[":
            start = i
            break
    if start is None:
        raise ValueError("no JSON found in LLM output")
    opener = s[start]
    closer = "}" if opener == "{" else "]"
    depth = 0
    in_str = False
    escape = False
    for i in range(start, len(s)):
        ch = s[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                candidate = s[start:i + 1]
                try:
                    return json.loads(candidate)
                except json.JSONDecodeError:
                    # Common minor repair: trailing commas.
                    repaired = re.sub(r",\s*([}\]])", r"\1", candidate)
                    return json.loads(repaired)
    raise ValueError("unbalanced JSON in LLM output")


def gmail_compose_url(to: str, subject: str, body: str) -> str:
    """1-click Gmail compose link."""
    params = {"view": "cm", "fs": "1", "to": to or "", "su": subject or "", "body": body or ""}
    return "https://mail.google.com/mail/?" + urllib.parse.urlencode(params)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
