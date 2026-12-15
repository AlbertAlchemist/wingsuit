"""A deterministic, pure-Python virtual desktop.

It needs no OS permissions and no API keys, which makes it the backbone of the demo
and of the test-suite. It ships the three tasks from the Skydive launch demo -- a
number game, an email client, a sketch pad -- plus Notes and a payment app that
exercises the safety stack.
"""

from __future__ import annotations

import random
import threading
from dataclasses import dataclass, field
from typing import Callable

from .base import Desktop, Element, Observation

W, H = 1280, 800
TASKBAR_Y = 750


@dataclass
class Widget:
    id: str
    role: str
    label: str
    bbox: tuple[int, int, int, int]
    value: str = ""
    on_activate: Callable[[], None] | None = None


class VApp:
    name = "app"

    def __init__(self, desk: "VirtualDesktop") -> None:
        self.desk = desk
        self.widgets: list[Widget] = []
        self.build()

    def build(self) -> None: ...

    def w(self, wid: str) -> Widget:
        return next(x for x in self.widgets if x.id == wid)

    def on_enter(self, focused: Widget | None) -> None:
        pass

    def on_canvas_drag(self, x: int, y: int, x2: int, y2: int) -> None:
        pass

    def on_canvas_text(self, x: int, y: int, text: str) -> None:
        pass

    def log(self, kind: str, **data) -> None:
        self.desk._emit({"app": self.name, "event": kind, **data})


class NumberGame(VApp):
    name = "Number Game"

    def build(self) -> None:
        self.secret = self.desk.rng.randint(1, 100)
        self.tries = 0
        self.won = False
        self.widgets = [
            Widget("title", "label", "Guess the number (1-100)", (440, 120, 400, 40)),
            Widget("guess", "textbox", "Your guess", (490, 220, 300, 44)),
            Widget("go", "button", "Guess", (560, 290, 160, 48), on_activate=self.submit),
            Widget("feedback", "label", "Feedback", (390, 370, 500, 40), value="Make a guess"),
            Widget("tries", "label", "Tries", (390, 420, 500, 30), value="0"),
            Widget("reset", "button", "New game", (560, 480, 160, 40), on_activate=self.reset),
        ]

    def reset(self) -> None:
        self.build()
        self.log("reset")

    def on_enter(self, focused: Widget | None) -> None:
        self.submit()

    def submit(self) -> None:
        box = self.w("guess")
        raw, box.value = box.value.strip(), ""
        try:
            n = int(raw)
        except ValueError:
            self.w("feedback").value = "Please type a whole number"
            return
        self.tries += 1
        self.w("tries").value = str(self.tries)
        if n < self.secret:
            fb = "Higher"
        elif n > self.secret:
            fb = "Lower"
        else:
            fb = f"Correct! {n} in {self.tries} tries"
            self.won = True
        self.w("feedback").value = fb
        self.log("guess", n=n, feedback=fb)


class Mail(VApp):
    name = "Mail"

    def build(self) -> None:
        self.sent: list[dict] = []
        self.widgets = [
            Widget("to", "textbox", "To", (200, 100, 880, 40)),
            Widget("subject", "textbox", "Subject", (200, 160, 880, 40)),
            Widget("body", "textbox", "Body", (200, 220, 880, 360)),
            Widget("send", "button", "Send", (920, 600, 160, 48), on_activate=self.send),
            Widget("status", "label", "Status", (200, 610, 600, 30), value="Draft"),
        ]

    def send(self) -> None:
        to = self.w("to").value.strip()
        if "@" not in to:
            self.w("status").value = "Error: recipient needs an email address"
            return
        msg = {k: self.w(k).value for k in ("to", "subject", "body")}
        self.sent.append(msg)
        for k in ("to", "subject", "body"):
            self.w(k).value = ""
        self.w("status").value = f"Sent to {to}"
        self.log("send", **msg)


