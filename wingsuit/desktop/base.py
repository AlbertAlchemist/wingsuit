"""Desktop abstraction shared by the real OS backend and the virtual demo desktop."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Iterable

from ..actions import Action


@dataclass
class Element:
    """An accessibility-tree style UI element (what the planner can 'see' as text)."""

    id: str
    role: str  # button | textbox | label | canvas | window
    label: str
    bbox: tuple[int, int, int, int]  # x, y, w, h
    value: str = ""
    app: str = ""
    focused: bool = False

    @property
    def center(self) -> tuple[int, int]:
        x, y, w, h = self.bbox
        return x + w // 2, y + h // 2

    def contains(self, x: int, y: int) -> bool:
        ex, ey, w, h = self.bbox
        return ex <= x < ex + w and ey <= y < ey + h


@dataclass
class Observation:
    width: int
    height: int
    active_app: str
    elements: list[Element] = field(default_factory=list)
    image_png: bytes | None = None  # never persisted; see ActionLog
    cursor: tuple[int, int] = (0, 0)
    timestamp: float = field(default_factory=time.time)

    def find(self, label: str) -> Element | None:
        return find_element(self.elements, label)

    def to_text(self, max_elements: int = 80) -> str:
        lines = [f"screen {self.width}x{self.height}, active app: {self.active_app or 'unknown'}"]
        for el in self.elements[:max_elements]:
            x, y, w, h = el.bbox
            val = f' value="{el.value}"' if el.value else ""
            foc = " [focused]" if el.focused else ""
            lines.append(f"- {el.role} \"{el.label}\" @({x},{y},{w},{h}){val}{foc}")
        if len(self.elements) > max_elements:
            lines.append(f"... {len(self.elements) - max_elements} more elements")
        return "\n".join(lines)


def find_element(elements: Iterable[Element], label: str) -> Element | None:
    """Exact (case-insensitive) label match first, then id, then substring."""
    want = label.strip().lower()
    els = list(elements)
    for el in els:
        if el.label.lower() == want:
            return el
    for el in els:
        if el.id.lower() == want:
            return el
    for el in els:
        if want and want in el.label.lower():
            return el
    return None


class GroundingError(LookupError):
    pass


class Desktop(ABC):
    """Minimal surface an agent needs to operate a computer."""

    name = "desktop"

    @abstractmethod
    def size(self) -> tuple[int, int]: ...

    @abstractmethod
    def observe(self, include_image: bool = False, max_dim: int = 1280) -> Observation: ...

    @abstractmethod
    def click(self, x: int, y: int, button: str = "left", count: int = 1) -> None: ...

    @abstractmethod
    def move(self, x: int, y: int, duration: float = 0.0) -> None: ...

    @abstractmethod
    def drag(self, x: int, y: int, x2: int, y2: int, duration: float = 0.0) -> None: ...

    @abstractmethod
    def type_text(self, text: str) -> None: ...

    @abstractmethod
    def press(self, keys: tuple[str, ...]) -> None: ...

    @abstractmethod
    def scroll(self, dx: int, dy: int, x: int | None = None, y: int | None = None) -> None: ...

    @abstractmethod
    def open_app(self, name: str) -> None: ...

    def find(self, label: str) -> Element | None:
        return self.observe().find(label)

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    # ------------------------------------------------------------------ grounding
    def ground(self, action: Action) -> Action:
        """Resolve ``target`` labels to coordinates (no-op when x/y already given)."""
        if action.point is not None or not action.get("target"):
            return action
        el = self.find(action.get("target"))
        if el is None:
            raise GroundingError(f"could not find element {action.get('target')!r} on screen")
        x, y = el.center
        return action.with_args(x=x, y=y)

    # ------------------------------------------------------------------ dispatch
    def apply(self, action: Action, glide: float = 0.0) -> None:
        """Execute a grounded action. ``glide`` is the cursor travel time in seconds."""
        k, a = action.kind, action.args
        if k in ("click", "double_click", "right_click", "move", "drag") or (k == "type" and a.get("target")):
            action = self.ground(action)
            a = action.args
        if k == "click":
            self.move(a["x"], a["y"], glide)
            self.click(a["x"], a["y"], a.get("button", "left"), 1)
        elif k == "double_click":
            self.move(a["x"], a["y"], glide)
            self.click(a["x"], a["y"], "left", 2)
        elif k == "right_click":
            self.move(a["x"], a["y"], glide)
            self.click(a["x"], a["y"], "right", 1)
        elif k == "move":
            self.move(a["x"], a["y"], glide)
        elif k == "drag":
            self.drag(a["x"], a["y"], a["x2"], a["y2"], max(glide, 0.05))
        elif k == "type":
            if a.get("target"):
                self.move(a["x"], a["y"], glide)
                self.click(a["x"], a["y"])
            self.type_text(a["text"])
        elif k == "key":
            self.press(tuple(a["keys"]))
        elif k == "scroll":
            self.scroll(a.get("dx", 0), a.get("dy", 0), a.get("x"), a.get("y"))
        elif k == "wait":
            self.sleep(a["seconds"])
        elif k == "open_app":
            self.open_app(a["name"])
        # say / observe / done are handled by the agent, not the desktop
