"""Optional Playwright UI automation helper for pre-filling job application forms.

Design choice: Always launches a visible browser and PAUSES before clicking Submit
so you stay in control, verify accuracy, and comply with site rules / CAPTCHAs.
"""

from __future__ import annotations

from typing import Any


def launch_prefill_session(job_url: str, candidate: dict[str, Any], resume_path: str = "") -> dict[str, Any]:
    """Open the application page and pre-fill common ATS fields (name, email, resume file)."""
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError:
        return {
            "ok": False,
            "message": (
                "Playwright is not installed yet. Install optionally with:\n"
                "  pip install playwright && playwright install chromium\n"
                f"In the meantime, open manually: {job_url}"
            ),
        }

    name = candidate.get("name", "")
    parts = name.split()
    first = parts[0] if parts else ""
    last = " ".join(parts[1:]) if len(parts) > 1 else ""
    email = candidate.get("email", "")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        page = browser.new_page()
        page.goto(job_url, wait_until="domcontentloaded", timeout=30000)

        # Best-effort fill for standard Greenhouse / Lever / Ashby field selectors
        field_map = [
            ("input[name*='first_name' i], input#first_name", first),
            ("input[name*='last_name' i], input#last_name", last),
            ("input[name='name' i], input[placeholder*='full name' i]", name),
            ("input[type='email'], input[name*='email' i]", email),
        ]
        filled = 0
        for selector, value in field_map:
            if not value:
                continue
            loc = page.locator(selector).first
            try:
                if loc.count() > 0 and loc.is_visible():
                    loc.fill(value)
                    filled += 1
            except Exception:
                pass

        if resume_path:
            file_input = page.locator("input[type='file']").first
            try:
                if file_input.count() > 0:
                    file_input.set_input_files(resume_path)
                    filled += 1
            except Exception:
                pass

        return {
            "ok": True,
            "message": f"Opened browser and pre-filled {filled} field(s). Please review and submit manually.",
        }
