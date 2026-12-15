from __future__ import annotations

import os

from .base import SYSTEM_PROMPT, PlanContext, Planner, ScriptedPlanner, render_user_message
from .offline import OfflinePlanner

__all__ = ["OfflinePlanner", "PlanContext", "Planner", "SYSTEM_PROMPT", "ScriptedPlanner",
           "make_planner", "render_user_message"]


def make_planner(provider: str | None = None, **kw) -> Planner:
    provider = (provider or os.environ.get("WINGSUIT_PROVIDER") or "offline").lower()
    if provider == "offline":
        return OfflinePlanner(**kw)
    if provider == "openai":
        from .openai_planner import OpenAIPlanner

        return OpenAIPlanner(**kw)
    if provider in ("anthropic", "claude"):
        from .anthropic_planner import AnthropicPlanner

        return AnthropicPlanner(**kw)
    raise ValueError(f"unknown provider {provider!r} (offline | openai | anthropic)")
