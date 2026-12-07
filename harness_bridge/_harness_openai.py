"""The OpenAI-compatible clients the durable agent sessions (ecarsi/agent/session.py) run their turns on:
Volcengine Ark by default, or another *provider* (``PROVIDERS``: openrouter, vllm), written
``openai@<provider>`` in the model catalog.

Environment:
  ARK_API_KEY          Volcengine Ark credential (the default provider).
  DOUBAO_BASE_URL      OpenAI-compatible API root (default Beijing /api/v3).
  VLLM_BASE_URL        self-hosted OpenAI-compatible server (provider vllm,
                       default http://127.0.0.1:8000/v1); VLLM_API_KEY is
                       whatever the server was started with ("local").
  OPENROUTER_API_KEY   OpenRouter credential (provider openrouter).
  OPENROUTER_BASE_URL  default https://openrouter.ai/api/v1.
  OPENAI_AGENTS_REQUEST_TIMEOUT_S
                       per-HTTP-request timeout on the client (default
                       900s), so a dead connection during a provider outage
                       fails in minutes, not hours. Not lower: one Doubao
                       reasoning turn after an image read is routinely
                       3-6 minutes (zmip plan, 2026-09-12), and the 300s
                       default of 0.2.10 timed those out five times in a row.
"""

from __future__ import annotations

import os
from typing import Any

from .harness import _env_float

DOUBAO_BASE_URL_DEFAULT = "https://ark.cn-beijing.volces.com/api/v3"
OPENROUTER_BASE_URL_DEFAULT = "https://openrouter.ai/api/v1"

# One OpenAI-compatible client, three providers. `harness` is the catalog backend the
# provider answers to (ecarsi.model_web.PROVIDERS).
PROVIDERS: dict[str, dict[str, Any]] = {
    "ark": {
        "harness": "openai",
        "key_env": "ARK_API_KEY",
        "base_env": "DOUBAO_BASE_URL",
        "base_default": DOUBAO_BASE_URL_DEFAULT,
        "headers": None,
    },
    "vllm": {
        # a self-hosted OpenAI-compatible server (vLLM); key is a placeholder
        "harness": "openai@vllm",
        "key_env": "VLLM_API_KEY",
        "base_env": "VLLM_BASE_URL",
        "base_default": "http://127.0.0.1:8000/v1",
        "headers": None,
    },
    "openrouter": {
        "harness": "openai@openrouter",
        "key_env": "OPENROUTER_API_KEY",
        "base_env": "OPENROUTER_BASE_URL",
        "base_default": OPENROUTER_BASE_URL_DEFAULT,
        # app attribution OpenRouter asks for; optional, honest, no gate depends on it
        "headers": {"HTTP-Referer": "https://github.com/chansigit/agent-harness-bridge", "X-Title": "agent-harness-bridge"},
    },
}


def _client(provider: str = "ark", key_env: str | None = None):
    """One client per model turn; the caller closes it so a runner's many turns do not each leave an httpx
    connection pool behind. key_env: a catalog entry's own key variable (eca-rsi #54), else the provider's."""
    from openai import AsyncOpenAI

    spec = PROVIDERS[provider]
    key_env = key_env or spec["key_env"]
    key = os.environ.get(key_env)
    if not key:
        raise RuntimeError(f"HARNESS={spec['harness']} needs {key_env}")  # e.g. HARNESS=openai@vllm
    return AsyncOpenAI(
        api_key=key,
        base_url=os.environ.get(spec["base_env"], spec["base_default"]),
        default_headers=spec["headers"],
        max_retries=0,
        # Bounded so a dead request during an Ark outage cannot hang a turn for
        # hours (eca-rsi BATCH_RUN_FINDINGS.md #19, Bladder 2.3h) -- but generous:
        # a long reasoning turn over an image legitimately runs 3-6 min, and
        # 300s (0.2.10) cut those off.
        timeout=_env_float("OPENAI_AGENTS_REQUEST_TIMEOUT_S", 900.0),
    )


def _model(model: str, api_mode: str, client):
    from agents import OpenAIChatCompletionsModel, OpenAIResponsesModel

    if api_mode == "responses":
        return OpenAIResponsesModel(model=model, openai_client=client)
    if api_mode == "chat_completions":
        return OpenAIChatCompletionsModel(model=model, openai_client=client)
    raise ValueError(
        f"invalid OPENAI_AGENTS_API={api_mode!r} (expected 'responses' or 'chat_completions')"
    )


# What the providers say when the input is too large. Ark's Responses API also caps the total conversation items
# (not tokens), e.g. "Maximum of 1000 items allowed in input.", hit by long tool-heavy sessions.
# ecarsi.agent.dispatch.error_class reads the same list.
CONTEXT_LIMIT_MESSAGES = ("exceed max message tokens", "maximum context length", "context length exceeded",
                          "items allowed in input")
