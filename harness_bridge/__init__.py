"""Stable public API for the agent harness bridge: logging and the model identities of the catalog. The
clients the durable agent sessions (ecarsi/agent/session.py) run their turns on are in _harness_openai."""

from ._logging import DEFAULT_FORMAT, configure_logging, ensure_logging
from .harness import AgentConfig, parse_model_pool

__all__ = [
    "AgentConfig",
    "DEFAULT_FORMAT",
    "configure_logging",
    "ensure_logging",
    "parse_model_pool",
]

__version__ = "0.2.15"  # the last agent-harness-bridge release; inside eca-rsi since decision 0018
