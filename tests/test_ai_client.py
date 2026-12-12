import pytest

from repair import ai_client
from repair.ai_client import AIClient, CallFailed, Provider, parse_json_object, providers_from_env
from scraper import common


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "DATA_DIR", tmp_path / "bronze")
    return tmp_path


def calls_log(sandbox):
    return common.read_jsonl(sandbox / "repair" / "ai_calls.jsonl")


GEMINI = Provider("gemini", "flash", "https://g", "k1", "gemini")
GROQ = Provider("groq", "llama", "https://q", "k2", "openai")


def gemini_reply(text):
    return {"candidates": [{"content": {"parts": [{"text": text}]}}],
            "usageMetadata": {"promptTokenCount": 900, "candidatesTokenCount": 20, "totalTokenCount": 920}}


def openai_reply(text):
    return {"choices": [{"message": {"content": text}}],
            "usage": {"prompt_tokens": 800, "completion_tokens": 15, "total_tokens": 815}}


def test_chain_order_and_skipping_providers_without_keys():
    env = {"GEMINI_API_KEY": "a", "MISTRAL_API_KEY": "b", "OLLAMA_MODEL": "qwen2.5"}
    assert [p.name for p in providers_from_env(env)] == ["gemini", "mistral", "ollama"]
    assert providers_from_env({}) == []
    full = {k: "x" for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "MISTRAL_API_KEY",
                             "GITHUB_MODELS_TOKEN", "OLLAMA_MODEL")}
    assert [p.name for p in providers_from_env(full)] == ["gemini", "groq", "openrouter", "mistral",
                                                          "github", "ollama"]
    assert providers_from_env(full)[2].model.endswith(":free")


def test_moves_on_after_rate_limit_and_logs_every_call(sandbox):
    seen = []

    def transport(url, body, headers, timeout):
        seen.append((url, headers))
        if url == "https://g":
            raise CallFailed("rate_limited", "HTTP 429")
        return openai_reply('{"price": "[data-testid=\\"p\\"]"}')

    value, provider = AIClient([GEMINI, GROQ], transport).ask("prompt", context={"purpose": "t"})
    assert value == {"price": '[data-testid="p"]'} and provider == "groq/llama"
    assert seen[0][1] == {"x-goog-api-key": "k1"}                       # key in a header, not the URL
    assert seen[1][1] == {"Authorization": "Bearer k2"}
    log = calls_log(sandbox)
    assert [(c["provider"], c["outcome"]) for c in log] == [("gemini", "rate_limited"), ("groq", "ok")]
    assert log[1]["tokens_total"] == 815 and log[1]["purpose"] == "t" and "prompt" not in log[1]


def test_gemini_request_shape_and_tokens(sandbox):
    captured = {}

    def transport(url, body, headers, timeout):
        captured.update(body)
        return gemini_reply('{"price": "#p"}')

    AIClient([GEMINI], transport).ask("hi", schema={"type": "OBJECT"})
    assert captured["generationConfig"]["responseMimeType"] == "application/json"
    assert captured["generationConfig"]["responseSchema"] == {"type": "OBJECT"}
    assert calls_log(sandbox)[0]["tokens_total"] == 920


def test_all_providers_failing_raises(sandbox):
    def transport(url, body, headers, timeout):
        raise CallFailed("timeout", "no answer")

    with pytest.raises(CallFailed) as exc:
        AIClient([GEMINI, GROQ], transport).ask("p")
    assert exc.value.outcome == "all_failed" and len(calls_log(sandbox)) == 2


def test_no_provider_configured(sandbox):
    with pytest.raises(CallFailed) as exc:
        AIClient([], lambda *a: {}).ask("p")
    assert exc.value.outcome == "no_provider"


def test_json_is_read_even_inside_code_fences():
    assert parse_json_object('```json\n{"price": "#a"}\n```') == {"price": "#a"}
    for bad in ("no json here", "[1, 2]", "{broken"):
        with pytest.raises(CallFailed):
            parse_json_object(bad)


def test_http_errors_are_mapped_without_leaking_the_url(monkeypatch):
    import io
    import urllib.error

    def fake_urlopen(request, timeout):
        raise urllib.error.HTTPError("https://secret?key=abc", 429, "Too Many", {}, io.BytesIO(b"quota"))

    monkeypatch.setattr(ai_client.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(CallFailed) as exc:
        ai_client.http_post("https://secret?key=abc", {}, {}, 5)
    assert exc.value.outcome == "rate_limited" and "secret" not in str(exc.value)
