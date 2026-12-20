"""Local web dashboard server (stdlib http.server) + JSON API."""

from __future__ import annotations

import importlib.util
import json
import mimetypes
import re
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import __version__, auto_apply, contacts as contacts_mod, db, mailer, pipeline, render, sources, tailorer
from .config import VALID_ATS, Settings, get_settings
from .llm_router import LLMRouter
from .util import domain_from_url, now_iso, sha256_text, slugify, today_str, truncate
from .resume_import import read_base_resume

WEB_DIR = Path(__file__).resolve().parents[1] / "web"
STATIC_FILES = {"app.js": "application/javascript; charset=utf-8", "styles.css": "text/css; charset=utf-8"}
_FILE_NAME_RE = re.compile(r"^(?:(?:resume|cover_letter|changes)_v\d+\.(?:md|html|pdf)|meta\.json)$")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _int_param(query: dict[str, list[str]], key: str, default: int, lo: int = 0, hi: int = 1000) -> int:
    try:
        raw = (query.get(key) or [str(default)])[0]
        return max(lo, min(hi, int(raw)))
    except (ValueError, TypeError):
        return default


def _str_param(query: dict[str, list[str]], key: str, default: str = "") -> str:
    return ((query.get(key) or [default])[0] or default).strip()


def integrations_status(settings: Settings) -> dict[str, Any]:
    base = read_base_resume(settings.resume_path)
    return {
        "smtp": settings.smtp_configured,
        "imap": settings.imap_configured,
        "telegram": settings.telegram_configured,
        "hunter": bool(settings.hunter_api_key),
        "serper": bool(settings.serper_api_key),
        "gemini": bool(settings.gemini_api_key),
        "openrouter": bool(settings.openrouter_api_key),
        "base_resume": bool(base.strip()),
        "base_resume_chars": len(base),
        "base_resume_sha256": sha256_text(base)[:16] if base else "",
        "base_resume_path": "resume/base_resume.md",
        "playwright": importlib.util.find_spec("playwright") is not None,
        "smtp_from": settings.smtp_from or settings.smtp_user,
        "digest_to": settings.digest_recipients(),
        "user_name": (tailorer.extract_profile(base).get("name") or settings.user_name),
        "web_base_url": settings.web_base_url,
        "resume_path": str(settings.resume_path),
        "output_dir": str(settings.output_dir),
        "db_path": str(settings.db_path),
    }


def settings_payload(conn: sqlite3.Connection, settings: Settings, state: "AppServer | None" = None,
                     refresh_providers: bool = False) -> dict[str, Any]:
    rt = mailer.get_runtime(conn, settings)
    providers = state.provider_status(refresh=refresh_providers) if state is not None else LLMRouter(settings).status()
    return {
        "sending_mode": rt["sending_mode"],
        "autopilot_daily_cap": rt["autopilot_daily_cap"],
        "autopilot_weekdays": sorted(settings.autopilot_weekdays),
        "autopilot_used_today": mailer._autopilot_count(conn, today_str()),
        "hybrid_min_score": settings.hybrid_min_score,
        "followup_days": settings.followup_days,
        "target_titles": settings.target_titles,
        "exclude_titles": settings.exclude_titles,
        "target_locations": settings.target_locations,
        "scheduler_enabled": settings.scheduler_enabled,
        "scheduler_interval_sec": settings.scheduler_interval_sec,
        "digest_auto": settings.digest_auto,
        "digest_hour": settings.digest_hour,
        "job_boards": {
            "enabled": bool(settings.scan_include_aggregators),
            "sources": list(settings.aggregator_sources),
            "keywords": list(settings.aggregator_keywords),
            "location": settings.aggregator_location,
            "pages": settings.aggregator_pages,
            "recent_days": settings.aggregator_recent_days,
            "max_jobs": settings.aggregator_max_jobs,
            "max_details": settings.aggregator_max_details,
            "fetch_details": settings.aggregator_fetch_details,
            "detail_budget_sec": settings.aggregator_detail_budget_sec,
            "indeed_cookie_configured": bool(settings.indeed_cookie),
            "custom_user_agent": bool(settings.aggregator_user_agent),
            "ats_included": True,
        },
        "providers": providers,
        "integrations": integrations_status(settings),
        "last_digest_date": db.get_meta(conn, "last_digest_date", ""),
        "last_digest_at": db.get_meta(conn, "last_digest_at", ""),
    }


