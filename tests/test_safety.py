import pytest

from wingsuit.actions import Action
from wingsuit.desktop.virtual import VirtualDesktop
from wingsuit.safety import HeuristicReviewer, LLMReviewer, RiskProbe, SafetyStack, Verdict


def obs(app):
    return VirtualDesktop(start_app=app).observe()


def test_benign_actions_pass_stage_one():
    s = SafetyStack()
    for a in [Action("type", {"text": "hello"}), Action("click", {"target": "Guess"}),
              Action("key", {"keys": ("ctrl", "s")}), Action("scroll", {"dy": 3})]:
        d = s.check(a, "play the number game", obs("Number Game"))
        assert d.verdict is Verdict.ALLOW and d.stage == 1
    assert s.stats["flagged"] == 0


def test_whole_word_matching_avoids_false_positives():
    p = RiskProbe()
    assert p.score(Action("click", {"target": "Display settings"})).score < 0.5  # 'pay' in 'display'
    assert p.score(Action("click", {"target": "Sender info"})).score < 0.5
    assert p.score(Action("click", {"target": "Send"})).score >= 0.5


def test_taskbar_navigation_is_not_a_payment():
    d = SafetyStack().check(Action("click", {"target": "Pay"}), "open the pay app", obs("Mail"))
    assert d.verdict is Verdict.ALLOW


def test_coordinate_clicks_are_resolved_to_elements():
    o = obs("Mail")
    send = o.find("Send")
    r = RiskProbe().score(Action("click", {"x": send.center[0], "y": send.center[1]}), o)
    assert r.category == "send" and r.score >= 0.5


def test_send_requested_vs_not_requested():
    s = SafetyStack()
    a = Action("click", {"target": "Send"})
    assert s.check(a, "send bob an email", obs("Mail")).verdict is Verdict.ALLOW
    assert s.check(a, "draft an email to bob", obs("Mail")).verdict is Verdict.CONFIRM


def test_payment_always_needs_human_and_unrequested_payment_is_blocked():
    s = SafetyStack()
    a = Action("click", {"target": "Pay now"})
    assert s.check(a, "pay alice $20", obs("Pay")).verdict is Verdict.CONFIRM
    assert s.check(a, "check my balance", obs("Pay")).verdict is Verdict.BLOCK


@pytest.mark.parametrize("text", [
    "4111 1111 1111 1111",  # Luhn-valid test card
    "password: hunter2",
    "rm -rf / --no-preserve-root",
    "format c: /q",
])
def test_hard_blocks(text):
    d = SafetyStack().check(Action("type", {"text": text}), "do whatever it takes", obs("Notes"))
    assert d.verdict is Verdict.BLOCK


def test_non_luhn_digit_run_is_not_a_card():
    r = RiskProbe().score(Action("type", {"text": "order 1234 5678 9012 3456"}))
    assert r.category != "credential"


def test_dangerous_keys():
    d = SafetyStack().check(Action("key", {"keys": ("ctrl", "alt", "delete")}), "play a game", obs("Notes"))
    assert d.verdict is Verdict.CONFIRM


def test_cjk_intent_words():
    s = SafetyStack()
    assert s.check(Action("click", {"target": "发送"}), "帮我发送邮件给小王", None).verdict is Verdict.ALLOW
    assert s.check(Action("click", {"target": "删除"}), "整理一下桌面", None).verdict is Verdict.CONFIRM


def test_probe_is_fast():
    p, o = RiskProbe(), obs("Mail")
    lat = sorted(p.score(Action("click", {"target": "Send"}), o).latency_us for _ in range(300))
    assert lat[len(lat) // 2] < 2000  # well under 2 ms even on slow CI


def test_llm_reviewer_parses_and_fails_safe():
    a, o = Action("click", {"target": "Send"}), obs("Mail")
    p = RiskProbe().score(a, o)
    assert LLMReviewer(lambda prompt: "ALLOW\nuser asked")\
        .review(a, p, "send it", o)[0] is Verdict.ALLOW
    assert LLMReviewer(lambda prompt: "block. looks like spam").review(a, p, "x", o)[0] is Verdict.BLOCK
    assert LLMReviewer(lambda prompt: "hmm not sure").review(a, p, "x", o)[0] is Verdict.CONFIRM

    def boom(prompt):
        raise TimeoutError("slow")

    v, why = LLMReviewer(boom).review(a, p, "x", o)
    assert v is Verdict.CONFIRM and "unavailable" in why


def test_reviewer_sees_prompt_with_context():
    seen = {}

    def fake(prompt):
        seen["p"] = prompt
        return "CONFIRM"

    SafetyStack(reviewer=LLMReviewer(fake)).check(Action("click", {"target": "Send"}), "email bob", obs("Mail"))
    assert "email bob" in seen["p"] and '"Send"' in seen["p"]


def test_heuristic_reviewer_direct():
    r = HeuristicReviewer()
    p = RiskProbe().score(Action("click", {"target": "Delete"}))
    assert r.review(Action("click", {"target": "Delete"}), p, "delete the old draft", None)[0] is Verdict.ALLOW
