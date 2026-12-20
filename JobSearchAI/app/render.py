"""Markdown -> standalone HTML rendering (for previews, downloads and optional PDF export via Playwright)."""

from __future__ import annotations

import html as html_lib
import re
from pathlib import Path
from typing import Any

DOC_CSS = """
:root { --ink: #1a1a1a; --muted: #555; --accent: #1f3a5f; --line: #d8dde3; }
* { box-sizing: border-box; }
body { margin: 0; background: #eef1f4; color: var(--ink);
  font-family: "Segoe UI", Calibri, "Helvetica Neue", Arial, sans-serif; line-height: 1.5; }
.doc { max-width: 860px; margin: 24px auto; background: #fff; padding: 44px 52px;
  box-shadow: 0 2px 16px rgba(0,0,0,.08); border-radius: 4px; }
h1 { font-size: 1.8rem; letter-spacing: .03em; margin: 0 0 6px; color: var(--accent); text-transform: uppercase; }
h2 { font-size: 1.02rem; text-transform: uppercase; letter-spacing: .07em; color: var(--accent);
  border-bottom: 1.5px solid var(--accent); padding-bottom: 3px; margin: 20px 0 8px; }
h3 { font-size: 1rem; margin: 14px 0 4px; }
h4 { font-size: .95rem; margin: 12px 0 4px; }
p { margin: 5px 0 8px; }
ul, ol { margin: 4px 0 10px; padding-left: 22px; }
li { margin: 3px 0; }
a { color: var(--accent); text-decoration: none; }
hr { border: 0; border-top: 1px solid var(--line); margin: 14px 0; }
code { background: #f2f4f7; padding: 1px 5px; border-radius: 3px; font-size: .92em; }
pre { background: #f6f8fa; padding: 10px 12px; border-radius: 6px; overflow-x: auto; white-space: pre-wrap; }
blockquote { border-left: 3px solid var(--line); margin: 8px 0; padding: 2px 12px; color: var(--muted); }
table { border-collapse: collapse; width: 100%; margin: 8px 0 12px; font-size: .93em; }
th, td { border: 1px solid var(--line); padding: 5px 8px; text-align: left; vertical-align: top; }
th { background: #f4f6f9; }
@media print {
  body { background: #fff; }
  .doc { box-shadow: none; margin: 0; max-width: none; padding: 0; border-radius: 0; }
}
"""


def _inline(text: str) -> str:
    """Inline markdown (escape first, then links, bold, italic, code)."""
    s = html_lib.escape(text, quote=False)
    placeholders: list[str] = []

    def stash(html: str) -> str:
        placeholders.append(html)
        return f"\x00{len(placeholders) - 1}\x00"

    # Code spans first so their contents are not formatted.
    s = re.sub(r"`([^`]+)`", lambda m: stash(f"<code>{m.group(1)}</code>"), s)
    # Links [text](url) - allow only http(s), mailto, and relative '#'.
    def link_repl(m: re.Match[str]) -> str:
        label, url = m.group(1), m.group(2).strip()
        if not re.match(r"^(https?://|mailto:|#)", url, re.I):
            return label
        return stash(f'<a href="{html_lib.escape(url, quote=True)}" target="_blank" rel="noopener">{label}</a>')

    s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link_repl, s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"__(.+?)__", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", s)
    s = re.sub(r"(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])", r"<em>\1</em>", s)
    for i, ph in enumerate(placeholders):
        s = s.replace(f"\x00{i}\x00", ph)
    return s


def _split_table_row(line: str) -> list[str]:
    row = line.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|"):
        row = row[:-1]
    # Split on unescaped pipes only.
    cells = re.split(r"(?<!\\)\|", row)
    return [c.strip().replace("\\|", "|") for c in cells]