def build_job_detail(conn: sqlite3.Connection, job_id: int, settings: Settings, version: int | None = None) -> dict[str, Any]:
    job = db.get_job(conn, job_id)
    if not job:
        raise ValueError(f"Job #{job_id} not found")
    score_info = pipeline.parse_score_reason(job)
    score_info.update({
        "verdict": score_info.get("verdict") or (pipeline._verdict_for(int(job["score"])) if job.get("score") is not None else ""),
        "provider": job.get("score_provider") or "",
        "matched_keywords": job.get("matched_keywords") or [],
        "missing_keywords": job.get("missing_keywords") or [],
    })
    contacts = db.list_contacts(conn, job_id)
    outreach = db.list_outreach(conn, job_id=job_id, limit=100)
    docs = tailorer.load_job_docs(job, settings, version=version)
    revisions = db.list_revisions(conn, job_id)
    company = db.get_company(conn, int(job["company_id"])) if job.get("company_id") else None
    domain = contacts_mod.resolve_domain(job, company, [])
    links = contacts_mod.search_links(job.get("company_name") or "", domain, job.get("title") or "")
    return {
        "job": job,
        "score_info": score_info,
        "contacts": contacts,
        "outreach": outreach,
        "docs": {
            "version": docs.get("version", 0), "versions": docs.get("versions", []),
            "resume": docs.get("resume", ""), "cover": docs.get("cover", ""), "changes": docs.get("changes", ""),
            "dir": docs.get("dir", ""), "files": docs.get("files") or {},
        },
        "revisions": revisions,
        "search_links": links,
        "contact_domain": domain,
        "company": company or {},
        "integrations": integrations_status(settings),
        "base_resume_ok": sha256_text(read_base_resume(settings.resume_path)) != "" if settings.resume_path.exists() else False,
    }


def overview_payload(conn: sqlite3.Connection, settings: Settings, state: "AppServer") -> dict[str, Any]:
    counts = db.status_counts(conn)
    rt = mailer.get_runtime(conn, settings)
    companies = db.list_companies(conn)
    last_scan = db.last_scan_run(conn)
    if last_scan:
        try:
            detail = json.loads(last_scan.get("detail") or "{}")
            last_scan["aggregators"] = detail.get("aggregators") or []
        except (TypeError, ValueError):
            last_scan["aggregators"] = []
    pending_apps = conn.execute("SELECT COUNT(*) AS n FROM outreach WHERE kind='application' AND status='pending'").fetchone()["n"]
    approved_apps = conn.execute("SELECT COUNT(*) AS n FROM outreach WHERE kind='application' AND status='approved'").fetchone()["n"]
    failed_apps = conn.execute("SELECT COUNT(*) AS n FROM outreach WHERE kind='application' AND status='failed'").fetchone()["n"]
    sent_apps = conn.execute("SELECT COUNT(*) AS n FROM outreach WHERE kind='application' AND status='sent'").fetchone()["n"]
    due_followups = conn.execute(
        "SELECT COUNT(*) AS n FROM outreach WHERE kind='followup' AND status IN ('pending','approved') AND scheduled_for IS NOT NULL AND date(scheduled_for) <= date(?)",
        (today_str(),),
    ).fetchone()["n"]
    return {
        "version": __version__,
        "today": today_str(),
        "now": now_iso(),
        "server_started_at": state.started_at,
        "counts": counts,
        "totals": {
            "jobs": sum(counts.values()),
            "open_jobs": counts.get("new", 0) + counts.get("shortlisted", 0) + counts.get("tailored", 0) + counts.get("approved", 0),
            "companies_total": len(companies), "companies_active": sum(1 for c in companies if c.get("active")),
            "companies_error": sum(1 for c in companies if c.get("last_scan_status") == "error"),
            "contacts": db.contact_summary(conn),
            "signals": int(conn.execute("SELECT COUNT(*) AS n FROM funding_signals").fetchone()["n"]),
            "pending_approvals": int(pending_apps), "approved_ready": int(approved_apps),
            "failed_apps": int(failed_apps), "sent_apps": int(sent_apps), "followups_due": int(due_followups),
        },
        "runtime": {
            "sending_mode": rt["sending_mode"], "autopilot_daily_cap": rt["autopilot_daily_cap"],
            "autopilot_used_today": mailer._autopilot_count(conn, today_str()),
        },
        "providers": state.provider_status(refresh=False),
        "integrations": integrations_status(settings),
        "sources": db.source_counts(conn),
        "job_boards": {
            "enabled": bool(settings.scan_include_aggregators),
            "sources": list(settings.aggregator_sources),
            "keywords": list(settings.aggregator_keywords),
            "location": settings.aggregator_location,
        },
        "last_scan": last_scan,
        "last_digest_date": db.get_meta(conn, "last_digest_date", ""),
        "last_digest_at": db.get_meta(conn, "last_digest_at", ""),
    }


