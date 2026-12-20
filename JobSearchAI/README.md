# JobSearchAI

A local-first, token-frugal job-search copilot for Product Manager roles.

It reads company ATS boards **directly** (Greenhouse, Ashby, Lever, Workable, Recruitee)
and also searches **public job boards** — LinkedIn (guest search), Wellfound and Indeed
(best-effort) — then filters titles and locations **locally before any AI call**, scores fit with a
local-first multi-provider AI chain, tailors your resume and cover letter per job,
finds the right human to email, and then either drafts a 1-click Gmail message
(default) or sends it for you — with follow-ups at +3 / +5 / +7 days.

Everything runs on your machine with **Python 3.12 and the standard library only**.
No Node.js, no build step, no required `pip install`. Playwright is optional and only
used for PDF export and the form pre-fill helper.

---

## Why it is cheap

```
ATS JSON  ──►  local pre-filter (titles, seniority, location)  ──►  AI scoring  ──►  tailoring
                 0 tokens                                            only for survivors
```

* The pre-filter is pure Python and runs on every fetched posting.
* Non-matching jobs are dropped before storage (`SCAN_STORE_SKIPPED=false`).
* The AI router tries **Ollama (local, free)** first, then **Gemini**, then
  **OpenRouter free tier**, and finally a **zero-token heuristic** so the app
  never hard-fails when nothing is reachable.

---

## Quickstart

```powershell
cd C:\Users\thaku\Documents\AntiGravity_DT\JobSearchAI

# 1) Optional: configure providers / email / keys
Copy-Item .env.example .env      # then edit .env (never commit it)

# 2) Create folders, database and the starter company boards
python run.py init

# 3) Fetch jobs (79 pre-verified boards + LinkedIn/Wellfound/Indeed + funding RSS)
python run.py scan

# 4) Open the dashboard
python run.py serve
# → http://127.0.0.1:8000
```

With zero keys and no Ollama running, everything still works: scanning, pre-filtering,
heuristic scoring, heuristic tailoring, contact discovery and Gmail draft links.

> On this machine use the explicit interpreter:
> `C:\Users\thaku\AppData\Local\Programs\Python\Python312\python.exe`

### First useful session

1. **Dashboard → Jobs** — sort by best fit, open a role.
2. **Tailor resume & cover** — writes `output/<company>-<id>-<date>/resume_v1.md`,
   `cover_letter_v1.md`, `changes_v1.md`; `resume/base_resume.md` is never modified.
3. **Find contacts** — hiring manager → recruiter → founder waterfall.
4. **Outreach tab** — review the draft, copy it, or open the 1-click Gmail compose link.
5. **Mark applied** — schedules follow-ups at +3/+5/+7 days.

---

## Dashboard

`python run.py serve` starts a stdlib HTTP server with a single-page dashboard:

| Tab | What it does |
| --- | --- |
| **Dashboard** | Counters, pipeline stages, integrations health, one-click scan/digest |
| **Jobs** | Searchable list with source filter (ATS / LinkedIn / Wellfound / Indeed), status chips, per-job detail with Overview / Documents / Contacts / Outreach / JD, and a one-click **Scan job boards** button |
| **Approvals** | Everything waiting for your click, with Gmail compose links |
| **Follow-ups** | Due and scheduled follow-ups, cancel or send now |
| **Funding signals** | Freshly funded startups from RSS — hidden-job radar |
| **Companies** | Add / edit / pause ATS boards (auto-detects the ATS from a careers URL) |
| **Activity** | Append-only event feed |
| **Settings** | Sending mode, daily cap, provider chain, public job boards status, integration status |

Deep links use the hash route `#job-<id>`.

---

## Public job boards (LinkedIn, Wellfound, Indeed)

`scan` (CLI, top-bar **Scan now**, and Dashboard **Scan all sources**) searches three public
job boards alongside your ATS boards. **Jobs → Scan job boards** runs just these three and skips
ATS/funding. Results go through the same local pre-filter and are stored with `source` set to
`linkedin`, `wellfound` or `indeed`; filter by them in the Jobs sidebar.

