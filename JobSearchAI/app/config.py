"""Configuration loaded from environment / .env (stdlib only)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .util import parse_bool, parse_int, split_csv

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_TARGET_TITLES = [
    "Product Manager",
    "Senior Product Manager",
    "Group Product Manager",
    "Principal Product Manager",
    "Staff Product Manager",
    "Technical Product Manager",
    "AI Product Manager",
    "Associate Product Manager",
    "Director of Product",
    "Head of Product",
    "VP of Product",
    "Product Lead",
    "Product Owner",
]

DEFAULT_EXCLUDE_TITLES = [
    "intern", "internship", "co-op", "cofounder", "co-founder", "trainee", "apprentice",
    "project manager", "program manager", "product marketing", "product designer",
    "product analyst", "product operations", "data analyst", "business analyst",
    "sales", "account executive", "marketing manager", "engineer", "developer",
    "scientist", "designer", "recruiter", "scrum master", "customer success",
    "consultant", "analyst", "architect", "technical account manager",
]

DEFAULT_TARGET_LOCATIONS = [
    "India", "Bengaluru", "Bangalore", "Hyderabad", "Gurgaon", "Gurugram", "Pune",
    "Mumbai", "Delhi", "Noida", "Chennai", "Kolkata", "Ahmedabad", "Remote",
]

DEFAULT_OLLAMA_MODELS = [
    "qwen2.5:7b", "qwen2.5:3b", "qwen2.5:1.5b", "llama3.2", "llama3.2:3b",
    "llama3.1:8b", "gemma3:4b", "gemma3:1b", "mistral:7b", "phi4-mini",
]

DEFAULT_GEMINI_MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-lite-latest"]

DEFAULT_OPENROUTER_MODELS = [
    "deepseek/deepseek-chat-v3-0324:free",
    "deepseek/deepseek-r1-0528:free",
    "meta-llama/llama-3.3-70b-instruct:free",
    "qwen/qwen3-235b-a22b:free",
    "google/gemma-3-27b-it:free",
    "mistralai/mistral-small-3.2-24b-instruct:free",
]

# Public job boards scanned without login (best-effort; sites may rate-limit).
DEFAULT_AGGREGATOR_SOURCES = ["linkedin", "wellfound", "indeed"]
DEFAULT_AGGREGATOR_KEYWORDS = ["Product Manager"]

DEFAULT_FUNDING_FEEDS = [
    "https://techcrunch.com/category/venture/feed/",
    "https://news.crunchbase.com/feed/",
    "https://www.eu-startups.com/feed/",
    "https://inc42.com/feed/",
    "https://entrackr.com/rss",
    "https://yourstory.com/feed/",
]

FUNDING_KEYWORDS = [
    "raises", "raised", "raising", "funding", "fundraise", "funding round", "seed round",
    "pre-seed", "preseed", "series a", "series b", "series c", "series d", "series e",
    "investment", "invests", "invested", "backed", "valuation", "led the round",
    "million", "billion", "crore", "venture round", "growth round", "capital raise",
]

VALID_SENDING_MODES = ("approve", "hybrid", "autopilot")
VALID_ATS = ("greenhouse", "ashby", "lever", "workable", "recruitee")


# ---------------------------------------------------------------------------
# .env loader
# ---------------------------------------------------------------------------
def load_dotenv(path: Path | None = None) -> dict[str, str]:
    """Parse a simple KEY=VALUE .env file into os.environ (existing env wins)."""
    env_path = path or (ROOT / ".env")
    loaded: dict[str, str] = {}
    if not env_path.exists():
        return loaded
    try:
        lines = env_path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return loaded
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key or not all(c.isalnum() or c == "_" for c in key):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        else:
            # Strip unquoted inline comments like "value  # comment".
            if " #" in value:
                value = value.split(" #", 1)[0].rstrip()
        loaded[key] = value
        if key not in os.environ:
            os.environ[key] = value
    return loaded


load_dotenv()


def _path(env: dict[str, str], key: str, default: str) -> Path:
    raw = (env.get(key) or default).strip() or default
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = ROOT / p
    return p


def _weekdays(value: str) -> set[int]:
    """ISO weekdays (1=Mon..7=Sun) -> Python weekday numbers (Mon=0)."""
    out: set[int] = set()
    for part in split_csv(value, ["1", "2", "3", "4", "5"]):
        try:
            n = int(part)
        except ValueError:
            continue
        if 1 <= n <= 7:
            out.add(n - 1)
    return out or {0, 1, 2, 3, 4}


def _followup_days(value: str) -> list[int]:
    days = []
    for part in split_csv(value, ["3", "5", "7"]):
        try:
            n = int(part)
        except ValueError:
            continue
        if 0 < n <= 60 and n not in days:
            days.append(n)
    return sorted(days) or [3, 5, 7]


@dataclass
class Settings:
    root: Path = ROOT
    data_dir: Path = ROOT / "data"
    output_dir: Path = ROOT / "output"
    db_path: Path = ROOT / "data" / "jobsearch.db"
    resume_path: Path = ROOT / "resume" / "base_resume.md"

    host: str = "127.0.0.1"
    port: int = 8000
    web_base_url: str = "http://127.0.0.1:8000"

    # Profile
    user_name: str = ""
    user_email: str = ""
    user_phone: str = ""
    user_location: str = ""
    user_linkedin: str = ""
    user_website: str = ""

    # Pre-filter
    target_titles: list[str] = field(default_factory=lambda: list(DEFAULT_TARGET_TITLES))
    exclude_titles: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE_TITLES))
    target_locations: list[str] = field(default_factory=lambda: list(DEFAULT_TARGET_LOCATIONS))
    title_filter_enabled: bool = True

    # Scanning
    scan_include_funding: bool = True
    funding_feeds: list[str] = field(default_factory=lambda: list(DEFAULT_FUNDING_FEEDS))
    scan_timeout: int = 25
    scan_store_skipped: bool = False

    # Public job boards (LinkedIn guest search, Wellfound, Indeed best-effort)
    scan_include_aggregators: bool = True
    aggregator_sources: list[str] = field(default_factory=lambda: list(DEFAULT_AGGREGATOR_SOURCES))
    aggregator_keywords: list[str] = field(default_factory=lambda: list(DEFAULT_AGGREGATOR_KEYWORDS))
    aggregator_location: str = "India"
    aggregator_pages: int = 1
    aggregator_recent_days: int = 14
    aggregator_max_jobs: int = 40
    aggregator_max_details: int = 10
    aggregator_fetch_details: bool = True
    aggregator_detail_budget_sec: int = 45
    aggregator_user_agent: str = ""
    indeed_cookie: str = ""

    # LLM router
    llm_providers: list[str] = field(default_factory=lambda: ["ollama", "gemini", "openrouter"])
    ollama_enabled: bool = True
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_timeout: int = 180
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_fallback_models: list[str] = field(default_factory=lambda: ["gemini-3.1-flash-lite", "gemini-flash-lite-latest"])
    gemini_timeout: int = 90
    openrouter_api_key: str = ""
    openrouter_models: list[str] = field(default_factory=lambda: list(DEFAULT_OPENROUTER_MODELS))
    openrouter_timeout: int = 90
    llm_max_tokens: int = 4096

    # Sending policy
    sending_mode: str = "approve"
    autopilot_daily_cap: int = 5
    autopilot_weekdays: set[int] = field(default_factory=lambda: {0, 1, 2, 3, 4})
    hybrid_min_score: int = 85
    followup_days: list[int] = field(default_factory=lambda: [3, 5, 7])

    # Email (SMTP / IMAP)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_pass: str = ""
    smtp_from: str = ""
    smtp_tls: bool = True
    smtp_ssl: bool = False
    digest_to: list[str] = field(default_factory=list)
    digest_hour: int = 8
    digest_auto: bool = False
    imap_host: str = ""
    imap_port: int = 993
    imap_user: str = ""
    imap_pass: str = ""
    imap_folder: str = "INBOX"
    imap_ssl: bool = True

    # Telegram
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # Contacts
    hunter_api_key: str = ""
    serper_api_key: str = ""
    max_contacts_per_job: int = 8
    enable_email_patterns: bool = True
    pattern_count: int = 5

    # Auto-fill / uploads
    resume_upload_path: str = ""

    # Scheduler (inside `serve`)
    scheduler_enabled: bool = True
    scheduler_interval_sec: int = 60

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_user and self.smtp_pass)

    @property
    def imap_configured(self) -> bool:
        return bool(self.imap_host and self.imap_user and self.imap_pass)

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)

    def digest_recipients(self) -> list[str]:
        return self.digest_to or ([self.smtp_user] if self.smtp_user else [])

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.resume_path.parent.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        e = dict(os.environ if env is None else env)

        def s(key: str, default: str = "") -> str:
            return (e.get(key) or default).strip()

        host = s("HOST", "127.0.0.1")
        port = parse_int(e.get("PORT"), 8000)
        web_base = s("WEB_BASE_URL", f"http://{host}:{port}").rstrip("/")

        # TARGET_LOCATIONS: unset -> sensible India/Remote defaults; explicit empty/all -> no filter.
        if "TARGET_LOCATIONS" in e:
            raw_loc = (e.get("TARGET_LOCATIONS") or "").strip()
            if raw_loc.lower() in ("", "all", "*", "any"):
                target_locations: list[str] = []
            else:
                target_locations = split_csv(raw_loc)
        else:
            target_locations = list(DEFAULT_TARGET_LOCATIONS)

        titles = split_csv(e.get("TARGET_TITLES"), DEFAULT_TARGET_TITLES) if s("TARGET_TITLES") else list(DEFAULT_TARGET_TITLES)
        excludes = split_csv(e.get("EXCLUDE_TITLES"), DEFAULT_EXCLUDE_TITLES) if s("EXCLUDE_TITLES") else list(DEFAULT_EXCLUDE_TITLES)

        mode = s("SENDING_MODE", "approve").lower()
        if mode not in VALID_SENDING_MODES:
            mode = "approve"

        gemini_model = s("GEMINI_MODEL", "gemini-3.5-flash-lite")
        gemini_fallbacks = [m for m in split_csv(e.get("GEMINI_FALLBACK_MODELS"), ["gemini-3.1-flash-lite", "gemini-flash-lite-latest"]) if m != gemini_model]

        smtp_port = parse_int(e.get("SMTP_PORT"), 587)
        smtp_ssl = parse_bool(e.get("SMTP_SSL"), smtp_port == 465)
        digest_to = split_csv(e.get("DIGEST_TO"), [])

        return cls(
            root=ROOT,
            data_dir=_path(e, "DATA_DIR", "data"),
            output_dir=_path(e, "OUTPUT_DIR", "output"),
            db_path=_path(e, "DB_PATH", "data/jobsearch.db"),
            resume_path=_path(e, "RESUME_PATH", "resume/base_resume.md"),
            host=host,
            port=port,
            web_base_url=web_base,
            user_name=s("USER_NAME"),
            user_email=s("USER_EMAIL"),
            user_phone=s("USER_PHONE"),
            user_location=s("USER_LOCATION"),
            user_linkedin=s("USER_LINKEDIN"),
            user_website=s("USER_WEBSITE"),
            target_titles=titles,
            exclude_titles=excludes,
            target_locations=target_locations,
            title_filter_enabled=parse_bool(e.get("TITLE_FILTER_ENABLED"), True),
            scan_include_funding=parse_bool(e.get("SCAN_INCLUDE_FUNDING"), True),
            funding_feeds=split_csv(e.get("FUNDING_FEEDS"), DEFAULT_FUNDING_FEEDS) if s("FUNDING_FEEDS") else list(DEFAULT_FUNDING_FEEDS),
            scan_timeout=parse_int(e.get("SCAN_TIMEOUT"), 25),
            scan_store_skipped=parse_bool(e.get("SCAN_STORE_SKIPPED"), False),
            scan_include_aggregators=parse_bool(e.get("SCAN_INCLUDE_AGGREGATORS"), True),
            aggregator_sources=list(dict.fromkeys(
                x.lower() for x in split_csv(e.get("AGGREGATOR_SOURCES"), DEFAULT_AGGREGATOR_SOURCES)
                if x.lower() in ("linkedin", "wellfound", "indeed")))
            if s("AGGREGATOR_SOURCES") else list(DEFAULT_AGGREGATOR_SOURCES),
            aggregator_keywords=split_csv(e.get("AGGREGATOR_KEYWORDS"), DEFAULT_AGGREGATOR_KEYWORDS)
            if s("AGGREGATOR_KEYWORDS") else list(DEFAULT_AGGREGATOR_KEYWORDS),
            aggregator_location=s("AGGREGATOR_LOCATION") or "India",
            aggregator_pages=max(1, min(5, parse_int(e.get("AGGREGATOR_PAGES"), 1))),
            aggregator_recent_days=max(1, min(60, parse_int(e.get("AGGREGATOR_RECENT_DAYS"), 14))),
            aggregator_max_jobs=max(1, min(100, parse_int(e.get("AGGREGATOR_MAX_JOBS"), 40))),
            aggregator_max_details=max(0, min(50, parse_int(e.get("AGGREGATOR_MAX_DETAILS"), 10))),
            aggregator_fetch_details=parse_bool(e.get("AGGREGATOR_FETCH_DETAILS"), True),
            aggregator_detail_budget_sec=max(5, min(300, parse_int(e.get("AGGREGATOR_DETAIL_BUDGET_SEC"), 45))),
            aggregator_user_agent=s("AGGREGATOR_USER_AGENT"),
            indeed_cookie=s("INDEED_COOKIE"),
            llm_providers=split_csv(e.get("LLM_PROVIDERS"), ["ollama", "gemini", "openrouter"]) if s("LLM_PROVIDERS") else ["ollama", "gemini", "openrouter"],
            ollama_enabled=parse_bool(e.get("OLLAMA_ENABLED"), True),
            ollama_url=s("OLLAMA_URL", "http://localhost:11434").rstrip("/"),
            ollama_model=s("OLLAMA_MODEL", "qwen2.5:7b"),
            ollama_timeout=parse_int(e.get("OLLAMA_TIMEOUT"), 180),
            gemini_api_key=s("GEMINI_API_KEY"),
            gemini_model=gemini_model,
            gemini_fallback_models=gemini_fallbacks,
            gemini_timeout=parse_int(e.get("GEMINI_TIMEOUT"), 90),
            openrouter_api_key=s("OPENROUTER_API_KEY"),
            openrouter_models=split_csv(e.get("OPENROUTER_MODELS"), DEFAULT_OPENROUTER_MODELS) if s("OPENROUTER_MODELS") else list(DEFAULT_OPENROUTER_MODELS),
            openrouter_timeout=parse_int(e.get("OPENROUTER_TIMEOUT"), 90),
            llm_max_tokens=parse_int(e.get("LLM_MAX_TOKENS"), 4096),
            sending_mode=mode,
            autopilot_daily_cap=max(0, parse_int(e.get("AUTOPILOT_DAILY_CAP"), 5)),
            autopilot_weekdays=_weekdays(e.get("AUTOPILOT_WEEKDAYS", "1,2,3,4,5")),
            hybrid_min_score=parse_int(e.get("HYBRID_MIN_SCORE"), 85),
            followup_days=_followup_days(e.get("FOLLOWUP_DAYS", "3,5,7")),
            smtp_host=s("SMTP_HOST"),
            smtp_port=smtp_port,
            smtp_user=s("SMTP_USER"),
            smtp_pass=s("SMTP_PASS"),
            smtp_from=s("SMTP_FROM") or s("SMTP_USER"),
            smtp_tls=parse_bool(e.get("SMTP_TLS"), True),
            smtp_ssl=smtp_ssl,
            digest_to=digest_to,
            digest_hour=parse_int(e.get("DIGEST_HOUR"), 8),
            digest_auto=parse_bool(e.get("DIGEST_AUTO"), False),
            imap_host=s("IMAP_HOST"),
            imap_port=parse_int(e.get("IMAP_PORT"), 993),
            imap_user=s("IMAP_USER") or s("SMTP_USER"),
            imap_pass=s("IMAP_PASS") or s("SMTP_PASS"),
            imap_folder=s("IMAP_FOLDER", "INBOX"),
            imap_ssl=parse_bool(e.get("IMAP_SSL"), True),
            telegram_bot_token=s("TELEGRAM_BOT_TOKEN"),
            telegram_chat_id=s("TELEGRAM_CHAT_ID"),
            hunter_api_key=s("HUNTER_API_KEY"),
            serper_api_key=s("SERPER_API_KEY"),
            max_contacts_per_job=max(1, parse_int(e.get("MAX_CONTACTS_PER_JOB"), 8)),
            enable_email_patterns=parse_bool(e.get("ENABLE_EMAIL_PATTERNS"), True),
            pattern_count=max(1, parse_int(e.get("PATTERN_COUNT"), 5)),
            resume_upload_path=s("RESUME_UPLOAD_PATH"),
            scheduler_enabled=parse_bool(e.get("SCHEDULER_ENABLED"), True),
            scheduler_interval_sec=max(10, parse_int(e.get("SCHEDULER_INTERVAL_SEC"), 60)),
        )


def get_settings() -> Settings:
    return Settings.from_env()
