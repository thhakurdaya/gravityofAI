# JobSearchAI

A **local-first AI job search, contact finder, and application tailoring dashboard** combining features from **The Anti Job Board** (`theantijobboard.com`) and **`autopilot-jobhunt`** — built in pure Python with **zero Node.js required**.

## Features Included
- **Direct ATS Job Ingestion** (no paid scraping API needed):
  - Greenhouse, Ashby, Lever, Workable, Recruitee public JSON endpoints
  - Startup funding RSS signal tracker (hidden-job signal feed)
- **Token-Saving Local Pre-Filter**: Filters titles locally (`Product Manager`, `Group PM`, `Principal PM`, `Staff PM`, etc.) *before* calling any LLM.
- **Local-First Multi-Provider AI Router** (`app/llm_router.py`):
  1. **Ollama** (local open models: `qwen2.5:7b`, `llama3.2`, `gemma3:4b`) — 100% free & offline
  2. **Google Gemini API** (supports both `AIza` and `AQ.` auth keys via `x-goog-api-key`)
  3. **OpenRouter free tier** fallback chain (ported from `autopilot-jobhunt`)
  4. **Zero-token Heuristic Fallback** so the app works immediately even without Ollama or API keys
- **Contact Waterfall** (`app/contacts.py`): Hiring manager → recruiter → founder (explicitly filters out `careers@`, `hr@`, `jobs@`), JD email extraction, free **Email Permutator**, plus optional **Hunter.io** and **Serper** enrichment.
- **Originality-Preserving Resume & Cover Tailor** (`app/tailorer.py`):
  - Your `resume/base_resume.md` is kept untouched as the source of truth.
  - Every tailored version is saved under `output/<company>-<id>-<date>/` with `changes_vN.md`.
- **Feedback Revision Loop**: Revise any job's resume & cover letter from the **web UI** *or* by replying to your daily digest email with `#JOB_ID your feedback`.
- **3 Sending Modes + 3/5/7-Day Follow-Ups**: `approve` (default, includes 1-click **Open in Gmail**), `hybrid`, and `autopilot` (capped per weekday).
- **Optional Playwright Pre-Fill Helper** (`app/auto_apply.py`): Opens a visible browser, pre-fills common ATS fields, and pauses for your review before submitting.

## Quick Start (Windows PowerShell)

You already have Python 3.12 installed at:
`C:\Users\thaku\AppData\Local\Programs\Python\Python312\python.exe`

```powershell
cd c:\Users\thaku\Documents\AntiGravity_DT\RandomAnalysis\JobSearchAI

# 1. Copy environment template (optional — only needed for Gemini/OpenRouter/SMTP/Hunter/Serper)
Copy-Item .env.example .env

# 2. Start the local dashboard (zero extra pip installs required!)
C:\Users\thaku\AppData\Local\Programs\Python\Python312\python.exe run.py serve
```

Then open **http://127.0.0.1:8000** in your browser.

### CLI Commands
```powershell
python run.py scan           # Scan ATS boards + funding RSS feeds into data/jobsearch.db
python run.py digest         # Send daily JD digest email (+ optional Telegram)
python run.py check-replies  # Poll IMAP inbox for `#JOB_ID feedback` replies
```

## Optional: Use Free Local Open Models with Ollama
1. Download & install Ollama from https://ollama.com/download
2. Pull a fast, strong local model:
   ```powershell
   ollama pull qwen2.5:7b
   ```
   *(If your laptop has 8 GB RAM, use `ollama pull qwen2.5:3b` or `ollama pull llama3.2:3b`.)*
3. `JobSearchAI` auto-detects Ollama at `http://localhost:11434` — no code changes needed!

## Optional: Use Your Google Gemini Key
Put your key in `.env`:
```env
GEMINI_API_KEY=your_key_here
```
*(Do not commit `.env` or paste live keys into chat.)*

## Optional: UI Auto-Fill (Playwright)
```powershell
pip install playwright
playwright install chromium
```
