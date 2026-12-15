"""The real-time agent loop.

observe -> planner streams text -> parser yields action -> safety -> pace -> execute
                     ^                                                       |
                     +------------- observe / replan / steer <--------------+

Key properties (mirroring what Skydive is described as doing):

* **Streaming execution** -- action N runs while the model is still writing action N+1.
* **Always interruptible** -- ``stop()`` from any thread aborts within one action (pacing
  sleeps wait on the stop event, so even a 0.6 s pause is cut short).
* **Steerable** -- ``steer("actually ...")`` abandons the in-flight stream and replans
  with the new instruction at the next action boundary.
* **Real-time safety** -- every action goes through the two-stage :class:`SafetyStack`.
"""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from . import local_commands
from .actions import Action, ActionStreamParser
from .desktop.base import Desktop, GroundingError
from .logstore import ActionLog
from .planners.base import PlanContext, Planner
from .safety import SafetyDecision, SafetyStack, Verdict
from .speed import Pacer, SpeedMode, UsageExhausted, UsageMeter

ConfirmFn = Callable[[Action, SafetyDecision], bool]


@dataclass
class AgentEvent:
    type: str  # status | action | say | safety | note | done | error
    data: dict
    t: float = field(default_factory=time.monotonic)


@dataclass
class RunResult:
    status: str  # done | stopped | max_turns | max_actions | usage_exhausted | error
    summary: str = ""
    actions: int = 0
    turns: int = 0
    duration: float = 0.0
    first_action_latency: float | None = None
    blocked: int = 0
    confirmations: int = 0
    denied: int = 0
    parse_errors: int = 0
    history: list[str] = field(default_factory=list)

    @property
    def actions_per_minute(self) -> float:
        return 60.0 * self.actions / self.duration if self.duration > 0 else 0.0


