import json
import threading
import time

import pytest

from wingsuit.agent import Agent
from wingsuit.desktop.virtual import VirtualDesktop
from wingsuit.logstore import ActionLog
from wingsuit.planners import OfflinePlanner, ScriptedPlanner
from wingsuit.speed import SpeedMode, UsageMeter


def fast_agent(desk, planner, **kw):
    """FASTEST mode with pacing sleeps disabled so tests are instant."""
    a = Agent(desk, planner, speed=SpeedMode.FASTEST, **kw)
    a.pacer._sleep = lambda s: None
    return a


# ----------------------------------------------------------------------------- launch demo
@pytest.mark.parametrize("seed", range(12))
def test_number_game_is_solved_by_binary_search(seed):
    d = VirtualDesktop(seed=seed)
    r = fast_agent(d, OfflinePlanner()).run("Play the number game")
    assert r.status == "done" and r.summary.startswith("Correct")
    assert d.app("Number Game").won
    assert d.app("Number Game").tries <= 7  # ceil(log2(100))


def test_email_with_confirmation_approved():
    d = VirtualDesktop()
    asked = []
    r = fast_agent(d, OfflinePlanner(), confirm=lambda a, dec: asked.append(a.describe()) or True)\
        .run("Write an email to bob@example.com about lunch saying See you at noon")
    assert r.status == "done" and asked == ["click Send"]
    assert d.app("Mail").sent == [{"to": "bob@example.com", "subject": "lunch", "body": "See you at noon"}]


def test_email_with_confirmation_denied_leaves_draft():
    d = VirtualDesktop()
    r = fast_agent(d, OfflinePlanner(), confirm=lambda a, dec: False)\
        .run("Write an email to bob@example.com about lunch saying See you at noon")
    assert r.status == "done" and r.denied == 1
    assert d.app("Mail").sent == []
    assert d.app("Mail").w("to").value == "bob@example.com"


def test_explicit_send_needs_no_confirmation():
    d = VirtualDesktop()
    r = fast_agent(d, OfflinePlanner(), confirm=None).run("Send an email to kim about the demo")
    assert r.status == "done" and r.confirmations == 0
    assert d.app("Mail").sent[0]["to"] == "kim@example.com"


def test_sketch_diagram():
    d = VirtualDesktop()
    r = fast_agent(d, OfflinePlanner()).run("Sketch a diagram of Voice -> Plan -> Act")
    s = d.app("Sketch")
    assert r.status == "done"
    assert [t for *_, t in s.texts] == ["Voice", "Plan", "Act"]
    assert len(s.strokes) == 3 * 4 + 2 * 3  # 3 boxes, 2 arrows with heads


def test_payment_flows():
    d = VirtualDesktop()
    r = fast_agent(d, OfflinePlanner(), confirm=lambda a, dec: True).run("Pay alice $20")
    assert r.status == "done" and d.app("Pay").payments == [{"to": "alice", "amount": 20.0}]
    d2 = VirtualDesktop()
    r2 = fast_agent(d2, OfflinePlanner(), confirm=lambda a, dec: False).run("给 bob 转账 15")
    assert r2.denied == 1 and d2.app("Pay").payments == []


def test_unknown_task_offline_says_so():
    r = fast_agent(VirtualDesktop(), OfflinePlanner()).run("book me a flight to Osaka")
    assert r.status == "done" and r.summary == "unsupported task"


# ----------------------------------------------------------------------------- streaming
def test_first_action_executes_before_the_model_finishes():
    """The core Skydive trick: act on action 1 while action 2 is still being generated."""
    d = VirtualDesktop(start_app="Notes")
    timeline = []
    d.listeners.append(lambda ev: ev.get("event") == "type" and timeline.append(("exec", time.perf_counter())))

    class SlowStream:
        name = "slow"

        def reset(self):
            pass

        def stream(self, ctx):
            yield '{"action":"type","target":"Note","text":"a"}\n'
            timeline.append(("still-generating", time.perf_counter()))
            time.sleep(0.05)
            yield '{"action":"done"}'

    fast_agent(d, SlowStream()).run("type a")
    assert [k for k, _ in timeline] == ["exec", "still-generating"]


def test_malformed_actions_are_skipped_not_fatal():
    d = VirtualDesktop(start_app="Notes")
    p = ScriptedPlanner(['{"action":"warp"} {"action":"type","target":"Note","text":"ok"} {"action":"done"}'])
    r = fast_agent(d, p).run("x")
    assert r.status == "done" and r.parse_errors == 1
    assert d.app("Notes").w("note").value == "ok"


