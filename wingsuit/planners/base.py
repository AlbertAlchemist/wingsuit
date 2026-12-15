"""Planner interface + the shared system prompt for LLM planners."""

from __future__ import annotations

import base64
import time
from dataclasses import dataclass, field
from typing import Iterator, Protocol

from ..desktop.base import Observation


@dataclass
class PlanContext:
    task: str
    observation: Observation
    history: list[str] = field(default_factory=list)  # "click Send -> ok", "type ... -> blocked"
    notes: list[str] = field(default_factory=list)  # steering + safety feedback, newest last
    turn: int = 0


class Planner(Protocol):
    name: str

    def reset(self) -> None: ...

    def stream(self, ctx: PlanContext) -> Iterator[str]:
        """Yield raw text chunks containing JSON action objects."""
        ...


SYSTEM_PROMPT = """You are Wingsuit, a real-time computer-use agent operating the user's desktop.
Respond ONLY with JSON objects, one per line, no prose. Each object is one action:

{"action":"click","target":"<element label>"}      or {"action":"click","x":<int>,"y":<int>}
{"action":"double_click"|"right_click"|"move", ...same addressing...}
{"action":"drag","x":..,"y":..,"x2":..,"y2":..}
{"action":"type","text":"...","target":"<optional textbox label to click first>"}
{"action":"key","keys":"ctrl+s"}
{"action":"scroll","dy":5}                        (positive = down)
{"action":"open_app","name":"Mail"}
{"action":"say","text":"short status for the user"}
{"action":"observe"}                              end this turn and get a fresh screen
{"action":"done","summary":"what you did"}         the task is complete

Rules:
- Be fast: emit several actions per turn when the outcome is predictable, then "observe".
- Prefer "target" with an exact label from the element list; use pixel coordinates only
  when no element is listed (coordinates are in screenshot pixels).
- Never type passwords, card numbers or secrets. Never pay, send, delete or submit unless
  the user asked for it; the safety layer may ask the user to confirm.
- If a note says the user changed their mind, follow the newest note.
- End every turn with "observe" or "done".
"""


def render_user_message(ctx: PlanContext, max_history: int = 12) -> str:
    parts = [f"Task: {ctx.task}"]
    if ctx.notes:
        parts.append("Notes (newest last):\n" + "\n".join(f"- {n}" for n in ctx.notes[-6:]))
    if ctx.history:
        parts.append("Recent actions:\n" + "\n".join(f"- {h}" for h in ctx.history[-max_history:]))
    parts.append("Screen:\n" + ctx.observation.to_text())
    return "\n\n".join(parts)


def png_b64(obs: Observation) -> str | None:
    return base64.standard_b64encode(obs.image_png).decode("ascii") if obs.image_png else None


class ScriptedPlanner:
    """Replays canned turns -- used by tests and for deterministic demos.

    ``turns`` is a list of strings (one per planning turn). ``chunk`` splits each turn into
    small pieces to mimic token streaming, ``delay`` sleeps between pieces.
    """

    name = "scripted"

    def __init__(self, turns: list[str], chunk: int = 7, delay: float = 0.0) -> None:
        self.turns = turns
        self.chunk = chunk
        self.delay = delay
        self.calls = 0
        self.contexts: list[PlanContext] = []

    def reset(self) -> None:
        self.calls = 0

    def stream(self, ctx: PlanContext) -> Iterator[str]:
        self.contexts.append(ctx)
        text = self.turns[min(self.calls, len(self.turns) - 1)]
        self.calls += 1
        for i in range(0, len(text), self.chunk):
            if self.delay:
                time.sleep(self.delay)
            yield text[i:i + self.chunk]
