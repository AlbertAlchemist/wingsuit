"""Zero-model fast path for trivial utterances ("open Mail", "scroll down", "按 enter").

These never touch a model, so they execute in well under a millisecond -- the same trick
real-time computer-use agents use to feel instant for the boring 30% of requests.
"""

from __future__ import annotations

import re

from .actions import Action

STOP_WORDS = {"stop", "cancel", "abort", "halt", "停", "停止", "停下", "取消", "别动", "やめて", "止めて", "ストップ"}

_SHORTCUTS = {
    "copy": ("ctrl", "c"), "复制": ("ctrl", "c"),
    "paste": ("ctrl", "v"), "粘贴": ("ctrl", "v"),
    "undo": ("ctrl", "z"), "撤销": ("ctrl", "z"),
    "redo": ("ctrl", "y"), "重做": ("ctrl", "y"),
    "save": ("ctrl", "s"), "保存": ("ctrl", "s"),
    "select all": ("ctrl", "a"), "全选": ("ctrl", "a"),
    "go back": ("alt", "left"), "返回": ("alt", "left"),
    "new tab": ("ctrl", "t"), "新标签页": ("ctrl", "t"),
    "close tab": ("ctrl", "w"), "关闭标签页": ("ctrl", "w"),
}

_PATTERNS: list[tuple[re.Pattern[str], callable]] = [
    (re.compile(r"^(?:open|launch|start|switch to)\s+(?:the\s+)?(.+?)(?:\s+app)?$", re.I),
     lambda m: [Action("open_app", {"name": m.group(1)})]),
    (re.compile(r"^(?:打开|启动|切换到)\s*(.+)$"), lambda m: [Action("open_app", {"name": m.group(1)})]),
    (re.compile(r"^scroll\s+(down|up)(?:\s+(\d+))?$", re.I),
     lambda m: [Action("scroll", {"dy": (1 if m.group(1).lower() == "down" else -1) * int(m.group(2) or 5)})]),
    (re.compile(r"^(?:向)?(下|上)(?:滚动|滑|翻)(?:\s*(\d+))?$"),
     lambda m: [Action("scroll", {"dy": (1 if m.group(1) == "下" else -1) * int(m.group(2) or 5)})]),
    (re.compile(r"^(?:press|hit|按)\s*([\w+\- ]+)$", re.I),
     lambda m: [Action("key", {"keys": tuple(k.strip().lower() for k in m.group(1).split("+"))})]),
    (re.compile(r"^(?:type|输入)\s*[\"“「](.+)[\"”」]$", re.I), lambda m: [Action("type", {"text": m.group(1)})]),
]


_COMPOUND = (" and ", " then ", ",", "，", "、", "然后", "并且", "再")


def is_stop(utterance: str) -> bool:
    u = utterance.strip().lower().rstrip("!.！。")
    return u in STOP_WORDS


def match(utterance: str) -> list[Action] | None:
    """Return actions for a trivially-parseable utterance, or None to defer to the planner."""
    u = utterance.strip().rstrip("。.!！")
    if not u or len(u) > 60 or any(sep in u.lower() for sep in _COMPOUND):
        return None  # multi-step requests go to the planner
    if u.lower() in _SHORTCUTS:
        return [Action("key", {"keys": _SHORTCUTS[u.lower()]})]
    for pattern, build in _PATTERNS:
        m = pattern.match(u)
        if m:
            return build(m)
    return None
