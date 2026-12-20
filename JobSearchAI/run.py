#!/usr/bin/env python3
"""JobSearchAI command line interface.

Usage examples:
    python run.py serve
    python run.py scan
    python run.py digest
    python run.py check-replies
    python run.py list --status new
    python run.py tailor 12
    python run.py providers
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import importlib.util
import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

# Make Windows consoles behave when printing arrows / emoji / box characters.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import __version__, auto_apply, contacts as contacts_mod, db, mailer, pipeline, render, sources, tailorer  # noqa: E402
from app.config import VALID_ATS, VALID_SENDING_MODES, Settings, get_settings  # noqa: E402
from app.llm_router import LLMRouter  # noqa: E402
from app.resume_import import extract_profile, import_resume_file, read_base_resume  # noqa: E402
from app.util import domain_from_url, parse_int, today_str, truncate  # noqa: E402

LINE = "─" * 72


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _rule(title: str = "") -> None:
    if title:
        print(f"\n{title}\n{LINE}")
    else:
        print(LINE)


def _open(settings: Settings) -> sqlite3.Connection:
    settings.ensure_dirs()
    conn = db.init_db(settings)
    return conn


def _seed_if_empty(conn: sqlite3.Connection, settings: Settings) -> int:
    added = pipeline.seed_if_empty(conn)
    if added:
        db.log_activity(conn, "setup", f"Seeded {added} starter companies with public ATS boards.")
    return added


def _resolve_job_id(conn: sqlite3.Connection, value: str) -> int:
    """Accept a numeric job id or an unambiguous id prefix like '#12'."""
    raw = str(value or "").strip().lstrip("#")
    if not raw.isdigit():
        raise ValueError(f"'{value}' is not a numeric job id. Use `python run.py list` to see ids.")
    job_id = int(raw)
    if not db.get_job(conn, job_id):
        raise ValueError(f"Job #{job_id} not found. Use `python run.py list` to see current jobs.")
    return job_id


def _fmt_job_line(j: dict[str, Any]) -> str:
    score = j.get("score")
    score_s = f"{int(score):>3}" if score is not None else "  -"
    bits = [
        f"#{j['id']:<4}",
        f"[{score_s}]",
        f"{j.get('status', '?'):<11}",
        f"{(j.get('company_name') or '')[:20]:<20}",
        f"{(j.get('title') or '')[:62]:<62}",
        f"{(j.get('location') or '')[:28]}",
    ]
    return " ".join(bits).rstrip()


def _print_job_table(jobs: list[dict[str, Any]]) -> None:
    if not jobs:
        print("  (no jobs)")
        return
    for j in jobs:
        print(_fmt_job_line(j))


def _ask_yes(prompt: str, default: bool = False) -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        return default
    try:
        ans = input(f"{prompt} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return default
    if not ans:
        return default
    return ans in ("y", "yes")


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
def cmd_serve(args: argparse.Namespace) -> int:
    settings = get_settings()
    if args.no_scheduler:
        settings.scheduler_enabled = False
    if args.port:
        settings.port = args.port
        settings.web_base_url = f"http://{args.host or settings.host}:{settings.port}"
    if args.host:
        settings.host = args.host
    from app.server import serve

    serve(settings, host=args.host or None, port=args.port or None, verbose=args.verbose)
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = _open(settings)
    try:
        n = _seed_if_empty(conn, settings)
        counts = db.status_counts(conn)
        _rule("JobSearchAI workspace initialised")
        print(f"  Database : {settings.db_path}")
        print(f"  Output   : {settings.output_dir}")
        print(f"  Resume   : {settings.resume_path} ({'found' if settings.resume_path.exists() else 'MISSING — run: python run.py import-resume <file>'})")
        print(f"  Companies: {len(db.list_companies(conn))} ({n} newly seeded)")
        print(f"  Jobs     : {sum(counts.values())} total")
        _rule()
        return 0
    finally:
        conn.close()


def cmd_scan(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = _open(settings)
    try:
        _seed_if_empty(conn, settings)
        company_ids = [int(x) for x in (args.company or []) if str(x).isdigit()] or None

        def progress(msg: str) -> None:
            if not args.quiet:
                print(f"  · {msg}", flush=True)

        include_funding = False if (args.no_funding or args.aggregators_only) else None
        include_aggregators = False if args.no_aggregators else (True if args.aggregators_only else None)
        agg_sources = [str(x).strip().lower() for x in (args.source or []) if str(x).strip()] or None
        if agg_sources:
            bad = [x for x in agg_sources if x not in ("linkedin", "wellfound", "indeed")]
            if bad:
                print(f"  ! Unknown job board(s): {', '.join(bad)} (use linkedin, wellfound, indeed)", flush=True)
                return 2
        stats = pipeline.scan(
            conn, settings, include_funding=include_funding, funding_only=args.funding_only,
            company_ids=company_ids, include_ats=not args.aggregators_only,
            include_aggregators=include_aggregators, aggregator_sources=agg_sources, progress=progress,
        )
        _rule("Scan result")
        print(f"  {stats['summary']}")
        for row in stats.get("per_company", []):
            if row["ok"]:
                print(f"  ✓ {row['name']:<24} fetched {row['fetched']:>4} · new {row['new']:>3} · filtered out {row['filtered_out']:>4}")
            else:
                print(f"  ✗ {row['name']:<24} {truncate(row.get('error', ''), 110)}")
        for row in stats.get("aggregators", []):
            if row["ok"]:
                print(f"  ✓ {row['name']:<10} fetched {row['fetched']:>4} · new {row['new']:>3} · filtered out {row['filtered_out']:>4} · descriptions {row['details_fetched']}")
                for w in (row.get("warnings") or [])[:2]:
                    print(f"      ! {truncate(w, 130)}")
            else:
                print(f"  ✗ {row['name']:<10} {truncate(row.get('error', ''), 150)}")
        feed_errors = [e for e in stats.get("errors", []) if e.get("company") in settings.funding_feeds]
        if feed_errors:
            print(f"  ! {len(feed_errors)} funding feed(s) failed")
            for e in feed_errors[:5]:
                print(f"      - {truncate(e['company'], 60)}: {truncate(e['error'], 90)}")
        counts = db.status_counts(conn)
        _rule("Pipeline now")
        print("  " + " · ".join(f"{k}: {v}" for k, v in counts.items() if v) if any(counts.values()) else "  (no jobs yet)")
        if stats.get("new_jobs"):
            print("\n  New roles (top by pre-filter score):")
            fresh = db.list_jobs(conn, status="new", sort="score", limit=15)["jobs"]
            _print_job_table(fresh)
            print("\n  Next: python run.py score <JOB_ID>  →  python run.py tailor <JOB_ID>  →  python run.py serve")
        _rule()
        return 0
    finally:
        conn.close()


def cmd_digest(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = _open(settings)
    try:
        _seed_if_empty(conn, settings)
        res = mailer.send_digest(
            conn, settings, today=args.today or None,
            send_email=not args.no_email, send_telegram_msg=not args.no_telegram,
        )
        _rule("Digest")
        print(f"  Subject      : {res['subject']}")
        print(f"  Email        : {'sent to ' + ', '.join(res['recipients']) if res['email_sent'] else 'not sent — ' + (res.get('email_error') or 'disabled')}")
        print(f"  Telegram     : {'sent' if res['telegram_sent'] else ('not configured' if not settings.telegram_configured else 'failed — ' + res.get('telegram_error', ''))}")
        print(f"  Preview HTML : {res['preview_path']}  (also at /api/digest/preview when the server runs)")
        fu = res.get("followups_processed") or []
        print(f"  Follow-ups   : {len(fu)} due processed")
        for f in fu:
            print(f"      · day +{f.get('day')} · job #{f.get('job_id')} → {f.get('action')}{(' — ' + f['error']) if f.get('error') else ''}")
        print("\n  Reply to the digest email with  #JOB_ID your feedback  then run: python run.py check-replies")
        _rule()
        return 0
    finally:
        conn.close()


def cmd_check_replies(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = _open(settings)
    try:
        router = LLMRouter(settings)
        res = mailer.check_replies(conn, settings, router=router, limit=args.limit)
        _rule("IMAP replies")
        if not res.get("ok"):
            print(f"  ! {res.get('error') or 'IMAP check failed'}")
            _rule()
            return 1
        print(f"  Emails inspected : {res.get('emails', 0)}")
        print(f"  Feedback parsed  : {res.get('feedback_sent', 0)}")
        processed = res.get("processed") or []
        if not processed:
            print("  No new #JOB_ID feedback found.")
        for p in processed:
            if p.get("ok"):
                print(f"  ✓ job #{p.get('job_id')} → revised to v{p.get('version')} — {truncate(p.get('summary', ''), 90)}")
            else:
                print(f"  ✗ job #{p.get('job_id')} → {truncate(p.get('error', ''), 110)}")
        _rule()
        return 0
    finally:
        conn.close()


def cmd_followups(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = _open(settings)
    try:
        results = mailer.process_due_followups(conn, settings, today=args.today or None)
        _rule(f"Due follow-ups ({today_str()})")
        if not results:
            print("  Nothing is due today.")
        for r in results:
            print(f"  · +{r.get('day')}d · job #{r.get('job_id')} → {r.get('action')}{(' — ' + r['error']) if r.get('error') else ''}")
        _rule()
        return 0
    finally:
        conn.close()


def cmd_score(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = _open(settings)
    try:
        if args.all:
            status = args.status or "new,shortlisted"
            rows = db.list_jobs(conn, status=status, sort="score", limit=500)["jobs"]
            todo = [j for j in rows if args.force or j.get("score") is None]
            if not todo:
                print("Every job in that set is already scored (use --force to re-score).")
                return 0
            _rule(f"Scoring {len(todo)} job(s)")
            router = LLMRouter(settings)
            for i, j in enumerate(todo, 1):
                try:
                    job = pipeline.score_job(conn, int(j["id"]), settings, router=router, force=args.force)
                    print(f"  [{i}/{len(todo)}] #{job['id']} → {job['score']}/100 ({job.get('score_provider')})  {job['title'][:55]} @ {job['company_name']}")
                except Exception as exc:  # noqa: BLE001
                    print(f"  [{i}/{len(todo)}] #{j['id']} failed: {truncate(str(exc), 120)}")
            _rule()
            return 0
        if not args.job_id:
            raise ValueError("Provide a JOB_ID, or use --all to score every unscored job.")
        job_id = _resolve_job_id(conn, args.job_id)
        job = pipeline.score_job(conn, job_id, settings, force=args.force)
        _print_score(job)
        return 0
    finally:
        conn.close()


def _print_score(job: dict[str, Any]) -> None:
    info = pipeline.parse_score_reason(job)
    _rule(f"Fit score — {job['title']} @ {job['company_name']}")
    print(f"  Score      : {job.get('score')}/100  ({info.get('verdict') or pipeline._verdict_for(int(job.get('score') or 0))})")
    print(f"  Scored by  : {job.get('score_provider') or '—'}")
    if info.get("summary"):
        print(f"  Summary    : {info['summary']}")
    if info.get("reasons"):
        print("  Reasons    :")
        for r in info["reasons"]:
            print(f"      - {r}")
    matched = job.get("matched_keywords") or []
    missing = job.get("missing_keywords") or []
    if matched:
        print("  Matched    : " + ", ".join(matched[:14]))
    if missing:
        print("  Gaps       : " + ", ".join(missing[:14]))
    _rule()


def cmd_tailor(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = _open(settings)
    try:
        job_id = _resolve_job_id(conn, args.job_id)
        _rule(f"Tailoring job #{job_id}")
        res = pipeline.tailor_job(conn, job_id, settings, feedback=args.feedback or None, source="cli")
        t = res["tailored"]
        job = res["job"]
        print(f"  Version  : v{t.get('version')}  →  {t.get('dir')}")
        print(f"  Provider : {t.get('provider')}{(':' + t['model']) if t.get('model') and t.get('model') != t.get('provider') else ''}{'  (heuristic fallback)' if t.get('fallback') else ''}")
        if t.get("summary"):
            print(f"  Summary  : {t['summary']}")
        ver = t.get("version")
        files_dir = str(t.get("dir", ""))
        print(f"  Files    : {t.get('resume_path') or (files_dir + '/resume_v' + str(ver) + '.md')}")
        if t.get("gaps"):
            print("  Gaps left out (never invented): " + ", ".join(str(g) for g in t["gaps"][:10]))
        if res.get("score_error"):
            print(f"  ! Score error: {res['score_error']}")
        if res.get("outreach_error"):
            print(f"  ! Outreach draft error: {res['outreach_error']}")
        app = res.get("application")
        if app:
            print(f"  Application draft #{app['id']} → {app['status']} · to {app.get('recipient') or '(no recipient email yet)'}")
            if app["status"] == "approved" and app.get("gmail_url"):
                print("  Open in Gmail (pre-filled): " + app["gmail_url"][:200] + ("…" if len(app["gmail_url"]) > 200 else ""))
            elif app["status"] == "pending":
                print("  Waiting for approval (Approve mode). Use the dashboard or `python run.py serve`.")
        print(f"\n  Open the dashboard for previews: python run.py serve  →  http://{settings.host}:{settings.port}/#job-{job_id}")
        _rule()
        return 0
    finally:
        conn.close()


def cmd_contacts(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = _open(settings)
    try:
        job_id = _resolve_job_id(conn, args.job_id)
        _rule(f"Contact waterfall — job #{job_id}")
        res = pipeline.find_contacts_for_job(conn, job_id, settings)
        for step in res.get("steps") or []:
            print(f"  · {step}")
        for err in res.get("errors") or []:
            print(f"  ! {err}")
        contacts = res.get("contacts") or []
        print(f"\n  {len(contacts)} contact(s) saved:")
        for c in contacts:
            tag = "★" if c.get("is_primary") else " "
            guess = " (pattern guess — verify before sending; never auto-sent)" if c.get("email_source") == "pattern" else ""
            print(f"  {tag} {c.get('name') or '(no name)'} · {c.get('role')} · {c.get('title') or ''}")
            if c.get("email"):
                print(f"      ✉ {c['email']}  [{c.get('email_source')}]{guess}")
            if c.get("linkedin_url"):
                print(f"      in {c['linkedin_url']}")
            if c.get("notes"):
                print(f"      {truncate(c['notes'], 160)}")
        links = contacts_mod.search_links((res.get("job") or {}).get("company_name", ""), res.get("domain", ""), "") if res.get("job") else []
        if links:
            print("\n  Manual lookup links:")
            for l in links:
                print(f"      - {l['label']}: {l['url']}")
        _rule()
        return 0
    finally:
        conn.close()


def cmd_list(args: argparse.Namespace) -> int:
    conn = _open(get_settings())
    try:
        res = db.list_jobs(conn, status=args.status or "all", q=args.q or "", sort=args.sort, limit=max(1, args.limit), offset=0)
        _rule(f"Jobs ({len(res['jobs'])} of {res['total']}) — status={args.status or 'all'} sort={args.sort}")
        _print_job_table(res["jobs"])
        _rule()
        return 0
    finally:
        conn.close()


def cmd_show(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = _open(settings)
    try:
        job_id = _resolve_job_id(conn, args.job_id)
        job = db.get_job(conn, job_id)
        assert job is not None
        info = pipeline.parse_score_reason(job)
        docs = tailorer.load_job_docs(job, settings)
        _rule(f"Job #{job_id}")
        print(f"  {job['title']}  @  {job['company_name']}")
        print(f"  Location : {job.get('location') or '—'}{' (remote)' if job.get('remote') else ''}")
        print(f"  Status   : {job.get('status')}   Score: {job.get('score') if job.get('score') is not None else 'unscored'} ({job.get('score_provider') or '—'})")
        print(f"  Source   : {job.get('source')} · id {job.get('external_id') or '—'}")
        print(f"  Apply    : {job.get('apply_url') or job.get('url') or '—'}")
        print(f"  Prefilter: {job.get('prefilter_score')} — {job.get('prefilter_reason')}")
        if info.get("summary"):
            print(f"  Summary  : {info['summary']}")
        for r in info.get("reasons") or []:
            print(f"      - {r}")
        if job.get("matched_keywords"):
            print("  Matched  : " + ", ".join(job["matched_keywords"][:14]))
        if job.get("missing_keywords"):
            print("  Gaps     : " + ", ".join(job["missing_keywords"][:14]))
        print(f"\n  Documents: {('v' + str(docs['version']) + ' in ' + str(docs.get('dir'))) if docs.get('version') else 'not tailored yet'}")
        for v in docs.get("versions") or []:
            print(f"      v{v['version']} · {v.get('created_at') or ''} · {v.get('provider') or ''}{(':' + v['model']) if v.get('model') else ''}")
        contacts = db.list_contacts(conn, job_id)
        print(f"\n  Contacts : {len(contacts)}")
        for c in contacts:
            print(f"      {'★' if c.get('is_primary') else '·'} {c.get('name') or '—'} · {c.get('role')} · {c.get('email') or 'no email'} [{c.get('email_source') or '—'}]")
        outreach = db.list_outreach(conn, job_id=job_id, limit=50)
        print(f"\n  Outreach : {len(outreach)} draft(s)/message(s)")
        for o in outreach:
            when = o.get("sent_at") or o.get("scheduled_for") or ""
            print(f"      #{o['id']} {o['kind']:<11} {o['status']:<9} → {o.get('recipient') or '—':<32} {when}  {truncate(o.get('subject') or '', 50)}")
            if o.get("error"):
                print(f"          ! {o['error']}")
        if args.description:
            print("\n  Description:\n" + (job.get("description") or "(none)"))
        _rule()
        return 0
    finally:
        conn.close()


def cmd_add_company(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = _open(settings)
    try:
        ats = (args.ats or "").strip().lower()
        slug = (args.slug or "").strip().strip("/")
        url = (args.url or "").strip()
        name = (args.name or "").strip()
        domain = (args.domain or "").strip().lower()
        careers_url = (args.careers_url or "").strip()
        if url and not (ats and slug):
            found = sources.detect_ats(url) or sources.discover_ats_from_page(url, timeout=15)
            if not found:
                raise ValueError("Could not detect Greenhouse/Ashby/Lever/Workable/Recruitee from that URL. Pass --ats and --slug.")
            ats, slug = found
            print(f"  Detected {ats} board '{slug}'.")
            careers_url = careers_url or url
        if ats not in VALID_ATS:
            raise ValueError(f"Unsupported ATS '{ats or '(blank)'}'. Use one of: {', '.join(VALID_ATS)}")
        import re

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
        existed = conn.execute("SELECT id FROM companies WHERE ats = ? AND lower(slug) = lower(?)", (ats, slug)).fetchone()
        cid = db.add_company(conn, name=name, ats=ats, slug=slug, domain=domain, careers_url=careers_url,
                             tier=(args.tier or "").strip(), active=1, notes=(args.notes or "").strip(), ignore_existing=False)
        company = db.get_company(conn, int(cid)) if cid else None
        print(f"  {'Updated' if existed else 'Added'}  {company['name']}  ({company['ats']}:{company['slug']})  id={company['id']}")
        if not args.no_verify:
            print("  Verifying the board is publicly readable…")
            try:
                data = sources.fetch_ats_company(company, timeout=settings.scan_timeout)
                n = len(data.get("jobs") or [])
                from app import prefilter

                qualifying = sum(1 for j in data["jobs"] if prefilter.filter_job(j, settings)["passed"])
                print(f"  ✓ Board reachable: {n} open job(s), {qualifying} pass your local pre-filter right now.")
            except Exception as exc:  # noqa: BLE001
                print(f"  ! Board check failed: {truncate(str(exc), 200)}")
                print("    The company was saved anyway; fix the slug/ATS or pause it in the dashboard.")
        db.log_activity(conn, "company", f"{'Updated' if existed else 'Added'} company {company['name']} ({ats}:{slug}) via CLI.")
        print(f"  Run `python run.py scan --company {company['id']}` to fetch its jobs now.")
        return 0
    finally:
        conn.close()


def cmd_import_resume(args: argparse.Namespace) -> int:
    settings = get_settings()
    settings.ensure_dirs()
    src = Path(args.source).expanduser()
    if not src.is_absolute():
        src = (Path.cwd() / src) if (Path.cwd() / src).exists() else (ROOT / src)
    dest = Path(args.dest).expanduser() if args.dest else settings.resume_path
    if not dest.is_absolute():
        dest = ROOT / dest
    info = import_resume_file(src, dest, backup=True)
    md = Path(info["dest"]).read_text(encoding="utf-8")
    profile = extract_profile(md)
    _rule("Resume imported")
    print(f"  Source : {src}")
    print(f"  Base   : {info['dest']}  ({info['chars']} chars)")
    if info.get("backup"):
        print(f"  Backup : {info['backup']}")
    print(f"  Profile: {profile.get('name') or '—'} · {profile.get('email') or '—'} · {profile.get('phone') or '—'} · {profile.get('location') or '—'}")
    if profile.get("linkedin"):
        print(f"           {profile['linkedin']}")
    print("\n  The original file is untouched. Tailored versions are written to output/<company>-<id>-<date>/ and never modify base_resume.md.")
    _rule()
    return 0


def cmd_pdf(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = _open(settings)
    try:
        job_id = _resolve_job_id(conn, args.job_id)
        job = db.get_job(conn, job_id)
        assert job is not None
        docs = tailorer.load_job_docs(job, settings, version=args.version)
        if not docs.get("version"):
            raise ValueError("This job has no tailored documents yet. Run: python run.py tailor %d" % job_id)
        directory = Path(docs["dir"])
        if not directory.is_absolute():
            directory = settings.root / directory
        v = int(docs["version"])
        out_resume = directory / f"resume_v{v}.pdf"
        out_cover = directory / f"cover_letter_v{v}.pdf"
        render.export_pdf(docs["resume"], out_resume, title=f"Resume — {job.get('title')}")
        render.export_pdf(docs["cover"], out_cover, title=f"Cover Letter — {job.get('company_name')}")
        db.log_activity(conn, "pdf", f"Exported PDFs for v{v} via CLI.", job_id)
        print(f"  ✓ Resume PDF : {out_resume}")
        print(f"  ✓ Cover PDF  : {out_cover}")
        return 0
    finally:
        conn.close()


def cmd_autofill(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = _open(settings)
    try:
        job_id = _resolve_job_id(conn, args.job_id)
        job = db.get_job(conn, job_id)
        assert job is not None
        print(f"Launching a visible Chromium window for: {job['title']} @ {job['company_name']}")
        print("It will pre-fill known fields and STOP. It never clicks submit — review and submit manually.")
        res = auto_apply.prefill_application(
            job_id, settings, keep_open_seconds=max(0, args.hold), pause_on_enter=not args.hold,
            headless=args.headless,
        )
        _rule("Pre-fill summary")
        print(f"  URL     : {res['url']}")
        print(f"  Filled  : {', '.join(res.get('filled') or []) or '(no fields recognised — fill manually)'}")
        for n in res.get("notes") or []:
            print(f"  Note    : {n}")
        print("  Submitted: no (this tool never submits application forms).")
        _rule()
        db.log_activity(conn, "autofill", f"Auto-fill pre-fill completed for job #{job_id} ({len(res.get('filled') or [])} field(s)); nothing submitted.", job_id)
        return 0
    finally:
        conn.close()


def cmd_providers(args: argparse.Namespace) -> int:
    settings = get_settings()
    router = LLMRouter(settings)
    info = router.status(refresh=True)
    _rule(f"AI provider chain — {__version__}")
    print(f"  Active first choice : {info.get('active')}")
    print(f"  Order               : {' → '.join(info.get('order') or [])} → heuristic (always on)")
    oll = info.get("ollama") or {}
    print(f"\n  Ollama   : {'enabled' if oll.get('enabled') else 'disabled'} · {'reachable' if oll.get('reachable') else 'not reachable'} at {oll.get('url')}")
    if oll.get("reachable"):
        print(f"             selected model: {oll.get('selected_model')} (configured {oll.get('configured_model')})")
    elif oll.get("error"):
        print(f"             {oll['error']}")
    gem = info.get("gemini") or {}
    print(f"  Gemini   : {'configured' if gem.get('configured') else 'not configured'}{((' · ' + str(gem.get('key_kind')) + ' key · ' + str(gem.get('model')) + ' → ' + ' → '.join(gem.get('fallbacks') or [])) if gem.get('configured') else '')}")
    orr = info.get("openrouter") or {}
    print(f"  OpenRouter: {'configured' if orr.get('configured') else 'not configured'}{(' · free models: ' + ', '.join(orr.get('models') or [])) if orr.get('configured') else ''}")
    print(f"  Heuristic: always available (zero tokens).")
    _rule()
    return 0


def cmd_mode(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = _open(settings)
    try:
        if args.mode:
            if args.mode not in VALID_SENDING_MODES:
                raise ValueError(f"Invalid mode '{args.mode}'. Use one of: {', '.join(VALID_SENDING_MODES)}")
            mailer.set_runtime(conn, sending_mode=args.mode, autopilot_daily_cap=args.cap if args.cap is not None else None)
            db.log_activity(conn, "settings", f"Sending mode set to '{args.mode}' via CLI.")
            print(f"  Sending mode is now {args.mode.upper()}.")
            if args.apply_policy:
                results = mailer.apply_policy_to_pending(conn, settings)
                print(f"  Policy applied to {len(results)} pending draft(s):")
                for r in results:
                    print(f"      · job #{r.get('job_id')} → {r.get('action')}{(' — ' + r['error']) if r.get('error') else ''}")
        rt = mailer.get_runtime(conn, settings)
        _rule("Sending policy")
        print(f"  Mode              : {rt['sending_mode']}")
        print(f"  Autopilot daily cap: {rt['autopilot_daily_cap']} (used today: {mailer._autopilot_count(conn, today_str())})")
        print(f"  Allowed weekdays   : {', '.join(('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')[d] for d in sorted(settings.autopilot_weekdays))}")
        print(f"  Hybrid min score   : {settings.hybrid_min_score}")
        print(f"  Follow-up days     : {', '.join('+' + str(d) for d in settings.followup_days)}")
        print(f"  SMTP configured    : {'yes' if settings.smtp_configured else 'no (drafts stay approved with a Gmail link)'}")
        _rule()
        return 0
    finally:
        conn.close()


def cmd_discover(args: argparse.Namespace) -> int:
    """Live-probe the bundled seed boards and optionally add the ones that respond."""
    from app.seeds import SEED_COMPANIES

    settings = get_settings()
    conn = _open(settings)
    try:
        targets = SEED_COMPANIES
        if args.only_missing:
            existing = {(c["ats"], c["slug"].lower()) for c in db.list_companies(conn)}
            targets = [c for c in SEED_COMPANIES if (c["ats"], c["slug"].lower()) not in existing]
        _rule(f"Probing {len(targets)} seed board(s) (this does not store jobs — run `scan` afterwards)")
        results: list[dict[str, Any]] = []

        def probe(c: dict[str, Any]) -> dict[str, Any]:
            t0 = time.time()
            try:
                data = sources.fetch_ats_company(c, timeout=min(20, settings.scan_timeout))
                from app import prefilter

                jobs = data.get("jobs") or []
                pm = sum(1 for j in jobs if prefilter.filter_job(j, settings)["passed"])
                return {"c": c, "ok": True, "jobs": len(jobs), "pm": pm, "ms": int((time.time() - t0) * 1000)}
            except Exception as exc:  # noqa: BLE001
                return {"c": c, "ok": False, "error": truncate(str(exc), 120), "ms": int((time.time() - t0) * 1000)}

        with cf.ThreadPoolExecutor(max_workers=min(8, max(1, len(targets)))) as pool:
            for r in pool.map(probe, targets):
                results.append(r)
                c = r["c"]
                if r["ok"]:
                    print(f"  ✓ {c['ats']:<10} {c['slug']:<16} jobs={r['jobs']:>4} matching now={r['pm']:>3}  {c['name']}")
                else:
                    print(f"  ✗ {c['ats']:<10} {c['slug']:<16} {r['error']}  ({c['name']})")
        ok = [r for r in results if r["ok"]]
        print(f"\n  {len(ok)}/{len(results)} boards reachable.")
        if args.add and ok:
            added = db.seed_companies(conn, [r["c"] for r in ok])
            db.log_activity(conn, "company", f"discover --add registered {added} verified board(s).")
            print(f"  Registered {added} new board(s).")
        _rule()
        return 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="run.py",
        description="JobSearchAI — local-first job search copilot (ATS scan → pre-filter → AI score → tailor → contacts → approve/send → follow-ups).",
    )
    p.add_argument("--version", action="version", version=f"JobSearchAI {__version__}")
    sub = p.add_subparsers(dest="command", metavar="COMMAND")

    sp = sub.add_parser("serve", help="Run the local web dashboard + API (default http://127.0.0.1:8000)")
    sp.add_argument("--host", default=None, help="Bind host (default HOST from .env / 127.0.0.1)")
    sp.add_argument("--port", type=int, default=None, help="Bind port (default PORT from .env / 8000)")
    sp.add_argument("--no-scheduler", action="store_true", help="Disable the in-process follow-ups/auto-digest scheduler")
    sp.add_argument("--verbose", action="store_true", help="Log HTTP requests and scheduler ticks to the console")
    sp.set_defaults(func=cmd_serve)

    sp = sub.add_parser("init", help="Create data folders/database and seed starter company boards")
    sp.set_defaults(func=cmd_init)

    sp = sub.add_parser("scan", help="Fetch all active ATS boards + public job boards (LinkedIn/Wellfound/Indeed) + funding RSS feeds")
    sp.add_argument("--funding-only", action="store_true", help="Only refresh funding signals (skip ATS boards and job boards)")
    sp.add_argument("--no-funding", action="store_true", help="Skip funding RSS feeds")
    sp.add_argument("--aggregators-only", action="store_true", help="Only search public job boards (LinkedIn, Wellfound, Indeed); skip ATS and funding")
    sp.add_argument("--no-aggregators", action="store_true", help="Skip public job board search (LinkedIn/Wellfound/Indeed)")
    sp.add_argument("--source", action="append", default=[], help="Only search this job board: linkedin, wellfound or indeed (repeatable)")
    sp.add_argument("--company", action="append", default=[], metavar="ID", help="Only scan this company id (repeatable)")
    sp.add_argument("--quiet", action="store_true", help="Do not print per-company progress lines")
    sp.set_defaults(func=cmd_scan)

    sp = sub.add_parser("digest", help="Process due follow-ups, build the digest preview, and send via SMTP/Telegram if configured")
    sp.add_argument("--no-email", action="store_true", help="Do not send via SMTP (still saves the HTML/text preview)")
    sp.add_argument("--no-telegram", action="store_true", help="Do not send to Telegram")
    sp.add_argument("--today", default="", help="Override today's date (YYYY-MM-DD) for testing follow-up schedules")
    sp.set_defaults(func=cmd_digest)

    sp = sub.add_parser("check-replies", help="Poll IMAP for replies containing '#JOB_ID feedback' and revise those jobs")
    sp.add_argument("--limit", type=int, default=20, help="Max emails to inspect per run (default 20)")
    sp.set_defaults(func=cmd_check_replies)

    sp = sub.add_parser("followups", help="Process follow-ups that are due today")
    sp.add_argument("--today", default="", help="Override today's date (YYYY-MM-DD)")
    sp.set_defaults(func=cmd_followups)

    sp = sub.add_parser("score", help="Score fit for one job, or every unscored job")
    sp.add_argument("job_id", nargs="?", help="Job id (see `list`)")
    sp.add_argument("--all", action="store_true", help="Score every unscored job")
    sp.add_argument("--status", default="new,shortlisted", help="Status filter used with --all (default new,shortlisted)")
    sp.add_argument("--force", action="store_true", help="Re-score even if already scored")
    sp.set_defaults(func=cmd_score)

    sp = sub.add_parser("tailor", help="Score (if needed) + tailor resume/cover + find contacts + prepare application draft")
    sp.add_argument("job_id", help="Job id")
    sp.add_argument("--feedback", default="", help="Optional revision feedback for this tailoring run")
    sp.set_defaults(func=cmd_tailor)

    sp = sub.add_parser("contacts", help="Run the contact waterfall (JD emails → Hunter/Serper if configured → pattern guesses)")
    sp.add_argument("job_id", help="Job id")
    sp.set_defaults(func=cmd_contacts)

    sp = sub.add_parser("list", help="List stored jobs")
    sp.add_argument("--status", default="all", help="all, active, or a status such as new/tailored/approved/sent/replied/interview/rejected")
    sp.add_argument("--limit", type=int, default=30, help="Max rows (default 30)")
    sp.add_argument("--sort", default="score", choices=["score", "newest", "updated", "company"], help="Sort order")
    sp.add_argument("--q", default="", help="Search title / company / location")
    sp.set_defaults(func=cmd_list)

    sp = sub.add_parser("show", help="Show one job with score, documents, contacts and outreach")
    sp.add_argument("job_id", help="Job id")
    sp.add_argument("--description", action="store_true", help="Also print the full job description")
    sp.set_defaults(func=cmd_show)

    sp = sub.add_parser("add-company", help="Add/update a company board by careers URL (auto-detect) or --ats + --slug")
    sp.add_argument("--url", default="", help="Careers page or job-board URL; ATS + slug are auto-detected")
    sp.add_argument("--name", default="", help="Company name")
    sp.add_argument("--ats", default="", help=f"One of: {', '.join(VALID_ATS)}")
    sp.add_argument("--slug", default="", help="ATS board slug, e.g. stripe")
    sp.add_argument("--domain", default="", help="Email domain for contact lookup, e.g. stripe.com")
    sp.add_argument("--careers-url", default="", help="Careers page URL (optional)")
    sp.add_argument("--tier", default="", help="Free-form tier/note label")
    sp.add_argument("--notes", default="", help="Notes")
    sp.add_argument("--no-verify", action="store_true", help="Skip the live board reachability check")
    sp.set_defaults(func=cmd_add_company)

    sp = sub.add_parser("import-resume", help="Import your base resume (.docx/.md/.txt) into resume/base_resume.md")
    sp.add_argument("source", help="Path to the resume file")
    sp.add_argument("--dest", default="", help="Destination markdown path (default resume/base_resume.md)")
    sp.set_defaults(func=cmd_import_resume)

    sp = sub.add_parser("pdf", help="Export the latest tailored resume + cover letter to PDF (requires Playwright)")
    sp.add_argument("job_id", help="Job id")
    sp.add_argument("--version", type=int, default=None, help="Document version (default latest)")
    sp.set_defaults(func=cmd_pdf)

    sp = sub.add_parser("autofill", help="Open a visible browser, pre-fill the application form, and stop for manual review (never submits)")
    sp.add_argument("job_id", help="Job id")
    sp.add_argument("--hold", type=int, default=0, help="Keep the browser open for N seconds after pre-filling (0 = wait for Enter)")
    sp.add_argument("--headless", action="store_true", help="Run headless (for debugging only — you cannot review the form)")
    sp.set_defaults(func=cmd_autofill)

    sp = sub.add_parser("providers", help="Show the AI provider fallback chain (Ollama → Gemini → OpenRouter → heuristic)")
    sp.set_defaults(func=cmd_providers)

    sp = sub.add_parser("mode", help="Show or change the sending mode (approve / hybrid / autopilot)")
    sp.add_argument("mode", nargs="?", default="", help="approve | hybrid | autopilot (omit to just show current policy)")
    sp.add_argument("--cap", type=int, default=None, help="Autopilot daily cap (applications per allowed weekday)")
    sp.add_argument("--no-apply-policy", dest="apply_policy", action="store_false", help="Do not re-run the policy on pending drafts after changing mode")
    sp.set_defaults(func=cmd_mode, apply_policy=True)

    sp = sub.add_parser("discover", help="Live-probe the bundled seed boards to see which are reachable right now")
    sp.add_argument("--add", action="store_true", help="Register boards that respond and are not already in the database")
    sp.add_argument("--only-missing", action="store_true", help="Only probe boards not already in the database")
    sp.set_defaults(func=cmd_discover)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        print("\nQuick start: python run.py import-resume <resume.docx>  →  python run.py scan  →  python run.py serve")
        return 0
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\nInterrupted.")
        return 130
    except (ValueError, FileNotFoundError, mailer.MailError, RuntimeError) as exc:
        print(f"\nError: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        if getattr(args, "verbose", False):
            raise
        print(f"\nUnexpected error: {type(exc).__name__}: {exc}", file=sys.stderr)
        print("Re-run with `--verbose` where supported, or check data/ logs. Use `python run.py providers` to test AI config.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
