"""Model identities for the agent bridge: a catalog row's `harness:model` and the AgentConfig it resolves to.

Every agent call is a durable session turn on the OpenAI Agents SDK (ecarsi/agent/session.py) against an
OpenAI-compatible endpoint, its *provider* (_harness_openai.PROVIDERS): Ark, written `openai`, or
`openai@openrouter` / `openai@vllm`.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

log = logging.getLogger(__name__)

# Providers behind the openai harness besides Ark (_harness_openai.PROVIDERS), written `openai@<provider>`.
OPENAI_PROVIDERS = frozenset({"openrouter", "vllm"})


def _env_float(name: str, default: float) -> float:
    """Float env knob. A blank or unparsable value falls back to the default
    rather than crashing (or silently unbounding) a multi-hour job on a typo."""
    raw = os.environ.get(name, "").strip()
    try:
        return float(raw) if raw else default
    except ValueError:
        log.warning(f"== ignoring non-numeric {name}={raw!r}; using {default:g}")
        return default


@dataclass(frozen=True, slots=True)
class AgentConfig:
    """Resolved runtime choice. Model ids remain open strings by design."""

    harness: str  # always openai: agent sessions run on the OpenAI Agents SDK
    model: str
    provider: str | None = None  # openai harness only; None = Ark

    @property
    def backend(self) -> str:
        """`openai`, `openai@vllm`, `openai@openrouter` -- what logs and manifests show."""
        return f"{self.harness}@{self.provider}" if self.provider else self.harness

    def as_manifest(self) -> dict[str, str]:
        out = {"harness": self.backend, "model": self.model}
        return out

    def __str__(self) -> str:
        return f"{self.backend}:{self.model}"


def parse_model_pool(spec: str) -> list[AgentConfig]:
    """'harness:model,harness:model,...' -- harness and model are always
    paired in one token, never two separate lists: a model pinned without its
    harness is exactly how a run asks one backend for another's model id
    (eca-pp#6, 257 generated job scripts pinned a claude model with no
    HARNESS=claude)."""
    out = []
    for item in spec.split(","):
        item = item.strip()
        if not item:
            continue
        harness, sep, model = item.partition(":")
        harness, model = harness.strip().lower(), model.strip()
        if not sep or not harness or not model:
            raise ValueError(f"model entry {item!r} must be 'harness:model'")
        name, separator, provider = harness.partition("@")
        if name != "openai":
            raise ValueError(f"unknown backend {name!r}: agent sessions run on the OpenAI Agents SDK "
                             "(openai, openai@openrouter, openai@vllm)")
        if separator and provider not in OPENAI_PROVIDERS | {"ark"}:
            raise ValueError(f"unknown openai provider {provider!r} (expected one of {sorted(OPENAI_PROVIDERS)} or ark)")
        out.append(AgentConfig(harness="openai", model=model, provider=None if provider in ("", "ark") else provider))
    if not out:
        raise ValueError("no model entry")
    return out
