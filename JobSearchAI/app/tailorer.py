"""Originality-preserving resume & cover letter tailoring with feedback revisions and zero-token fallback.

Golden rule: resume/base_resume.md is NEVER modified here. Every generated version lives under
output/<company>-<id>-<date>/ as resume_vN.md, cover_letter_vN.md and changes_vN.md.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from . import db
from .config import Settings, get_settings
from .llm_router import LLMRouter
from .prefilter import JD_KEYWORDS, keyword_hits, normalize
from .render import render_document
from .resume_import import extract_profile, read_base_resume
from .util import now_iso, sha256_text, slugify, truncate

# ---------------------------------------------------------------------------
# Stopwords / keyword helpers
# ---------------------------------------------------------------------------
STOPWORDS = {
    "about", "above", "across", "after", "again", "against", "along", "also", "among", "and", "another",
    "any", "are", "around", "because", "been", "before", "being", "below", "between", "both", "but",
    "can", "could", "did", "does", "doing", "done", "down", "during", "each", "either", "else", "even",
    "ever", "every", "few", "for", "from", "further", "had", "has", "have", "having", "here", "hers",
    "herself", "him", "himself", "his", "how", "however", "into", "its", "itself", "just", "like",
    "make", "many", "may", "might", "more", "most", "much", "must", "myself", "near", "need", "needs",
    "never", "next", "none", "nor", "not", "now", "off", "often", "once", "only", "other", "our", "ours",
    "ourselves", "out", "over", "own", "per", "plus", "rather", "really", "same", "shall", "she",
    "should", "since", "some", "still", "such", "than", "that", "the", "their", "theirs", "them",
    "themselves", "then", "there", "these", "they", "this", "those", "though", "through", "thus", "too",
    "under", "until", "upon", "very", "via", "was", "well", "were", "what", "when", "where", "whether",
    "which", "while", "who", "whom", "whose", "why", "will", "with", "within", "without", "would",
    "your", "yours", "yourself", "yourselves", "you", "role", "team", "teams", "work", "working",
    "experience", "experienced", "years", "year", "strong", "ability", "skills", "skill", "including",
    "join", "help", "build", "building", "company", "companies", "job", "candidate", "candidates",
    "ideal", "preferred", "required", "requirements", "responsibilities", "qualifications", "plus",
    "etc", "new", "using", "use", "used", "ensure", "drive", "driving", "looking", "seeking", "want",
    "world", "class", "high", "highly", "great", "good", "best", "opportunity", "position", "apply",
    "applicants", "employment", "equal", "benefits", "salary", "range", "office", "remote", "hybrid",
    "time", "full", "part", "level", "levels", "senior", "staff", "principal", "associate", "lead",
    "leader", "leadership", "management", "manager", "director", "head", "product", "products",
    "someone", "thing", "things", "area", "areas", "lot", "everyone", "people", "person", "own",
    "owns", "end", "day", "days", "week", "month", "months", "least", "well", "way", "ways",
}


def _present(phrase: str, norm_text: str) -> bool:
    p = normalize(phrase)
    if not p:
        return False
    return (" " + p + " ") in (" " + norm_text + " ")


def jd_keywords(job: dict[str, Any], limit: int = 30) -> list[str]:
    """Known PM/AI keywords present in the JD, plus frequent meaningful JD terms (title terms first)."""
    title = job.get("title") or ""
    desc = job.get("description") or ""
    text = f"{title}\n{desc}"
    norm = normalize(text)
    found: list[str] = []
    # Known phrases in order of appearance / importance.
    for kw in JD_KEYWORDS:
        if _present(kw, norm) and kw not in found:
            found.append(kw)
    # Frequent tokens from the description.
    freq: dict[str, int] = {}
    for tok in re.findall(r"[a-zA-Z][a-zA-Z0-9+#.-]{3,}", desc):
        t = tok.strip(".-").lower()
        if len(t) < 4 or t in STOPWORDS or t.isdigit():
            continue
        if any(ch.isupper() for ch in tok[1:]) and len(tok) <= 6:  # acronyms like RAG, LLM, SQL
            pass
        freq[t] = freq.get(t, 0) + 1
    for tok, count in sorted(freq.items(), key=lambda kv: (-kv[1], kv[0])):
        if count >= 2 and tok not in found:
            found.append(tok)
        if len(found) >= limit + 8:
            break
    # Title words first.
    title_norm = normalize(title)
    title_terms = {w for w in re.findall(r"[a-z][a-z0-9+#.-]{2,}", title_norm) if w not in STOPWORDS and w not in {"manager", "senior", "staff", "principal", "group", "associate", "director", "head", "lead", "vp"}}
    ordered = sorted(
        enumerate(found),
        key=lambda pair: (0 if any(t in normalize(pair[1]).split() for t in title_terms) else 1, pair[0]),
    )
    return [k for _, k in ordered][:limit]


def matched_and_missing(resume_text: str, job: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    kws = jd_keywords(job)
    norm = normalize(resume_text)
    matched = [k for k in kws if _present(k, norm)]
    missing = [k for k in kws if k not in matched]
    return kws, matched, missing


# ---------------------------------------------------------------------------
# Heuristic scoring (zero tokens)
# ---------------------------------------------------------------------------
def heuristic_score(job: dict[str, Any], resume_text: str) -> dict[str, Any]:
    kws, matched, missing = matched_and_missing(resume_text, job)
    coverage = (len(matched) / len(kws)) if kws else 0.0
    title = job.get("title") or ""
    seniority = (job.get("seniority") or "").lower()
    seniority_bonus = {"leadership": 10, "principal": 8, "group": 8, "staff": 8, "senior": 5, "mid": 2}.get(seniority, 0)
    score = int(round(38 + coverage * 42 + seniority_bonus))
    # Extra weight for high-signal matches.
    for strong in ("agentic", "ai", "llm", "data platform", "roadmap", "0-1", "enterprise", "product strategy", "platform"):
        if strong in matched:
            score += 2
    score = max(15, min(96, score))
    if score >= 80:
        verdict = "strong_fit"
    elif score >= 62:
        verdict = "good_fit"
    elif score >= 45:
        verdict = "partial_fit"
    else:
        verdict = "weak_fit"
    reasons = [f"Zero-token keyword analysis: {len(matched)}/{len(kws)} JD keywords found in the resume ({int(coverage * 100)}%)"]
    if matched:
        reasons.append("Matched: " + ", ".join(matched[:10]))
    if seniority:
        reasons.append(f"Title pre-filter: '{title}' (seniority: {seniority})")
    if missing:
        reasons.append("Not evidenced in resume (do not invent): " + ", ".join(missing[:8]))
    return {
        "fit_score": score, "verdict": verdict, "reasons": reasons, "missing_keywords": missing[:12],
        "matched_keywords": matched[:15],
        "summary": f"{verdict.replace('_', ' ')} - {int(coverage * 100)}% JD keyword coverage (heuristic)",
    }


# ---------------------------------------------------------------------------
# Heuristic resume tailoring (ordering + truthful focus line only)
# ---------------------------------------------------------------------------
SUMMARY_HEADINGS = ("summary", "profile", "objective", "about me", "professional overview")
SKILL_HEADINGS = ("skill", "specializ", "specialis", "competenc", "expertise", "technical depth", "tech stack", "tools")
EXPERIENCE_HEADINGS = ("experience", "employment", "work history", "professional background", "career history")


def _is_bullet(line: str) -> bool:
    return bool(re.match(r"^\s*[-*+•]\s+", line))


def _bullet_body(line: str) -> str:
    return re.sub(r"^\s*[-*+•]\s+", "", line).strip()


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\*\*|__|`", "", text or "")).strip()


def _score_terms(text: str, terms: list[str], weights: dict[str, float] | None = None) -> float:
    norm = normalize(text)
    score = 0.0
    for term in terms:
        t = normalize(term)
        if not t:
            continue
        if _present(t, norm):
            score += (weights or {}).get(t, 1.0) * (1.0 + min(len(t.split()), 3) * 0.15)
    return score


def _parse_feedback(feedback: str) -> dict[str, Any]:
    fb = (feedback or "").strip()
    low = fb.lower()
    emphasis: list[str] = []
    removals: list[str] = []
    for m in re.finditer(r"(?:emphasi[sz]e|highlight|focus(?:ed)? on|prioriti[sz]e|more on|stress|play up|lean into|showcase)\s+([^.;\n]+)", low):
        chunk = re.split(r"\band\b|,|/|\bplus\b", m.group(1))
        for part in chunk:
            words = [w for w in re.findall(r"[a-z][a-z0-9+#.-]{2,}", part) if w not in STOPWORDS]
            if words:
                phrase = " ".join(words[:4]).strip()
                if phrase and phrase not in emphasis:
                    emphasis.append(phrase)
    for m in re.finditer(r"(?:remove|drop|delete|cut|omit|de-?emphasi[sz]e|take out)\s+([^.;\n]+)", low):
        chunk = re.split(r"\band\b|,|/", m.group(1))
        for part in chunk:
            words = [w for w in re.findall(r"[a-z][a-z0-9+#.-]{2,}", part) if w not in STOPWORDS]
            if words:
                phrase = " ".join(words[:4]).strip()
                if phrase and phrase not in removals:
                    removals.append(phrase)
    concise = bool(re.search(r"\b(short(?:er)?|concise|brief(?:er)?|trim|tighten|condense|one[- ]page|1[- ]page|less verbose|cut (?:it|the) down)\b", low))
    expand = bool(re.search(r"\b(longer|more detail(?:ed)?|expand|elaborate|add more detail)\b", low))
    mentions_cover = bool(re.search(r"\bcover(?:\s+letter)?\b", low))
    mentions_resume = bool(re.search(r"\b(resume|cv|bullets?|work experience|summary)\b", low))
    if mentions_cover and not mentions_resume:
        targets = {"cover"}
    elif mentions_resume and not mentions_cover:
        targets = {"resume"}
    else:
        targets = {"resume", "cover"}
    extra_terms = [w for w in re.findall(r"[a-z][a-z0-9+#.-]{3,}", low) if w not in STOPWORDS and w not in {
        "resume", "cover", "letter", "make", "change", "please", "feedback", "more", "less", "shorter",
        "longer", "this", "that", "version", "look", "feel", "sound", "write", "rewrite", "keep",
    }]
    return {"raw": fb, "emphasis": emphasis, "extra_terms": extra_terms[:12], "removals": removals,
            "concise": concise, "expand": expand, "targets": sorted(targets)}


def _reorder_skill_line(line: str, terms: list[str], weights: dict[str, float]) -> tuple[str, bool]:
    """Reorder the items after the first '|' on a skills line by JD relevance (first segment = label)."""
    if "|" not in line:
        return line, False
    lead = line[: len(line) - len(line.lstrip())]
    parts = [p.strip() for p in line.strip().split("|")]
    if len(parts) < 2:
        return line, False
    label, items = parts[0], parts[1:]
    scored = [(i, p, _score_terms(p, terms, weights)) for i, p in enumerate(items)]
    ordered = [p for _, p, _ in sorted(scored, key=lambda x: (-x[2], x[0]))]
    if ordered == items:
        return line, False
    return lead + " | ".join([label, *ordered]), True


def _focus_line(job: dict[str, Any], matched: list[str]) -> str:
    title = (job.get("title") or "this role").strip()
    company = (job.get("company_name") or "the company").strip()
    kws = matched[:6]
    if kws:
        return f"Role focus: {title} at {company} — strengths evidenced in my experience include {', '.join(kws)}."
    return f"Role focus: {title} at {company}."


def _process_resume_heuristic(resume_md: str, job: dict[str, Any], terms: list[str], weights: dict[str, float],
                              *, feedback: dict[str, Any] | None = None, add_focus: bool = True) -> tuple[str, list[str], dict[str, int]]:
    """Reorder bullets and skill items by relevance; optionally insert/refresh a truthful role-focus line."""
    fb = feedback or {"removals": [], "concise": False}
    removals = [r.lower() for r in fb.get("removals", [])]
    concise = bool(fb.get("concise"))
    lines = resume_md.replace("\r\n", "\n").split("\n")
    resume_norm = normalize(resume_md)
    out: list[str] = []
    section = ""
    changes: list[str] = []
    stats = {"bullets_reordered": 0, "skill_items_reordered": 0, "bullets_removed": 0, "bullets_trimmed": 0}
    focus_written = False

    def flush_bullets(buf: list[str]) -> None:
        nonlocal focus_written
        if not buf:
            return
        kept: list[tuple[int, str, float]] = []
        for idx, b in enumerate(buf):
            body = _bullet_body(b)
            if any(r and _present(r, normalize(body)) for r in removals):
                stats["bullets_removed"] += 1
                continue
            kept.append((idx, b, _score_terms(body, terms, weights)))
        ordered = sorted(kept, key=lambda x: (-x[2], x[0]))
        if [k[0] for k in ordered] != [k[0] for k in kept]:
            stats["bullets_reordered"] += 1
        result = [k[1] for k in ordered]
        if concise and len(result) > 4:
            stats["bullets_trimmed"] += len(result) - 4
            result = result[:4]
        out.extend(result)

    i = 0
    bullet_buf: list[str] = []
    in_skills = False
    in_experience = False

    def close_section() -> None:
        nonlocal bullet_buf, in_skills, in_experience
        flush_bullets(bullet_buf)
        bullet_buf = []

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## ") or stripped.startswith("# "):
            close_section()
            heading = stripped.lstrip("#").strip().lower()
            in_skills = any(k in heading for k in SKILL_HEADINGS)
            in_experience = any(k in heading for k in EXPERIENCE_HEADINGS)
            # If there is no summary section at all, add one before the experience section.
            if add_focus and not focus_written and in_experience and not any(h in resume_md.lower() for h in ("## executive summary", "## summary", "## professional summary", "## profile", "## objective")):
                kws_matched = [k for k in terms if _present(k, resume_norm)]
                out.extend(["## PROFESSIONAL SUMMARY", "", _focus_line(job, kws_matched), ""])
                focus_written = True
            section = heading
            out.append(line)
            continue

        if _is_bullet(line):
            bullet_buf.append(line)
            continue

        # A non-bullet line closes a pending bullet group.
        if bullet_buf:
            flush_bullets(bullet_buf)
            bullet_buf = []

        if in_skills and "|" in line:
            new_line, moved = _reorder_skill_line(line, terms, weights)
            if moved:
                stats["skill_items_reordered"] += 1
            out.append(new_line)
            continue

        # Summary sections: keep content, insert/replace the truthful role-focus line.
        if add_focus and any(h in section for h in SUMMARY_HEADINGS):
            if stripped.startswith("Role focus:"):
                if not focus_written:
                    kws_matched = [k for k in terms if _present(k, resume_norm)]
                    out.append(_focus_line(job, kws_matched))
                    focus_written = True
                continue
        out.append(line)

    close_section()

    if add_focus and not focus_written:
        # No summary section found: add a compact one right after the first heading block (before first ## section).
        focus = _focus_line(job, [k for k in terms if _present(k, resume_norm)])
        insert_at = next((idx for idx, ln in enumerate(out) if ln.strip().startswith("## ")), len(out))
        out[insert_at:insert_at] = ["## PROFESSIONAL SUMMARY", "", focus, ""]
        focus_written = True

    # Remove feedback-requested terms from itemised skills lines too.
    if removals:
        cleaned: list[str] = []
        for ln in out:
            if "|" in ln and not ln.strip().startswith("#"):
                parts = [p.strip() for p in ln.split("|")]
                kept_parts = [p for p in parts if not any(r and _present(r, normalize(p)) for r in removals)]
                if len(kept_parts) != len(parts):
                    stats["bullets_removed"] += len(parts) - len(kept_parts)
                    cleaned.append(" | ".join(kept_parts))
                    continue
            cleaned.append(ln)
        out = cleaned

    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
    return text, changes, stats


def _first_sentence(text: str, limit: int = 320) -> str:
    cleaned = _plain(text)
    if not cleaned:
        return ""
    m = re.search(r"(.+?[.!?])(?:\s|$)", cleaned)
    sent = m.group(1) if m else cleaned
    return truncate(sent, limit)


def heuristic_cover_letter(resume_md: str, job: dict[str, Any], profile: dict[str, str],
                           emphasis: list[str] | None = None, concise: bool = False) -> str:
    name = profile.get("name") or "Candidate"
    email = profile.get("email") or ""
    phone = profile.get("phone") or ""
    linkedin = profile.get("linkedin") or ""
    title = (job.get("title") or "the role").strip()
    company = (job.get("company_name") or "your company").strip()
    terms = jd_keywords(job) + list(emphasis or [])
    _, matched, _ = matched_and_missing(resume_md, job)
    matched = matched[:8]
    for e in emphasis or []:
        if e not in matched and _present(e, normalize(resume_md)):
            matched.insert(0, e)
    weights = {normalize(e): 2.5 for e in (emphasis or [])}

    # Bullets straight from the resume (relevance-ranked, verbatim after stripping markdown).
    bullets = []
    for ln in resume_md.splitlines():
        if _is_bullet(ln):
            body = _plain(_bullet_body(ln))
            if len(body) >= 35:
                bullets.append((_score_terms(body, terms, weights), body))
    bullets.sort(key=lambda x: -x[0])
    chosen = [b for _, b in bullets[: (2 if concise else 3)]]

    summary_sentence = ""
    lines = resume_md.splitlines()
    for idx, ln in enumerate(lines):
        if ln.strip().startswith("## ") and any(h in ln.lower() for h in SUMMARY_HEADINGS):
            for nxt in lines[idx + 1:]:
                if nxt.strip().startswith("## "):
                    break
                if nxt.strip() and not nxt.strip().startswith("Role focus:"):
                    summary_sentence = _first_sentence(nxt)
                    break
            break
    if not summary_sentence:
        summary_sentence = f"My background combines {', '.join(matched[:4]) or 'product leadership and delivery'}."

    contact_line = " | ".join(p for p in [email, phone, linkedin] if p)
    header = [name]
    if contact_line:
        header.append(contact_line)

    paras: list[str] = []
    paras.append(
        f"I am writing to apply for the {title} role at {company}. {summary_sentence}"
    )
    if chosen:
        intro = "A few highlights from my experience that align closely with this role:"
        bullet_md = "\n".join(f"- {b}" for b in chosen)
        paras.append(intro + "\n" + bullet_md)
    if matched:
        paras.append(
            f"My experience with {', '.join(matched[:5])} maps directly to what this role needs. "
            f"I would welcome the opportunity to discuss how I can contribute to {company}'s priorities."
        )
    else:
        paras.append(f"I would welcome the opportunity to discuss how I can contribute to {company}'s priorities.")
    if concise and len(paras) > 2:
        paras = paras[:2] + [f"I would welcome the opportunity to discuss how I can contribute to {company}'s priorities."]

    closing = "Sincerely,"
    signature = "\n".join(p for p in [name, email] if p)
    body_parts = [f"{header[0]}", *(header[1:]), "", datetime.now().strftime("%B %d, %Y"), "", "Hiring Team", company, "",
                  f"**Re: {title}**", "", "Dear Hiring Team,", ""]
    body_parts.append("\n\n".join(paras))
    body_parts.extend(["", closing, signature])
    return "\n".join(body_parts).strip() + "\n"


def heuristic_tailor(base_md: str, job: dict[str, Any], profile: dict[str, str], feedback: str = "") -> dict[str, Any]:
    """Zero-token tailoring. Only reorders existing content and adds a truthful role-focus line."""
    kws, matched, missing = matched_and_missing(base_md, job)
    terms = kws or jd_keywords(job)
    weights: dict[str, float] = {}
    fb = _parse_feedback(feedback)
    for e in fb["emphasis"] + fb["extra_terms"]:
        weights[normalize(e)] = 2.5 if e in fb["emphasis"] else 1.4
    resume, _, stats = _process_resume_heuristic(base_md, job, terms, weights, feedback=None, add_focus=True)
    cover = heuristic_cover_letter(resume, job, profile, emphasis=fb["emphasis"], concise=False)

    changes = [
        "Reordered experience bullets and skill items by relevance to this job description, keeping all facts and wording truthful.",
        "Added a truthful 'Role focus' summary line using only strengths already evidenced in the base resume.",
        "Generated a role-specific cover letter from the resume's own achievements (no new claims).",
    ]
    if stats["bullets_reordered"] or stats["skill_items_reordered"]:
        changes.append(f"Relevance ordering applied to {stats['bullets_reordered']} bullet group(s) and {stats['skill_items_reordered']} skills line(s).")
    gaps = [f"'{k}' appears in the JD but is not evidenced in the base resume - left out rather than invented." for k in missing[:10]]
    summary = "Heuristic tailoring: relevance reordering, truthful role-focus line and a cover letter built only from resume facts."
    return {
        "resume_markdown": resume, "cover_letter_markdown": cover, "changes": changes,
        "keywords_added": [], "gaps": gaps, "summary": summary,
        "_stats": stats, "_matched": matched, "_missing": missing, "_fb": fb,
    }


def heuristic_revise(prev_resume: str, prev_cover: str, feedback: str, base_md: str,
                     job: dict[str, Any], profile: dict[str, str]) -> dict[str, Any]:
    """Zero-token feedback application: emphasis/removal/concise directives + full re-ranking."""
    fb = _parse_feedback(feedback)
    kws, matched, missing = matched_and_missing(base_md, job)
    terms = kws or jd_keywords(job)
    weights: dict[str, float] = {}
    for e in fb["emphasis"]:
        weights[normalize(e)] = 3.0
    for e in fb["extra_terms"]:
        weights.setdefault(normalize(e), 1.4)
    targets = fb["targets"]
    changes: list[str] = []

    new_resume = prev_resume
    if "resume" in targets:
        new_resume, _, stats = _process_resume_heuristic(
            prev_resume, job, terms, weights, feedback=fb, add_focus=True,
        )
        if fb["emphasis"] or fb["extra_terms"]:
            changes.append("Boosted the relevance ranking of: " + ", ".join(fb["emphasis"] + fb["extra_terms"][:5]) + ".")
        if fb["removals"]:
            changes.append("Removed items mentioning: " + ", ".join(fb["removals"]) + f" ({stats['bullets_removed']} item(s) removed).")
        if fb["concise"]:
            changes.append(f"Tightened bullet groups to at most 4 bullets ({stats['bullets_trimmed']} bullet(s) trimmed).")
        if fb["expand"]:
            changes.append("Kept all bullets from the previous version (expand directive); no new claims invented in heuristic mode.")
        changes.append("Re-ranked bullets and skills by relevance with the updated emphasis.")

    new_cover = prev_cover
    if "cover" in targets:
        new_cover = heuristic_cover_letter(new_resume, job, profile, emphasis=fb["emphasis"] + fb["extra_terms"][:4], concise=fb["concise"])
        if fb["concise"]:
            changes.append("Shortened the cover letter to its two strongest evidence points plus closing.")
        elif fb["emphasis"] or fb["extra_terms"]:
            changes.append("Refreshed the cover letter to lead with the emphasised strengths (still only resume-backed facts).")
        else:
            changes.append("Regenerated the cover letter from the latest resume content.")

    if not changes:
        changes.append("No actionable keyword directives detected in the feedback in zero-token mode; regenerated version with same facts for review.")

    gaps = [f"'{k}' appears in the JD but is not evidenced in the base resume - left out rather than invented." for k in missing[:10]]
    return {
        "resume_markdown": new_resume, "cover_letter_markdown": new_cover, "changes": changes,
        "keywords_added": [], "gaps": gaps,
        "summary": f"Heuristic revision for feedback: {truncate(feedback, 140)}",
    }


# ---------------------------------------------------------------------------
# LLM prompts
# ---------------------------------------------------------------------------
TRUTH_RULES = """NON-NEGOTIABLE TRUTH & ORIGINALITY RULES:
1. The BASE RESUME is the only source of truth about the candidate. NEVER invent or exaggerate employers, job titles, employment dates, degrees, certifications, technologies, metrics, numbers, awards, or achievements.
2. Keep every employer, job title, employment date, degree and certification from the BASE RESUME. You may not drop employment history.
3. You MAY reorder bullets and skills, re-emphasize existing achievements, rewrite existing content for clarity and impact, and mirror job-description terminology ONLY where the BASE RESUME genuinely supports it (exact synonyms or clearly equivalent existing experience).
4. NEVER add a number, percentage, dollar figure, date range, team size, or scale that is not already in the BASE RESUME.
5. If the job description asks for something the BASE RESUME does not evidence, do NOT add it. List it under "gaps" instead.
6. Keep the candidate's name and contact details accurate. Keep Markdown formatting clean (# name heading, ## section headings, - bullets).
7. Output ONE valid JSON object and nothing else. No code fences, no commentary outside JSON."""

JSON_SCHEMA_HINT = """Return JSON with exactly these keys:
{
  "resume_markdown": "the complete tailored resume as Markdown (full document, ready to send)",
  "cover_letter_markdown": "the complete cover letter as Markdown, 150-220 words, addressed to the real company and role, using only facts from the resume",
  "changes": ["short specific change relative to the base (or previous version for revisions)", "..."],
  "keywords_added": ["JD keywords now reflected truthfully in the resume", "..."],
  "gaps": ["JD requirements not evidenced in the base resume and therefore NOT invented", "..."],
  "summary": "one sentence describing this version"
}"""


def _job_block(job: dict[str, Any], desc_limit: int = 7000) -> str:
    return (
        f"Job title: {job.get('title', '')}\n"
        f"Company: {job.get('company_name', '')}\n"
        f"Location: {job.get('location', '')}{' (remote)' if job.get('remote') else ''}\n"
        f"Source URL: {job.get('url') or job.get('apply_url') or ''}\n"
        f"Job description:\n{truncate(job.get('description') or '(no description provided)', desc_limit)}"
    )


def _profile_block(profile: dict[str, str]) -> str:
    return (
        f"Name: {profile.get('name', '')}\nEmail: {profile.get('email', '')}\n"
        f"Phone: {profile.get('phone', '')}\nLinkedIn: {profile.get('linkedin', '')}\n"
        f"Location: {profile.get('location', '')}"
    )


def build_tailor_messages(job: dict[str, Any], base_md: str, profile: dict[str, str],
                          feedback: str = "", previous: dict[str, str] | None = None) -> tuple[str, str]:
    base_trunc = truncate(base_md, 16000)
    if previous and previous.get("resume"):
        system = (
            "You are an elite executive resume writer and cover-letter specialist revising an already-tailored "
            "application. Apply the candidate's feedback faithfully while preserving 100% truthfulness.\n\n"
            + TRUTH_RULES + "\n8. For revisions: keep earlier improvements unless the feedback asks to change them; "
            "'changes' must describe what changed in THIS revision relative to the previous version.\n\n" + JSON_SCHEMA_HINT
        )
        user = (
            f"CANDIDATE PROFILE\n{_profile_block(profile)}\n\n"
            f"TARGET JOB\n{_job_block(job)}\n\n"
            f"BASE RESUME (source of truth - the only facts you may use)\n<<<BASE_RESUME\n{base_trunc}\nBASE_RESUME>>>\n\n"
            f"PREVIOUS TAILORED RESUME (v{previous.get('version', 1)})\n<<<PREV_RESUME\n{truncate(previous['resume'], 16000)}\nPREV_RESUME>>>\n\n"
            f"PREVIOUS COVER LETTER\n<<<PREV_COVER\n{truncate(previous.get('cover', ''), 6000)}\nPREV_COVER>>>\n\n"
            f"PREVIOUS CHANGES SUMMARY\n{truncate(previous.get('changes', ''), 2500)}\n\n"
            f"CANDIDATE FEEDBACK TO APPLY NOW\n<<<FEEDBACK\n{feedback.strip()}\nFEEDBACK>>>\n\n"
            "Produce the revised complete resume, revised complete cover letter, changes made in this revision, "
            "keywords newly emphasized, remaining gaps and a one-sentence summary. Respond with JSON only."
        )
        return system, user

    system = (
        "You are an elite executive resume writer, ATS optimizer and cover-letter specialist. "
        "You tailor a candidate's application to a specific job while preserving truthfulness and the "
        "candidate's original voice and achievements.\n\n" + TRUTH_RULES + "\n\n" + JSON_SCHEMA_HINT
    )
    extra = ""
    if feedback.strip():
        extra = f"\n\nADDITIONAL CANDIDATE INSTRUCTIONS FOR THIS VERSION\n{feedback.strip()}\n"
    user = (
        f"CANDIDATE PROFILE\n{_profile_block(profile)}\n\n"
        f"TARGET JOB\n{_job_block(job)}\n\n"
        f"BASE RESUME (source of truth - kept untouched; tailor from it)\n<<<BASE_RESUME\n{base_trunc}\nBASE_RESUME>>>\n"
        f"{extra}\n"
        "Tailor the resume for this exact role: mirror the job's most important keywords where the base resume "
        "genuinely supports them, lead with the most relevant achievements, reorder skills and bullets for "
        "relevance, and write a compelling specific cover letter (150-220 words). Keep it ATS-friendly and truthful. "
        "Respond with JSON only."
    )
    return system, user


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------
def _clean_md(text: Any) -> str:
    s = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*\n", "", s)
        s = re.sub(r"\n```\s*$", "", s).strip()
    return s + "\n" if s else ""


def _as_str_list(value: Any, limit: int = 25) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for v in value:
        s = _plain(str(v)) if not isinstance(v, str) else str(v).strip()
        if s:
            out.append(s[:500])
    return out[:limit]


_NUM_RE = re.compile(r"(?<![A-Za-z0-9])(\d[\d,]*(?:\.\d+)?%?\+?)")


def _numbers(text: str) -> set[str]:
    out: set[str] = set()
    for m in _NUM_RE.finditer(text or ""):
        tok = m.group(1).replace(",", "").rstrip(".")
        if tok:
            out.add(tok)
    return out


def audit_output(base_md: str, new_resume: str, job: dict[str, Any] | None = None,
                 profile: dict[str, str] | None = None) -> list[str]:
    """Deterministic truth/quality audit. Flags anything that deserves a human look."""
    flags: list[str] = []
    job = job or {}
    profile = profile or {}
    jd_nums = _numbers(job.get("description") or "")
    base_nums = _numbers(base_md)
    new_nums = _numbers(new_resume)
    suspicious: list[str] = []
    for tok in sorted(new_nums - base_nums):
        # Ignore trivial single digits 0/1/2 which are usually list/ordinal artifacts.
        if tok.rstrip("%+") in {"0", "1", "2"}:
            continue
        # A number that merely appears in the JD is still not a candidate fact: flag it too.
        suspicious.append(tok)
    if suspicious:
        in_jd = [t for t in suspicious if t in jd_nums]
        extra = f" (also appears in the JD: {', '.join(in_jd)})" if in_jd else ""
        flags.append(
            "Figures in tailored resume not found in base resume: " + ", ".join(suspicious[:15]) + extra +
            ". Verify each one is genuinely yours before sending."
        )
    email = profile.get("email") or ""
    if email and email.lower() not in new_resume.lower():
        flags.append(f"Base email '{email}' is missing from the tailored resume.")
    name = (profile.get("name") or "").strip()
    if name and _present(name, normalize(new_resume)) is False and normalize(name) not in normalize(new_resume):
        flags.append(f"Candidate name '{name}' was not found in the tailored resume.")
    base_words = len(re.findall(r"\S+", base_md))
    new_words = len(re.findall(r"\S+", new_resume))
    if base_words and new_words < base_words * 0.4:
        flags.append(f"Tailored resume is only {int(new_words / base_words * 100)}% of the base resume's length - check nothing important was dropped.")
    if not new_resume.lstrip().startswith("#"):
        flags.append("Tailored resume does not start with a Markdown heading (# Name).")
    return flags


def _write_changes_md(*, job: dict[str, Any], version: int, created_at: str, provider: str, model: str,
                      fallback: bool, base_path: str, base_sha: str, feedback: str, summary: str,
                      changes: list[str], keywords_added: list[str], gaps: list[str], flags: list[str],
                      stats_line: str, files: list[tuple[str, str]], previous_version: int | None) -> str:
    lines = [
        f"# Tailoring Changes — v{version}",
        "",
        f"- **Job:** {(job.get('title') or '').strip()} at {(job.get('company_name') or '').strip()} (job #{job.get('id')})",
        f"- **Generated:** {created_at}",
        f"- **AI provider:** `{provider}`" + (f" (model: `{model}`)" if model and model != provider else ""),
        f"- **Mode:** {'zero-token heuristic fallback' if fallback else 'LLM'}",
        f"- **Base resume:** `{base_path}` — **kept untouched** (sha256 `{base_sha[:16]}…`)",
        f"- **Version:** v{version}" + (f" (revises v{previous_version})" if previous_version else " (initial tailored version)"),
    ]
    if job.get("url"):
        lines.append(f"- **Job link:** {job.get('url')}")
    lines += ["", "## Feedback addressed" if previous_version else "## Candidate instructions", ""]
    lines.append(feedback.strip() if feedback and feedback.strip() else "None — initial tailoring.")

    lines += ["", "## Summary", "", summary.strip() or "—"]

    lines += ["", "## Changes", ""]
    if changes:
        lines += [f"- {c}" for c in changes]
    else:
        lines.append("- No specific change notes were returned by the provider; review the diff below.")

    if stats_line:
        lines += ["", "## Local diff stats", "", stats_line]

    lines += ["", "## Keywords added / emphasized", ""]
    if keywords_added:
        lines += [f"- {k}" for k in keywords_added]
    else:
        lines.append("- None explicitly added (see the role-focus line and reordered content).")

    lines += ["", "## Gaps — JD asks, resume does not evidence (NOT invented)", ""]
    if gaps:
        lines += [f"- {g}" for g in gaps[:20]]
    else:
        lines.append("- No major uncovered requirements detected.")

    lines += ["", "## Automated truth & quality audit", ""]
    if flags:
        lines += [f"- ⚠ {f}" for f in flags]
        lines.append("- Action: review the flagged items and edit the resume if needed before sending.")
    else:
        lines.append("- ✓ No new numbers or missing identity details detected automatically. Always do a final human read.")

    lines += ["", "## Files in this version", ""]
    lines += [f"- `{name}` — {desc}" for name, desc in files]
    lines += [
        "", "---", "",
        f"_The source of truth `{base_path}` was not modified. This folder contains an independent tailored copy._", "",
    ]
    return "\n".join(lines)


def output_dir_for(job: dict[str, Any], settings: Settings) -> Path:
    existing = (job.get("tailored_dir") or "").strip()
    if existing:
        p = Path(existing)
        if not p.is_absolute():
            p = settings.root / p
        if p.exists() or not job.get("latest_version"):
            return p
    date_part = datetime.now().strftime("%Y-%m-%d")
    return settings.output_dir / f"{slugify(job.get('company_name') or 'company', 32)}-{job.get('id')}-{date_part}"


def _list_versions(directory: Path) -> list[int]:
    versions: list[int] = []
    if directory.exists():
        for f in directory.glob("resume_v*.md"):
            m = re.match(r"resume_v(\d+)\.md$", f.name)
            if m:
                versions.append(int(m.group(1)))
    return sorted(set(versions))


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
    except OSError:
        return ""


def _update_meta_json(directory: Path, job: dict[str, Any], entry: dict[str, Any]) -> None:
    path = directory / "meta.json"
    meta: dict[str, Any] = {}
    if path.exists():
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            meta = {}
    meta.update({
        "job_id": job.get("id"), "company": job.get("company_name"), "title": job.get("title"),
        "job_url": job.get("url"), "base_resume": "resume/base_resume.md",
    })
    versions = [v for v in meta.get("versions", []) if isinstance(v, dict) and v.get("version") != entry.get("version")]
    versions.append(entry)
    versions.sort(key=lambda v: v.get("version", 0))
    meta["versions"] = versions
    path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")


def merge_profile(settings: Settings, resume_text: str) -> dict[str, str]:
    extracted = extract_profile(resume_text)
    return {
        "name": settings.user_name or extracted.get("name", ""),
        "email": settings.user_email or extracted.get("email", ""),
        "phone": settings.user_phone or extracted.get("phone", ""),
        "linkedin": settings.user_linkedin or extracted.get("linkedin", ""),
        "location": settings.user_location or extracted.get("location", ""),
        "website": settings.user_website or extracted.get("website", ""),
    }


def _keyword_line(old_text: str, new_text: str, job: dict[str, Any]) -> str:
    kws = jd_keywords(job)
    if not kws:
        return ""
    old_norm, new_norm = normalize(old_text), normalize(new_text)
    before = sum(1 for k in kws if _present(k, old_norm))
    after = sum(1 for k in kws if _present(k, new_norm))
    return (
        f"JD keyword coverage: {before}/{len(kws)} ({int(before / len(kws) * 100)}%) → "
        f"{after}/{len(kws)} ({int(after / len(kws) * 100)}%). "
        f"Resume length: {len(old_text.split())} → {len(new_text.split())} words."
    )


# ---------------------------------------------------------------------------
# Main entry point: tailor or revise a job's documents
# ---------------------------------------------------------------------------
def tailor_for_job(conn: sqlite3.Connection, job_id: int, settings: Settings | None = None, *,
                   feedback: str | None = None, source: str = "web", router: LLMRouter | None = None) -> dict[str, Any]:
    """Create the next tailored version for a job (v1 initial, v2+ when feedback is supplied)."""
    settings = settings or get_settings()
    settings.ensure_dirs()
    router = router or LLMRouter(settings)
    job = db.get_job(conn, job_id)
    if not job:
        raise ValueError(f"Job #{job_id} not found")
    base_md = read_base_resume(settings.resume_path)
    if not base_md.strip():
        raise RuntimeError(
            f"Base resume not found or empty at {settings.resume_path}. "
            "Import one with: python run.py import-resume Resume_Mine/<your_resume>.docx"
        )
    base_sha_before = sha256_text(base_md)
    feedback = (feedback or "").strip()

    directory = output_dir_for(job, settings)
    directory.mkdir(parents=True, exist_ok=True)
    existing_versions = _list_versions(directory)
    previous_version = max(existing_versions + [int(job.get("latest_version") or 0)]) if (existing_versions or int(job.get("latest_version") or 0)) else 0
    version = previous_version + 1

    previous: dict[str, str] | None = None
    if previous_version >= 1:
        prev_resume = _read_text(directory / f"resume_v{previous_version}.md")
        prev_cover = _read_text(directory / f"cover_letter_v{previous_version}.md")
        prev_changes = _read_text(directory / f"changes_v{previous_version}.md")
        if not prev_resume:
            raise RuntimeError(f"Previous version v{previous_version} is missing resume_v{previous_version}.md in {directory}")
        previous = {"version": str(previous_version), "resume": prev_resume, "cover": prev_cover, "changes": prev_changes}

    profile = merge_profile(settings, base_md)
    kws, matched, missing = matched_and_missing(base_md, job)

    # Heuristic fallback closure (zero tokens).
    def heuristic() -> dict[str, Any]:
        if previous is not None:
            return heuristic_revise(previous["resume"], previous["cover"], feedback, base_md, job, profile)
        return heuristic_tailor(base_md, job, profile, feedback)

    # On a revision with empty feedback, still allow re-tailoring; on v1 there is no previous.
    system, user = build_tailor_messages(job, base_md, profile, feedback=feedback, previous=previous)
    data, result = router.complete_json(
        system, user, heuristic=heuristic, temperature=0.25,
        max_tokens=max(int(settings.llm_max_tokens), 6144),
    )

    provider, model, fallback = result.provider, result.model, bool(result.fallback)
    if not isinstance(data, dict):
        data = heuristic()
        provider, model, fallback = "heuristic", "zero-token", True

    resume_md = _clean_md(data.get("resume_markdown"))
    cover_md = _clean_md(data.get("cover_letter_markdown"))
    # If an LLM response is missing either document, complete it from the truthful heuristic.
    if not resume_md.strip():
        fb = heuristic()
        resume_md = _clean_md(fb["resume_markdown"])
        if not fallback:
            fallback = False  # provider still produced part of the output; audit will note heuristic resume
        if not cover_md.strip():
            cover_md = _clean_md(fb["cover_letter_markdown"])
    if not cover_md.strip():
        # Generate cover from the (new) resume with the profile.
        cover_md = _clean_md(heuristic_cover_letter(resume_md, job, profile,
                                                    emphasis=_parse_feedback(feedback)["emphasis"],
                                                    concise=_parse_feedback(feedback)["concise"]))
    if len(_plain(cover_md)) < 60:
        cover_md = _clean_md(heuristic_cover_letter(resume_md, job, profile))

    changes = _as_str_list(data.get("changes"))
    keywords_added = _as_str_list(data.get("keywords_added"))
    gaps = _as_str_list(data.get("gaps"), limit=20)
    if not gaps and missing:
        gaps = [f"'{k}' appears in the JD but is not evidenced in the base resume - left out rather than invented." for k in missing[:10]]
    summary = _plain(str(data.get("summary") or "")) or (
        "Heuristic tailoring." if fallback else "AI-tailored resume and cover letter."
    )

    # Normalise trailing newlines.
    resume_md = resume_md.replace("\r\n", "\n").strip() + "\n"
    cover_md = cover_md.replace("\r\n", "\n").strip() + "\n"

    # Truth & quality audit + local diff stats.
    flags = audit_output(base_md, resume_md, job, profile)
    old_resume = previous["resume"] if previous else base_md
    stats_line = _keyword_line(old_resume, resume_md, job)
    old_lines = {ln.strip() for ln in old_resume.splitlines() if ln.strip()}
    new_lines = {ln.strip() for ln in resume_md.splitlines() if ln.strip()}
    stats_line += f" Lines added: {len(new_lines - old_lines)}, removed: {len(old_lines - new_lines)}."
    if previous and previous.get("cover"):
        stats_line += f" Cover letter: {len(previous['cover'].split())} → {len(cover_md.split())} words."
    else:
        stats_line += f" Cover letter: {len(cover_md.split())} words."

    created_at = now_iso()
    resume_path = directory / f"resume_v{version}.md"
    cover_path = directory / f"cover_letter_v{version}.md"
    changes_path = directory / f"changes_v{version}.md"
    resume_html_path = directory / f"resume_v{version}.html"
    cover_html_path = directory / f"cover_letter_v{version}.html"
    changes_html_path = directory / f"changes_v{version}.html"

    resume_path.write_text(resume_md, encoding="utf-8")
    cover_path.write_text(cover_md, encoding="utf-8")
    resume_html_path.write_text(render_document(resume_md, title=f"Resume v{version} — {profile.get('name', '')}", subtitle=f"{job.get('title', '')} · {job.get('company_name', '')}"), encoding="utf-8")
    cover_html_path.write_text(render_document(cover_md, title=f"Cover Letter v{version} — {job.get('company_name', '')}"), encoding="utf-8")

    files = [
        (f"resume_v{version}.md", "tailored resume (Markdown)"),
        (f"resume_v{version}.html", "print-ready resume preview"),
        (f"cover_letter_v{version}.md", "cover letter (Markdown)"),
        (f"cover_letter_v{version}.html", "print-ready cover letter preview"),
        (f"changes_v{version}.md", "this change log, gaps and audit"),
        (f"changes_v{version}.html", "preview of this change log"),
    ]
    changes_md = _write_changes_md(
        job=job, version=version, created_at=created_at, provider=provider, model=model, fallback=fallback,
        base_path="resume/base_resume.md", base_sha=base_sha_before, feedback=feedback, summary=summary,
        changes=changes, keywords_added=keywords_added, gaps=gaps, flags=flags, stats_line=stats_line,
        files=files, previous_version=previous_version or None,
    )
    changes_path.write_text(changes_md, encoding="utf-8")
    changes_html_path.write_text(render_document(changes_md, title=f"Changes v{version} — {job.get('company_name', '')}"), encoding="utf-8")

    _update_meta_json(directory, job, {
        "version": version, "created_at": created_at, "provider": provider, "model": model,
        "fallback": fallback, "feedback": feedback, "summary": summary, "changes": changes,
        "keywords_added": keywords_added, "gaps": gaps, "audit_flags": flags,
        "base_resume_sha256": base_sha_before,
        "files": [f"resume_v{version}.md", f"cover_letter_v{version}.md", f"changes_v{version}.md",
                  f"resume_v{version}.html", f"cover_letter_v{version}.html", f"changes_v{version}.html"],
    })

    # Verify the golden rule: base resume is untouched.
    base_sha_after = sha256_text(read_base_resume(settings.resume_path))
    if base_sha_after != base_sha_before:
        raise RuntimeError("Base resume changed during tailoring — aborting to protect your source of truth!")

    try:
        rel_dir = str(directory.resolve().relative_to(settings.root.resolve()))
    except ValueError:
        rel_dir = str(directory)

    db.update_job(conn, job_id, tailored_dir=rel_dir, latest_version=version)
    if (job.get("status") or "new") in ("new", "shortlisted"):
        db.update_job(conn, job_id, status="tailored")
    db.add_revision(conn, job_id, version, feedback, summary, source=source, provider=f"{provider}:{model}" if model else provider)
    db.log_activity(
        conn, "tailor",
        f"v{version} tailored for {job.get('company_name')} — {job.get('title')} ({provider}{': ' + model if model and model != provider else ''})",
        job_id,
    )

    return {
        "job_id": job_id, "version": version, "previous_version": previous_version or None,
        "dir": rel_dir, "abs_dir": str(directory),
        "files": {"resume": resume_path.name, "cover": cover_path.name, "changes": changes_path.name,
                  "resume_html": resume_html_path.name, "cover_html": cover_html_path.name, "changes_html": changes_html_path.name},
        "provider": provider, "model": model, "fallback": fallback, "error": result.error,
        "summary": summary, "changes": changes, "keywords_added": keywords_added, "gaps": gaps,
        "audit_flags": flags, "stats_line": stats_line, "created_at": created_at,
        "resume_markdown": resume_md, "cover_letter_markdown": cover_md, "changes_markdown": changes_md,
        "base_resume_sha256": base_sha_before,
    }


# ---------------------------------------------------------------------------
# Reading versions for UI / CLI / auto-apply
# ---------------------------------------------------------------------------
def list_version_files(job: dict[str, Any], settings: Settings) -> list[dict[str, Any]]:
    """Metadata for every version on disk for a job."""
    raw_dir = (job.get("tailored_dir") or "").strip()
    if not raw_dir:
        return []
    directory = Path(raw_dir)
    if not directory.is_absolute():
        directory = settings.root / directory
    if not directory.exists():
        return []
    out = []
    for v in _list_versions(directory):
        out.append({
            "version": v,
            "resume": f"resume_v{v}.md", "cover": f"cover_letter_v{v}.md", "changes": f"changes_v{v}.md",
            "resume_html": f"resume_v{v}.html", "cover_html": f"cover_letter_v{v}.html",
            "changes_html": f"changes_v{v}.html",
            "resume_pdf": f"resume_v{v}.pdf" if (directory / f"resume_v{v}.pdf").exists() else "",
            "cover_pdf": f"cover_letter_v{v}.pdf" if (directory / f"cover_letter_v{v}.pdf").exists() else "",
            "created_at": datetime.fromtimestamp((directory / f"resume_v{v}.md").stat().st_mtime).isoformat(timespec="seconds"),
        })
    return out


def load_job_docs(job: dict[str, Any], settings: Settings, version: int | None = None) -> dict[str, Any]:
    """Return latest (or requested) version docs + markdown/HTML for preview."""
    raw_dir = (job.get("tailored_dir") or "").strip()
    if not raw_dir:
        return {"version": 0, "versions": [], "resume": "", "cover": "", "changes": "", "dir": ""}
    directory = Path(raw_dir)
    if not directory.is_absolute():
        directory = settings.root / directory
    versions = list_version_files(job, settings)
    if not versions:
        return {"version": 0, "versions": [], "resume": "", "cover": "", "changes": "", "dir": raw_dir}
    nums = [v["version"] for v in versions]
    want = version if version in nums else max(nums)
    files = next(v for v in versions if v["version"] == want)
    return {
        "version": want, "versions": versions, "dir": raw_dir, "files": files,
        "resume": _read_text(directory / files["resume"]),
        "cover": _read_text(directory / files["cover"]),
        "changes": _read_text(directory / files["changes"]),
        "resume_html": _read_text(directory / files["resume_html"]) if files.get("resume_html") else "",
        "cover_html": _read_text(directory / files["cover_html"]) if files.get("cover_html") else "",
        "changes_html": _read_text(directory / files["changes_html"]) if files.get("changes_html") else "",
    }


def latest_resume_and_cover(job: dict[str, Any], settings: Settings) -> tuple[str, str, int]:
    docs = load_job_docs(job, settings)
    return docs.get("resume", ""), docs.get("cover", ""), int(docs.get("version") or 0)
