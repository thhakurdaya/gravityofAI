"""Local-first LLM router: Ollama (local open models) -> Gemini -> OpenRouter free -> Heuristic fallback.

Uses Python standard library HTTP so no extra SDKs or Node.js are required.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str] | None = None, timeout: int = 90) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def ollama_available(base_url: str = "http://localhost:11434") -> bool:
    try:
        req = urllib.request.Request(f"{base_url.rstrip('/')}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


def _call_ollama(cfg: dict, prompt: str, system: str = "", temperature: float = 0.2) -> str:
    base_url = (cfg.get("ollama_base_url") or "http://localhost:11434").rstrip("/")
    model = cfg.get("ollama_model") or "qwen2.5:7b"
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    resp = _post_json(
        f"{base_url}/api/chat",
        {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature},
        },
        timeout=120,
    )
    return (resp.get("message") or {}).get("content", "").strip()


def _call_gemini(cfg: dict, prompt: str, system: str = "", temperature: float = 0.2) -> str:
    api_key = os.getenv("GEMINI_API_KEY") or cfg.get("gemini_api_key") or ""
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")
    model = cfg.get("gemini_model") or "gemini-2.0-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload: dict[str, Any] = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature},
    }
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    # Use header x-goog-api-key (works cleanly with both AIza and AQ. auth keys)
    resp = _post_json(url, payload, headers={"x-goog-api-key": api_key}, timeout=90)
    candidates = resp.get("candidates") or []
    if not candidates:
        raise RuntimeError("Gemini returned no candidates")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts).strip()


def _call_openrouter(cfg: dict, prompt: str, system: str = "", temperature: float = 0.2) -> str:
    api_key = os.getenv("OPENROUTER_API_KEY") or cfg.get("openrouter_api_key") or ""
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY not set")
    primary = cfg.get("openrouter_model") or "meta-llama/llama-3.3-70b-instruct:free"
    fallbacks = cfg.get("openrouter_fallback_models") or []
    models = [primary] + [m for m in fallbacks if m != primary]
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    last_err = None
    for model in models:
        try:
            resp = _post_json(
                "https://openrouter.ai/api/v1/chat/completions",
                {"model": model, "messages": messages, "temperature": temperature},
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=90,
            )
            choices = resp.get("choices") or []
            if choices:
                return (choices[0].get("message") or {}).get("content", "").strip()
        except Exception as e:
            last_err = e
    raise RuntimeError(f"All OpenRouter free models failed: {last_err}")


def detect_active_provider(cfg: dict) -> str:
    pref = (cfg.get("llm_provider") or "auto").lower()
    has_ollama = ollama_available(cfg.get("ollama_base_url", "http://localhost:11434"))
    has_gemini = bool(os.getenv("GEMINI_API_KEY") or cfg.get("gemini_api_key"))
    has_or = bool(os.getenv("OPENROUTER_API_KEY") or cfg.get("openrouter_api_key"))

    if pref == "hybrid":
        if has_ollama and has_gemini:
            return f"hybrid (ollama:{cfg.get('ollama_model', 'qwen3.5:4b')} + gemini)"
        if has_ollama:
            return f"ollama:{cfg.get('ollama_model', 'qwen3.5:4b')}"
        if has_gemini:
            return "gemini"
        if has_or:
            return "openrouter"
        return "heuristic"
    if pref in ("ollama", "gemini", "openrouter", "heuristic"):
        return pref
    if has_ollama:
        return "ollama"
    if has_gemini:
        return "gemini"
    if has_or:
        return "openrouter"
    return "heuristic"


def get_provider_order(cfg: dict, task: str = "general") -> list[str]:
    pref = (cfg.get("llm_provider") or "hybrid").lower()
    if pref in ("ollama", "gemini", "openrouter"):
        return [pref]
    if pref == "heuristic":
        return []
    routing = cfg.get("task_routing") or {}
    if task in routing and isinstance(routing[task], list):
        order = list(routing[task])
        if "openrouter" not in order:
            order.append("openrouter")
        return order
    if task in ("tailor", "revise"):
        return ["gemini", "ollama", "openrouter"]
    return ["ollama", "gemini", "openrouter"]


def generate_text(
    cfg: dict,
    prompt: str,
    system: str = "",
    temperature: float = 0.2,
    task: str = "general",
) -> tuple[str, str]:
    """Route generation by task (hybrid: Ollama for bulk scoring/extraction, Gemini for writing/revisions)."""
    order = get_provider_order(cfg, task=task)

    for provider in order:
        try:
            if provider == "ollama":
                if not ollama_available(cfg.get("ollama_base_url", "http://localhost:11434")):
                    continue
                model_name = cfg.get("ollama_model", "qwen3.5:4b")
                return _call_ollama(cfg, prompt, system, temperature), f"ollama:{model_name}"
            if provider == "gemini":
                return _call_gemini(cfg, prompt, system, temperature), f"gemini:{cfg.get('gemini_model', 'gemini-2.0-flash')}"
            if provider == "openrouter":
                return _call_openrouter(cfg, prompt, system, temperature), f"openrouter:{cfg.get('openrouter_model', 'free')}"
        except (urllib.error.URLError, RuntimeError, TimeoutError, json.JSONDecodeError):
            continue

    raise RuntimeError("No LLM backend available (install Ollama locally or set GEMINI_API_KEY / OPENROUTER_API_KEY).")


def heuristic_score_job(job: dict[str, Any], resume_text: str, target_roles: list[str]) -> dict[str, Any]:
    """Zero-token local keyword scorer used when no LLM is configured yet."""
    title = (job.get("title") or "").lower()
    jd = (job.get("jd_text") or "").lower()
    resume_words = set(re.findall(r"\b[a-z][a-z0-9+#.-]{2,}\b", resume_text.lower()))
    jd_words = set(re.findall(r"\b[a-z][a-z0-9+#.-]{2,}\b", jd))

    stop = {
        "the", "and", "for", "with", "that", "this", "you", "your", "are", "will", "from",
        "have", "has", "our", "not", "all", "can", "about", "who", "more", "what", "into",
        "work", "team", "role", "experience", "years", "strong", "ability", "including",
    }
    meaningful_jd = jd_words - stop
    overlap = sorted(meaningful_jd & resume_words)

    score = 45
    if any(r.lower() in title for r in target_roles):
        score += 20
    if any(k in title for k in ("group product", "principal product", "staff product", "head of product", "director")):
        score += 8
    score += min(25, len(overlap) // 2)
    score = max(0, min(98, score))

    skills = ", ".join(overlap[:8]) if overlap else "product, strategy"
    return {
        "score": score,
        "key_skills": skills,
        "reason": f"Local keyword match ({len(overlap)} overlapping terms with your resume).",
        "worth_applying": score >= 60,
    }
