"""Anthropic (Claude) planner: Messages API streaming with a screenshot image block.

Defaults: ``claude-opus-5-5`` at ``effort: low`` (real-time control favours latency), with
server-side refusal fallbacks enabled (``fallbacks: "default"``). Override the model with
``WINGSUIT_ANTHROPIC_MODEL`` and the effort with ``WINGSUIT_ANTHROPIC_EFFORT``.

Request extras are sent through ``extra_body`` / ``extra_headers`` so the planner also
works with older ``anthropic`` SDK releases that predate those typed parameters.
"""

from __future__ import annotations

import os
from typing import Any, Iterator

from .base import SYSTEM_PROMPT, PlanContext, png_b64, render_user_message

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicPlanner:
    name = "anthropic"

    def __init__(self, model: str | None = None, client: Any = None, max_tokens: int = 4096,
                 effort: str | None = None, fallbacks: bool = True) -> None:
        self.model = model or os.environ.get("WINGSUIT_ANTHROPIC_MODEL", "claude-opus-5-5")
        self.effort = effort or os.environ.get("WINGSUIT_ANTHROPIC_EFFORT", "low")
        self.fallbacks = fallbacks
        if client is None:
            import anthropic  # type: ignore

            client = anthropic.Anthropic()  # ANTHROPIC_API_KEY or an `ant auth login` profile
        self.client = client
        self.max_tokens = max_tokens
        self.last_stop_reason: str | None = None

    def reset(self) -> None:
        pass

    def build_messages(self, ctx: PlanContext) -> list[dict]:
        content: list[dict] = []
        b64 = png_b64(ctx.observation)
        if b64:
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}})
        content.append({"type": "text", "text": render_user_message(ctx)})
        return [{"role": "user", "content": content}]

    def request_kwargs(self, ctx: PlanContext) -> dict:
        extra_body: dict[str, Any] = {"output_config": {"effort": self.effort}}
        kwargs: dict[str, Any] = dict(model=self.model, max_tokens=self.max_tokens, system=SYSTEM_PROMPT,
                                      messages=self.build_messages(ctx))
        if self.fallbacks:
            extra_body["fallbacks"] = "default"
            kwargs["extra_headers"] = {"anthropic-beta": FALLBACK_BETA}
        kwargs["extra_body"] = extra_body
        return kwargs

    def stream(self, ctx: PlanContext) -> Iterator[str]:
        with self.client.messages.stream(**self.request_kwargs(ctx)) as stream:
            for text in stream.text_stream:
                yield text
            final = stream.get_final_message()
        self.last_stop_reason = getattr(final, "stop_reason", None)
        if self.last_stop_reason == "refusal":
            yield '\n{"action":"say","text":"The model declined this step."}\n{"action":"done","summary":"refused"}'
