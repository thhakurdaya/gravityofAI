"""Core orchestration pipeline: ATS scan -> role pre-filter -> score -> contacts -> draft -> digest -> feedback."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from app import ats_scraper, contacts, db, emailer, llm_router, tailorer
from app.config import load_base_resume, load_companies, load_config


def _llm_score_job(cfg: dict, job: dict[str, Any], resume: str) -> tuple[dict[str, Any], str]:
    cand = cfg.get("candidate", {})
    prompt = f"""Score this job for the candidate. Return ONLY valid JSON.

CANDIDATE PROFILE:
{cand.get('profile', '')}
Target roles: {', '.join(cand.get('target_roles', []))}

RESUME (summary):
{resume[:2200]}

JOB:
Company: {job.get('company')}
Title: {job.get('title')}
Location: {job.get('location')}
JD:
{(job.get('jd_text') or '')[:2200]}

Output JSON object:
{{
  "score": 0,
  "key_skills": "comma-separated up to 6 skills",
  "reason": "one concise sentence why it fits or does not fit",
  "worth_applying": true
}}
"""
    raw, provider = llm_router.generate_text(cfg, prompt, temperature=0.1, task="score")
    start, end = raw.find("{"), raw.rfind("}") + 1
    if start == -1 or end <= start:
        raise ValueError("No JSON object in LLM response")
    parsed = json.loads(raw[start:end])
    score = int(parsed.get("score", 0))
    return (
        {
            "score": max(0, min(100, score)),
            "key_skills": str(parsed.get("key_skills", "")),
            "reason": str(parsed.get("reason", "")),
            "worth_applying": score >= int(cand.get("min_score", 60)),
        },
        provider,
    )


def run_scan(max_companies: int | None = None) -> dict[str, Any]:
    db.init_db()
    cfg = load_config()
    companies = load_companies()
    if max_companies:
        companies = companies[:max_companies]

    cand = cfg.get("candidate", {})
    target_roles = cand.get("target_roles", [])
    exclude_kw = cand.get("exclude_keywords", [])
    preferred_locs = cand.get("locations", [])
    min_score = int(cand.get("min_score", 60))
    max_to_score = int(cand.get("max_jobs_to_score_per_scan", 40))
    resume = load_base_resume(cfg)

    provider = llm_router.detect_active_provider(cfg)
    total_fetched = 0
    total_matched = 0
    new_saved = 0
    scored_count = 0
    errors: list[str] = []

    for co in companies:
        raw_jobs, err = ats_scraper.scrape_company(co)
        if err:
            errors.append(err)
            continue
        total_fetched += len(raw_jobs)
        role_hits = [
            j for j in raw_jobs
            if ats_scraper.matches_target_role(j, target_roles, exclude_kw)
            and ats_scraper.matches_location(j, preferred_locs)
        ]
        total_matched += len(role_hits)

        for job in role_hits:
            if scored_count < max_to_score and provider != "heuristic":
                try:
                    sc, _ = _llm_score_job(cfg, job, resume)
                    scored_count += 1
                except Exception:
                    sc = llm_router.heuristic_score_job(job, resume, target_roles)
            else:
                sc = llm_router.heuristic_score_job(job, resume, target_roles)

            job["score"] = sc["score"]
            job["key_skills"] = sc["key_skills"]
            job["match_reason"] = sc["reason"]
            job["worth_applying"] = sc["score"] >= min_score

            job_id, is_new = db.upsert_job(job)
            if is_new:
                new_saved += 1
                # Pull direct JD emails automatically for new strong matches (0 extra API cost)
                if job["worth_applying"]:
                    found = contacts.find_contacts_for_job({**job, "id": job_id})
                    for c in found[:3]:
                        db.save_contact(c)

    # Funding signals (Antijob hidden-job feed)
    signals_added = 0
    feeds = cfg.get("funding_feeds", [])
    if feeds:
        for sig in ats_scraper.fetch_funding_signals(feeds):
            if db.save_funding_signal(sig):
                signals_added += 1

    return {
        "companies_scanned": len(companies),
        "jobs_fetched": total_fetched,
        "role_matched": total_matched,
        "new_jobs_saved": new_saved,
        "funding_signals_added": signals_added,
        "provider": provider,
        "errors": errors[:10],
    }


def draft_for_job(job_id: int, feedback: str = "", feedback_source: str = "web_ui") -> dict[str, Any]:
    db.init_db()
    cfg = load_config()
    job = db.get_job(job_id)
    if not job:
        raise ValueError(f"Job #{job_id} not found")

    base_resume = load_base_resume(cfg)
    primary_contact = (job.get("contacts") or [None])[0]
    prev_draft = (job.get("drafts") or [None])[0]
    next_version = (int(prev_draft["version"]) + 1) if prev_draft else 1

    if feedback:
        db.add_feedback(job_id, feedback, source=feedback_source, applied=True)

    pack = tailorer.generate_tailored_pack(
        cfg=cfg,
        job=job,
        base_resume=base_resume,
        contact=primary_contact,
        feedback=feedback,
        previous_draft=prev_draft,
        version_hint=next_version,
    )
    version = db.save_draft({"job_id": job_id, **pack})
    db.update_job_status(job_id, "drafted")

    # Queue outreach if we have a target email
    if primary_contact and primary_contact.get("email"):
        mode = cfg.get("sending_mode", "approve")
        status = "queued_autopilot" if mode == "autopilot" else "pending_approval"
        db.enqueue_outreach(
            {
                "job_id": job_id,
                "contact_id": primary_contact.get("id"),
                "to_email": primary_contact["email"],
                "subject": pack["cold_email_subject"],
                "body": pack["cold_email_body"],
                "mode": mode,
                "stage": "initial",
                "status": status,
            }
        )

    return {"job_id": job_id, "version": version, **pack}


def send_daily_digest() -> dict[str, Any]:
    db.init_db()
    cfg = load_config()
    cand = cfg.get("candidate", {})
    top_n = int(cand.get("top_n", 15))
    min_score = int(cand.get("min_score", 60))
    jobs = db.list_jobs(min_score=min_score, limit=top_n)
    if not jobs:
        return {"ok": False, "message": "No matched jobs above min_score yet. Run a scan first."}

    date_str = datetime.now().strftime("%d %b %Y")
    subject, body = emailer.build_digest_email(jobs, date_str)
    to_email = cfg.get("digest", {}).get("to_email") or cand.get("email", "")
    sent, info = emailer.send_email(to_email, subject, body) if to_email else (False, "No recipient email set")

    tg_sent = False
    if cfg.get("telegram", {}).get("enabled"):
        tg_msg = f"<b>JobSearchAI — {date_str}</b>\n{len(jobs)} matched roles\n" + "\n".join(
            f"#{j['id']} [{j['score']}] {j['title']} @ {j['company']}" for j in jobs[:5]
        )
        tg_sent = emailer.send_telegram(tg_msg)

    return {"ok": sent, "info": info, "telegram_sent": tg_sent, "subject": subject, "preview": body[:1200]}


def process_email_feedback_replies() -> dict[str, Any]:
    db.init_db()
    replies = emailer.poll_feedback_replies()
    processed = []
    for r in replies:
        try:
            res = draft_for_job(r["job_id"], feedback=r["feedback_text"], feedback_source="email_reply")
            processed.append({"job_id": r["job_id"], "version": res["version"], "feedback": r["feedback_text"]})
        except Exception as e:
            processed.append({"job_id": r["job_id"], "error": str(e)})
    return {"found": len(replies), "processed": processed}


def send_outreach_item(outreach_id: int) -> dict[str, Any]:
    cfg = load_config()
    items = [o for o in db.list_outreach() if o["id"] == outreach_id]
    if not items:
        return {"ok": False, "message": "Outreach item not found"}
    item = items[0]
    ok, info = emailer.send_email(item["to_email"], item["subject"], item["body"])
    if ok:
        db.mark_outreach_status(outreach_id, "sent")
        db.update_job_status(item["job_id"], "contacted")
        # Create 3/5/7-day follow-up placeholders
        for stage, due_at in emailer.build_follow_up_schedule(cfg.get("follow_up_days", [3, 5, 7])):
            db.enqueue_outreach(
                {
                    "job_id": item["job_id"],
                    "contact_id": item.get("contact_id"),
                    "to_email": item["to_email"],
                    "subject": f"Re: {item['subject']}",
                    "body": f"Hi again — just bumping my note on the {item['job_title']} role at {item['company']} in case it got buried.\n\nBest,\n{cfg.get('candidate', {}).get('name', '')}",
                    "mode": item.get("mode", "approve"),
                    "stage": stage,
                    "status": "scheduled",
                    "scheduled_for": due_at,
                }
            )
    return {"ok": ok, "message": info, "gmail_url": emailer.gmail_compose_url(item["to_email"], item["subject"], item["body"])}