class Agent:
    def __init__(self, desktop: Desktop, planner: Planner, speed: SpeedMode | str = SpeedMode.DEFAULT,
                 safety: SafetyStack | None = None, confirm: ConfirmFn | None = None,
                 usage: UsageMeter | None = None, log: ActionLog | None = None,
                 include_image: bool | None = None, max_turns: int = 40, max_actions: int = 500,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.desktop = desktop
        self.planner = planner
        self.speed = SpeedMode.parse(speed)
        self.safety = safety or SafetyStack()
        self.confirm = confirm
        self.usage = usage
        self.log = log
        # Screenshots only help pixel-level backends; the virtual desktop is fully described as text.
        self.include_image = include_image if include_image is not None else desktop.name != "virtual"
        self.max_turns = max_turns
        self.max_actions = max_actions
        self._clock = clock
        self._stop = threading.Event()
        self._steer: queue.Queue[str] = queue.Queue()
        self._listeners: list[Callable[[AgentEvent], None]] = []
        self.pacer = Pacer(self.speed, clock=clock, sleep=lambda s: self._stop.wait(s))
        self.running = False

    # ------------------------------------------------------------------ control surface
    def subscribe(self, fn: Callable[[AgentEvent], None]) -> None:
        self._listeners.append(fn)

    def stop(self) -> None:
        self._stop.set()
        self._emit("status", state="stopping")

    def steer(self, text: str) -> None:
        if local_commands.is_stop(text):
            self.stop()
        else:
            self._steer.put(text)
            self._emit("note", text=f"steer: {text}")

    def set_speed(self, mode: SpeedMode | str) -> None:
        self.speed = SpeedMode.parse(mode)
        self.pacer.mode = self.speed
        self._emit("status", state="speed", speed=self.speed.profile.label)

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def _emit(self, type_: str, **data) -> None:
        ev = AgentEvent(type_, data)
        if self.log is not None:
            self.log.write(ev)
        for fn in list(self._listeners):
            try:
                fn(ev)
            except Exception:  # a broken UI must never take down the agent
                pass

    # ------------------------------------------------------------------ main loop
    def run(self, task: str) -> RunResult:
        self._stop.clear()
        self.running = True
        self.planner.reset()
        res = RunResult("error")
        notes: list[str] = []
        t0 = self._clock()
        self._t0 = t0
        self._last_charge = t0
        self._emit("status", state="started", task=task, speed=self.speed.profile.label)
        try:
            res = self._loop(task, notes, res)
        except UsageExhausted as exc:
            res.status, res.summary = "usage_exhausted", str(exc)
        except Exception as exc:  # surface, don't crash the host UI
            res.status, res.summary = "error", f"{type(exc).__name__}: {exc}"
            self._emit("error", message=res.summary)
        finally:
            res.duration = self._clock() - t0
            try:
                self._charge()
            except UsageExhausted:
                pass
            self.running = False
            self._emit("done", status=res.status, summary=res.summary, actions=res.actions,
                       duration=round(res.duration, 3))
        return res

    def _charge(self) -> None:
        if self.usage is None:
            return
        now = self._clock()
        elapsed, self._last_charge = now - self._last_charge, now
        self.usage.charge(elapsed, self.speed)

    def _loop(self, task: str, notes: list[str], res: RunResult) -> RunResult:
        # Fast path: a trivially parseable request never touches the model.
        quick = local_commands.match(task)
        if quick:
            for action in quick:
                outcome = self._execute(action, task, notes, res)
                if outcome != "ok":
                    break
            res.status, res.summary = ("stopped", "stopped by user") if self.stopped else ("done", "local command")
            return res

        empty_turns = 0
        for turn in range(self.max_turns):
            res.turns = turn + 1
            if self.stopped:
                res.status, res.summary = "stopped", "stopped by user"
                return res
            self._drain_steering(notes)
            obs = self.desktop.observe(self.include_image, self.speed.profile.screenshot_max_dim)
            ctx = PlanContext(task, obs, res.history, notes, turn)
            self._emit("status", state="thinking", turn=turn)
            parser = ActionStreamParser()
            outcome = "observe"
            got_action = False
            stream = self.planner.stream(ctx)
            try:
                for chunk in stream:
                    for action in parser.feed(chunk):
                        got_action = True
                        outcome = self._execute(action, task, notes, res)
                        if outcome != "ok":
                            break
                    else:
                        if self.stopped or not self._steer.empty():
                            outcome = "stop" if self.stopped else "steer"
                        else:
                            continue
                    break
            finally:
                close = getattr(stream, "close", None)
                if close:
                    close()  # abandon generation early -- the model may still be writing
            res.parse_errors += len(parser.errors)
            for err in parser.errors[-3:]:
                notes.append(f"parser: ignored malformed action ({err[:80]})")
            self._charge()
            if outcome == "done":
                res.status = "done"
                return res
            if outcome == "stop" or self.stopped:
                res.status, res.summary = "stopped", "stopped by user"
                return res
            if outcome == "max_actions":
                res.status = "max_actions"
                return res
            empty_turns = 0 if got_action else empty_turns + 1
            if empty_turns >= 3:
                res.status, res.summary = "error", "planner produced no valid actions three times"
                return res
        res.status, res.summary = "max_turns", f"gave up after {self.max_turns} turns"
        return res

    def _drain_steering(self, notes: list[str]) -> None:
        while not self._steer.empty():
            text = self._steer.get_nowait()
            notes.append(f"user: {text}")

    # ------------------------------------------------------------------ one action
    def _execute(self, action: Action, task: str, notes: list[str], res: RunResult) -> str:
        """Returns ok | observe | done | replan | stop | max_actions."""
        if self.stopped:
            return "stop"
        if action.kind == "say":
            self._emit("say", text=action.get("text"))
            return "ok"
        if action.kind == "done":
            res.summary = action.get("summary") or res.summary or "done"
            return "done"
        if action.kind == "observe":
            return "observe"
        if res.actions >= self.max_actions:
            return "max_actions"

        obs = self.desktop.observe(False)
        decision = self.safety.check(action, task, obs)
        if decision.stage == 2:
            self._emit("safety", action=action.describe(), verdict=decision.verdict.value,
                       score=round(decision.probe.score, 2), reasons=decision.probe.reasons,
                       rationale=decision.rationale)
        if decision.verdict is Verdict.BLOCK:
            res.blocked += 1
            notes.append(f"safety: blocked '{action.describe()}' -- {decision.rationale}")
            res.history.append(f"{action.describe()} -> BLOCKED")
            return "replan"
        if decision.verdict is Verdict.CONFIRM:
            res.confirmations += 1
            self._emit("status", state="awaiting_confirmation", action=action.describe())
            approved = bool(self.confirm and self.confirm(action, decision))
            if self.stopped:
                return "stop"
            if not approved:
                res.denied += 1
                notes.append(f"user denied '{action.describe()}'")
                res.history.append(f"{action.describe()} -> DENIED by user")
                return "replan"

        self.pacer.wait()
        if self.stopped:
            return "stop"
        try:
            self.desktop.apply(action, glide=self.speed.profile.glide)
        except GroundingError as exc:
            notes.append(f"grounding: {exc}")
            res.history.append(f"{action.describe()} -> FAILED ({exc})")
            self._emit("error", message=str(exc))
            return "replan"
        res.actions += 1
        if res.first_action_latency is None:
            res.first_action_latency = self._clock() - self._t0
        res.history.append(f"{action.describe()} -> ok")
        self._emit("action", text=action.describe(), kind=action.kind, args=_jsonable(action.args), n=res.actions)
        return "ok"


def _jsonable(args: dict) -> dict:
    return {k: (list(v) if isinstance(v, tuple) else v) for k, v in args.items()}
