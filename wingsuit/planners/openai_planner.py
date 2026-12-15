"""OpenAI planner (Chat Completions streaming, vision input)."""

from __future__ import annotations

import os
from typing import Any, Iterator

from .base import SYSTEM_PROMPT, PlanContext, png_b64, render_user_message


class OpenAIPlanner:
    name = "openai"

    def __init__(self, model: str | None = None, client: Any = None, max_tokens: int = 1024) -> None:
        self.model = model or os.environ.get("WINGSUIT_OPENAI_MODEL", "gpt-5")
        if client is None:
            from openai import OpenAI  # type: ignore

            client = OpenAI()
        self.client = client
        self.max_tokens = max_tokens

    def reset(self) -> None:
        pass

    def build_messages(self, ctx: PlanContext) -> list[dict]:
        content: list[dict] = [{"type": "text", "text": render_user_message(ctx)}]
        b64 = png_b64(ctx.observation)
        if b64:
            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
        return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": content}]

    def stream(self, ctx: PlanContext) -> Iterator[str]:
        stream = self.client.chat.completions.create(
            model=self.model, messages=self.build_messages(ctx), stream=True,
            max_completion_tokens=self.max_tokens,
        )
        for event in stream:
            if not event.choices:
                continue
            delta = event.choices[0].delta.content
            if delta:
                yield delta