def test_grounding_failure_triggers_replan_with_note():
    d = VirtualDesktop(start_app="Notes")
    p = ScriptedPlanner(['{"action":"click","target":"Nope"}{"action":"done"}', '{"action":"done","summary":"recovered"}'])
    r = fast_agent(d, p).run("x")
    assert r.summary == "recovered" and p.calls == 2
    assert any(n.startswith("grounding:") for n in p.contexts[1].notes)


def test_blocked_action_is_reported_to_planner():
    d = VirtualDesktop(start_app="Notes")
    p = ScriptedPlanner(['{"action":"type","target":"Note","text":"password: hunter2"}{"action":"observe"}',
                         '{"action":"done"}'])
    r = fast_agent(d, p).run("write my password in notes")
    assert r.blocked == 1 and d.app("Notes").w("note").value == ""
    assert any("blocked" in n for n in p.contexts[1].notes)


def test_planner_that_never_acts_gives_up():
    r = fast_agent(VirtualDesktop(), ScriptedPlanner(["I am thinking really hard"])).run("x")
    assert r.status == "error" and "no valid actions" in r.summary


def test_max_turns():
    r = fast_agent(VirtualDesktop(), ScriptedPlanner(['{"action":"scroll","dy":1}{"action":"observe"}']),
                   max_turns=4).run("scroll forever")
    assert r.status == "max_turns" and r.actions == 4


# ----------------------------------------------------------------------------- control surface
def test_stop_from_another_thread_interrupts_quickly():
    d = VirtualDesktop()
    agent = Agent(d, ScriptedPlanner(['{"action":"scroll","dy":1}' * 50 + '{"action":"observe"}']),
                  speed=SpeedMode.DEFAULT)  # real 0.6 s pacing
    result = {}
    th = threading.Thread(target=lambda: result.setdefault("r", agent.run("scroll")))
    th.start()
    time.sleep(0.9)
    t = time.perf_counter()
    agent.stop()
    th.join(2)
    assert not th.is_alive()
    assert time.perf_counter() - t < 0.3  # the pacing sleep is cut short
    assert result["r"].status == "stopped" and 1 <= result["r"].actions <= 3


def test_voice_stop_word_stops():
    agent = Agent(VirtualDesktop(), OfflinePlanner())
    agent.steer("停止")
    assert agent.stopped


def test_steering_switches_task_mid_run():
    d = VirtualDesktop()
    agent = fast_agent(d, OfflinePlanner())
    steered = []

    def on_event(ev):
        if ev.type == "action" and not steered:
            steered.append(True)
            agent.steer("actually, take a note: call mom")

    agent.subscribe(on_event)
    r = agent.run("Play the number game")
    assert r.status == "done"
    assert d.app("Notes").saved == ["call mom"]
    assert not d.app("Number Game").won


def test_set_speed_changes_pacing():
    agent = Agent(VirtualDesktop(), OfflinePlanner())
    agent.set_speed("fastest")
    assert agent.pacer.mode is SpeedMode.FASTEST


def test_real_pacing_hits_target_rate():
    d = VirtualDesktop()
    agent = Agent(d, ScriptedPlanner(['{"action":"scroll","dy":1}' * 11 + '{"action":"done"}']),
                  speed=SpeedMode.FASTEST)
    r = agent.run("scroll")
    apm = agent.pacer.actions_per_minute()
    assert r.actions == 11 and 250 <= apm <= 305


def test_local_fast_path_skips_the_planner():
    p = ScriptedPlanner(['{"action":"done"}'])
    d = VirtualDesktop()
    r = fast_agent(d, p).run("打开 Mail")
    assert r.summary == "local command" and p.calls == 0 and d.active.name == "Mail"


# ----------------------------------------------------------------------------- usage + privacy
def test_usage_exhaustion_stops_the_run():
    meter = UsageMeter("pro100", used_units=UsageMeter("pro100").budget_units - 0.001)
    agent = Agent(VirtualDesktop(), ScriptedPlanner(['{"action":"scroll","dy":1}{"action":"observe"}']),
                  speed=SpeedMode.FASTEST, usage=meter)
    r = agent.run("scroll")
    assert r.status == "usage_exhausted"


def test_action_log_never_contains_pixels(tmp_path):
    path = tmp_path / "log.jsonl"
    log = ActionLog(path)
    agent = fast_agent(VirtualDesktop(), OfflinePlanner(), log=log)
    agent._emit("status", state="x", image_png=b"\x89PNG", screenshot="base64...")
    agent.run("Play the number game")
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert any(r["type"] == "action" for r in lines)
    assert all("image_png" not in r and "screenshot" not in r for r in lines)
