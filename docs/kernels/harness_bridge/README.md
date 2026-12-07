# Agent Harness Bridge

`harness_bridge` was the standalone `agent-harness-bridge` package (last
release 0.2.15); since decision 0018 it lives inside eca-rsi. Every agent call
is now a durable session turn (`ecarsi/agent/session.py`) on the OpenAI Agents
SDK, and the bridge keeps only what those turns need:

- `parse_model_pool` and `AgentConfig`: a model catalog row `harness:model`
  and the identity it resolves to. The harness is always `openai`, against
  Volcengine Ark (`openai`), OpenRouter (`openai@openrouter`) or a
  self-hosted vLLM server (`openai@vllm`); any other backend is refused.
- `_harness_openai`: `PROVIDERS`, `_client` (one bounded `AsyncOpenAI` client
  per turn), `_model` (Responses or Chat Completions) and
  `CONTEXT_LIMIT_MESSAGES`. Pinned session adapters import these names, so
  they keep their names and signatures.
- `configure_logging` and `ensure_logging`: one flushed stream for the
  `harness_bridge` logger family and the application's own.

The `run_agent` API over the OpenAI Agents SDK, the Claude Agent SDK and
DeepSeek Harness (`dsh`), with its host tools, model-pool fallback, pause
signals, telemetry and log timing, went in eca-rsi 0.5.0: production had not
called it since organize planning became a durable session. CHANGELOG.md
records the standalone releases.

## Environment

| Variable | Meaning |
|---|---|
| `ARK_API_KEY` | Volcengine Ark credential (provider `ark`, catalog `openai`). |
| `DOUBAO_BASE_URL` | Ark API root (default `https://ark.cn-beijing.volces.com/api/v3`). |
| `OPENROUTER_API_KEY`, `OPENROUTER_BASE_URL` | OpenRouter credential and root (default `https://openrouter.ai/api/v1`). |
| `VLLM_API_KEY`, `VLLM_BASE_URL` | vLLM server key and root (default `http://127.0.0.1:8000/v1`). |
| `OPENAI_AGENTS_REQUEST_TIMEOUT_S` | Per-request client timeout (default 900 s). |

A catalog entry with its own `key_env` uses that variable instead of the
provider's (eca-rsi #54).
