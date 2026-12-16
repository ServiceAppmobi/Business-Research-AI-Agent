"""Chinese AI provider: selection, sanitising, mocked HTTP, Gemini fallback."""
import io
import json
import urllib.error

import pytest

from app import agent, ai_provider
from app.config import settings


@pytest.fixture(autouse=True)
def clean_keys(monkeypatch):
    for attr, value in [
        ("ai_text_provider", "auto"), ("qwen_api_key", ""), ("deepseek_api_key", ""),
        ("qwen_base_url", ai_provider.QWEN_BASE_URL), ("qwen_model", "qwen-flash"),
        ("deepseek_base_url", ai_provider.DEEPSEEK_BASE_URL), ("deepseek_model", "deepseek-chat"),
        ("gemini_api_key", ""), ("gemini_model", "gemini-test"),
    ]:
        monkeypatch.setattr(settings, attr, value)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def mock_http(monkeypatch, content='{"ok": true}', capture=None):
    def fake_urlopen(req, timeout=None):
        if capture is not None:
            capture["url"] = req.full_url
            capture["headers"] = dict(req.headers)
            capture["payload"] = json.loads(req.data.decode("utf-8"))
        body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        return FakeResponse(body)
    monkeypatch.setattr(ai_provider.urllib.request, "urlopen", fake_urlopen)


def test_sanitize_strips_email_and_phone_keeps_stats():
    text = "Contact jan@example.com or +55 11 98765-4321; market grew 12% in 2026 to 4900 PLN."
    out = ai_provider.sanitize_for_chinese_ai(text)
    assert "jan@example.com" not in out and "98765" not in out
    assert "[email]" in out and "[phone]" in out
    assert "2026" in out and "4900" in out


def test_no_chinese_key_means_no_provider():
    assert ai_provider.chinese_provider() is None


def test_qwen_preferred_with_singapore_defaults(monkeypatch):
    monkeypatch.setattr(settings, "qwen_api_key", "q-test")
    monkeypatch.setattr(settings, "deepseek_api_key", "d-test")
    name, base, _key, model = ai_provider.chinese_provider()
    assert (name, model) == ("qwen", "qwen-flash")
    assert base == "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"


def test_deepseek_and_env_overrides_and_disable(monkeypatch):
    monkeypatch.setattr(settings, "deepseek_api_key", "d-test")
    monkeypatch.setattr(settings, "deepseek_model", "deepseek-custom")
    name, base, _key, model = ai_provider.chinese_provider()
    assert (name, base, model) == ("deepseek", "https://api.deepseek.com", "deepseek-custom")
    monkeypatch.setattr(settings, "ai_text_provider", "gemini")
    assert ai_provider.chinese_provider() is None


def test_chinese_chat_json_posts_sanitized_openai_payload(monkeypatch):
    monkeypatch.setattr(settings, "qwen_api_key", "q-test")
    capture = {}
    mock_http(monkeypatch, capture=capture)
    text, engine, error = ai_provider.chinese_chat_json("mail me at a@b.com, call 555-123-4567")
    assert (text, engine, error) == ('{"ok": true}', "qwen", None)
    assert capture["url"].endswith("/compatible-mode/v1/chat/completions")
    assert capture["payload"]["model"] == "qwen-flash"
    sent = capture["payload"]["messages"][1]["content"]
    assert "a@b.com" not in sent and "555-123-4567" not in sent


def test_generate_json_uses_chinese_first(monkeypatch):
    monkeypatch.setattr(settings, "deepseek_api_key", "d-test")
    mock_http(monkeypatch, content='{"from": "deepseek"}')
    data, engine = agent._generate_json("prompt")
    assert data == {"from": "deepseek"} and engine == "deepseek"


def test_generate_json_falls_back_to_gemini_on_http_error(monkeypatch):
    monkeypatch.setattr(settings, "qwen_api_key", "q-test")
    monkeypatch.setattr(settings, "gemini_api_key", "g-test")

    def boom(req, timeout=None):
        raise urllib.error.URLError("down")
    monkeypatch.setattr(ai_provider.urllib.request, "urlopen", boom)

    class FakeModels:
        def generate_content(self, **kwargs):
            assert kwargs["model"] == "gemini-test"
            return type("R", (), {"text": '{"from": "gemini"}'})()

    class FakeClient:
        def __init__(self, api_key=None):
            self.models = FakeModels()
    monkeypatch.setattr(agent.genai, "Client", FakeClient)
    data, engine = agent._generate_json("prompt")
    assert data == {"from": "gemini"} and engine == "gemini"


def test_generate_json_no_provider_raises():
    with pytest.raises(RuntimeError, match="No AI provider"):
        agent._generate_json("prompt")