| Board | How it is read | Typical result |
| --- | --- | --- |
| **LinkedIn** | Guest job search (`sortBy=DD`, recent-days filter) → brief cards; detail pages for roles passing the pre-filter (up to `AGGREGATOR_MAX_DETAILS` per board) | Good coverage of India PM roles; may rate-limit (HTTP 429). Retries with backoff; partial results are kept. |
| **Wellfound** | Public role pages `/role/r/<keyword>` → cards; `JobPosting` JSON-LD on detail pages | Good coverage including remote roles |
| **Indeed** | RSS and embedded job-map on `in.indeed.com` | Usually blocked by Cloudflare (HTTP 403) from automated IPs. Best-effort only. |

* Only public, unauthenticated pages are read — **no login, no CAPTCHA bypass, no cookie extraction**.
* If Indeed blocks your network, paste your own browser session `Cookie` header into `INDEED_COOKIE` in `.env` (optional).
* A failing or blocked board is reported per source and never stops the rest of the scan.
* Tuning lives in `.env`: `AGGREGATOR_SOURCES` (default `linkedin,wellfound,indeed`),
  `AGGREGATOR_KEYWORDS` (default `Product Manager`), `AGGREGATOR_LOCATION` (default `India`),
  `AGGREGATOR_PAGES` (default 1), `AGGREGATOR_RECENT_DAYS` (default 14),
  `AGGREGATOR_MAX_JOBS` (default 40), `AGGREGATOR_MAX_DETAILS` (default 10),
  `AGGREGATOR_DETAIL_BUDGET_SEC` (default 45), `AGGREGATOR_FETCH_DETAILS` (default true),
  `AGGREGATOR_USER_AGENT`, `INDEED_COOKIE`, and `SCAN_INCLUDE_AGGREGATORS=false` to disable.
* CLI flags: `--aggregators-only`, `--no-aggregators`, `--source linkedin` (repeatable),
  plus the existing `--no-funding`, `--funding-only`, `--company ID`.

---

## CLI

```powershell
python run.py serve            # dashboard + API + in-process scheduler
python run.py init             # folders, DB schema, seed company boards
python run.py scan             # ATS boards + public job boards (LinkedIn/Wellfound/Indeed) + funding RSS
python run.py scan --aggregators-only   # only LinkedIn / Wellfound / Indeed
python run.py scan --no-aggregators     # only ATS boards + funding RSS
python run.py score 134        # score one job   (--force to re-score)
python run.py score --all      # score every unscored job
python run.py tailor 134       # score + tailor + contacts + application draft
python run.py contacts 134     # contact waterfall only
python run.py list             # stored jobs   (--status new --limit 20)
python run.py show 134         # score, documents, contacts, outreach, files
python run.py digest           # due follow-ups + digest email/Telegram
python run.py check-replies    # IMAP poll for "#JOB_ID feedback"
python run.py followups        # process follow-ups due today
python run.py add-company --url https://boards.greenhouse.io/acme
python run.py import-resume path\to\resume.docx
python run.py pdf 134          # PDF export (needs Playwright)
python run.py autofill 134     # visible browser pre-fill, pauses, never submits
python run.py providers        # show the AI fallback chain and live status
python run.py mode hybrid      # show or change the sending mode
python run.py discover         # live-probe the bundled seed boards
```

---

## Sending modes

Set in `.env` or live in **Settings** (stored in the DB, no restart needed):

| Mode | Behaviour |
| --- | --- |
| **approve** (default) | Nothing leaves without a click. Drafts become *Approved — ready* with a 1-click Gmail compose link. |
| **hybrid** | Auto-approve + send applications with fit score ≥ `HYBRID_MIN_SCORE` (default 85) when SMTP is configured. Everything else waits. |
| **autopilot** | Auto-approve + send up to `AUTOPILOT_DAILY_CAP` (default 5) per allowed weekday (`AUTOPILOT_WEEKDAYS`, Mon–Fri). |

