"""The OpenAI-compatible clients the durable sessions run their turns on: keys, base URLs, timeouts."""

from __future__ import annotations

import pytest

from harness_bridge import _harness_openai as H


def test_client_uses_a_bounded_request_timeout_by_default(monkeypatch):
    captured = {}

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr("openai.AsyncOpenAI", FakeAsyncOpenAI)
    monkeypatch.setenv("ARK_API_KEY", "k")
    monkeypatch.delenv("OPENAI_AGENTS_REQUEST_TIMEOUT_S", raising=False)
    H._client()
    assert captured["timeout"] == 900.0


def test_client_request_timeout_is_env_overridable(monkeypatch):
    captured = {}

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr("openai.AsyncOpenAI", FakeAsyncOpenAI)
    monkeypatch.setenv("ARK_API_KEY", "k")
    monkeypatch.setenv("OPENAI_AGENTS_REQUEST_TIMEOUT_S", "45")
    H._client()
    assert captured["timeout"] == 45.0


def test_openrouter_client_uses_its_own_key_base_url_and_attribution(monkeypatch):
    captured = {}

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr("openai.AsyncOpenAI", FakeAsyncOpenAI)
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-k")
    H._client("openrouter")
    assert captured["api_key"] == "or-k"
    assert captured["base_url"] == "https://openrouter.ai/api/v1"
    assert captured["default_headers"]["X-Title"] == "agent-harness-bridge"


def test_openrouter_client_needs_its_key_not_arks(monkeypatch):
    monkeypatch.setenv("ARK_API_KEY", "k")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="HARNESS=openai@openrouter needs OPENROUTER_API_KEY"):
        H._client("openrouter")


def test_vllm_client_points_at_the_local_server(monkeypatch):
    captured = {}

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr("openai.AsyncOpenAI", FakeAsyncOpenAI)
    monkeypatch.setenv("VLLM_API_KEY", "local")
    monkeypatch.delenv("VLLM_BASE_URL", raising=False)
    H._client("vllm")
    assert captured["base_url"] == "http://127.0.0.1:8000/v1" and captured["api_key"] == "local"