# ---------------------------------------------------------------------------
# Server state / handler
# ---------------------------------------------------------------------------
class AppServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], handler: type[BaseHTTPRequestHandler], settings: Settings):
        super().__init__(address, handler)
        self.settings = settings
        self.started_at = now_iso()
        self._provider_cache: tuple[float, dict[str, Any] | None] = (0.0, None)
        self._provider_lock = threading.Lock()

    def provider_status(self, refresh: bool = False) -> dict[str, Any]:
        with self._provider_lock:
            ts, val = self._provider_cache
            if val is None or refresh or (time.time() - ts) > 15:
                try:
                    val = LLMRouter(self.settings).status(refresh=True)
                except Exception as exc:  # noqa: BLE001
                    val = {"order": [], "heuristic": True, "active": "heuristic", "error": str(exc)}
                self._provider_cache = (time.time(), val)
            return val

    def invalidate_provider_cache(self) -> None:
        with self._provider_lock:
            self._provider_cache = (0.0, None)


class Handler(BaseHTTPRequestHandler):
    server: AppServer
    protocol_version = "HTTP/1.1"

    # ---------- plumbing ----------
    def handle(self) -> None:  # noqa: D401 - suppress noise from clients closing keep-alive sockets
        try:
            super().handle()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def handle_one_request(self) -> None:
        try:
            super().handle_one_request()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            self.close_connection = True

    def log_message(self, fmt: str, *args: Any) -> None:  # quiet by default
        if getattr(self.server, "verbose", False):
            sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def _settings(self) -> Settings:
        return self.server.settings

    def _send(self, status: int, body: bytes, content_type: str, extra_headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def _json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _error(self, message: str, status: int = 400, extra: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"ok": False, "error": message}
        if extra:
            payload.update(extra)
        self._json(payload, status)

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        if length > 2_000_000:
            raise ValueError("Request body too large")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError(f"Invalid JSON body: {exc}") from exc
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _conn(self) -> sqlite3.Connection:
        return db.connect(self.server.settings.db_path)

    def _serve_file(self, path: Path, content_type: str, download: bool = False) -> None:
        if not path.exists() or not path.is_file():
            self._error("File not found", 404)
            return
        data = path.read_bytes()
        headers = {}
        if download:
            headers["Content-Disposition"] = f'attachment; filename="{path.name}"'
        self._send(200, data, content_type, headers)

    # ---------- GET ----------
    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = urllib.parse.parse_qs(parsed.query)
        try:
            if path == "/":
                self._serve_file(WEB_DIR / "index.html", "text/html; charset=utf-8")
                return
            if path == "/favicon.ico":
                self._send(204, b"", "image/x-icon")
                return
            if path.startswith("/static/"):
                name = path[len("/static/"):]
                if name in STATIC_FILES:
                    self._serve_file(WEB_DIR / name, STATIC_FILES[name])
                else:
                    self._error("Static file not found", 404)
                return
            if path == "/api/health":
                self._json({"ok": True, "version": __version__, "time": now_iso()})
                return
            if path == "/api/digest/preview":
                self._serve_file(self._settings().data_dir / "digest_preview.html", "text/html; charset=utf-8")
                return

            conn = self._conn()
            try:
                self._route_get(path, query, conn)
            finally:
                conn.close()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            # The browser navigated away or cancelled the request; nothing to report.
            return
        except ValueError as exc:
            self._error(str(exc), 400)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._error(f"Server error: {truncate(str(exc), 300)}", 500)

    def _route_get(self, path: str, query: dict[str, list[str]], conn: sqlite3.Connection) -> None:
        settings = self._settings()
        if path == "/api/overview":
            self._json(overview_payload(conn, settings, self.server))
            return
        if path == "/api/settings":
            self._json(settings_payload(conn, settings, self.server, refresh_providers=_str_param(query, "refresh") == "1"))
            return
        if path == "/api/jobs":
            res = db.list_jobs(
                conn, status=_str_param(query, "status", "all"), q=_str_param(query, "q"),
                company=_str_param(query, "company") or None, source=_str_param(query, "source", "all") or "all",
                sort=_str_param(query, "sort", "score"),
                limit=_int_param(query, "limit", 200, 1, 500), offset=_int_param(query, "offset", 0, 0, 100000),
            )
            self._json(res)
            return
        m = re.fullmatch(r"/api/jobs/(\d+)", path)
        if m:
            version = None
            if _str_param(query, "version"):
                try:
                    version = int(_str_param(query, "version"))
                except ValueError:
                    version = None
            self._json(build_job_detail(conn, int(m.group(1)), settings, version))
            return
        if path == "/api/outreach":
            rows = db.list_outreach(
                conn, kind=_str_param(query, "kind") or None, status=_str_param(query, "status", "all"),
                job_id=int(_str_param(query, "job_id")) if _str_param(query, "job_id").isdigit() else None,
                limit=_int_param(query, "limit", 200, 1, 500),
            )
            self._json({"outreach": rows})
            return
        if path == "/api/companies":
            self._json({"companies": db.list_companies(conn)})
            return
        if path == "/api/signals":
            self._json({"signals": db.list_signals(conn, limit=_int_param(query, "limit", 60, 1, 500))})
            return
        if path == "/api/activity":
            self._json({"activity": db.recent_activity(conn, limit=_int_param(query, "limit", 50, 1, 500))})
            return
        if path.startswith("/api/files/"):
            rest = path[len("/api/files/"):]
            parts = rest.split("/", 1)
            if len(parts) != 2 or not parts[0].isdigit() or not _FILE_NAME_RE.match(parts[1]):
                self._error("Invalid file request", 400)
                return
            job = db.get_job(conn, int(parts[0]))
            if not job or not job.get("tailored_dir"):
                self._error("No tailored files for this job", 404)
                return
            base = Path(job["tailored_dir"])
            if not base.is_absolute():
                base = settings.root / base
            target = (base / parts[1]).resolve()
            try:
                target.relative_to(base.resolve())
            except ValueError:
                self._error("Invalid file path", 400)
                return
            ctype = mimetypes.guess_type(parts[1])[0] or "application/octet-stream"
            if parts[1].endswith(".md"):
                ctype = "text/plain; charset=utf-8"
            self._serve_file(target, ctype, download=_str_param(query, "download") == "1")
            return
        self._error("Not found", 404)

    # ---------- POST ----------
    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        try:
            body = self._read_json()
            conn = self._conn()
            try:
                self._route_post(path, body, conn)
            finally:
                conn.close()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            return
        except ValueError as exc:
            self._error(str(exc), 400)
        except mailer.MailError as exc:
            self._error(str(exc), 400)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._error(f"Server error: {truncate(str(exc), 300)}", 500)

    def _route_post(self, path: str, body: dict[str, Any], conn: sqlite3.Connection) -> None:
        settings = self._settings()

        if path == "/api/scan":
            funding_only = bool(body.get("funding_only"))
            include_funding = body.get("include_funding")
            include_ats = bool(body.get("include_ats", True))
            include_aggregators = body.get("include_aggregators")
            if include_aggregators is not None:
                include_aggregators = bool(include_aggregators)
            raw_sources = body.get("sources", body.get("aggregator_sources"))
            agg_sources: list[str] | None = None
            if isinstance(raw_sources, str):
                agg_sources = [x.strip().lower() for x in raw_sources.split(",") if x.strip()]
            elif isinstance(raw_sources, (list, tuple)):
                agg_sources = [str(x).strip().lower() for x in raw_sources if str(x).strip()]
            if agg_sources is not None:
                bad = [x for x in agg_sources if x not in ("linkedin", "wellfound", "indeed")]
                if bad:
                    raise ValueError(f"Unknown job board(s): {', '.join(bad)}. Use linkedin, wellfound or indeed.")
                agg_sources = agg_sources or None
            stats = pipeline.scan(conn, settings, include_funding=include_funding, funding_only=funding_only,
                                  include_ats=include_ats, include_aggregators=include_aggregators,
                                  aggregator_sources=agg_sources)
            self.server.invalidate_provider_cache()
            self._json({"ok": True, "stats": stats, "overview": overview_payload(conn, settings, self.server)})
            return

        if path == "/api/digest":
            res = mailer.send_digest(conn, settings)
            self._json({"ok": True, "result": res, "preview_url": "/api/digest/preview", "overview": overview_payload(conn, settings, self.server)})
            return

        if path == "/api/check-replies":
            res = mailer.check_replies(conn, settings, router=LLMRouter(settings))
            self._json({"ok": bool(res.get("ok")), **res, "overview": overview_payload(conn, settings, self.server)})
            return

        if path == "/api/followups/run":
            results = mailer.process_due_followups(conn, settings)
            self._json({"ok": True, "results": results, "overview": overview_payload(conn, settings, self.server)})
            return

        if path == "/api/policy/apply":
            results = mailer.apply_policy_to_pending(conn, settings)
            self._json({"ok": True, "results": results, "overview": overview_payload(conn, settings, self.server)})
            return

        if path == "/api/settings":
            try:
                if "sending_mode" in body:
                    mailer.set_runtime(conn, sending_mode=body.get("sending_mode"))
                if "autopilot_daily_cap" in body:
                    mailer.set_runtime(conn, autopilot_daily_cap=int(body.get("autopilot_daily_cap")))
            except (TypeError, ValueError) as exc:
                raise ValueError(str(exc)) from exc
            policy_results = []
            if body.get("apply_policy", True):
                policy_results = mailer.apply_policy_to_pending(conn, settings)
            rt = mailer.get_runtime(conn, settings)
            db.log_activity(conn, "settings", f"Runtime settings updated: sending mode '{rt['sending_mode']}', autopilot cap {rt['autopilot_daily_cap']}/day.")
            self._json({"ok": True, "settings": settings_payload(conn, settings, self.server),
                        "policy_results": policy_results, "overview": overview_payload(conn, settings, self.server)})
            return

        m = re.fullmatch(r"/api/jobs/(\d+)/score", path)
        if m:
            job = pipeline.score_job(conn, int(m.group(1)), settings, force=bool(body.get("force", True)))
            self._json({"ok": True, "job": job, "detail": build_job_detail(conn, int(m.group(1)), settings),
                        "overview": overview_payload(conn, settings, self.server)})
            return

        m = re.fullmatch(r"/api/jobs/(\d+)/tailor", path)
        if m:
            res = pipeline.tailor_job(conn, int(m.group(1)), settings, feedback=(body.get("feedback") or "").strip() or None, source="web")
            self._json({"ok": True, "tailored": res["tailored"], "outreach_error": res.get("outreach_error", ""),
                        "score_error": res.get("score_error", ""),
                        "detail": build_job_detail(conn, int(m.group(1)), settings),
                        "overview": overview_payload(conn, settings, self.server)})
            return

        m = re.fullmatch(r"/api/jobs/(\d+)/revise", path)
        if m:
            feedback = (body.get("feedback") or "").strip()
            if not feedback:
                raise ValueError("Feedback is required to revise.")
            res = pipeline.revise_job(conn, int(m.group(1)), feedback, settings, source="web")
            self._json({"ok": True, "tailored": res["tailored"], "outreach_error": res.get("outreach_error", ""),
                        "detail": build_job_detail(conn, int(m.group(1)), settings),
                        "overview": overview_payload(conn, settings, self.server)})
            return

        m = re.fullmatch(r"/api/jobs/(\d+)/contacts", path)
        if m:
            res = pipeline.find_contacts_for_job(conn, int(m.group(1)), settings)
            self._json({"ok": True, "steps": res.get("steps", []), "errors": res.get("errors", []),
                        "detail": build_job_detail(conn, int(m.group(1)), settings),
                        "overview": overview_payload(conn, settings, self.server)})
            return

        m = re.fullmatch(r"/api/jobs/(\d+)/contacts/manual", path)
        if m:
            job_id = int(m.group(1))
            job = db.get_job(conn, job_id)
            if not job:
                raise ValueError(f"Job #{job_id} not found")
            name = (body.get("name") or "").strip()
            email = (body.get("email") or "").strip().lower()
            linkedin = (body.get("linkedin_url") or "").strip()
            if not (name or email):
                raise ValueError("Provide at least a name or an email.")
            if email and not contacts_mod.is_valid_email(email):
                raise ValueError("That email address doesn't look valid.")
            role = (body.get("role") or "").strip().lower()
            if role not in contacts_mod.ROLE_PRIORITY:
                role = contacts_mod.classify_role(body.get("title") or "")
            cid = db.add_manual_contact(
                conn, job_id, job.get("company_name") or "", name=name, title=(body.get("title") or "").strip(),
                role=role, email=email, email_source="manual" if email else "", email_confidence=1.0 if email else 0.0,
                linkedin_url=linkedin, phone=(body.get("phone") or "").strip(), notes="Added manually.",
                is_primary=bool(body.get("is_primary", False)),
            )
            db.log_activity(conn, "contacts", f"Manual contact added for job #{job_id}: {name or email}.", job_id)
            self._json({"ok": True, "contact_id": cid, "detail": build_job_detail(conn, job_id, settings),
                        "overview": overview_payload(conn, settings, self.server)})
            return

        m = re.fullmatch(r"/api/jobs/(\d+)/status", path)
        if m:
            job = pipeline.mark_job_status(conn, int(m.group(1)), str(body.get("status") or ""), settings)
            self._json({"ok": True, "job": job, "detail": build_job_detail(conn, int(m.group(1)), settings),
                        "overview": overview_payload(conn, settings, self.server)})
            return

        m = re.fullmatch(r"/api/jobs/(\d+)/applied", path)
        if m:
            res = pipeline.mark_job_applied(conn, int(m.group(1)), settings)
            self._json({"ok": True, "application": res, "detail": build_job_detail(conn, int(m.group(1)), settings),
                        "overview": overview_payload(conn, settings, self.server)})
            return

        m = re.fullmatch(r"/api/jobs/(\d+)/pdf", path)
        if m:
            job_id = int(m.group(1))
            job = db.get_job(conn, job_id)
            if not job:
                raise ValueError(f"Job #{job_id} not found")
            docs = tailorer.load_job_docs(job, settings)
            if not docs.get("version"):
                raise ValueError("Tailor the resume first, then export PDFs.")
            directory = Path(docs["dir"])
            if not directory.is_absolute():
                directory = settings.root / directory
            v = int(docs["version"])
            try:
                render.export_pdf(docs["resume"], directory / f"resume_v{v}.pdf", title=f"Resume — {job.get('title')}")
                render.export_pdf(docs["cover"], directory / f"cover_letter_v{v}.pdf", title=f"Cover Letter — {job.get('company_name')}")
            except Exception as exc:  # noqa: BLE001
                raise ValueError(str(exc)) from exc
            db.log_activity(conn, "pdf", f"Exported PDFs for v{v} of {job.get('company_name')} — {job.get('title')}.", job_id)
            self._json({"ok": True, "detail": build_job_detail(conn, job_id, settings)})
            return

        m = re.fullmatch(r"/api/jobs/(\d+)/autofill", path)
        if m:
            job_id = int(m.group(1))
            job = db.get_job(conn, job_id)
            if not job:
                raise ValueError(f"Job #{job_id} not found")
            if importlib.util.find_spec("playwright") is None:
                raise ValueError("Playwright is not installed. Run: pip install playwright && playwright install chromium")
            hold = max(30, min(1800, int(body.get("hold") or 300)))
            settings.ensure_dirs()
            log_path = settings.data_dir / f"autofill_job_{job_id}.log"
            log_file = open(log_path, "w", encoding="utf-8")
            cmd = [sys.executable, "-X", "utf8", str(settings.root / "run.py"), "autofill", str(job_id), "--hold", str(hold)]
            kwargs: dict[str, Any] = {"cwd": str(settings.root), "stdout": log_file, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL}
            if sys.platform == "win32":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.Popen(cmd, **kwargs)
            log_file.close()
            db.log_activity(conn, "autofill", f"Launched visible browser pre-fill for job #{job_id} (holds {hold}s for review; nothing is submitted automatically).", job_id)
            self._json({"ok": True, "pid": proc.pid, "hold": hold,
                        "message": f"A visible Chromium window is opening and will pre-fill the form. Review it and submit manually. It stays open for about {hold // 60} minutes. Log: data/autofill_job_{job_id}.log"})
            return

        m = re.fullmatch(r"/api/outreach/(\d+)/(approve|send|mark-sent|skip)", path)
        if m:
            oid, action = int(m.group(1)), m.group(2)
            o = db.get_outreach(conn, oid)
            if not o:
                raise ValueError(f"Outreach #{oid} not found")
            if action == "approve":
                updated = mailer.approve_outreach(conn, oid, settings)
            elif action == "send":
                updated = mailer.send_outreach(conn, oid, settings)
            elif action == "mark-sent":
                updated = mailer.mark_sent_manual(conn, oid, settings)
            else:
                updated = mailer.skip_outreach(conn, oid, str(body.get("reason") or ""))
            self._json({"ok": True, "outreach": updated, "detail": build_job_detail(conn, int(o["job_id"]), settings),
                        "overview": overview_payload(conn, settings, self.server)})
            return

        if path == "/api/companies":
            ats = (body.get("ats") or "").strip().lower()
            slug = (body.get("slug") or "").strip().strip("/")
            name = (body.get("name") or "").strip()
            domain = (body.get("domain") or "").strip().lower()
            careers_url = (body.get("careers_url") or "").strip()
            url = (body.get("url") or "").strip()
            steps: list[str] = []
            if url and not (ats and slug):
                found = sources.detect_ats(url)
                if not found:
                    steps.append("Checking careers page for ATS links…")
                    found = sources.discover_ats_from_page(url, timeout=15)
                if not found:
                    raise ValueError("Could not detect Greenhouse/Ashby/Lever/Workable/Recruitee from that URL. Add the ATS and board slug manually.")
                ats, slug = found
                steps.append(f"Detected {ats} board '{slug}'.")
                if not careers_url:
                    careers_url = url
            if ats not in VALID_ATS:
                raise ValueError(f"Unsupported ATS '{ats or '(blank)'}'. Use one of: {', '.join(VALID_ATS)}.")
            if not re.match(r"^[A-Za-z0-9_.-]{1,80}$", slug):
                raise ValueError("Board slug must be a short identifier like 'stripe' or 'acme-careers'.")
            if not name:
                name = slug.replace("-", " ").replace("_", " ").title()
            if not domain and url:
                d = domain_from_url(url)
                if d and not contacts_mod.is_blocked_email_domain(d):
                    domain = d
            if not careers_url:
                careers_url = sources.board_url(ats, slug)
            existing = conn.execute("SELECT id FROM companies WHERE ats = ? AND lower(slug) = lower(?)", (ats, slug)).fetchone()
            cid = db.add_company(conn, name=name, ats=ats, slug=slug, domain=domain, careers_url=careers_url,
                                 tier=(body.get("tier") or "").strip(), active=1, notes=(body.get("notes") or "").strip(),
                                 ignore_existing=False)
            if existing:
                name = db.get_company(conn, int(cid))["name"]  # type: ignore[index]
            db.log_activity(conn, "company", f"{'Updated' if existing else 'Added'} company {name} ({ats}:{slug}).")
            self._json({"ok": True, "company": db.get_company(conn, int(cid)), "existed": bool(existing), "steps": steps,
                        "overview": overview_payload(conn, settings, self.server)})
            return

        m = re.fullmatch(r"/api/companies/(\d+)", path)
        if m:
            cid = int(m.group(1))
            c = db.get_company(conn, cid)
            if not c:
                raise ValueError("Company not found")
            fields: dict[str, Any] = {}
            for key in ("name", "domain", "careers_url", "tier", "notes"):
                if key in body:
                    fields[key] = str(body.get(key) or "").strip()
            if "active" in body:
                fields["active"] = 1 if body.get("active") else 0
            db.update_company(conn, cid, **fields)
            db.log_activity(conn, "company", f"Updated company {fields.get('name') or c.get('name')}.")
            self._json({"ok": True, "company": db.get_company(conn, cid), "overview": overview_payload(conn, settings, self.server)})
            return

        if path == "/api/funding/check":
            feeds = [f for f in settings.funding_feeds if f]
            signals, errors = sources.collect_funding_signals(feeds, timeout=min(20, settings.scan_timeout))
            new = sum(1 for s in signals if db.upsert_signal(conn, s))
            db.log_activity(conn, "scan", f"Funding-only check: {new} new signal(s) of {len(signals)} matched item(s).")
            self._json({"ok": True, "new": new, "matched": len(signals), "errors": errors,
                        "overview": overview_payload(conn, settings, self.server)})
            return

        self._error("Not found", 404)

    # ---------- DELETE ----------
    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        try:
            m = re.fullmatch(r"/api/companies/(\d+)", path)
            if not m:
                self._error("Not found", 404)
                return
            conn = self._conn()
            try:
                cid = int(m.group(1))
                c = db.get_company(conn, cid)
                if not c:
                    raise ValueError("Company not found")
                db.delete_company(conn, cid)
                db.log_activity(conn, "company", f"Removed company {c['name']} ({c['ats']}:{c['slug']}).")
                self._json({"ok": True, "overview": overview_payload(conn, self._settings(), self.server)})
            finally:
                conn.close()
        except ValueError as exc:
            self._error(str(exc), 400)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._error(f"Server error: {truncate(str(exc), 300)}", 500)


# ---------------------------------------------------------------------------
# Scheduler thread + serve entry point
# ---------------------------------------------------------------------------
def _scheduler_loop(server: AppServer, stop_event: threading.Event) -> None:
    settings = server.settings
    interval = max(10, int(settings.scheduler_interval_sec))
    if stop_event.wait(min(5, interval)):
        return
    while not stop_event.is_set():
        try:
            conn = db.connect(settings.db_path)
            try:
                due = mailer.process_due_followups(conn, settings)
                if due:
                    server.verbose_log(f"Scheduler: processed {len(due)} due follow-up(s).")
                if settings.digest_auto and (settings.smtp_configured or settings.telegram_configured):
                    now = datetime.now()
                    today = now.strftime("%Y-%m-%d")
                    if now.hour >= settings.digest_hour and db.get_meta(conn, "last_digest_date", "") != today:
                        res = mailer.send_digest(conn, settings)
                        server.verbose_log(f"Scheduler: daily digest sent (email={res['email_sent']}, telegram={res['telegram_sent']}).")
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001
            server.verbose_log(f"Scheduler error: {truncate(str(exc), 200)}")
        if stop_event.wait(interval):
            break


def make_server(settings: Settings, host: str | None = None, port: int | None = None) -> AppServer:
    h = host or settings.host
    p = int(port if port is not None else settings.port)
    return AppServer((h, p), Handler, settings)


def serve(settings: Settings | None = None, host: str | None = None, port: int | None = None,
          verbose: bool = False) -> None:
    settings = settings or get_settings()
    settings.ensure_dirs()
    conn = db.init_db(settings)
    seeded = pipeline.seed_if_empty(conn)
    if seeded:
        db.log_activity(conn, "setup", f"Seeded {seeded} starter companies with public ATS boards.")
    counts = db.status_counts(conn)
    conn.close()
    server = make_server(settings, host, port)
    server.verbose = verbose  # type: ignore[attr-defined]
    server.verbose_log = lambda msg: print(f"[scheduler] {msg}", flush=True) if verbose else None  # type: ignore[attr-defined]
    stop_event = threading.Event()
    if settings.scheduler_enabled:
        t = threading.Thread(target=_scheduler_loop, args=(server, stop_event), daemon=True, name="jobsearchai-scheduler")
        t.start()
    url = f"http://{server.server_address[0]}:{server.server_address[1]}"
    info = server.provider_status(refresh=True)
    print("=" * 64)
    print("  JobSearchAI dashboard is running")
    print(f"  Open:      {url}")
    print(f"  Database:  {settings.db_path}")
    print(f"  Resume:    {settings.resume_path} ({'found' if settings.resume_path.exists() else 'MISSING - import one'})")
    print(f"  AI:        {LLMRouter.describe_status(info)}")
    print(f"  Scheduler: {'on' if settings.scheduler_enabled else 'off'} (follow-ups every {settings.scheduler_interval_sec}s; auto digest: {'on' if settings.digest_auto else 'off'})")
    print(f"  Pipeline:  {counts.get('new', 0)} new · {counts.get('tailored', 0)} tailored · {counts.get('approved', 0)} approved · {counts.get('sent', 0)} sent")
    print("  Press Ctrl+C to stop.")
    print("=" * 64, flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\nShutting down…")
    finally:
        stop_event.set()
        server.server_close()
