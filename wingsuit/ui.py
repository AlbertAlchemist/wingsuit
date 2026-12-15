"""Tk user interfaces.

* :class:`DemoWindow` -- renders the virtual desktop live (ghost cursor, click ripples,
  sketch strokes) with the Wingsuit HUD docked on top. Zero setup, zero API keys.
* :class:`Hud` -- a small always-on-top floating pill for driving the *real* desktop.

Both share the same control surface: a command box (type a task, or type while it runs to
steer), a Stop button + Esc, a speed selector, a mic button (if voice is installed) and
modal confirmation for actions the safety stack escalates.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox

from .actions import Action
from .agent import Agent, AgentEvent
from .safety import SafetyDecision
from .speed import SpeedMode

BG, PANEL, FG, MUTED, ACCENT, WARN, OK = "#0f1117", "#1b1e27", "#e8eaf0", "#8b90a0", "#4f8cff", "#ff9f43", "#2ecc71"
STATE_COLORS = {"idle": MUTED, "thinking": ACCENT, "acting": OK, "awaiting_confirmation": WARN,
                "stopping": "#ff5c5c", "listening": "#c56cf0"}


class _Controller:
    """Glue between an Agent running in a worker thread and the Tk main loop."""

    def __init__(self, root: tk.Tk, agent: Agent) -> None:
        self.root = root
        self.agent = agent
        self.events: queue.Queue[AgentEvent] = queue.Queue()
        agent.subscribe(self.events.put)
        agent.confirm = self._confirm_from_worker
        self.worker: threading.Thread | None = None

    def submit(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        if self.agent.running:
            self.agent.steer(text)
        else:
            self.worker = threading.Thread(target=self.agent.run, args=(text,), daemon=True)
            self.worker.start()

    def _confirm_from_worker(self, action: Action, decision: SafetyDecision) -> bool:
        answer: dict[str, bool] = {}
        done = threading.Event()

        def ask() -> None:
            answer["ok"] = messagebox.askyesno(
                "Wingsuit - confirm action",
                f"{action.describe()}\n\nWhy this was flagged: {'; '.join(decision.probe.reasons)}\n"
                f"Reviewer: {decision.rationale}\n\nAllow it?", parent=self.root)
            done.set()

        self.root.after(0, ask)
        while not done.wait(0.1):
            if self.agent.stopped:
                return False
        return answer.get("ok", False)


def _build_hud(parent: tk.Misc, ctl: _Controller, compact: bool = False) -> dict:
    frame = tk.Frame(parent, bg=PANEL, padx=10, pady=8)
    top = tk.Frame(frame, bg=PANEL)
    top.pack(fill="x")
    dot = tk.Canvas(top, width=14, height=14, bg=PANEL, highlightthickness=0)
    dot_id = dot.create_oval(2, 2, 12, 12, fill=MUTED, outline="")
    dot.pack(side="left")
    state = tk.Label(top, text="Wingsuit ready", fg=FG, bg=PANEL, font=("Segoe UI", 10, "bold"))
    state.pack(side="left", padx=6)
    speed_var = tk.StringVar(value=ctl.agent.speed.profile.label)
    speed = tk.OptionMenu(top, speed_var, *[m.profile.label for m in SpeedMode],
                          command=lambda v: ctl.agent.set_speed(v))
    speed.configure(bg=PANEL, fg=FG, highlightthickness=0, activebackground=ACCENT, relief="flat")
    speed.pack(side="right")
    tk.Button(top, text="■ Stop (Esc)", command=ctl.agent.stop, bg="#ff5c5c", fg="white", relief="flat",
              padx=8).pack(side="right", padx=6)
    entry = tk.Entry(frame, bg=BG, fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 11))
    entry.pack(fill="x", pady=(8, 4), ipady=5)
    entry.insert(0, "Play the number game")

    def send(_e=None) -> None:
        ctl.submit(entry.get())
        entry.delete(0, "end")

    entry.bind("<Return>", send)
    row = tk.Frame(frame, bg=PANEL)
    row.pack(fill="x")
    tk.Button(row, text="Go ⏎", command=send, bg=ACCENT, fg="white", relief="flat", padx=10).pack(side="left")
    mic = tk.Button(row, text="🎤 Speak", bg=PANEL, fg=FG, relief="flat")
    mic.pack(side="left", padx=6)
    last = tk.Label(row, text="", fg=MUTED, bg=PANEL, font=("Consolas", 9), anchor="w")
    last.pack(side="left", fill="x", expand=True)
    log = None
    if not compact:
        log = tk.Text(frame, height=7, bg=BG, fg=FG, relief="flat", font=("Consolas", 9), wrap="word")
        log.pack(fill="x", pady=(6, 0))

    def listen() -> None:
        from . import voice

        def work() -> None:
            ctl.events.put(AgentEvent("status", {"state": "listening"}))
            try:
                text = voice.listen_once()
                ctl.events.put(AgentEvent("note", {"text": f"heard: {text}"}))
                ctl.root.after(0, lambda: ctl.submit(text))
            except Exception as exc:  # voice extras missing or mic error
                ctl.events.put(AgentEvent("error", {"message": f"voice: {exc}"}))

        threading.Thread(target=work, daemon=True).start()

    mic.configure(command=listen)
    parent.bind_all("<Escape>", lambda e: ctl.agent.stop())
    return {"frame": frame, "dot": dot, "dot_id": dot_id, "state": state, "last": last, "log": log,
            "entry": entry, "speed_var": speed_var}


def _pump(ctl: _Controller, hud: dict) -> None:
    while True:
        try:
            ev = ctl.events.get_nowait()
        except queue.Empty:
            break
        d = ev.data
        line = None
        if ev.type == "status":
            st = d.get("state", "")
            if st == "speed":
                hud["speed_var"].set(d["speed"])
                continue
            label = {"started": "acting", "thinking": "thinking"}.get(st, st)
            hud["dot"].itemconfigure(hud["dot_id"], fill=STATE_COLORS.get(label, ACCENT))
            hud["state"].configure(text={"started": f"▶ {d.get('task', '')[:48]}",
                                         "thinking": "Thinking…", "awaiting_confirmation": "Needs your OK",
                                         "listening": "Listening…", "stopping": "Stopping"}.get(st, st))
        elif ev.type == "action":
            hud["dot"].itemconfigure(hud["dot_id"], fill=OK)
            hud["last"].configure(text=f"#{d['n']} {d['text']}")
            line = f"→ {d['text']}"
        elif ev.type == "say":
            line = f"💬 {d['text']}"
        elif ev.type == "safety":
            line = f"🛡 {d['verdict'].upper()} {d['action']} (score {d['score']})"
        elif ev.type in ("note", "error"):
            line = f"· {d.get('text') or d.get('message')}"
        elif ev.type == "done":
            hud["dot"].itemconfigure(hud["dot_id"], fill=MUTED)
            hud["state"].configure(text=f"✓ {d['status']}: {d.get('summary', '')}"[:70])
            line = f"■ {d['status']} — {d['actions']} actions in {d['duration']}s"
        if line and hud["log"] is not None:
            hud["log"].insert("end", line + "\n")
            hud["log"].see("end")
    ctl.root.after(30, _pump, ctl, hud)


class DemoWindow:
    """Virtual desktop + HUD in one window."""

    SCALE = 0.75

    def __init__(self, agent: Agent) -> None:
        from .desktop.virtual import TASKBAR_Y, VirtualDesktop

        assert isinstance(agent.desktop, VirtualDesktop)
        self.desk = agent.desktop
        self.taskbar_y = TASKBAR_Y
        self.root = tk.Tk()
        self.root.title("Wingsuit — live demo (virtual desktop)")
        self.root.configure(bg=BG)
        self.ctl = _Controller(self.root, agent)
        self.hud = _build_hud(self.root, self.ctl)
        self.hud["frame"].pack(fill="x")
        w, h = self.desk.size()
        self.canvas = tk.Canvas(self.root, width=int(w * self.SCALE), height=int(h * self.SCALE), bg="#f4f6fb",
                                highlightthickness=0)
        self.canvas.pack()
        self.ghost = list(self.desk.cursor)
        self.ripples: list[list[float]] = []
        self.desk.listeners.append(self._on_desktop_event)

    def _on_desktop_event(self, ev: dict) -> None:
        if ev.get("event") == "click":
            self.ripples.append([*ev["at"], 0.0])

    def _draw(self) -> None:
        c, s = self.canvas, self.SCALE
        c.delete("all")
        with self.desk.lock:
            active = self.desk.active
            focused = self.desk.focused
            widgets = list(active.widgets) if active else []
            taskbar = self.desk._taskbar()
            strokes = list(getattr(active, "strokes", [])) if active else []
            texts = list(getattr(active, "texts", [])) if active else []
            target = self.desk.cursor
        c.create_text(16, 12, anchor="nw", text=active.name if active else "Desktop — pick an app below",
                      font=("Segoe UI", 13, "bold"), fill="#30344a")
        for wd in widgets:
            x, y, w, h = (v * s for v in wd.bbox)
            if wd.role == "button":
                c.create_rectangle(x, y, x + w, y + h, fill=ACCENT, outline="")
                c.create_text(x + w / 2, y + h / 2, text=wd.label, fill="white", font=("Segoe UI", 10, "bold"))
            elif wd.role == "textbox":
                c.create_rectangle(x, y, x + w, y + h, fill="white",
                                   outline=ACCENT if wd is focused else "#c9cede", width=2)
                if wd.value:
                    c.create_text(x + w - 6, y + 2, anchor="ne", text=wd.label, fill="#9aa0b4", font=("Segoe UI", 7))
                    if h < 50:
                        c.create_text(x + 6, y + h / 2, anchor="w", text=wd.value, fill="#1b1e27", font=("Segoe UI", 10))
                    else:
                        c.create_text(x + 6, y + 6, anchor="nw", text=wd.value, fill="#1b1e27",
                                      font=("Segoe UI", 10), width=w - 12)
                else:
                    c.create_text(x + 6, y + (h / 2 if h < 50 else 12), anchor="w", text=wd.label, fill="#9aa0b4",
                                  font=("Segoe UI", 9))
            elif wd.role == "label":
                c.create_text(x, y + h / 2, anchor="w", text=f"{wd.value or wd.label}",
                              fill="#30344a", font=("Segoe UI", 12, "bold" if wd.id in ("title", "feedback") else ""))
            elif wd.role == "canvas":
                c.create_rectangle(x, y, x + w, y + h, fill="white", outline="#c9cede")
        for x1, y1, x2, y2 in strokes:
            c.create_line(x1 * s, y1 * s, x2 * s, y2 * s, fill="#30344a", width=2)
        for x, y, t in texts:
            c.create_text(x * s, y * s, anchor="w", text=t, fill="#30344a", font=("Segoe UI", 11, "bold"))
        c.create_rectangle(0, self.taskbar_y * s, 1280 * s, 800 * s, fill="#262a36", outline="")
        for wd in taskbar:
            x, y, w, h = (v * s for v in wd.bbox)
            on = active is not None and wd.label == active.name
            c.create_rectangle(x, y, x + w, y + h, fill=ACCENT if on else "#3a3f50", outline="")
            c.create_text(x + w / 2, y + h / 2, text=wd.label, fill="white", font=("Segoe UI", 9))
        # ghost cursor glides toward the real cursor; click ripples fade out
        self.ghost[0] += (target[0] - self.ghost[0]) * 0.45
        self.ghost[1] += (target[1] - self.ghost[1]) * 0.45
        gx, gy = self.ghost[0] * s, self.ghost[1] * s
        for r in self.ripples:
            r[2] += 0.08
            rad = 6 + 26 * r[2]
            c.create_oval(r[0] * s - rad, r[1] * s - rad, r[0] * s + rad, r[1] * s + rad, outline=ACCENT, width=2)
        self.ripples = [r for r in self.ripples if r[2] < 1.0]
        c.create_polygon(gx, gy, gx, gy + 20, gx + 5, gy + 15, gx + 9, gy + 23, gx + 12, gy + 22, gx + 8, gy + 14,
                         gx + 15, gy + 14, fill="#111", outline="white")
        self.root.after(16, self._draw)

    def run(self) -> None:
        _pump(self.ctl, self.hud)
        self._draw()
        self.root.mainloop()


class Hud:
    """Floating always-on-top pill for the real desktop."""

    def __init__(self, agent: Agent) -> None:
        self.root = tk.Tk()
        self.root.title("Wingsuit")
        self.root.attributes("-topmost", True)
        try:
            self.root.attributes("-alpha", 0.94)
        except tk.TclError:
            pass
        self.root.configure(bg=PANEL)
        sw = self.root.winfo_screenwidth()
        self.root.geometry(f"560x150+{sw // 2 - 280}+12")
        self.ctl = _Controller(self.root, agent)
        self.hud = _build_hud(self.root, self.ctl, compact=True)
        self.hud["frame"].pack(fill="both", expand=True)
        self.hud["entry"].delete(0, "end")

    def run(self) -> None:
        _pump(self.ctl, self.hud)
        self.root.mainloop()
