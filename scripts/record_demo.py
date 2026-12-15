"""Record docs/demo.gif: runs the GUI demo on the virtual desktop and screen-grabs the window."""
import ctypes
import sys
import time
from pathlib import Path

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

from wingsuit import Agent, OfflinePlanner, VirtualDesktop  # noqa: E402
from wingsuit.ui import DemoWindow  # noqa: E402

TASKS = sys.argv[1:] or ["Play the number game", "Send an email to sam@example.com about the launch saying We ship Monday!", "Sketch a diagram of Voice -> Plan -> Act -> Observe"]
OUT = Path(__file__).resolve().parents[1] / "docs" / "demo.gif"

agent = Agent(VirtualDesktop(seed=11), OfflinePlanner(), speed="fast", confirm=lambda a, d: True)
win = DemoWindow(agent)
win.root.attributes("-topmost", True)
frames = []
state = {"next": 0, "idle_since": time.time()}


def grab():
    r = win.root
    x, y = r.winfo_rootx(), r.winfo_rooty()
    img = ImageGrab.grab(bbox=(x, y, x + r.winfo_width(), y + r.winfo_height()))
    frames.append(img.convert("P", palette=1, colors=128))
    busy = win.ctl.worker is not None and win.ctl.worker.is_alive()
    if busy:
        state["idle_since"] = None
    else:
        if state["idle_since"] is None:
            state["idle_since"] = time.time()
        idle = time.time() - state["idle_since"]
        if state["next"] < len(TASKS) and idle > 1.0:
            win.ctl.submit(TASKS[state["next"]])
            state["next"] += 1
            state["idle_since"] = None
        elif state["next"] >= len(TASKS) and idle > 2.0:
            r.quit()
            return
    r.after(90, grab)


win.root.after(800, grab)
win.run()
small = [f.resize((f.width * 2 // 3, f.height * 2 // 3)) for f in frames]
small[0].save(OUT, save_all=True, append_images=small[1:], duration=90, loop=0, optimize=True)
print(f"wrote {OUT} ({len(frames)} frames, {OUT.stat().st_size / 1e6:.1f} MB)")