Safety rules that always apply:

* Pattern-guessed email addresses are **never** auto-sent.
* Without SMTP configured, nothing is ever marked "sent" — approved drafts stay
  ready with a Gmail link, so the database never lies about what went out.
* Sent applications are never overwritten by later resume revisions.
* Changing the mode re-runs the policy over pending drafts (`apply_policy_to_pending`).

Follow-ups are scheduled at `FOLLOWUP_DAYS=3,5,7` after a send, are unique per
`(job, day)`, and are cancelled automatically when a job moves to a terminal status
(replied / interview / offer / rejected / skipped / archived).

---

## Digest + reply-to-revise

`python run.py digest` builds an HTML digest of new roles, approvals and follow-ups,
saves a preview, and sends it via SMTP (and Telegram if configured).
Set `DIGEST_AUTO=true` to let the in-process scheduler send it after `DIGEST_HOUR`.

Reply to the digest with a first-line tag:

```
#134 make the cover letter shorter and lead with agentic AI platform work
```

`python run.py check-replies` polls IMAP, parses every `#JOB_ID feedback` tag, and
creates a new version (`resume_v2.md`, …) with a `changes_v2.md` explaining the edit.
The web UI has the same loop on the Documents tab.

---

## Contacts: the waterfall

For each job the app tries, in order:

1. **Hiring manager** named in the job description.
2. **Recruiter** / talent partner.
3. **Founder** (small startups).

Then it enriches each person:

* Emails found inside the JD text.
* Domain-based **pattern guesses** (`first.last@`, `first@`, …) — always labelled
  as guesses and excluded from auto-send.
* **Hunter.io** domain search / email finder (optional).
* **Serper.dev** people search for LinkedIn profiles (optional).

Generic inboxes (`careers@`, `hr@`, `jobs@`, `info@`, `hello@`, …) are filtered out so
you write to a human, not a void. Manual contacts can always be added in the UI.

---

## AI providers

`LLM_PROVIDERS=ollama,gemini,openrouter` — the router walks the chain and remembers
what worked:

1. **Ollama** — local and private. Auto-detects `http://localhost:11434`, probes
   installed tags, and sends `"think": false` so reasoning models don't burn the budget.
2. **Gemini** — `GEMINI_API_KEY` accepts both `AIza…` and `AQ…` key formats
   (sent via the `x-goog-api-key` header), with fallback models.
3. **OpenRouter** — free-tier model chain, tries the next model on failure.
4. **Heuristic** — deterministic keyword/evidence scoring and tailoring. Zero tokens,
   always available, clearly labelled as a fallback in the UI.

`python run.py providers` prints the live chain and which providers respond.

---

## Auto-fill (optional)

```powershell
pip install playwright
playwright install chromium
python run.py autofill 134
```

Opens a **visible** browser, pre-fills the application form (name, email, phone,
LinkedIn, cover letter, resume PDF), then pauses for your review.
**It never clicks submit.** The dashboard's *Pre-fill form* button does the same.

---

## Privacy and keys

* `.env` is git-ignored and is the only place secrets live. `.env.example` ships blank.
* The database (`data/`), generated documents (`output/`), your resume
  (`resume/base_resume.md`) and the source folder `Resume_Mine/` are git-ignored.
* Nothing is uploaded anywhere except the providers **you** configure
  (Gemini/OpenRouter/Hunter/Serper) — with no keys, no job data leaves the machine.
* Your base resume is read-only input; every tailored version is a separate file.

---

## Project layout

