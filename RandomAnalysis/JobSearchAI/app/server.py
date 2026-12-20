"""Zero-dependency local HTTP server + JSON API serving the JobSearchAI dashboard."""

from __future__ import annotations

import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from app import auto_apply, contacts, db, emailer, llm_router, pipeline
from app.config import BASE_DIR, load_base_resume, load_companies, load_config, save_companies, save_config

STATIC_DIR = BASE_DIR / "static"


class JobSearchHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        print(f"[web] {self.address_string()} - {format % args}")

    def _send_json(self, data: Any, status: int = 200) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/status":
            cfg = load_config()
            return self._send_json(
                {
                    "stats": db.get_stats(),
                    "provider": llm_router.detect_active_provider(cfg),
                    "ollama_running": llm_router.ollama_available(cfg.get("ollama_base_url", "http://localhost:11434")),
                    "smtp_configured": emailer.smtp_configured(),
                    "sending_mode": cfg.get("sending_mode", "approve"),
                }
            )

        if path == "/api/jobs":
            role = qs.get("role", [""])[0]
            location = qs.get("location", [""])[0]
            min_score = int(qs.get("min_score", ["0"])[0] or 0)
            min_tc = float(qs.get("min_tc", ["0"])[0] or 0)
            max_days = int(qs.get("days", ["0"])[0] or 0)
            status = qs.get("status", [""])[0]
            return self._send_json(
                {
                    "jobs": db.list_jobs(
                        role_filter=role,
                        location_filter=location,
                        min_score=min_score,
                        min_tc_lpa=min_tc,
                        max_age_days=max_days,
                        status=status,
                    )
                }
            )

        if path.startswith("/api/jobs/"):
            try:
                job_id = int(path.split("/")[3])
            except Exception:
                return self._send_json({"error": "Invalid job id"}, 400)
            job = db.get_job(job_id)
            if not job:
                return self._send_json({"error": "Job not found"}, 404)
            return self._send_json(job)

        if path == "/api/signals":
            return self._send_json({"signals": db.list_funding_signals()})

        if path == "/api/outreach":
            items = db.list_outreach()
            for it in items:
                it["gmail_url"] = emailer.gmail_compose_url(it["to_email"], it["subject"], it["body"])
            return self._send_json({"outreach": items})

        if path == "/api/config":
            return self._send_json(
                {
                    "config": load_config(),
                    "companies": load_companies(),
                    "base_resume": load_base_resume(),
                }
            )

        # Static files
        rel = "index.html" if path == "/" else path.lstrip("/")
        file_path = (STATIC_DIR / rel).resolve()
        if not str(file_path).startswith(str(STATIC_DIR.resolve())) or not file_path.is_file():
            file_path = STATIC_DIR / "index.html"
        content = file_path.read_bytes()
        ctype, _ = mimetypes.guess_type(str(file_path))
        self.send_response(200)
        self.send_header("Content-Type", ctype or "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        body = self._read_json()

        try:
            if path == "/api/scan":
                max_co = body.get("max_companies")
                res = pipeline.run_scan(max_companies=int(max_co) if max_co else None)
                return self._send_json(res)

            if path == "/api/digest":
                return self._send_json(pipeline.send_daily_digest())

            if path == "/api/check-replies":
                return self._send_json(pipeline.process_email_feedback_replies())

            if path == "/api/permute-emails":
                emails = contacts.permute_emails(body.get("name", ""), body.get("domain", ""))
                return self._send_json({"emails": emails})

            if path == "/api/config":
                if "config" in body:
                    save_config(body["config"])
                if "companies" in body:
                    save_companies(body["companies"])
                if "base_resume" in body:
                    cfg = load_config()
                    rpath = BASE_DIR / cfg.get("candidate", {}).get("resume_path", "resume/base_resume.md")
                    rpath.parent.mkdir(parents=True, exist_ok=True)
                    rpath.write_text(body["base_resume"], encoding="utf-8")
                return self._send_json({"ok": True})

            if path.startswith("/api/jobs/") and path.endswith("/draft"):
                job_id = int(path.split("/")[3])
                res = pipeline.draft_for_job(job_id, feedback=body.get("feedback", ""), feedback_source="web_ui")
                return self._send_json(res)

            if path.startswith("/api/jobs/") and path.endswith("/contacts"):
                job_id = int(path.split("/")[3])
                job = db.get_job(job_id)
                if not job:
                    return self._send_json({"error": "Job not found"}, 404)
                if body.get("manual"):
                    cid = db.save_contact(
                        {
                            "job_id": job_id,
                            "company": job["company"],
                            "name": body.get("name", ""),
                            "role_title": body.get("role_title", ""),
                            "contact_type": body.get("contact_type", "hiring_manager"),
                            "email": body.get("email", ""),
                            "email_status": "manual",
                            "linkedin_url": body.get("linkedin_url", ""),
                            "source": "manual",
                        }
                    )
                    return self._send_json({"ok": True, "contact_id": cid})
                found = contacts.find_contacts_for_job(job)
                for c in found:
                    db.save_contact(c)
                return self._send_json({"ok": True, "contacts": found})

            if path.startswith("/api/jobs/") and path.endswith("/auto-apply"):
                job_id = int(path.split("/")[3])
                job = db.get_job(job_id)
                if not job:
                    return self._send_json({"error": "Job not found"}, 404)
                cfg = load_config()
                res = auto_apply.launch_prefill_session(job["url"], cfg.get("candidate", {}))
                return self._send_json(res)

            if path.startswith("/api/outreach/") and path.endswith("/send"):
                oid = int(path.split("/")[3])
                return self._send_json(pipeline.send_outreach_item(oid))

            if path.startswith("/api/outreach/") and path.endswith("/mark-sent"):
                oid = int(path.split("/")[3])
                db.mark_outreach_status(oid, "sent")
                return self._send_json({"ok": True})

            return self._send_json({"error": f"Unknown endpoint: {path}"}, 404)
        except Exception as e:
            return self._send_json({"error": str(e)}, 500)


def start_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    db.init_db()
    server = ThreadingHTTPServer((host, port), JobSearchHandler)
    print(f"JobSearchAI dashboard running at http://{host}:{port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.server_close()