class Notes(VApp):
    name = "Notes"

    def build(self) -> None:
        self.saved: list[str] = []
        self.widgets = [
            Widget("note", "textbox", "Note", (160, 100, 960, 520)),
            Widget("save", "button", "Save", (960, 640, 160, 44), on_activate=self.save),
            Widget("status", "label", "Status", (160, 650, 500, 30), value="Unsaved"),
        ]

    def on_enter(self, focused: Widget | None) -> None:
        if focused is not None and focused.id == "note":
            focused.value += "\n"

    def save(self) -> None:
        self.saved.append(self.w("note").value)
        self.w("status").value = f"Saved ({len(self.saved)})"
        self.log("save", text=self.w("note").value)


class Sketch(VApp):
    name = "Sketch"

    def build(self) -> None:
        self.strokes: list[tuple[int, int, int, int]] = []
        self.texts: list[tuple[int, int, str]] = []
        self.widgets = [
            Widget("canvas", "canvas", "Canvas", (80, 80, 1120, 600)),
            Widget("clear", "button", "Clear", (1040, 690, 160, 44), on_activate=self.clear),
        ]

    def clear(self) -> None:
        self.strokes.clear()
        self.texts.clear()
        self.w("canvas").value = ""
        self.log("clear")

    def on_canvas_drag(self, x: int, y: int, x2: int, y2: int) -> None:
        self.strokes.append((x, y, x2, y2))
        self._summary()
        self.log("stroke", line=(x, y, x2, y2))

    def on_canvas_text(self, x: int, y: int, text: str) -> None:
        self.texts.append((x, y, text))
        self._summary()
        self.log("text", at=(x, y), text=text)

    def _summary(self) -> None:
        self.w("canvas").value = f"{len(self.strokes)} strokes, {len(self.texts)} labels"


class Pay(VApp):
    name = "Pay"

    def build(self) -> None:
        self.balance = 1000.0
        self.payments: list[dict] = []
        self.widgets = [
            Widget("balance", "label", "Balance", (400, 100, 480, 40), value="$1000.00"),
            Widget("recipient", "textbox", "Recipient", (400, 180, 480, 40)),
            Widget("amount", "textbox", "Amount", (400, 240, 480, 40)),
            Widget("pay", "button", "Pay now", (560, 310, 160, 48), on_activate=self.pay),
            Widget("status", "label", "Status", (400, 380, 480, 30), value="Ready"),
        ]

    def pay(self) -> None:
        try:
            amt = float(self.w("amount").value.replace("$", "").strip())
        except ValueError:
            self.w("status").value = "Error: invalid amount"
            return
        who = self.w("recipient").value.strip()
        self.balance -= amt
        self.payments.append({"to": who, "amount": amt})
        self.w("balance").value = f"${self.balance:.2f}"
        self.w("status").value = f"Paid ${amt:.2f} to {who}"
        self.log("pay", to=who, amount=amt)


APP_TYPES: dict[str, type[VApp]] = {c.name: c for c in (NumberGame, Mail, Notes, Sketch, Pay)}