def markdown_to_html(md_text: str) -> str:
    lines = (md_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)
    para: list[str] = []

    def flush_para() -> None:
        nonlocal para
        if para:
            out.append("<p>" + "<br>\n".join(_inline(ln.strip()) for ln in para) + "</p>")
            para = []

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Fenced code block
        if stripped.startswith("```"):
            flush_para()
            code_lines = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            out.append("<pre><code>" + html_lib.escape("\n".join(code_lines)) + "</code></pre>")
            i += 1
            continue

        if not stripped:
            flush_para()
            i += 1
            continue

        # Horizontal rule
        if re.match(r"^(\-\s*){3,}$|^(\*\s*){3,}$|^(_\s*){3,}$", stripped):
            flush_para()
            out.append("<hr>")
            i += 1
            continue

        # Heading
        m = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", stripped)
        if m:
            flush_para()
            level = len(m.group(1))
            out.append(f"<h{level}>{_inline(m.group(2))}</h{level}>")
            i += 1
            continue

        # Table (header + separator)
        if "|" in stripped and i + 1 < n and re.match(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$", lines[i + 1]):
            flush_para()
            header = _split_table_row(stripped)
            i += 2
            body_rows = []
            while i < n and lines[i].strip() and "|" in lines[i]:
                body_rows.append(_split_table_row(lines[i].strip()))
                i += 1
            t = ["<table><thead><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in header) + "</tr></thead><tbody>"]
            for r in body_rows:
                r = (r + [""] * len(header))[: max(len(header), len(r))]
                t.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>")
            t.append("</tbody></table>")
            out.append("".join(t))
            continue

        # Blockquote
        if stripped.startswith(">"):
            flush_para()
            quote = []
            while i < n and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].strip())
                i += 1
            out.append("<blockquote>" + "<br>".join(_inline(q) for q in quote) + "</blockquote>")
            continue

        # Lists (unordered / ordered)
        if re.match(r"^[-*+•]\s+", stripped) or re.match(r"^\d+[.)]\s+", stripped):
            flush_para()
            ordered = bool(re.match(r"^\d+[.)]\s+", stripped))
            tag = "ol" if ordered else "ul"
            item_pat = r"^\d+[.)]\s+" if ordered else r"^[-*+•]\s+"
            items = []
            while i < n and re.match(item_pat, lines[i].strip()):
                item = re.sub(item_pat, "", lines[i].strip(), count=1)
                i += 1
                # Continuation lines (indented, not a new list item / blank / heading).
                while i < n and lines[i].strip() and not re.match(item_pat, lines[i].strip()) \
                        and not re.match(r"^(#{1,6}\s|>|```|\|)", lines[i].strip()) \
                        and (lines[i].startswith("  ") or lines[i].startswith("\t")):
                    item += " " + lines[i].strip()
                    i += 1
                items.append(f"<li>{_inline(item)}</li>")
            out.append(f"<{tag}>" + "".join(items) + f"</{tag}>")
            continue

        para.append(line)
        i += 1

    flush_para()
    return "\n".join(out)


def render_document(md_text: str, title: str = "Document", *, subtitle: str = "") -> str:
    body = markdown_to_html(md_text)
    sub = f'<div class="subtitle">{html_lib.escape(subtitle)}</div>' if subtitle else ""
    return (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{html_lib.escape(title)}</title><style>{DOC_CSS}</style></head>"
        f"<body><article class=\"doc\">{sub}{body}</article></body></html>"
    )


def export_pdf(md_text: str, out_pdf: str | Path, title: str = "Resume") -> Path:
    """Render markdown to PDF using optional Playwright + Chromium."""
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is not installed. Run: pip install playwright && playwright install chromium"
        ) from exc
    out = Path(out_pdf)
    out.parent.mkdir(parents=True, exist_ok=True)
    html_text = render_document(md_text, title=title)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.set_content(html_text, wait_until="load")
            page.pdf(path=str(out), format="A4", print_background=True,
                     margin={"top": "14mm", "bottom": "14mm", "left": "14mm", "right": "14mm"})
            browser.close()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"PDF export failed ({exc}). If Chromium is missing run: playwright install chromium"
        ) from exc
    return out
