from __future__ import annotations

from types import SimpleNamespace

import pytest

from app import gemini_client


@pytest.fixture(autouse=True)
def isolate_llm_env(monkeypatch):
    names = [
        "GEMINI_API_KEY",
        "GEMINI_API_KEY_FALLBACK",
        "GEMINI_API_KEYS",
        "GEMINI_API_KEY_2",
        "GEMINI_MODELS",
        "GEMINI_FALLBACK_MODELS",
        "GIGACHAT_API_KEY",
        "GIGACHAT_API_KEY_FALLBACK",
        "GIGACHAT_API_KEYS",
        "GIGACHAT_API_KEY_2",
        "GIGACHAT_MODEL",
    ]
    for name in names:
        monkeypatch.setenv(name, "")
    gemini_client._make_openai_client.cache_clear()
    gemini_client._GIGACHAT_TOKEN_CACHE.clear()


def _response(content: str):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content),
            )
        ]
    )


def _messages() -> list[dict[str, str]]:
    return [{"role": "user", "content": "Return JSON."}]


def test_gemini_fallback_uses_second_key_before_degrading_model(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEYS", "primary-key,fallback-key")
    monkeypatch.setenv("GEMINI_MODELS", "gemini-primary,gemini-lite")
    calls: list[tuple[str | None, str]] = []

    def fake_make_gemini_client(api_key=None, base_url=None):
        class FakeCompletions:
            def create(self, model, messages, temperature):
                calls.append((api_key, model))
                if api_key == "primary-key":
                    raise RuntimeError("quota exhausted")
                return _response('{"language": "ru", "routing": {"top3": []}}')

        return SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))

    monkeypatch.setattr(gemini_client, "make_gemini_client", fake_make_gemini_client)

    result = gemini_client.complete_chat_with_failover(
        primary_model="gemini-primary",
        messages=_messages(),
        temperature=0.2,
        require_json=True,
    )

    assert result.provider == "gemini"
    assert result.model == "gemini-primary"
    assert result.key_label == "key#2"
    assert calls == [
        ("primary-key", "gemini-primary"),
        ("fallback-key", "gemini-primary"),
    ]


def test_gemini_degrades_to_next_model_when_response_is_not_json(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "primary-key")
    monkeypatch.setenv("GEMINI_MODELS", "gemini-primary,gemini-lite")
    calls: list[tuple[str | None, str]] = []

    def fake_make_gemini_client(api_key=None, base_url=None):
        class FakeCompletions:
            def create(self, model, messages, temperature):
                calls.append((api_key, model))
                if model == "gemini-primary":
                    return _response("not json")
                return _response('{"language": "ru", "routing": {"top3": []}}')

        return SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))

    monkeypatch.setattr(gemini_client, "make_gemini_client", fake_make_gemini_client)

    result = gemini_client.complete_chat_with_failover(
        primary_model="gemini-primary",
        messages=_messages(),
        temperature=0.2,
        require_json=True,
    )

    assert result.provider == "gemini"
    assert result.model == "gemini-lite"
    assert calls == [
        ("primary-key", "gemini-primary"),
        ("primary-key", "gemini-lite"),
    ]


def test_failover_uses_gigachat_after_gemini_attempts_fail(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "primary-key")
    monkeypatch.setenv("GEMINI_MODELS", "gemini-primary")
    monkeypatch.setenv("GIGACHAT_API_KEY", "giga-key")
    monkeypatch.setenv("GIGACHAT_MODEL", "GigaChat")

    def fake_make_gemini_client(api_key=None, base_url=None):
        class FakeCompletions:
            def create(self, model, messages, temperature):
                raise RuntimeError("gemini unavailable")

        return SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))

    def fake_call_gigachat(attempt, messages, temperature):
        assert attempt.api_key == "giga-key"
        assert attempt.model == "GigaChat"
        return '{"language": "ru", "routing": {"top3": []}}'

    monkeypatch.setattr(gemini_client, "make_gemini_client", fake_make_gemini_client)
    monkeypatch.setattr(gemini_client, "_call_gigachat", fake_call_gigachat)

    result = gemini_client.complete_chat_with_failover(
        primary_model="gemini-primary",
        messages=_messages(),
        temperature=0.2,
        require_json=True,
    )

    assert result.provider == "gigachat"
    assert result.model == "GigaChat"
    assert result.key_label == "key#1"
