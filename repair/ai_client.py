"""Ask a free AI model for JSON, trying providers in order until one answers.

Chain (CLAUDE.md): Gemini -> Groq -> OpenRouter (:free model) -> Mistral -> GitHub Models -> Ollama.
A provider without a key in .env is skipped. After a 429 (rate limit), a timeout, a 5xx or a
network error we move on to the next provider; other errors also move on, but are logged as errors.
Gemini uses its own API; all the others use the OpenAI-compatible /chat/completions format.
Standard library only (urllib), no SDKs.

Every call is logged to data/repair/ai_calls.jsonl: time, provider, model, tokens, seconds, result.
The prompt itself is not logged (it can be large), only its size.

PRIVACY RULE: callers send public marketplace HTML only. Never own-sales / client data.

.env keys (all optional except one provider):
    GEMINI_API_KEY [GEMINI_MODEL]   GROQ_API_KEY [GROQ_MODEL]   OPENROUTER_API_KEY [OPENROUTER_MODEL]
    MISTRAL_API_KEY [MISTRAL_MODEL] GITHUB_MODELS_TOKEN [GITHUB_MODELS_MODEL]   OLLAMA_MODEL [OLLAMA_URL]
"""
from __future__ import annotations

import json
import logging
import os
import re
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Optional

from scraper import common
from scraper.common import utc_now

log = logging.getLogger("ai_client")
TIMEOUT_S = 120


@dataclass
class Provider:
    name: str
    model: str
    url: str
    key: str                                  # "" for Ollama (local, no key)
    kind: str                                 # "gemini" | "openai"


def providers_from_env(env: Optional[dict[str, str]] = None) -> list[Provider]:
    """The configured providers, in chain order. Missing keys = provider skipped."""
    e = os.environ if env is None else env
    get = lambda k, d="": (e.get(k) or d).strip()   # noqa: E731
    out: list[Provider] = []
    if get("GEMINI_API_KEY"):
        model = get("GEMINI_MODEL", "gemini-3.5-flash-lite")
        out.append(Provider("gemini", model,
                            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                            get("GEMINI_API_KEY"), "gemini"))
    table = [("groq", "GROQ_API_KEY", "GROQ_MODEL", "llama-3.3-70b-versatile",
              "https://api.groq.com/openai/v1/chat/completions"),
             ("openrouter", "OPENROUTER_API_KEY", "OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free",
              "https://openrouter.ai/api/v1/chat/completions"),
             ("mistral", "MISTRAL_API_KEY", "MISTRAL_MODEL", "mistral-small-latest",
              "https://api.mistral.ai/v1/chat/completions"),
             ("github", "GITHUB_MODELS_TOKEN", "GITHUB_MODELS_MODEL", "openai/gpt-4.1-mini",
              "https://models.github.ai/inference/chat/completions")]
    for name, key_var, model_var, default_model, url in table:
        if get(key_var):
            out.append(Provider(name, get(model_var, default_model), url, get(key_var), "openai"))
    if get("OLLAMA_MODEL"):
        base = get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
        out.append(Provider("ollama", get("OLLAMA_MODEL"), f"{base}/v1/chat/completions", "", "openai"))
    return out


class CallFailed(RuntimeError):
    def __init__(self, outcome: str, detail: str) -> None:
        super().__init__(f"{outcome}: {detail}")
        self.outcome = outcome                # rate_limited | timeout | server_error | network | error


Transport = Callable[[str, dict[str, Any], dict[str, str], float], dict[str, Any]]


def http_post(url: str, body: dict[str, Any], headers: dict[str, str], timeout: float) -> dict[str, Any]:
    """POST JSON, return JSON. Errors never include the URL or key."""
    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200]
        outcome = "rate_limited" if exc.code == 429 else ("server_error" if exc.code >= 500 else "error")
        raise CallFailed(outcome, f"HTTP {exc.code}: {detail}") from None
    except (TimeoutError, socket.timeout):
        raise CallFailed("timeout", f"no answer in {timeout:.0f} s") from None
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise CallFailed("timeout", f"no answer in {timeout:.0f} s") from None
        raise CallFailed("network", str(exc.reason)[:200]) from None
    except (ConnectionError, ValueError) as exc:
        raise CallFailed("network", type(exc).__name__) from None


