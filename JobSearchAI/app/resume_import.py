"""Import resumes (.docx/.md/.txt) into resume/base_resume.md using only the stdlib."""

from __future__ import annotations

import re
import shutil
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any

from .util import norm_ws

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _run_text(run: ET.Element) -> str:
    parts: list[str] = []
    for child in run:
        tag = child.tag
        if tag == W + "t":
            parts.append(child.text or "")
        elif tag == W + "tab":
            parts.append(" ")
        elif tag in (W + "br", W + "cr"):
            parts.append("\n")
    text = "".join(parts)
    if not text.strip():
        return text
    rpr = run.find(W + "rPr")
    is_bold = False
    if rpr is not None:
        b = rpr.find(W + "b")
        if b is not None and (b.attrib.get(W + "val") or "true").lower() not in ("0", "false", "none"):
            is_bold = True
    if is_bold:
        stripped = text.strip()
        if len(stripped) >= 2:
            lead = text[: len(text) - len(text.lstrip())]
            trail = text[len(text.rstrip()):]
            return f"{lead}**{stripped}**{trail}"
    return text


def _para_text(p: ET.Element) -> str:
    runs = []
    for child in p:
        if child.tag == W + "r":
            runs.append(_run_text(child))
        elif child.tag in (W + "hyperlink", W + "ins", W + "smartTag"):
            for r in child.iter(W + "r"):
                runs.append(_run_text(r))
    return "".join(runs).replace("\u00a0", " ").strip()


def _para_style(p: ET.Element) -> str:
    ppr = p.find(W + "pPr")
    if ppr is None:
        return ""
    style = ppr.find(W + "pStyle")
    return (style.attrib.get(W + "val") or "") if style is not None else ""


def _is_list(p: ET.Element) -> bool:
    ppr = p.find(W + "pPr")
    return bool(ppr is not None and ppr.find(W + "numPr") is not None)


