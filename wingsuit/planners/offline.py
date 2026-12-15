"""Offline planner: no API key, no network, deterministic.

It understands the virtual desktop's apps well enough to replay the Skydive launch demo
(number game, writing an email, sketching a diagram) plus notes and payments. It is
written like a model would behave -- read the screen, emit a burst of actions, observe --
so the agent loop, streaming parser, safety stack and HUD all get exercised for real.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Iterator

from ..desktop.base import Observation
from .base import PlanContext

A = dict[str, Any]


def _observe() -> A:
    return {"action": "observe"}


def _done(summary: str) -> A:
    return {"action": "done", "summary": summary}


def _fill(obs: Observation, label: str, value: str) -> list[A]:
    el = obs.find(label)
    if el is None or el.value == value:
        return []
    if el.value:
        return [{"action": "click", "target": label}, {"action": "key", "keys": "ctrl+a"},
                {"action": "type", "text": value}]
    return [{"action": "type", "target": label, "text": value}]


def detect_intent(text: str) -> str | None:
    t = text.lower()
    if re.search(r"\b(pay|transfer)\b|转账|付款|支付|払", t):
        return "pay"
    if re.search(r"e-?mail|\bmail\b|邮件|メール", t):
        return "email"
    if re.search(r"number game|guess(ing)? (the )?number|猜数|数字游戏|数当て", t):
        return "number"
    if re.search(r"\b(draw|sketch|diagram)\b|画|图|図", t):
        return "sketch"
    if re.search(r"\b(note|jot|write down)\b|笔记|记下|记录|メモ", t):
        return "note"
    return None


class OfflinePlanner:
    name = "offline"

    def __init__(self, chunk: int = 12, token_delay: float = 0.0) -> None:
        self.chunk = chunk
        self.token_delay = token_delay  # simulated per-chunk generation latency
        self.reset()

    def reset(self) -> None:
        self.lo, self.hi = 1, 100
        self.last_guess: int | None = None
        self._task_key: str | None = None

    # ---------------------------------------------------------------- streaming
    def stream(self, ctx: PlanContext) -> Iterator[str]:
        text = "\n".join(json.dumps(a, ensure_ascii=False) for a in self.plan(ctx))
        for i in range(0, len(text), self.chunk):
            if self.token_delay:
                time.sleep(self.token_delay)
            yield text[i:i + self.chunk]

    # ---------------------------------------------------------------- planning
    def effective_task(self, ctx: PlanContext) -> str:
        for note in reversed(ctx.notes):
            if note.startswith("user: ") and detect_intent(note[6:]):
                return note[6:]
        return ctx.task

    def plan(self, ctx: PlanContext) -> list[A]:
        task = self.effective_task(ctx)
        if task != self._task_key:
            self.reset()
            self._task_key = task
        denied = any(n.startswith(("safety:", "user denied")) for n in ctx.notes)
        intent = detect_intent(task)
        obs = ctx.observation
        handler = {
            "number": self._number, "email": self._email, "sketch": self._sketch,
            "pay": self._pay, "note": self._note,
        }.get(intent or "")
        if handler is None:
            return [{"action": "say", "text": "The offline planner only knows the demo apps. "
                                              "Set WINGSUIT_PROVIDER=openai or anthropic for anything else."},
                    _done("unsupported task")]
        return handler(task, obs, denied)

    @staticmethod
    def _ensure(obs: Observation, app: str) -> list[A] | None:
        if obs.active_app != app:
            return [{"action": "say", "text": f"Opening {app}"}, {"action": "open_app", "name": app}, _observe()]
        return None

    def _number(self, task: str, obs: Observation, denied: bool) -> list[A]:
        if (pre := self._ensure(obs, "Number Game")) is not None:
            return pre
        fb = obs.find("Feedback").value if obs.find("Feedback") else ""
        if fb.startswith("Correct"):
            return [{"action": "say", "text": fb}, _done(fb)]
        if self.last_guess is not None:
            if fb == "Higher":
                self.lo = self.last_guess + 1
            elif fb == "Lower":
                self.hi = self.last_guess - 1
        if self.lo > self.hi:  # the game was reset under us
            self.lo, self.hi = 1, 100
        guess = (self.lo + self.hi) // 2
        self.last_guess = guess
        return [{"action": "type", "target": "Your guess", "text": str(guess)},
                {"action": "key", "keys": "enter"}, _observe()]

    @staticmethod
    def parse_email(task: str) -> tuple[str, str, str]:
        m = re.search(r"([\w.+-]+@[\w-]+\.[\w.]+)", task)
        if m:
            to = m.group(1)
        else:
            m = re.search(r"\bto\s+([A-Za-z]\w*)|给\s*(\w+?)\s*(?:写|发)", task)
            name = (m.group(1) or m.group(2)) if m else "friend"
            to = f"{name.lower()}@example.com"
        subj = re.search(r"(?:about|subject|re:?|关于)\s*[\"“「]?(.+?)[\"”」]?(?=\s+(?:saying|that says|body|说)|[,，.。]|$)",
                         task, re.I)
        body = re.search(r"(?:saying|that says|body|说)\s*[:：]?\s*[\"“「]?(.+?)[\"”」]?$", task, re.I)
        subject = subj.group(1).strip() if subj else "Hello"
        text = body.group(1).strip() if body else f"Hi! Quick note about {subject.lower()}."
        return to, subject, text

    def _email(self, task: str, obs: Observation, denied: bool) -> list[A]:
        if (pre := self._ensure(obs, "Mail")) is not None:
            return pre
        status = obs.find("Status").value if obs.find("Status") else ""
        if status.startswith("Sent"):
            return [_done(status)]
        if denied:
            return [{"action": "say", "text": "OK, I left the draft unsent."}, _done("draft ready, not sent")]
        to, subject, body = self.parse_email(task)
        acts: list[A] = []
        for label, value in (("To", to), ("Subject", subject), ("Body", body)):
            acts += _fill(obs, label, value)
        return acts + [{"action": "click", "target": "Send"}, _observe()]

    @staticmethod
    def parse_labels(task: str) -> list[str]:
        m = re.search(r"(?:of|showing|:|：)\s*(.+)$", task)
        src = m.group(1) if m else ""
        parts = [p.strip(" .。\"'") for p in re.split(r"\s*(?:->|→|=>|,|，|、|\band\b|\bthen\b)\s*", src) if p.strip()]
        parts = [p for p in parts if 0 < len(p) <= 18]
        return parts[:5] if len(parts) >= 2 else ["Plan", "Build", "Ship"]

    def _sketch(self, task: str, obs: Observation, denied: bool) -> list[A]:
        if (pre := self._ensure(obs, "Sketch")) is not None:
            return pre
        canvas = obs.find("Canvas")
        if canvas and canvas.value:
            return [_done(f"diagram drawn ({canvas.value})")]
        labels = self.parse_labels(task)
        cx, cy, cw, ch = canvas.bbox if canvas else (80, 80, 1120, 600)
        n = len(labels)
        bw, bh = 180, 100
        gap = (cw - n * bw) // (n + 1)
        top = cy + ch // 2 - bh // 2
        acts: list[A] = [{"action": "say", "text": f"Sketching {' -> '.join(labels)}"}]
        for i, label in enumerate(labels):
            x = cx + gap + i * (bw + gap)
            corners = [(x, top), (x + bw, top), (x + bw, top + bh), (x, top + bh)]
            for (x1, y1), (x2, y2) in zip(corners, corners[1:] + corners[:1]):
                acts.append({"action": "drag", "x": x1, "y": y1, "x2": x2, "y2": y2})
            acts.append({"action": "click", "x": x + 20, "y": top + bh // 2})
            acts.append({"action": "type", "text": label})
            if i < n - 1:
                ax1, ax2, ay = x + bw + 8, x + bw + gap - 8, top + bh // 2
                acts += [{"action": "drag", "x": ax1, "y": ay, "x2": ax2, "y2": ay},
                         {"action": "drag", "x": ax2 - 14, "y": ay - 10, "x2": ax2, "y2": ay},
                         {"action": "drag", "x": ax2 - 14, "y": ay + 10, "x2": ax2, "y2": ay}]
        return acts + [_observe()]

    @staticmethod
    def parse_payment(task: str) -> tuple[str, str]:
        m = re.search(r"pay\s+([A-Za-z]\w*)\s+\$?(\d+(?:\.\d+)?)", task, re.I) \
            or re.search(r"pay\s+\$?(\d+(?:\.\d+)?)\s+to\s+([A-Za-z]\w*)", task, re.I)
        if m and m.group(1)[0].isdigit():
            return m.group(2), m.group(1)
        if m:
            return m.group(1), m.group(2)
        m = re.search(r"给\s*(\w+?)\s*(?:转账|付款|支付)\s*(\d+(?:\.\d+)?)", task)
        if m:
            return m.group(1), m.group(2)
        return "unknown", "0"

    def _pay(self, task: str, obs: Observation, denied: bool) -> list[A]:
        if (pre := self._ensure(obs, "Pay")) is not None:
            return pre
        status = obs.find("Status").value if obs.find("Status") else ""
        if status.startswith("Paid"):
            return [_done(status)]
        if denied:
            return [{"action": "say", "text": "Payment cancelled."}, _done("payment not made")]
        who, amount = self.parse_payment(task)
        return (_fill(obs, "Recipient", who) + _fill(obs, "Amount", amount)
                + [{"action": "click", "target": "Pay now"}, _observe()])

    def _note(self, task: str, obs: Observation, denied: bool) -> list[A]:
        if (pre := self._ensure(obs, "Notes")) is not None:
            return pre
        status = obs.find("Status").value if obs.find("Status") else ""
        if status.startswith("Saved"):
            return [_done(status)]
        m = re.search(r"(?:note|down|记下|记录|メモ)\s*(?:that)?\s*[:：]?\s*(.+)$", task, re.I)
        text = m.group(1).strip() if m else task
        return _fill(obs, "Note", text) + [{"action": "click", "target": "Save"}, _observe()]
