"""Command line entry point: ``wingsuit demo | run | hud | bench``."""

from __future__ import annotations

import argparse
import statistics
import sys
import time

from .actions import ActionStreamParser
from .agent import Agent, AgentEvent
from .desktop.virtual import VirtualDesktop
from .logstore import ActionLog
from .planners import OfflinePlanner, make_planner
from .safety import RiskProbe, SafetyStack
from .speed import SpeedMode, UsageMeter

LAUNCH_DEMO = [
    "Play the number game",
    "Write an email to sam@example.com about the launch saying We ship on Monday!",
    "Sketch a diagram of Voice -> Plan -> Act -> Observe",
]


def _printer(ev: AgentEvent) -> None:
    d = ev.data
    if ev.type == "action":
        print(f"  → {d['text']}")
    elif ev.type == "say":
        print(f"  💬 {d['text']}")
    elif ev.type == "safety":
        print(f"  🛡  {d['verdict'].upper()}: {d['action']}  [{'; '.join(d['reasons'])}]")
    elif ev.type == "error":
        print(f"  ! {d['message']}")


def _cli_confirm(action, decision) -> bool:
    try:
        return input(f"  ⚠  Allow '{action.describe()}'? ({decision.rationale}) [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _auto(answer: bool):
    return lambda a, d: answer


def cmd_demo(args: argparse.Namespace) -> int:
    planner = OfflinePlanner(token_delay=args.token_delay)
    if not args.headless:
        from .ui import DemoWindow

        agent = Agent(VirtualDesktop(seed=args.seed), planner, speed=args.speed)
        DemoWindow(agent).run()
        return 0
    confirm = _auto(True) if args.yes else _cli_confirm
    tasks = [args.task] if args.task else LAUNCH_DEMO
    for task in tasks:
        desk = VirtualDesktop(seed=args.seed)
        agent = Agent(desk, planner, speed=args.speed, confirm=confirm)
        agent.subscribe(_printer)
        print(f"\n▶ {task}  [{agent.speed.profile.label}]")
        r = agent.run(task)
        print(f"■ {r.status}: {r.summary} — {r.actions} actions, {r.turns} turns, {r.duration:.2f}s "
              f"({r.actions_per_minute:.0f} actions/min)")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    if args.virtual:
        desk = VirtualDesktop(seed=args.seed)
    else:
        from .desktop.real import RealDesktop

        desk = RealDesktop()
    planner = make_planner(args.provider)
    agent = Agent(desk, planner, speed=args.speed, confirm=_cli_confirm,
                  usage=UsageMeter(args.plan), log=ActionLog(args.log) if args.log else None)
    agent.subscribe(_printer)
    print(f"▶ {args.task}  [{planner.name} · {agent.speed.profile.label} · {desk.name}]  Ctrl+C to stop")
    try:
        r = agent.run(args.task)
    except KeyboardInterrupt:
        agent.stop()
        return 130
    print(f"■ {r.status}: {r.summary} — {r.actions} actions in {r.duration:.2f}s; "
          f"{agent.usage.remaining_hours(agent.speed):.2f} h left this week at {agent.speed.profile.label}")
    return 0 if r.status == "done" else 1


def cmd_hud(args: argparse.Namespace) -> int:
    from .desktop.real import RealDesktop
    from .ui import Hud

    agent = Agent(RealDesktop(), make_planner(args.provider), speed=args.speed, usage=UsageMeter(args.plan),
                  log=ActionLog(args.log) if args.log else None)
    Hud(agent).run()
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    print("Wingsuit micro-benchmarks (this machine)\n")
    # 1. streaming parser throughput
    line = '{"action":"click","target":"Send"}\n{"action":"type","text":"hello world"}\n'
    blob = line * 5000
    p = ActionStreamParser()
    t = time.perf_counter()
    for i in range(0, len(blob), 7):
        p.feed(blob[i:i + 7])
    dt = time.perf_counter() - t
    print(f"stream parser      : {p.count / dt:,.0f} actions/s  ({dt / p.count * 1e6:.1f} µs/action, 7-char chunks)")
    # 2. safety probe latency
    from .actions import Action

    probe = RiskProbe()
    obs = VirtualDesktop(start_app="Mail").observe()
    acts = [Action("click", {"target": "Send"}), Action("type", {"text": "lunch at noon?"}),
            Action("key", {"keys": ("ctrl", "s")})] * 2000
    lat = [probe.score(a, obs).latency_us for a in acts]
    print(f"safety probe       : median {statistics.median(lat):.1f} µs, p99 {sorted(lat)[int(len(lat) * .99)]:.1f} µs")
    stack = SafetyStack()
    t = time.perf_counter()
    for a in acts:
        stack.check(a, "send an email", obs)
    print(f"full safety stack  : {(time.perf_counter() - t) / len(acts) * 1e6:.1f} µs/action incl. reviewer")
    # 3. end-to-end launch demo at each speed (real pacing, offline planner)
    for mode in SpeedMode:
        rows = []
        for task in LAUNCH_DEMO:
            agent = Agent(VirtualDesktop(seed=args.seed), OfflinePlanner(), speed=mode, confirm=_auto(True))
            r = agent.run(task)
            rows.append(r)
        acts_ = sum(r.actions for r in rows)
        dur = sum(r.duration for r in rows)
        ttfa = statistics.median(r.first_action_latency or 0 for r in rows) * 1000
        print(f"launch demo {mode.profile.label:8}: {acts_} actions in {dur:5.2f}s = {60 * acts_ / dur:5.0f} actions/min,"
              f" first action after {ttfa:.2f} ms")
    # 4. usage maths
    for plan in ("pro100", "pro200", "pro500"):
        m = UsageMeter(plan)
        print(f"weekly budget {plan}: {m.weekly_hours(SpeedMode.DEFAULT):.1f} h Default · "
              f"{m.weekly_hours(SpeedMode.FAST):.1f} h Fast · {m.weekly_hours(SpeedMode.FASTEST):.1f} h Fastest")
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser(prog="wingsuit", description="Talk. It clicks. Real-time computer use.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--speed", default="default", choices=["default", "fast", "fastest"])
        p.add_argument("--seed", type=int, default=7)

    d = sub.add_parser("demo", help="virtual-desktop demo (no permissions, no API key)")
    common(d)
    d.add_argument("--headless", action="store_true", help="print a timeline instead of opening a window")
    d.add_argument("--task", help="run a single task instead of the launch-demo trio")
    d.add_argument("--yes", action="store_true", help="auto-approve safety confirmations")
    d.add_argument("--token-delay", type=float, default=0.0, help="simulated model latency per chunk")
    d.set_defaults(fn=cmd_demo)

    r = sub.add_parser("run", help="run one task with a real model")
    common(r)
    r.add_argument("task")
    r.add_argument("--provider", default=None, help="offline | openai | anthropic (or WINGSUIT_PROVIDER)")
    r.add_argument("--virtual", action="store_true", help="drive the virtual desktop instead of your screen")
    r.add_argument("--plan", default="pro200", choices=["pro100", "pro200", "pro500"])
    r.add_argument("--log", help="JSONL action log path (never contains screenshots)")
    r.set_defaults(fn=cmd_run)

    h = sub.add_parser("hud", help="floating HUD that drives your real desktop")
    common(h)
    h.add_argument("--provider", default=None)
    h.add_argument("--plan", default="pro200", choices=["pro100", "pro200", "pro500"])
    h.add_argument("--log")
    h.set_defaults(fn=cmd_hud)

    b = sub.add_parser("bench", help="micro-benchmarks + launch-demo timing")
    common(b)
    b.set_defaults(fn=cmd_bench)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
