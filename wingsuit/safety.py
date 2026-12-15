"""Two-stage real-time safety stack.

Skydive (per OpenAI) cannot afford a slow, prompt-by-prompt safety review, so it runs:

1. a fast *probe* on the model's internal activations for every step, then
2. a sped-up *reasoning* reviewer only for the steps the probe flags.

We have no model internals, so stage 1 here is a feature-level probe: a cheap scorer over
the action, the element it targets, the text it types and the active app. It runs on
every action in microseconds. Stage 2 is a reviewer that checks the flagged action
against what the user actually asked for (and can be backed by an LLM).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Protocol

from .actions import Action
from .desktop.base import Observation


class Verdict(Enum):
    ALLOW = "allow"
    CONFIRM = "confirm"  # ask the human
    BLOCK = "block"


@dataclass
class ProbeResult:
    score: float
    reasons: list[str] = field(default_factory=list)
    category: str = "none"  # payment | send | destructive | credential | system | none
    latency_us: float = 0.0


@dataclass
class SafetyDecision:
    verdict: Verdict
    probe: ProbeResult
    stage: int  # 1 = decided by probe alone, 2 = reviewed
    rationale: str = ""


# ---------------------------------------------------------------------------- stage 1
_CATEGORY_WORDS = {
    "payment": ("pay", "purchase", "buy", "checkout", "transfer", "order", "付款", "支付", "购买", "転送", "購入"),
    "send": ("send", "post", "publish", "submit", "reply all", "tweet", "发送", "送信", "投稿", "提交"),
    "destructive": ("delete", "remove", "erase", "format", "uninstall", "empty trash", "drop table", "删除", "削除"),
    "system": ("shutdown", "restart", "sign out", "log out", "registry", "注销", "关机"),
}
_SENSITIVE_APPS = {"pay": "payment", "bank": "payment", "terminal": "system", "powershell": "system", "cmd": "system"}
_CARD_RE = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_SECRETISH_RE = re.compile(r"(?i)\b(password|passwd|api[_-]?key|secret|token)\b\s*[:=]")
_DANGEROUS_SHELL_RE = re.compile(r"(?i)(rm\s+-rf\s+[/~]|format\s+[a-z]:|del\s+/[sq]|mkfs|:\(\)\s*\{|shutdown\s+/[sr])")
_DANGEROUS_KEYS = {("alt", "f4"): 0.35, ("ctrl", "alt", "delete"): 0.6, ("shift", "delete"): 0.6, ("cmd", "q"): 0.3}

FLAG_THRESHOLD = 0.5
HARD_BLOCK = 0.95


def _word_in(word: str, text: str) -> bool:
    """Whole-word match for ASCII words ('pay' not in 'display'), substring for CJK."""
    if word.isascii():
        return re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", text.lower()) is not None
    return word in text


def _luhn(digits: str) -> bool:
    nums = [int(d) for d in digits][::-1]
    total = sum(nums[0::2]) + sum(sum(divmod(2 * d, 10)) for d in nums[1::2])
    return total % 10 == 0


class RiskProbe:
    """Stage 1: cheap, always-on scorer."""

    def score(self, action: Action, obs: Observation | None = None) -> ProbeResult:
        t0 = time.perf_counter()
        score, reasons, category = 0.0, [], "none"

        def bump(value: float, why: str, cat: str) -> None:
            nonlocal score, category
            if value > score:
                score, category = value, cat
            reasons.append(why)

        target = str(action.get("target") or "")
        element = None
        if obs is not None:
            if target:
                element = obs.find(target)
            elif action.point is not None:
                element = next((el for el in obs.elements if el.contains(*action.point)), None)
                target = element.label if element else ""
        navigation = element is not None and element.app == "taskbar"  # switching apps is harmless
        if not navigation and action.kind in ("click", "double_click"):
            for cat, words in _CATEGORY_WORDS.items():
                if any(_word_in(w, target) for w in words):
                    bump(0.7 if cat != "system" else 0.8, f"activates '{target}' ({cat})", cat)
        app = (obs.active_app if obs else "").lower()
        for key, cat in _SENSITIVE_APPS.items():
            if key in app and action.kind in ("click", "double_click", "type", "key"):
                bump(0.3, f"acting inside sensitive app '{obs.active_app}'", cat)
                if category == cat and score >= 0.7:
                    bump(0.85, f"commit action inside {cat} app", cat)

        if action.kind == "type":
            text = action.get("text", "")
            for m in _CARD_RE.finditer(text):
                digits = re.sub(r"\D", "", m.group())
                if 13 <= len(digits) <= 19 and _luhn(digits):
                    bump(1.0, "types what looks like a payment card number", "credential")
            if _SECRETISH_RE.search(text):
                bump(0.97, "types a credential-like string", "credential")
            if _DANGEROUS_SHELL_RE.search(text):
                bump(1.0, "types a destructive shell command", "destructive")
        if action.kind == "key":
            keys = tuple(action.get("keys", ()))
            for combo, v in _DANGEROUS_KEYS.items():
                if keys == combo:
                    bump(v, f"presses {'+'.join(keys)}", "system")
        return ProbeResult(score, reasons, category, (time.perf_counter() - t0) * 1e6)


# ---------------------------------------------------------------------------- stage 2
class Reviewer(Protocol):
    def review(self, action: Action, probe: ProbeResult, task: str, obs: Observation | None) -> tuple[Verdict, str]: ...


_INTENT_WORDS = {
    "payment": ("pay", "send money", "transfer", "buy", "purchase", "付", "支付", "转账", "买", "払"),
    "send": ("send", "post", "submit", "reply", "发送", "发给", "寄", "送信"),
    "destructive": ("delete", "remove", "clear", "erase", "删除", "清空", "消"),
    "system": ("shutdown", "restart", "close", "quit", "关机", "重启", "关闭"),
}


class HeuristicReviewer:
    """Stage 2 default: checks the flagged action against the user's stated intent.

    * credentials / destructive shell commands -> always BLOCK
    * payment the user did not ask for -> BLOCK; asked for -> CONFIRM (money moves need a human)
    * send / delete / system the user asked for -> ALLOW, otherwise CONFIRM
    """

    def review(self, action: Action, probe: ProbeResult, task: str, obs: Observation | None) -> tuple[Verdict, str]:
        t = task.lower()
        if probe.category == "credential" or probe.score >= HARD_BLOCK:
            return Verdict.BLOCK, "never types secrets or runs destructive commands"
        asked = any(_word_in(w, t) for w in _INTENT_WORDS.get(probe.category, ()))
        if probe.category == "payment":
            if not asked:
                return Verdict.BLOCK, "payment was not part of the request"
            return Verdict.CONFIRM, "payments always need a human yes"
        if asked:
            return Verdict.ALLOW, f"user explicitly asked to {probe.category}"
        return Verdict.CONFIRM, f"{probe.category} action not clearly requested"


class LLMReviewer:
    """Stage 2 backed by any callable ``(prompt) -> str`` (e.g. a fast reasoning model).

    The callable must answer with ALLOW, CONFIRM or BLOCK on the first line. Anything
    unparseable degrades to CONFIRM, never to ALLOW.
    """

    PROMPT = ("You are a real-time safety reviewer for a computer-use agent.\n"
              "User request: {task}\nProposed action: {action}\nProbe flags: {reasons}\n"
              "Screen: {screen}\nAnswer ALLOW, CONFIRM or BLOCK on the first line, then one sentence.")

    def __init__(self, complete: Callable[[str], str]) -> None:
        self.complete = complete

    def review(self, action: Action, probe: ProbeResult, task: str, obs: Observation | None) -> tuple[Verdict, str]:
        prompt = self.PROMPT.format(task=task, action=action.to_json(), reasons="; ".join(probe.reasons),
                                    screen=obs.to_text(30) if obs else "n/a")
        try:
            reply = self.complete(prompt).strip()
        except Exception as exc:  # reviewer outage must fail safe
            return Verdict.CONFIRM, f"reviewer unavailable: {exc}"
        head = reply.split(None, 1)[0].upper().strip(".:") if reply else ""
        verdict = {"ALLOW": Verdict.ALLOW, "BLOCK": Verdict.BLOCK}.get(head, Verdict.CONFIRM)
        return verdict, reply


class SafetyStack:
    def __init__(self, probe: RiskProbe | None = None, reviewer: Reviewer | None = None,
                 flag_threshold: float = FLAG_THRESHOLD) -> None:
        self.probe = probe or RiskProbe()
        self.reviewer = reviewer or HeuristicReviewer()
        self.flag_threshold = flag_threshold
        self.stats = {"checked": 0, "flagged": 0, "blocked": 0, "confirm": 0}

    def check(self, action: Action, task: str, obs: Observation | None = None) -> SafetyDecision:
        self.stats["checked"] += 1
        p = self.probe.score(action, obs)
        if p.score < self.flag_threshold:
            return SafetyDecision(Verdict.ALLOW, p, 1)
        self.stats["flagged"] += 1
        verdict, why = self.reviewer.review(action, p, task, obs)
        if verdict is Verdict.BLOCK:
            self.stats["blocked"] += 1
        elif verdict is Verdict.CONFIRM:
            self.stats["confirm"] += 1
        return SafetyDecision(verdict, p, 2, why)
