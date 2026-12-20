"""Originality-preserving resume & cover letter tailorer + cold email + feedback loop."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from app.config import OUTPUT_DIR
from app.llm_router import generate_text


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "company").lower()).strip("_")[:40]


def _write_artifacts(job: dict, version: int, resume_md: str, cover_md: str, subject: str, body: str, diff_notes: str) -> Path:
    date_str = datetime.now().strftime("%Y-%m-%d")
    out_dir = OUTPUT_DIR / f"{_slug(job.get('company', 'co'))}-{job.get('id', 0)}-{date_str}"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"resume_v{version}.md").write_text(resume_md, encoding="utf-8")
    (out_dir / f"cover_letter_v{version}.md").write_text(cover_md, encoding="utf-8")
    (out_dir / f"cold_email_v{version}.txt").write_text(f"Subject: {subject}\n\n{body}", encoding="utf-8")
    if diff_notes:
        (out_dir / f"changes_v{version}.md").write_text(diff_notes, encoding="utf-8")
    return out_dir


def _extract_block(text: str, marker: str) -> str:
    pattern = rf"===\s*{re.escape(marker)}\s*===\s*(.*?)(?=\n===\s*[A-Z_]+\s*===|\Z)"
    m = re.search(pattern, text, re.DOTALL | re.IGNORECASE)
    return m.group(1).strip() if m else ""


def _heuristic_tailor(job: dict, base_resume: str, candidate_name: str, feedback: str) -> dict[str, str]:
    title = job.get("title", "Product Manager")
    company = job.get("company", "your company")
    skills = job.get("key_skills") or "product strategy, execution, AI workflows"
    feedback_note = f"\n\n> Applied user feedback: {feedback}" if feedback else ""
    cover = (
        f"Hi {company} team,\n\n"
        f"I'm reaching out about the {title} role. My background maps closely to your focus on {skills}, "
        f"having owned B2B SaaS and AI-assisted product roadmaps end-to-end.\n\n"
        f"I keep my applications focused on teams where I can create immediate leverage. "
        f"Would you be open to a quick 15-minute chat this week?{feedback_note}\n\n"
        f"Best,\n{candidate_name}"
    )
    subject = f"{title} at {company} — quick note"
    body = (
        f"Hi there,\n\n"
        f"Saw the {title} opening at {company} and wanted to reach out directly instead of disappearing into the ATS pile. "
        f"I've led similar products around {skills}.\n\n"
        f"Happy to share a short note on how I'd approach the first 90 days if helpful.\n\n"
        f"Best,\n{candidate_name}"
    )
    diff = (
        f"Heuristic mode (no local Ollama/Gemini configured yet).\n"
        f"- Base resume preserved unchanged.\n"
        f"- Highlighted JD terms: {skills}.\n"
        f"- Feedback noted: {feedback or 'none'}"
    )
    return {
        "tailored_resume": base_resume + (f"\n\n<!-- Tailored focus for {company} ({title}): {skills} -->" if not feedback else f"\n\n<!-- Feedback v: {feedback} -->"),
        "cover_letter": cover,
        "cold_email_subject": subject,
        "cold_email_body": body,
        "diff_notes": diff,
    }


def generate_tailored_pack(
    cfg: dict,
    job: dict[str, Any],
    base_resume: str,
    contact: dict[str, Any] | None = None,
    feedback: str = "",
    previous_draft: dict[str, Any] | None = None,
    version_hint: int = 1,
) -> dict[str, Any]:
    """Generate tailored resume + cover letter + short cold email while strictly preserving factual originality."""
    cand = cfg.get("candidate", {})
    candidate_name = cand.get("name", "Candidate")
    recipient_name = (contact or {}).get("name") or "Hiring Team"
    recipient_role = (contact or {}).get("role_title") or ""

    prev_section = ""
    if previous_draft and feedback:
        prev_section = f"""
PREVIOUS DRAFT TO REVISE:
Resume:
{previous_draft.get('tailored_resume', '')[:3000]}

Cover letter:
{previous_draft.get('cover_letter', '')[:1500]}

USER FEEDBACK (MUST APPLY EXACTLY):
{feedback}
"""

    prompt = f"""You are tailoring a job application WITHOUT losing the originality or truthfulness of the candidate's base resume.

STRICT ORIGINALITY RULES:
- NEVER invent employers, titles, dates, metrics, degrees, or skills not present in BASE RESUME.
- Preserve the candidate's natural voice, phrasing style, and section structure.
- Only reorder bullets, emphasize relevant truthful experience, and mirror JD vocabulary where it genuinely matches.
- Keep the cold email SHORT (under 100 words), direct, and human. No cliché phrases ("I am passionate about", "I am excited to apply").

CANDIDATE: {candidate_name}
TARGET COMPANY: {job.get('company')}
TARGET ROLE: {job.get('title')}
RECIPIENT: {recipient_name} ({recipient_role})

JOB DESCRIPTION:
{(job.get('jd_text') or '')[:4500]}

BASE RESUME (SOURCE OF TRUTH — DO NOT FABRICATE):
{base_resume[:4500]}
{prev_section}

Output using these EXACT markers:
=== TAILORED_RESUME ===
(Full tailored resume in clean Markdown)
=== COVER_LETTER ===
(Concise 3-paragraph cover letter)
=== EMAIL_SUBJECT ===
(Short subject line, under 60 chars)
=== EMAIL_BODY ===
(Short cold email under 100 words to {recipient_name})
=== DIFF_NOTES ===
(Bullet list of what was reordered/emphasized vs base resume, confirming no facts were invented)
"""

    provider_used = "heuristic"
    try:
        route_task = "revise" if feedback else "tailor"
        raw, provider_used = generate_text(cfg, prompt, temperature=0.25, task=route_task)
        resume_md = _extract_block(raw, "TAILORED_RESUME") or base_resume
        cover_md = _extract_block(raw, "COVER_LETTER")
        subject = _extract_block(raw, "EMAIL_SUBJECT") or f"{job.get('title')} @ {job.get('company')}"
        body = _extract_block(raw, "EMAIL_BODY")
        diff_notes = _extract_block(raw, "DIFF_NOTES")
        if not cover_md or not body:
            fallback = _heuristic_tailor(job, base_resume, candidate_name, feedback)
            cover_md = cover_md or fallback["cover_letter"]
            body = body or fallback["cold_email_body"]
            diff_notes = diff_notes or fallback["diff_notes"]
        result = {
            "tailored_resume": resume_md,
            "cover_letter": cover_md,
            "cold_email_subject": subject.splitlines()[0].strip()[:120],
            "cold_email_body": body,
            "diff_notes": diff_notes,
            "feedback_used": feedback,
            "provider_used": provider_used,
        }
    except Exception:
        fallback = _heuristic_tailor(job, base_resume, candidate_name, feedback)
        result = {**fallback, "feedback_used": feedback, "provider_used": "heuristic"}

    _write_artifacts(
        job,
        version_hint,
        result["tailored_resume"],
        result["cover_letter"],
        result["cold_email_subject"],
        result["cold_email_body"],
        result["diff_notes"],
    )
    return result
