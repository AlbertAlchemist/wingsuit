"""Real OS backend: pyautogui for input, mss + Pillow for screen capture.

Install with ``pip install wingsuit[desktop]``. Works on Windows, macOS and Linux (X11).
Element-level grounding is not available here (no accessibility tree yet), so planners
must emit pixel coordinates; ``observe(include_image=True)`` provides the screenshot.
"""

from __future__ import annotations

import io
import subprocess
import sys

from .base import Desktop, Element, Observation

_KEY_ALIASES = {"cmd": "command", "return": "enter", "esc": "escape", "win": "winleft", "super": "winleft"}


class RealDesktop(Desktop):
    name = "real"

    def __init__(self) -> None:
        try:
            import pyautogui  # type: ignore
        except ImportError as exc:  # pragma: no cover - depends on optional deps
            raise RuntimeError("RealDesktop needs: pip install 'wingsuit[desktop]'") from exc
        self.pg = pyautogui
        pyautogui.FAILSAFE = True  # slam the mouse into a screen corner to abort
        pyautogui.PAUSE = 0.0  # pacing is owned by wingsuit.speed.Pacer
        self._scale = 1.0

    def size(self) -> tuple[int, int]:
        w, h = self.pg.size()
        return int(w), int(h)

    def observe(self, include_image: bool = False, max_dim: int = 1280) -> Observation:
        w, h = self.size()
        png = None
        self._scale = 1.0
        if include_image:
            import mss  # type: ignore
            from PIL import Image  # type: ignore

            with mss.mss() as sct:
                shot = sct.grab(sct.monitors[1])
                img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            if max(img.size) > max_dim:
                self._scale = max(img.size) / max_dim
                img = img.resize((round(img.width / self._scale), round(img.height / self._scale)))
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=False)
            png = buf.getvalue()
        x, y = self.pg.position()
        return Observation(w, h, _active_window_title(), [Element("screen", "window", "screen", (0, 0, w, h))],
                           png, (int(x), int(y)))

    def to_screen(self, x: int, y: int) -> tuple[int, int]:
        """Map coordinates in the (possibly downscaled) screenshot back to the screen."""
        return round(x * self._scale), round(y * self._scale)

    def move(self, x: int, y: int, duration: float = 0.0) -> None:
        sx, sy = self.to_screen(x, y)
        self.pg.moveTo(sx, sy, duration=duration)

    def click(self, x: int, y: int, button: str = "left", count: int = 1) -> None:
        sx, sy = self.to_screen(x, y)
        self.pg.click(sx, sy, clicks=count, button=button)

    def drag(self, x: int, y: int, x2: int, y2: int, duration: float = 0.0) -> None:
        sx, sy = self.to_screen(x, y)
        ex, ey = self.to_screen(x2, y2)
        self.pg.moveTo(sx, sy)
        self.pg.dragTo(ex, ey, duration=max(duration, 0.05), button="left")

    def type_text(self, text: str) -> None:
        if text.isascii():
            self.pg.write(text, interval=0.0)
        else:  # pyautogui cannot type CJK/emoji directly: paste via clipboard
            _paste(self.pg, text)

    def press(self, keys: tuple[str, ...]) -> None:
        mapped = [_KEY_ALIASES.get(k, k) for k in keys]
        if len(mapped) == 1:
            self.pg.press(mapped[0])
        else:
            self.pg.hotkey(*mapped)

    def scroll(self, dx: int, dy: int, x: int | None = None, y: int | None = None) -> None:
        kw = {}
        if x is not None and y is not None:
            kw = dict(zip(("x", "y"), self.to_screen(x, y)))
        if dy:
            self.pg.scroll(-dy, **kw)  # positive dy = scroll down
        if dx:
            self.pg.hscroll(dx, **kw)

    def open_app(self, name: str) -> None:
        if sys.platform == "win32":
            self.pg.press("win")
            self.pg.sleep(0.25)
            _paste(self.pg, name)
            self.pg.sleep(0.35)
            self.pg.press("enter")
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-a", name])
        else:
            subprocess.Popen([name.lower()])


def _paste(pg, text: str) -> None:
    try:
        import pyperclip  # type: ignore

        pyperclip.copy(text)
        pg.hotkey("command" if sys.platform == "darwin" else "ctrl", "v")
    except Exception:  # pragma: no cover
        pg.write(text)


def _active_window_title() -> str:
    try:
        import pygetwindow  # type: ignore

        win = pygetwindow.getActiveWindow()
        return win.title if win else ""
    except Exception:
        return ""
