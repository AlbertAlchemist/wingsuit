"""Privacy-preserving action log.

Like Skydive, Wingsuit never writes screenshots, video or audio to disk. The log keeps a
JSONL record of actions, safety verdicts and status changes only. Any value that looks
like binary/image payload is dropped before writing.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

_DROP_KEYS = {"image", "image_png", "screenshot", "audio", "frame"}


class ActionLog:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else None
        self.records: list[dict] = []
        self._lock = threading.Lock()
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _clean(data: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in data.items() if k not in _DROP_KEYS and not isinstance(v, (bytes, bytearray))}

    def write(self, event: Any) -> None:
        rec = {"ts": round(time.time(), 3), "type": event.type, **self._clean(event.data)}
        with self._lock:
            self.records.append(rec)
            if self.path:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
