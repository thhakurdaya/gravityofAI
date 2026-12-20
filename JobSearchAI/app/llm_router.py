"""Local-first multi-provider AI router: Ollama -> Gemini -> OpenRouter free chain -> zero-token heuristic."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .config import DEFAULT_OLLAMA_MODELS, Settings, get_settings
from .util import HttpError, extract_json, http_json, http_request, truncate

_UNSET = object()


class ProviderError(Exception):
    """Internal error raised when one provider fails; the router moves to the next provider."""


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str = ""
    fallback: bool = False
    error: str = ""
    latency_ms: int = 0
    attempts: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.provider}:{self.model}" if self.model else self.provider


@dataclass
class LLMRouter:
    settings: Settings = field(default_factory=get_settings)

    def __post_init__(self) -> None:
        self._ollama_model: Any = _UNSET
        self._ollama_checked_at: float = 0.0
        self._ollama_error: str = ""
        self.last_attempts: list[str] = []

    # ------------------------------------------------------------------
    # Provider order / status
    # ------------------------------------------------------------------
    def provider_order(self) -> list[str]:
        s = self.settings
        order: list[str] = []
        for p in s.llm_providers:
            p = (p or "").strip().lower()
            if p == "ollama" and not s.ollama_enabled:
                continue
            if p == "gemini" and not s.gemini_api_key:
                continue
            if p == "openrouter" and not s.openrouter_api_key:
                continue
            if p in ("ollama", "gemini", "openrouter") and p not in order:
                order.append(p)
        return order

    def _ollama_model_name(self, refresh: bool = False) -> str | None:
        """Detect an installed Ollama model (prefer the configured one). Cached briefly."""
        now = time.monotonic()
        if not refresh and self._ollama_model is not _UNSET and (now - self._ollama_checked_at) < 15:
            return self._ollama_model  # type: ignore[return-value]
        s = self.settings
        self._ollama_checked_at = now
        self._ollama_model = None
        self._ollama_error = ""
        try:
            data = http_json(f"{s.ollama_url}/api/tags", timeout=2.5, retries=0)
        except Exception as exc:  # noqa: BLE001 - Ollama not running is normal
            self._ollama_error = f"Ollama unreachable at {s.ollama_url}: {truncate(str(exc), 140)}"
            return None
        installed: list[str] = []
        for m in (data.get("models") or []) if isinstance(data, dict) else []:
            name = (m.get("name") or m.get("model") or "").strip() if isinstance(m, dict) else ""
            if name:
                installed.append(name)
        if not installed:
            self._ollama_error = "Ollama is running but has no models installed (try: ollama pull qwen2.5:7b)"
            return None

        def base(n: str) -> str:
            return n[:-7] if n.endswith(":latest") else n

        installed_bases = {base(n): n for n in installed}
        wanted = [s.ollama_model, *DEFAULT_OLLAMA_MODELS]
        for w in wanted:
            wb = base(w)
            if w in installed:
                self._ollama_model = w
                break
            if wb in installed_bases:
                self._ollama_model = installed_bases[wb]
                break
            # Also accept versioned tags like qwen2.5:7b-instruct when the base matches.
            match = next((n for n in installed if base(n).split("-")[0] == wb), None)
            if match:
                self._ollama_model = match
                break
        if self._ollama_model is None:
            candidates = [n for n in installed if "embed" not in n.lower() and "nomic" not in n.lower()]
            self._ollama_model = candidates[0] if candidates else installed[0]
        return self._ollama_model  # type: ignore[return-value]

    def status(self, refresh: bool = True) -> dict[str, Any]:
        s = self.settings
        order = self.provider_order()
        info: dict[str, Any] = {"order": order, "heuristic": True, "active": order[0] if order else "heuristic"}
        if s.ollama_enabled:
            model = self._ollama_model_name(refresh=refresh) if refresh else (self._ollama_model if self._ollama_model is not _UNSET else None)
            info["ollama"] = {
                "enabled": True, "reachable": bool(model), "selected_model": model or "",
                "configured_model": s.ollama_model, "url": s.ollama_url,
                "error": "" if model else (self._ollama_error or "not checked"),
            }
        else:
            info["ollama"] = {"enabled": False, "reachable": False, "selected_model": "", "configured_model": s.ollama_model,
                              "url": s.ollama_url, "error": "disabled"}
        key = s.gemini_api_key
        info["gemini"] = {
            "configured": bool(key), "model": s.gemini_model,
            "fallbacks": list(s.gemini_fallback_models),
            "key_kind": ("AQ" if key.startswith("AQ.") else ("AIza" if key.startswith("AIza") else ("custom" if key else ""))),
        }
        info["openrouter"] = {"configured": bool(s.openrouter_api_key), "models": list(s.openrouter_models)}
        return info

    @staticmethod
    def describe_status(info: dict[str, Any]) -> str:
        parts = []
        ol = info.get("ollama", {})
        if ol.get("enabled"):
            parts.append(f"Ollama: {'ready (' + ol['selected_model'] + ')' if ol.get('reachable') else 'not available'}")
        if info.get("gemini", {}).get("configured"):
            parts.append(f"Gemini: configured ({info['gemini']['model']})")
        if info.get("openrouter", {}).get("configured"):
            parts.append(f"OpenRouter: configured ({len(info['openrouter']['models'])} free models)")
        parts.append("Heuristic fallback: always on")
        return " | ".join(parts)

    # ------------------------------------------------------------------
    # Public completion API
    # ------------------------------------------------------------------
    def complete(self, system: str, prompt: str, *, heuristic: Callable[[], Any] | None = None,
                 temperature: float = 0.3, max_tokens: int | None = None, json_mode: bool = False,
                 timeout: float | None = None) -> LLMResult:
        """Try providers in order; fall back to zero-token heuristic if all fail."""
        s = self.settings
        start = time.monotonic()
        max_tok = int(max_tokens or s.llm_max_tokens)
        attempts: list[str] = []
        last_error = ""

        for provider in self.provider_order():
            p_start = time.monotonic()
            try:
                if provider == "ollama":
                    model = self._ollama_model_name()
                    if not model:
                        raise ProviderError(self._ollama_error or "Ollama not available")
                    text = self._call_ollama(model, system, prompt, temperature, max_tok, timeout or s.ollama_timeout)
                elif provider == "gemini":
                    model, text = self._call_gemini(system, prompt, temperature, max_tok, json_mode, timeout or s.gemini_timeout)
                elif provider == "openrouter":
                    model, text = self._call_openrouter(system, prompt, temperature, max_tok, timeout or s.openrouter_timeout)
                else:
                    continue
                if not (text or "").strip():
                    raise ProviderError(f"{provider} returned empty response")
                if json_mode:
                    extract_json(text)  # raises ValueError if malformed -> try next provider
                attempts.append(f"{provider}:{model}:ok:{int((time.monotonic() - p_start) * 1000)}ms")
                self.last_attempts = attempts
                return LLMResult(text=text.strip(), provider=provider, model=model,
                                 latency_ms=int((time.monotonic() - start) * 1000), attempts=attempts)
            except Exception as exc:  # noqa: BLE001 - any provider failure moves to the next
                msg = truncate(str(exc), 240)
                last_error = f"{provider}: {msg}"
                attempts.append(f"{provider}:fail:{msg}")
                continue

        # Zero-token heuristic fallback.
        if heuristic is not None:
            try:
                data = heuristic()
            except Exception as exc:  # noqa: BLE001
                raise RuntimeError(f"All LLM providers failed ({last_error}); heuristic also failed: {exc}") from exc
            if isinstance(data, str):
                text = data
            else:
                text = json.dumps(data, ensure_ascii=False, indent=2, default=str)
            if json_mode:
                try:
                    extract_json(text)
                except ValueError as exc:
                    raise RuntimeError(f"Heuristic fallback did not return valid JSON: {exc}") from exc
            attempts.append("heuristic:ok")
            self.last_attempts = attempts
            return LLMResult(
                text=text, provider="heuristic", model="zero-token", fallback=True,
                error=truncate(last_error, 500), latency_ms=int((time.monotonic() - start) * 1000),
                attempts=attempts,
            )

        attempts.append("no-heuristic")
        self.last_attempts = attempts
        raise RuntimeError(f"No LLM provider succeeded and no heuristic fallback was provided. Last error: {last_error}")

    def complete_json(self, system: str, prompt: str, *, heuristic: Callable[[], Any] | None = None,
                      temperature: float = 0.2, max_tokens: int | None = None,
                      timeout: float | None = None) -> tuple[Any, LLMResult]:
        result = self.complete(system, prompt, heuristic=heuristic, temperature=temperature,
                               max_tokens=max_tokens, json_mode=True, timeout=timeout)
        return extract_json(result.text), result

    # ------------------------------------------------------------------
    # Ollama
    # ------------------------------------------------------------------
    def _call_ollama(self, model: str, system: str, prompt: str, temperature: float,
                     max_tokens: int, timeout: float) -> str:
        s = self.settings
        body = {
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "options": {"temperature": float(temperature), "num_predict": int(max_tokens)},
            "keep_alive": "5m",
            # Thinking models (qwen3 / qwen3.5 / deepseek-r1 / gpt-oss ...) otherwise spend the
            # whole token budget on hidden reasoning and return empty content (or time out).
            "think": False,
        }
        try:
            data = http_json(f"{s.ollama_url}/api/chat", method="POST", json_body=body,
                             timeout=timeout, retries=0)
        except HttpError as exc:
            # Older Ollama builds / models that reject the field: retry once without it.
            if exc.status == 400 and "think" in (exc.body or "").lower():
                body.pop("think", None)
                data = http_json(f"{s.ollama_url}/api/chat", method="POST", json_body=body,
                                 timeout=timeout, retries=0)
            else:
                raise
        if isinstance(data, dict):
            msg = data.get("message") or {}
            content = msg.get("content") if isinstance(msg, dict) else ""
            if not content:
                content = data.get("response") or ""
            return str(content or "")
        raise ProviderError("Unexpected Ollama response")

    # ------------------------------------------------------------------
    # Google Gemini (AIza... and AQ.... keys both via x-goog-api-key)
    # ------------------------------------------------------------------
    def _call_gemini(self, system: str, prompt: str, temperature: float, max_tokens: int,
                     json_mode: bool, timeout: float) -> tuple[str, str]:
        s = self.settings
        models: list[str] = []
        for m in [s.gemini_model, *s.gemini_fallback_models]:
            if m and m not in models:
                models.append(m)
        errors: list[str] = []
        for model in models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            headers = {"x-goog-api-key": s.gemini_api_key, "Content-Type": "application/json", "Accept": "application/json"}
            gen_cfg: dict[str, Any] = {"temperature": float(temperature), "maxOutputTokens": int(max_tokens)}
            if json_mode:
                gen_cfg["responseMimeType"] = "application/json"
            body: dict[str, Any] = {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": gen_cfg,
            }
            if system:
                body["systemInstruction"] = {"parts": [{"text": system}]}
            use_thinking_off = ("2.5" in model and "flash" in model)
            if use_thinking_off:
                gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
            try:
                try:
                    _, raw, _ = http_request(url, method="POST", headers=headers, json_body=body,
                                             timeout=timeout, retries=0)
                except HttpError as exc:
                    # Some Flash variants reject thinkingConfig; retry once without it.
                    if use_thinking_off and exc.status == 400 and "thinking" in (exc.body or "").lower():
                        gen_cfg.pop("thinkingConfig", None)
                        _, raw, _ = http_request(url, method="POST", headers=headers, json_body=body,
                                                 timeout=timeout, retries=0)
                    else:
                        raise
                data = json.loads(raw.decode("utf-8", errors="replace"))
            except HttpError as exc:
                errors.append(f"{model}: {truncate(str(exc), 160)}")
                if exc.status in (400, 401, 403):
                    # Invalid key or malformed request - other models will not help either.
                    break
                continue  # 404 model retired / 429 quota -> next model
            except (json.JSONDecodeError, ValueError) as exc:
                errors.append(f"{model}: bad JSON response ({exc})")
                continue

            if not isinstance(data, dict):
                errors.append(f"{model}: unexpected response")
                continue
            if data.get("promptFeedback") and data["promptFeedback"].get("blockReason"):
                raise ProviderError(f"Gemini blocked the prompt: {data['promptFeedback']['blockReason']}")
            candidates = data.get("candidates") or []
            if not candidates:
                errors.append(f"{model}: no candidates returned")
                continue
            parts = ((candidates[0] or {}).get("content") or {}).get("parts") or []
            text = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict) and not p.get("thought"))
            if not text.strip():
                finish = (candidates[0] or {}).get("finishReason", "")
                errors.append(f"{model}: empty response (finishReason={finish or 'unknown'})")
                continue
            return model, text
        raise ProviderError("; ".join(errors) or "Gemini call failed")

    # ------------------------------------------------------------------
    # OpenRouter free-model fallback chain
    # ------------------------------------------------------------------
    def _call_openrouter(self, system: str, prompt: str, temperature: float, max_tokens: int,
                         timeout: float) -> tuple[str, str]:
        s = self.settings
        url = "https://openrouter.ai/api/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {s.openrouter_api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "HTTP-Referer": s.web_base_url or "http://127.0.0.1:8000",
            "X-Title": "JobSearchAI",
        }
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        errors: list[str] = []
        for model in s.openrouter_models:
            body = {"model": model, "messages": messages, "temperature": float(temperature),
                    "max_tokens": int(max_tokens)}
            try:
                data = http_json(url, method="POST", headers=headers, json_body=body, timeout=timeout, retries=0)
            except HttpError as exc:
                errors.append(f"{model}: {truncate(str(exc), 140)}")
                if exc.status in (401, 403):
                    break  # bad key
                continue  # rate limit / model retired / provider error -> next free model
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{model}: {truncate(str(exc), 140)}")
                continue
            if not isinstance(data, dict):
                errors.append(f"{model}: unexpected response")
                continue
            if data.get("error"):
                err = data["error"]
                msg = err.get("message") if isinstance(err, dict) else str(err)
                errors.append(f"{model}: {truncate(str(msg), 140)}")
                continue
            choices = data.get("choices") or []
            if not choices:
                errors.append(f"{model}: no choices")
                continue
            message = (choices[0] or {}).get("message") or {}
            text = str(message.get("content") or "")
            if not text.strip():
                errors.append(f"{model}: empty content")
                continue
            return model, text
        raise ProviderError("; ".join(errors) or "OpenRouter call failed")


def router_status(settings: Settings | None = None) -> dict[str, Any]:
    router = LLMRouter(settings or get_settings())
    return router.status()