def _request(p: Provider, prompt: str, schema: Optional[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, str]]:
    if p.kind == "gemini":
        config: dict[str, Any] = {"responseMimeType": "application/json", "temperature": 0}
        if schema:
            config["responseSchema"] = schema
        return ({"contents": [{"parts": [{"text": prompt}]}], "generationConfig": config},
                {"x-goog-api-key": p.key})                     # key in a header, never in the URL
    body = {"model": p.model, "temperature": 0, "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": "Reply with one JSON object only."},
                         {"role": "user", "content": prompt}]}
    return body, ({"Authorization": f"Bearer {p.key}"} if p.key else {})


def _read_reply(p: Provider, reply: dict[str, Any]) -> tuple[str, dict[str, Optional[int]]]:
    try:
        if p.kind == "gemini":
            u = reply.get("usageMetadata", {})
            text = reply["candidates"][0]["content"]["parts"][0]["text"]
            return text, {"tokens_in": u.get("promptTokenCount"), "tokens_out": u.get("candidatesTokenCount"),
                          "tokens_total": u.get("totalTokenCount")}
        u = reply.get("usage") or {}
        text = reply["choices"][0]["message"]["content"]
        return text, {"tokens_in": u.get("prompt_tokens"), "tokens_out": u.get("completion_tokens"),
                      "tokens_total": u.get("total_tokens")}
    except (KeyError, IndexError, TypeError):
        raise CallFailed("error", "reply had no text") from None


def parse_json_object(text: str) -> dict[str, Any]:
    """The first JSON object in the model's reply (some models wrap it in ```json fences)."""
    text = text.strip()
    try:
        value = json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise CallFailed("bad_json", "no JSON object in the reply") from None
        try:
            value = json.loads(m.group(0))
        except ValueError:
            raise CallFailed("bad_json", "reply is not valid JSON") from None
    if not isinstance(value, dict):
        raise CallFailed("bad_json", "reply is JSON but not an object")
    return value


def log_call(entry: dict[str, Any]) -> None:
    path = common.DATA_DIR.parent / "repair" / "ai_calls.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


class AIClient:
    """ask(prompt) -> (JSON object, provider name). Raises CallFailed if every provider failed."""

    def __init__(self, providers: Optional[list[Provider]] = None, transport: Transport = http_post,
                 timeout: float = TIMEOUT_S) -> None:
        self.providers = providers_from_env() if providers is None else providers
        self.transport = transport
        self.timeout = timeout

    def ask(self, prompt: str, schema: Optional[dict[str, Any]] = None,
            context: Optional[dict[str, Any]] = None) -> tuple[dict[str, Any], str]:
        if not self.providers:
            raise CallFailed("no_provider", "no AI key in .env (GEMINI_API_KEY, GROQ_API_KEY, ...)")
        errors = []
        for p in self.providers:
            entry: dict[str, Any] = {"called_at": utc_now().isoformat(), "provider": p.name, "model": p.model,
                                     "prompt_chars": len(prompt), **(context or {})}
            t0 = time.monotonic()
            try:
                body, headers = _request(p, prompt, schema)
                text, usage = _read_reply(p, self.transport(p.url, body, headers, self.timeout))
                entry.update(usage)
                value = parse_json_object(text)
            except CallFailed as exc:
                entry.update(outcome=exc.outcome, detail=str(exc)[:300], seconds=round(time.monotonic() - t0, 1))
                log_call(entry)
                (log.warning if exc.outcome in ("rate_limited", "timeout", "server_error", "network")
                 else log.error)("AI call: provider=%s model=%s %s -> next provider", p.name, p.model, exc)
                errors.append(f"{p.name}: {exc.outcome}")
                continue
            entry.update(outcome="ok", seconds=round(time.monotonic() - t0, 1))
            log_call(entry)
            log.info("AI call: provider=%s model=%s tokens=%s ok", p.name, p.model, entry.get("tokens_total"))
            return value, f"{p.name}/{p.model}"
        raise CallFailed("all_failed", ", ".join(errors))
