"""The model identities the bridge accepts: a paired `harness:model`, on the OpenAI Agents SDK only."""

from __future__ import annotations

import pytest

import harness_bridge
from harness_bridge import AgentConfig, parse_model_pool
from harness_bridge import harness as H


def test_public_types_are_singletons_across_package_exports():
    assert harness_bridge.AgentConfig is H.AgentConfig
    assert harness_bridge.parse_model_pool is H.parse_model_pool


def test_providers_are_selected_under_the_openai_harness():
    pool = parse_model_pool("openai:doubao-x, openai@openrouter:a/b,openai@vllm:local-coder,openai@ark:doubao-y")
    assert [str(c) for c in pool] == ["openai:doubao-x", "openai@openrouter:a/b", "openai@vllm:local-coder", "openai:doubao-y"]
    assert pool[1] == AgentConfig("openai", "a/b", "openrouter")
    assert pool[2].as_manifest() == {"harness": "openai@vllm", "model": "local-coder"}


@pytest.mark.parametrize("spec", ["openai", "openai:", ":doubao-x", "openai:x,openai"])
def test_parse_model_pool_rejects_an_unpaired_entry(spec):
    # eca-pp#6: a model pinned without its harness is exactly this mistake,
    # one list per axis instead of one paired token — must fail to parse,
    # not silently fall back to a default harness for a stray model id.
    with pytest.raises(ValueError, match="harness:model"):
        parse_model_pool(spec)


@pytest.mark.parametrize("spec", ["claude:claude-sonnet-5", "deepseek:doubao-x", "claude@ark:x"])
def test_only_the_openai_agents_sdk_runs_sessions(spec):
    with pytest.raises(ValueError, match="OpenAI Agents SDK"):
        parse_model_pool(spec)


@pytest.mark.parametrize("spec", ["openai@:x", "openai@bedrock:x", "openai@vllm@ark:x"])
def test_unknown_providers_are_refused(spec):
    with pytest.raises(ValueError, match="unknown openai provider"):
        parse_model_pool(spec)