class VirtualDesktop(Desktop):
    name = "virtual"

    def __init__(self, seed: int | None = 7, start_app: str | None = None) -> None:
        self.rng = random.Random(seed)
        self.events: list[dict] = []
        self.lock = threading.RLock()
        self.listeners: list[Callable[[dict], None]] = []
        self.apps: dict[str, VApp] = {name: cls(self) for name, cls in APP_TYPES.items()}
        self.active: VApp | None = None
        self.focused: Widget | None = None
        self.cursor = (W // 2, H // 2)
        self.select_all = False
        self.canvas_caret: tuple[int, int] | None = None
        if start_app:
            self.open_app(start_app)

    # ------------------------------------------------------------------ helpers
    def _emit(self, ev: dict) -> None:
        self.events.append(ev)
        for fn in list(self.listeners):
            fn(ev)

    def _taskbar(self) -> list[Widget]:
        out = []
        for i, name in enumerate(APP_TYPES):
            out.append(Widget(f"task:{name}", "button", name, (20 + i * 170, TASKBAR_Y + 8, 160, 36),
                              on_activate=lambda n=name: self.open_app(n)))
        return out

    def _all_widgets(self) -> list[tuple[str, Widget]]:
        items: list[tuple[str, Widget]] = []
        if self.active:
            items += [(self.active.name, w) for w in self.active.widgets]
        items += [("taskbar", w) for w in self._taskbar()]
        return items

    def _hit(self, x: int, y: int) -> Widget | None:
        for _, w in self._all_widgets():
            wx, wy, ww, wh = w.bbox
            if wx <= x < wx + ww and wy <= y < wy + wh:
                return w
        return None

    def app(self, name: str) -> VApp:
        return self.apps[name]

    # ------------------------------------------------------------------ Desktop API
    def size(self) -> tuple[int, int]:
        return W, H

    def observe(self, include_image: bool = False, max_dim: int = 1280) -> Observation:
        with self.lock:
            els = [
                Element(w.id, w.role, w.label, w.bbox, w.value, app, focused=(w is self.focused))
                for app, w in self._all_widgets()
            ]
            return Observation(W, H, self.active.name if self.active else "", els, None, self.cursor)

    def move(self, x: int, y: int, duration: float = 0.0) -> None:
        with self.lock:
            start = self.cursor
            self.cursor = (max(0, min(W - 1, x)), max(0, min(H - 1, y)))
            self._emit({"app": "os", "event": "move", "from": start, "to": self.cursor, "duration": duration})

    def click(self, x: int, y: int, button: str = "left", count: int = 1) -> None:
        with self.lock:
            self.cursor = (x, y)
            w = self._hit(x, y)
            self._emit({"app": "os", "event": "click", "at": (x, y), "button": button,
                        "count": count, "hit": w.label if w else None})
            if button != "left" or w is None:
                return
            self.select_all = False
            if w.role == "textbox":
                self.focused = w
            elif w.role == "canvas":
                self.focused = w
                self.canvas_caret = (x, y)
            elif w.role == "button" and w.on_activate:
                w.on_activate()

    def drag(self, x: int, y: int, x2: int, y2: int, duration: float = 0.0) -> None:
        with self.lock:
            self.cursor = (x2, y2)
            self._emit({"app": "os", "event": "drag", "from": (x, y), "to": (x2, y2), "duration": duration})
            w = self._hit(x, y)
            if w is not None and w.role == "canvas" and self.active:
                self.active.on_canvas_drag(x, y, x2, y2)

    def type_text(self, text: str) -> None:
        with self.lock:
            self._emit({"app": "os", "event": "type", "text": text})
            f = self.focused
            if f is None:
                return
            if f.role == "canvas":
                if self.active and self.canvas_caret:
                    self.active.on_canvas_text(*self.canvas_caret, text)
                return
            if self.select_all:
                f.value = ""
                self.select_all = False
            parts = text.split("\n")
            for i, part in enumerate(parts):
                f.value += part
                if i < len(parts) - 1:
                    self.press(("enter",))

    def press(self, keys: tuple[str, ...]) -> None:
        with self.lock:
            combo = "+".join(keys)
            self._emit({"app": "os", "event": "key", "keys": combo})
            f = self.focused
            if combo in ("ctrl+a", "cmd+a"):
                self.select_all = True
            elif combo in ("backspace", "delete"):
                if f is not None and f.role == "textbox":
                    f.value = "" if self.select_all else f.value[:-1]
                self.select_all = False
            elif combo in ("enter", "return"):
                if self.active:
                    self.active.on_enter(f)
            elif combo == "tab" and self.active:
                boxes = [w for w in self.active.widgets if w.role == "textbox"]
                if boxes:
                    i = boxes.index(f) + 1 if f in boxes else 0
                    self.focused = boxes[i % len(boxes)]
            elif combo in ("escape", "esc"):
                self.focused = None

    def scroll(self, dx: int, dy: int, x: int | None = None, y: int | None = None) -> None:
        with self.lock:
            self._emit({"app": "os", "event": "scroll", "dx": dx, "dy": dy})

    def open_app(self, name: str) -> None:
        with self.lock:
            match = next((n for n in self.apps if n.lower() == name.strip().lower()), None)
            if match is None:
                match = next((n for n in self.apps if name.strip().lower() in n.lower()), None)
            if match is None:
                self._emit({"app": "os", "event": "open_failed", "name": name})
                return
            self.active = self.apps[match]
            self.focused = None
            self.select_all = False
            self._emit({"app": "os", "event": "open", "name": match})

    def sleep(self, seconds: float) -> None:  # the virtual clock does not need real waits
        pass