```
run.py                 CLI entry point (serve / scan / tailor / digest / …)
app/
  config.py            Settings.from_env, defaults, valid ATS + modes, funding feeds
  db.py                SQLite schema, migrations, CRUD, job/outreach fields
  prefilter.py         Title / seniority / location filter (incl. remote-region rules)
  sources.py           Greenhouse, Ashby, Lever, Workable, Recruitee + RSS
  aggregators.py       Public job boards: LinkedIn guest search, Wellfound, Indeed (best-effort)
  llm_router.py        Ollama → Gemini → OpenRouter → heuristic
  resume_import.py     .docx/.md/.txt → resume/base_resume.md + profile extraction
  tailorer.py          Scoring, tailoring, revision, change logs, feedback parsing
  contacts.py          Waterfall, JD email extraction, pattern guesses, Hunter/Serper
  mailer.py            Sending policy, SMTP, digest, IMAP replies, follow-ups
  pipeline.py          Orchestration: scan → score → tailor → contacts → outreach
  render.py            Markdown/HTML rendering for documents and the digest
  auto_apply.py        Optional Playwright pre-fill (never submits)
  server.py            HTTP server + JSON API + scheduler + static assets
  seeds.py             79 live-verified company boards across all five ATS types
web/                   index.html, styles.css, app.js (vanilla, no build step)
resume/base_resume.md  Your base resume (generated by import-resume)
data/                  SQLite database (git-ignored)
output/                Per-job document versions (git-ignored)
```

---

## Configuration notes

* **Locations** — leave `TARGET_LOCATIONS` unset for the built-in India + Remote list.
  Set it to empty, `all` or `*` to disable location filtering. Region-restricted
  remote roles ("Remote - US", "Remote Canada") are rejected unless that region is a target.
* **Titles** — empty `TARGET_TITLES` / `EXCLUDE_TITLES` uses the built-in PM defaults.
* **Scanning** — per-company, per-feed and per-job-board errors are tolerated and reported per row.
  LinkedIn may return HTTP 429 under rapid scanning; lower `AGGREGATOR_PAGES` / `AGGREGATOR_MAX_DETAILS`
  or wait a few minutes. Indeed typically returns HTTP 403 Cloudflare verification — see the job-board section.
* **Gmail SMTP** — use an App Password (`smtp.gmail.com`, port 587, TLS), not your password.
* **IMAP** — defaults to the SMTP credentials (`imap.gmail.com`, 993, SSL).

---

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `python` not found | Use the full path to `Python312\python.exe`. |
| AI always says *heuristic* | Start Ollama (`ollama serve`) or add a Gemini/OpenRouter key; run `python run.py providers`. |
| Scoring is slow on Ollama | Use a smaller pulled model (`ollama pull qwen2.5:3b`) or set `OLLAMA_MODEL`. |
| No jobs stored after a scan | Your title/location filters are too tight; check `python run.py scan -v` output. |
| Indeed shows "blocked automated requests" | Expected without your own session cookie. LinkedIn/Wellfound/ATS boards still run; optionally set `INDEED_COOKIE` in `.env`. |
| LinkedIn returns 429 / partial results | The guest endpoint rate-limits bursts. Wait a few minutes or lower `AGGREGATOR_PAGES` / `AGGREGATOR_MAX_DETAILS`. |
| "Approved — ready" but nothing sent | SMTP is not configured; that's intentional. Use the Gmail link. |
| PDF export fails | `pip install playwright && playwright install chromium`. |
| Port 8000 busy | `python run.py serve --port 8010`. |

---

## Tests

An offline suite (89 checks) covers the pre-filter, contact waterfall, feedback parsing,
DB upsert, heuristic scoring/tailoring/revision, job-board parsers (LinkedIn, Wellfound,
Indeed), source filters, all three sending modes (including caps,
weekends and the pattern-guess guard), follow-up scheduling/cancellation, mocked SMTP and
router fallback. A server suite (48 checks) exercises every API route, static asset,
scan (including job-board toggles and source filters), score, tailor, revise, approve, send, follow-up, settings, company CRUD, digest and
error path against a throwaway workspace.

Both run without network keys and without touching your real `data/` or `output/`.
