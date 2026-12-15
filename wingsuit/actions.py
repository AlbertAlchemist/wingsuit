"""Action protocol: schema, validation and an incremental (streaming) parser.

The planner emits one JSON object per action, e.g.::

    {"action": "click", "target": "Send"}
    {"action": "type", "text": "hello"}
    {"action": "observe"}

Objects may be separated by newlines, commas, whitespace, wrapped in a JSON array or a
markdown fence -- the streaming parser just extracts every balanced top-level ``{...}``
as soon as its closing brace arrives, so the agent can execute action N while the model
is still generating action N+1.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable

# kind -> (required args, optional args)
SCHEMA: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "click": ((), ("x", "y", "target", "button")),
    "double_click": ((), ("x", "y", "target")),
    "right_click": ((), ("x", "y", "target")),
    "move": ((), ("x", "y", "target")),
    "drag": (("x2", "y2"), ("x", "y", "target")),
    "type": (("text",), ("target",)),
    "key": (("keys",), ()),
    "scroll": ((), ("dx", "dy", "x", "y")),
    "wait": (("seconds",), ()),
    "open_app": (("name",), ()),
    "say": (("text",), ()),
    "observe": ((), ()),
    "done": ((), ("summary",)),
}

POINTER_KINDS = {"click", "double_click", "right_click", "move", "drag"}
TERMINAL_KINDS = {"observe", "done"}


class ActionError(ValueError):
    """Raised for malformed actions."""


@dataclass(frozen=True)
class Action:
    kind: str
    args: dict[str, Any] = field(default_factory=dict)

    def get(self, key: str, default: Any = None) -> Any:
        return self.args.get(key, default)

    @property
    def point(self) -> tuple[int, int] | None:
        if "x" in self.args and "y" in self.args:
            return int(self.args["x"]), int(self.args["y"])
        return None

    def with_args(self, **kw: Any) -> "Action":
        return Action(self.kind, {**self.args, **kw})

    def to_json(self) -> str:
        return json.dumps({"action": self.kind, **self.args}, ensure_ascii=False)

    def describe(self) -> str:
        a = self.args
        if self.kind in POINTER_KINDS:
            where = a.get("target") or (f"({a.get('x')},{a.get('y')})" if "x" in a else "?")
            extra = f" -> ({a['x2']},{a['y2']})" if self.kind == "drag" else ""
            return f"{self.kind} {where}{extra}"
        if self.kind == "type":
            t = a["text"]
            return f'type "{t[:40]}{"..." if len(t) > 40 else ""}"'
        if self.kind == "key":
            return f"key {'+'.join(a['keys'])}"
        if self.kind == "scroll":
            return f"scroll dy={a.get('dy', 0)} dx={a.get('dx', 0)}"
        if self.kind in ("open_app",):
            return f"open {a['name']}"
        if self.kind in ("say", "done"):
            return f"{self.kind}: {a.get('text') or a.get('summary') or ''}"
        if self.kind == "wait":
            return f"wait {a['seconds']}s"
        return self.kind


def _normalize_keys(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        parts = [p for p in value.replace(" ", "").split("+") if p]
    elif isinstance(value, (list, tuple)):
        parts = [str(p).strip() for p in value if str(p).strip()]
    else:
        raise ActionError(f"keys must be a string or list, got {type(value).__name__}")
    if not parts:
        raise ActionError("keys must not be empty")
    return tuple(p.lower() for p in parts)


def parse_action(obj: dict[str, Any]) -> Action:
    """Validate a decoded JSON object and turn it into an :class:`Action`."""
    if not isinstance(obj, dict):
        raise ActionError("action must be a JSON object")
    kind = obj.get("action") or obj.get("type_") or obj.get("kind")
    if not isinstance(kind, str):
        raise ActionError(f"missing 'action' field in {obj!r}")
    kind = kind.strip().lower()
    if kind not in SCHEMA:
        raise ActionError(f"unknown action {kind!r}")
    required, optional = SCHEMA[kind]
    allowed = set(required) | set(optional)
    args: dict[str, Any] = {}
    for key, value in obj.items():
        if key in ("action", "type_", "kind"):
            continue
        if key not in allowed:
            continue  # tolerate chatty extras such as "reason"
        args[key] = value
    missing = [r for r in required if r not in args]
    if missing:
        raise ActionError(f"{kind}: missing {', '.join(missing)}")
    if kind in POINTER_KINDS and "target" not in args and not ("x" in args and "y" in args):
        raise ActionError(f"{kind}: needs either target or x/y")
    for k in ("x", "y", "x2", "y2", "dx", "dy"):
        if k in args:
            try:
                args[k] = int(round(float(args[k])))
            except (TypeError, ValueError) as exc:
                raise ActionError(f"{kind}: {k} must be a number") from exc
    if kind == "key":
        args["keys"] = _normalize_keys(args["keys"])
    if kind == "wait":
        args["seconds"] = max(0.0, min(float(args["seconds"]), 10.0))
    if kind in ("type", "say") and not isinstance(args["text"], str):
        args["text"] = str(args["text"])
    if kind == "click" and args.get("button") not in (None, "left", "right", "middle"):
        raise ActionError("click: button must be left/right/middle")
    return Action(kind, args)


class ActionStreamParser:
    """Incrementally extracts actions from a stream of text chunks.

    ``feed`` returns every action whose closing brace arrived in this chunk. Malformed
    objects are collected in ``errors`` instead of raising, so one bad action never
    stalls the stream.
    """

    def __init__(self) -> None:
        self._buf: list[str] = []
        self._depth = 0
        self._in_str = False
        self._escape = False
        self.errors: list[str] = []
        self.count = 0

    def feed(self, chunk: str) -> list[Action]:
        out: list[Action] = []
        for ch in chunk:
            if self._depth == 0:
                if ch == "{":
                    self._depth = 1
                    self._buf = ["{"]
                continue  # skip separators, fences, prose between objects
            self._buf.append(ch)
            if self._in_str:
                if self._escape:
                    self._escape = False
                elif ch == "\\":
                    self._escape = True
                elif ch == '"':
                    self._in_str = False
                continue
            if ch == '"':
                self._in_str = True
            elif ch == "{":
                self._depth += 1
            elif ch == "}":
                self._depth -= 1
                if self._depth == 0:
                    raw = "".join(self._buf)
                    self._buf = []
                    action = self._decode(raw)
                    if action is not None:
                        out.append(action)
        return out

    def _decode(self, raw: str) -> Action | None:
        try:
            action = parse_action(json.loads(raw))
        except (json.JSONDecodeError, ActionError) as exc:
            self.errors.append(f"{exc} :: {raw[:120]}")
            return None
        self.count += 1
        return action

    @property
    def pending(self) -> bool:
        """True while an object is partially received."""
        return self._depth > 0


def parse_all(text: str | Iterable[str]) -> list[Action]:
    parser = ActionStreamParser()
    chunks = [text] if isinstance(text, str) else text
    out: list[Action] = []
    for c in chunks:
        out.extend(parser.feed(c))
    return out
