"""Orchestration: scan -> local prefilter -> AI score -> tailor -> contacts -> outreach policy."""

from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

from . import aggregators, contacts as contacts_mod
from . import db, mailer, prefilter, sources, tailorer
from .config import Settings, get_settings
from .llm_router import LLMRouter
from .resume_import import read_base_resume
from .util import now_iso, today_str, truncate


# ---------------------------------------------------------------------------
# Seed companies
# ---------------------------------------------------------------------------
def seed_if_empty(conn: sqlite3.Connection, *, force: bool = False) -> int:
    from .seeds import SEED_COMPANIES
    if not force:
        n = conn.execute("SELECT COUNT(*) AS n FROM companies").fetchone()["n"]
        if n:
            return 0
    return db.seed_companies(conn, SEED_COMPANIES)


# ---------------------------------------------------------------------------
# Scan: ATS boards + funding RSS
# ---------------------------------------------------------------------------
def scan(conn: sqlite3.Connection, settings: Settings | None = None, *, include_funding: bool | None = None,
         funding_only: bool = False, company_ids: list[int] | None = None,
         include_ats: bool = True, include_aggregators: bool | None = None,
         aggregator_sources: list[str] | None = None,
         progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    started = now_iso()
    stats: dict[str, Any] = {
        "started_at": started, "finished_at": "", "companies_total": 0, "companies_ok": 0,
        "companies_failed": 0, "new_jobs": 0, "updated_jobs": 0, "filtered_out": 0, "new_signals": 0,
        "errors": [], "per_company": [], "aggregators": [], "aggregators_ok": 0, "aggregators_failed": 0,
    }

    def say(msg: str) -> None:
        if progress:
            try:
                progress(msg)
            except Exception:  # noqa: BLE001
                pass

    # ---------- ATS boards ----------
    if not funding_only and include_ats:
        companies = db.list_companies(conn, active_only=True)
        if company_ids:
            wanted = set(company_ids)
            companies = [c for c in companies if int(c["id"]) in wanted]
        stats["companies_total"] = len(companies)
        results: dict[int, dict[str, Any]] = {}
        if companies:
            say(f"Fetching {len(companies)} ATS board(s)…")
            with ThreadPoolExecutor(max_workers=min(6, len(companies))) as pool:
                futures = {pool.submit(sources.fetch_ats_company, c, settings.scan_timeout): c for c in companies}
                for fut in as_completed(futures):
                    c = futures[fut]
                    try:
                        results[int(c["id"])] = {"ok": True, "data": fut.result()}
                    except Exception as exc:  # noqa: BLE001 - one failing board must not stop the scan
                        results[int(c["id"])] = {"ok": False, "error": truncate(str(exc), 400)}

        for c in companies:
            cid = int(c["id"])
            res = results.get(cid, {"ok": False, "error": "no result"})
            scan_at = now_iso()
            if not res["ok"]:
                stats["companies_failed"] += 1
                err = res["error"]
                stats["errors"].append({"company": c["name"], "error": err})
                stats["per_company"].append({"id": cid, "name": c["name"], "ok": False, "error": err,
                                             "fetched": 0, "new": 0, "updated": 0, "filtered_out": 0})
                db.update_company(conn, cid, last_scan_at=scan_at, last_scan_status="error",
                                  last_error=err, last_scan_new=0)
                continue
            data = res["data"]
            fetched = passed = new = updated = filtered = 0
            for raw_job in data.get("jobs") or []:
                fetched += 1
                verdict = prefilter.filter_job(raw_job, settings)
                if not verdict["passed"] and not settings.scan_store_skipped:
                    filtered += 1
                    continue
                job = {
                    **raw_job,
                    "company_id": cid,
                    "company_name": data.get("name") or c["name"],
                    "company_domain": c.get("domain") or "",
                    "source": data.get("ats") or c["ats"],
                    "prefilter_score": verdict["score"],
                    "prefilter_reason": verdict["reason"],
                    "matched_title": verdict["matched_title"],
                    "seniority": verdict["seniority"],
                    "status": "new" if verdict["passed"] else "skipped",
                }
                job["dedupe_hash"] = db.job_dedupe_hash(
                    job["source"], job["company_name"], job.get("external_id", ""),
                    job.get("apply_url") or job.get("url") or "", job.get("title", ""), job.get("location", ""),
                )
                job_id, created = db.upsert_job(conn, job)
                if created:
                    new += 1
                    db.log_activity(conn, "new_job", f"New role: {job['title']} at {job['company_name']} ({job.get('location') or 'location N/A'})", job_id)
                else:
                    updated += 1
                if verdict["passed"]:
                    passed += 1
                else:
                    filtered += 1
            stats["companies_ok"] += 1
            stats["new_jobs"] += new
            stats["updated_jobs"] += updated
            stats["filtered_out"] += filtered
            stats["per_company"].append({"id": cid, "name": c["name"], "ok": True, "error": "",
                                         "fetched": fetched, "new": new, "updated": updated, "filtered_out": filtered})
            db.update_company(conn, cid, last_scan_at=scan_at, last_scan_status="ok", last_scan_count=fetched,
                              last_scan_new=new, last_error="")
            say(f"{c['name']}: fetched {fetched}, kept {passed}, new {new}, updated {updated}")

    # ---------- Public job boards (LinkedIn / Wellfound / Indeed) ----------
    want_aggregators = settings.scan_include_aggregators if include_aggregators is None else bool(include_aggregators)
    if aggregator_sources is not None:
        wanted_sources = [str(x).strip().lower() for x in aggregator_sources if str(x).strip()]
    else:
        wanted_sources = list(settings.aggregator_sources or [])
    wanted_sources = [x for x in dict.fromkeys(wanted_sources) if x in aggregators.VALID_AGGREGATORS]
    if want_aggregators and not funding_only and wanted_sources:
        say(f"Searching {len(wanted_sources)} job board(s): {', '.join(aggregators.AGGREGATOR_LABELS.get(x, x) for x in wanted_sources)}…")
        for src in wanted_sources:
            name = aggregators.AGGREGATOR_LABELS.get(src, src)
            try:
                res = aggregators.collect_source(src, settings, progress=say)
            except Exception as exc:  # noqa: BLE001 - a site failure must never stop the scan
                res = {"source": src, "name": name, "ok": False, "jobs": [], "fetched": 0, "passed": 0,
                       "filtered_out": 0, "details_fetched": 0, "warnings": [],
                       "error": truncate(str(exc), 400)}
            row = {
                "source": src, "name": name, "ok": bool(res.get("ok")), "error": res.get("error") or "",
                "fetched": int(res.get("fetched") or 0), "passed": int(res.get("passed") or 0),
                "filtered_out": int(res.get("filtered_out") or 0),
                "details_fetched": int(res.get("details_fetched") or 0),
                "new": 0, "updated": 0, "warnings": list(res.get("warnings") or []),
            }
            if not res.get("ok"):
                stats["aggregators_failed"] += 1
                stats["errors"].append({"company": f"{name} job board", "source": src,
                                        "error": row["error"] or "scan failed"})
                stats["aggregators"].append(row)
                say(f"{name}: failed — {truncate(row['error'], 140)}")
                continue
            stats["aggregators_ok"] += 1
            for raw_job in res.get("jobs") or []:
                job = {**raw_job, "source": src, "company_id": None, "company_domain": ""}
                job["dedupe_hash"] = db.job_dedupe_hash(
                    src, job.get("company_name", ""), job.get("external_id", ""),
                    job.get("apply_url") or job.get("url") or "", job.get("title", ""), job.get("location", ""),
                )
                job_id, created = db.upsert_job(conn, job)
                if created:
                    row["new"] += 1
                    db.log_activity(conn, "new_job",
                                    f"New role ({name}): {job['title']} at {job['company_name']} "
                                    f"({job.get('location') or 'location N/A'})", job_id)
                else:
                    row["updated"] += 1
            stats["new_jobs"] += row["new"]
            stats["updated_jobs"] += row["updated"]
            stats["filtered_out"] += row["filtered_out"]
            stats["aggregators"].append(row)
            say(f"{name}: {row['fetched']} fetched, {row['passed']} passed pre-filter, "
                f"{row['new']} new, {row['updated']} refreshed")

    # ---------- Funding RSS signals ----------
    want_funding = settings.scan_include_funding if include_funding is None else include_funding
    if want_funding and settings.funding_feeds:
        say(f"Scanning {len(settings.funding_feeds)} funding feed(s)…")
        signals, errors = sources.collect_funding_signals(settings.funding_feeds, timeout=min(20, settings.scan_timeout))
        for s in signals:
            if db.upsert_signal(conn, s):
                stats["new_signals"] += 1
        for e in errors:
            stats["errors"].append({"company": e["feed"], "error": e["error"]})
        say(f"Funding signals: {stats['new_signals']} new of {len(signals)} matched item(s).")

    stats["finished_at"] = now_iso()
    db.add_scan_run(conn, stats)
    parts: list[str] = []
    if not funding_only and include_ats:
        parts.append(
            f"{stats['companies_ok']}/{stats['companies_total']} ATS board(s) ok"
            + (f", {stats['companies_failed']} failed" if stats["companies_failed"] else "")
        )
    agg_rows = stats.get("aggregators") or []
    if agg_rows:
        agg_txt = f"job boards {stats['aggregators_ok']}/{len(agg_rows)} ok"
        blocked = [r["name"] for r in agg_rows if not r["ok"]]
        if blocked:
            agg_txt += f" ({', '.join(blocked)} blocked/failed)"
        parts.append(agg_txt)
    if not parts:
        parts.append("no boards selected")
    summary = (
        "Scan complete in " + "; ".join(parts)
        + f": {stats['new_jobs']} new job(s), {stats['updated_jobs']} refreshed, "
        f"{stats['filtered_out']} pre-filtered out locally, {stats['new_signals']} new funding signal(s)."
    )
    stats["summary"] = summary
    db.log_activity(conn, "scan", summary)
    say(summary)
    return stats


# ---------------------------------------------------------------------------
# AI fit scoring
# ---------------------------------------------------------------------------
SCORE_SYSTEM = (
    "You are a strict, honest job-fit evaluator for a senior product manager. Compare the candidate's resume "
    "with the job description and return a realistic fit assessment. Do not inflate scores: 85+ means an "
    "exceptional, direct match on most must-have requirements; 70-84 strong fit with 1-2 gaps; 55-69 partial "
    "fit; below 55 weak fit. Base your judgement only on evidence in the resume. Output ONE valid JSON object "
    "with keys: fit_score (integer 0-100), verdict (one of strong_fit, good_fit, partial_fit, weak_fit), "
    "reasons (array of 3-5 concise evidence-based strings), matched_keywords (array), missing_keywords (array), "
    "summary (one short sentence). No code fences or extra text."
)


def _score_prompt(job: dict[str, Any], base_md: str) -> str:
    return (
        f"JOB\nTitle: {job.get('title', '')}\nCompany: {job.get('company_name', '')}\n"
        f"Location: {job.get('location', '')}\nDescription:\n{truncate(job.get('description') or '', 6500)}\n\n"
        f"CANDIDATE RESUME\n{truncate(base_md, 8000)}\n\n"
        "Evaluate the fit and respond with JSON only."
    )


def _verdict_for(score: int) -> str:
    if score >= 80:
        return "strong_fit"
    if score >= 62:
        return "good_fit"
    if score >= 45:
        return "partial_fit"
    return "weak_fit"


def parse_score_reason(job: dict[str, Any]) -> dict[str, Any]:
    raw = job.get("score_reason") or ""
    if not raw:
        return {"summary": "", "reasons": [], "verdict": ""}
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except (json.JSONDecodeError, TypeError):
        pass
    return {"summary": raw, "reasons": [], "verdict": ""}


def score_job(conn: sqlite3.Connection, job_id: int, settings: Settings | None = None, *,
              router: LLMRouter | None = None, force: bool = False) -> dict[str, Any]:
    settings = settings or get_settings()
    job = db.get_job(conn, job_id)
    if not job:
        raise ValueError(f"Job #{job_id} not found")
    if job.get("score") is not None and not force:
        return job
    base_md = read_base_resume(settings.resume_path)
    heuristic = lambda: prefilter_heuristic(job, base_md)  # noqa: E731
    if not base_md.strip():
        data = heuristic()
        provider = "heuristic:zero-token"
    else:
        router = router or LLMRouter(settings)
        data, result = router.complete_json(
            SCORE_SYSTEM, _score_prompt(job, base_md), heuristic=heuristic, temperature=0.1, max_tokens=900,
        )
        provider = result.provider if result.provider == "heuristic" else f"{result.provider}:{result.model}"
    # Normalise fields defensively.
    h = prefilter_heuristic(job, base_md)
    try:
        fit = int(round(float(data.get("fit_score"))))
    except (TypeError, ValueError):
        fit = h["fit_score"]
    fit = max(0, min(100, fit))
    verdict = str(data.get("verdict") or "").strip().lower()
    if verdict not in ("strong_fit", "good_fit", "partial_fit", "weak_fit"):
        verdict = _verdict_for(fit)
    reasons = tailorer._as_str_list(data.get("reasons"), limit=8) or h["reasons"]
    matched = tailorer._as_str_list(data.get("matched_keywords"), limit=20) or h["matched_keywords"]
    missing = tailorer._as_str_list(data.get("missing_keywords"), limit=20) or h["missing_keywords"]
    summary = tailorer._plain(str(data.get("summary") or "")) or h["summary"]
    payload = {"summary": summary, "reasons": reasons, "verdict": verdict}
    db.update_job(conn, job_id, score=fit, score_reason=json.dumps(payload, ensure_ascii=False),
                  score_provider=provider, matched_keywords=matched, missing_keywords=missing)
    db.log_activity(conn, "score", f"Fit scored {fit}/100 ({verdict.replace('_', ' ')}) for {job.get('company_name')} — {job.get('title')} via {provider}.", job_id)
    return db.get_job(conn, job_id)  # type: ignore[return-value]


def prefilter_heuristic(job: dict[str, Any], base_md: str) -> dict[str, Any]:
    return tailorer.heuristic_score(job, base_md)


# ---------------------------------------------------------------------------
# Contacts
# ---------------------------------------------------------------------------
def find_contacts_for_job(conn: sqlite3.Connection, job_id: int, settings: Settings | None = None, *,
                          timeout: float = 15) -> dict[str, Any]:
    settings = settings or get_settings()
    job = db.get_job(conn, job_id)
    if not job:
        raise ValueError(f"Job #{job_id} not found")
    company = db.get_company(conn, int(job["company_id"])) if job.get("company_id") else None
    result = contacts_mod.find_contacts(job, company, settings, timeout=timeout)
    saved = db.replace_contacts(conn, job_id, job.get("company_name") or "", result["contacts"])
    result["contacts"] = saved
    n = len(saved)
    with_email = sum(1 for c in saved if c.get("email"))
    db.log_activity(conn, "contacts", f"Contact waterfall for {job.get('company_name')} — {job.get('title')}: {n} contact(s), {with_email} with email.", job_id)
    return result


def ensure_contacts(conn: sqlite3.Connection, job_id: int, settings: Settings) -> list[dict[str, Any]]:
    existing = db.list_contacts(conn, job_id)
    if existing:
        return existing
    try:
        res = find_contacts_for_job(conn, job_id, settings)
        return res["contacts"]
    except Exception as exc:  # noqa: BLE001 - enrichment must never block tailoring
        db.log_activity(conn, "error", f"Contact lookup failed for job #{job_id}: {truncate(str(exc), 200)}", job_id)
        return []


# ---------------------------------------------------------------------------
# Tailor / revise
# ---------------------------------------------------------------------------
def tailor_job(conn: sqlite3.Connection, job_id: int, settings: Settings | None = None, *,
               feedback: str | None = None, source: str = "web", router: LLMRouter | None = None) -> dict[str, Any]:
    """Score (if needed) -> tailor/revise docs -> ensure contacts -> prepare/refresh outreach draft."""
    settings = settings or get_settings()
    router = router or LLMRouter(settings)
    job = db.get_job(conn, job_id)
    if not job:
        raise ValueError(f"Job #{job_id} not found")
    feedback = (feedback or "").strip()
    if feedback and not (job.get("tailored_dir") and int(job.get("latest_version") or 0) >= 1):
        # Feedback on an untailored job becomes an instruction for v1.
        pass

    # 1) Fit score first (skipped if already scored).
    score_error = ""
    try:
        job = score_job(conn, job_id, settings, router=router)
    except Exception as exc:  # noqa: BLE001 - scoring failure shouldn't block tailoring
        score_error = truncate(str(exc), 200)
        db.log_activity(conn, "error", f"Scoring failed for job #{job_id}: {score_error}", job_id)
        job = db.get_job(conn, job_id)  # type: ignore[assignment]

    # 2) Tailored documents.
    tailored = tailorer.tailor_for_job(conn, job_id, settings, feedback=feedback or None, source=source, router=router)

    # 3) Contacts (free waterfall; APIs only if configured).
    ensure_contacts(conn, job_id, settings)

    # 4) Application draft + sending policy.
    application = None
    outreach_error = ""
    try:
        application = mailer.prepare_application(conn, job_id, settings, refresh=True, router=router)
    except Exception as exc:  # noqa: BLE001
        outreach_error = truncate(str(exc), 300)
        db.log_activity(conn, "error", f"Outreach preparation failed for job #{job_id}: {outreach_error}", job_id)

    return {
        "job": db.get_job(conn, job_id), "tailored": tailored, "application": application,
        "score_error": score_error, "outreach_error": outreach_error,
    }


def revise_job(conn: sqlite3.Connection, job_id: int, feedback: str, settings: Settings | None = None, *,
               source: str = "web", router: LLMRouter | None = None) -> dict[str, Any]:
    feedback = (feedback or "").strip()
    if not feedback:
        raise ValueError("Feedback is required to revise documents.")
    return tailor_job(conn, job_id, settings, feedback=feedback, source=source, router=router)


# ---------------------------------------------------------------------------
# Job status management
# ---------------------------------------------------------------------------
def mark_job_status(conn: sqlite3.Connection, job_id: int, status: str, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    job = db.get_job(conn, job_id)
    if not job:
        raise ValueError(f"Job #{job_id} not found")
    status = (status or "").strip().lower()
    if status not in db.JOB_STATUSES:
        raise ValueError(f"Invalid status '{status}'. Valid: {', '.join(db.JOB_STATUSES)}")
    db.update_job(conn, job_id, status=status)
    if status in db.TERMINAL_STATUSES:
        mailer.cancel_followups(conn, job_id, f"Cancelled because job status changed to '{status}'.")
    db.log_activity(conn, "status", f"Job #{job_id} ({job.get('company_name')} — {job.get('title')}) marked '{status}'.", job_id)
    return db.get_job(conn, job_id)  # type: ignore[return-value]


def mark_job_applied(conn: sqlite3.Connection, job_id: int, settings: Settings | None = None) -> dict[str, Any]:
    """Mark an application as sent manually (Apply link clicked, no tracked email draft)."""
    settings = settings or get_settings()
    job = db.get_job(conn, job_id)
    if not job:
        raise ValueError(f"Job #{job_id} not found")
    existing = db.get_application(conn, job_id)
    if existing and existing["status"] == "sent":
        return existing
    if existing and existing["status"] in ("approved", "failed"):
        return mailer.mark_sent_manual(conn, int(existing["id"]), settings)
    now = now_iso()
    oid = db.create_outreach(
        conn, job_id=job_id, contact_id=None, kind="application", channel="manual", recipient="",
        subject=mailer.application_subject(job, tailorer.merge_profile(settings, read_base_resume(settings.resume_path))),
        body="", gmail_url="", status="sent", sent_at=now, scheduled_for=today_str(),
        notes="Marked as applied manually (applied via job link or another channel).",
    )
    if existing and existing["status"] == "pending":
        db.update_outreach(conn, int(existing["id"]), status="cancelled", notes=mailer._append_note(existing.get("notes") or "", "Superseded by manual application."))
    app_row = db.get_outreach(conn, oid)
    db.update_job(conn, job_id, status="sent")
    mailer.schedule_followups(conn, app_row, settings)  # type: ignore[arg-type]
    db.log_activity(conn, "sent", f"Application marked as applied manually for {job.get('company_name')} — {job.get('title')}; follow-ups scheduled.", job_id)
    return db.get_outreach(conn, oid)  # type: ignore[return-value]