def _clean_inline(text: str) -> str:
    text = re.sub(r"\*\*\s*\*\*", "", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def docx_to_markdown(path: str | Path) -> str:
    with zipfile.ZipFile(path) as z:
        if "word/document.xml" not in z.namelist():
            raise ValueError("Not a valid .docx file (word/document.xml missing)")
        root = ET.fromstring(z.read("word/document.xml"))
    body = root.find(W + "body")
    if body is None:
        return ""

    blocks: list[str] = []
    first_heading_seen = False

    def add_block(md: str) -> None:
        if blocks and blocks[-1] != "":
            blocks.append("")
        blocks.append(md)

    for el in body:
        if el.tag == W + "p":
            raw = _para_text(el)
            style = _para_style(el).lower()
            text = _clean_inline(raw)
            if not text or text in ("**", "***"):
                continue
            is_list_para = _is_list(el)
            bullet_char = text[:1] in ("▸", "•", "▪", "●", "◦", "‣", "-", "–", "—") and len(text) > 2
            if bullet_char:
                text = re.sub(r"^[▸•▪●◦‣\-–—]\s*", "", text).strip()
                text = re.sub(r"^\*\*(.*)\*\*$", r"\1", text)  # avoid fully-bold bullets
                add_block(f"- {text}")
            elif is_list_para:
                add_block(f"- {text}")
            elif "heading" in style or "title" in style or "subtitle" in style:
                clean = text.replace("**", "").strip()
                if not first_heading_seen:
                    add_block(f"# {clean}")
                    first_heading_seen = True
                else:
                    add_block(f"## {clean}")
            elif not first_heading_seen:
                clean = text.replace("**", "").strip()
                add_block(f"# {clean}")
                first_heading_seen = True
            elif len(text) <= 70 and text.replace("**", "").isupper() and not any(ch.isdigit() for ch in text) and "|" not in text:
                # ALL-CAPS section header (EXECUTIVE SUMMARY, EDUCATION, ...)
                add_block(f"## {text.replace('**', '').strip()}")
            else:
                add_block(text)
        elif el.tag == W + "tbl":
            rows: list[list[str]] = []
            for tr in el.findall(W + "tr"):
                cells = []
                for tc in tr.findall(W + "tc"):
                    cell_text = " ".join(_clean_inline(_para_text(p)) for p in tc.findall(W + "p"))
                    cell_text = norm_ws(cell_text.replace("**", "")).replace("|", "/")
                    cells.append(cell_text)
                if any(cells):
                    rows.append(cells)
            if rows:
                width = max(len(r) for r in rows)
                rows = [r + [""] * (width - len(r)) for r in rows]
                md_rows = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
                md_rows += ["| " + " | ".join(r) + " |" for r in rows[1:]]
                add_block("\n".join(md_rows))

    text = "\n".join(blocks)
    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
    return text


def import_resume_file(source: str | Path, dest: str | Path, *, backup: bool = True) -> dict[str, Any]:
    """Copy/convert a resume into base_resume.md. Returns info dict."""
    src = Path(source).expanduser().resolve()
    dst = Path(dest).expanduser()
    if not src.exists():
        raise FileNotFoundError(f"Resume file not found: {src}")
    ext = src.suffix.lower()
    if ext == ".docx":
        md = docx_to_markdown(src)
    elif ext in (".md", ".markdown", ".txt"):
        md = src.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n").strip() + "\n"
    else:
        raise ValueError("Unsupported resume format. Use .docx, .md or .txt (export PDFs to DOCX/text first).")
    if len(md.strip()) < 50 or " " not in md:
        raise ValueError("Extracted resume text looks empty; aborting import.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    backup_path = None
    if backup and dst.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_path = dst.with_name(f"{dst.stem}.backup-{stamp}{dst.suffix}")
        shutil.copy2(dst, backup_path)
    dst.write_text(md, encoding="utf-8")
    return {"dest": str(dst), "backup": str(backup_path) if backup_path else "", "chars": len(md)}


def extract_profile(md_text: str) -> dict[str, str]:
    """Best-effort contact details from the base resume markdown."""
    text = md_text or ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    name = ""
    for ln in lines[:5]:
        if ln.startswith("# "):
            name = ln[2:].strip().strip("*")
            break
    if not name and lines:
        name = re.sub(r"^#+\s*", "", lines[0]).replace("**", "").strip()
    if name and name.isupper():
        name = name.title()  # "DAYANAND THAKUR" → "Dayanand Thakur"

    email_m = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text)
    email = email_m.group(0) if email_m else ""

    phone = ""
    for m in re.finditer(r"(?:\+?\d[\d\s().\-]{8,17}\d)", text[:4000]):
        cand = m.group(0).strip()
        digits = re.sub(r"\D", "", cand)
        if 9 <= len(digits) <= 15:
            phone = cand
            break

    li_m = re.search(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[A-Za-z0-9_%.-]+", text)
    linkedin = li_m.group(0) if li_m else ""
    if linkedin and not linkedin.startswith("http"):
        linkedin = "https://" + linkedin

    website = ""
    for m in re.finditer(r"https?://[^\s)|,;]+", text[:4000]):
        url = m.group(0).rstrip(".,;)")
        if "linkedin.com" in url.lower() or "mailto:" in url.lower():
            continue
        website = url
        break

    location = ""
    header_lines = lines[:8]
    for ln in header_lines:
        if ln.startswith("#") or "linkedin.com" in ln.lower() or "@" in ln:
            # Contact line often contains "•" separators with location as one segment.
            segments = re.split(r"\s*[•|·]\s*", ln)
            for seg in segments:
                seg_clean = seg.strip().strip("*")
                if "," in seg_clean and "@" not in seg_clean and "http" not in seg_clean.lower() and "com" not in seg_clean.lower():
                    if re.search(r"[A-Za-z]{3,}", seg_clean) and not any(w in seg_clean.lower() for w in ("years", "experience", "summary")):
                        location = seg_clean
                        break
            if location:
                break
    if not location:
        # Fall back to a "City, Region, Country" segment in the first contact line.
        for ln in header_lines:
            for seg in re.split(r"\s*[•|·]\s*", ln):
                seg_clean = seg.strip().strip("*")
                if seg_clean.count(",") >= 1 and "@" not in seg_clean and "http" not in seg_clean.lower() and len(seg_clean) < 60:
                    if re.match(r"^[A-Z][A-Za-z .'-]+,\s*[A-Z][A-Za-z .'-]+", seg_clean):
                        location = seg_clean
                        break
            if location:
                break

    return {"name": name, "email": email, "phone": phone, "linkedin": linkedin,
            "website": website, "location": location}


def read_base_resume(resume_path: str | Path) -> str:
    p = Path(resume_path)
    if not p.exists():
        return ""
    return p.read_text(encoding="utf-8", errors="replace")
