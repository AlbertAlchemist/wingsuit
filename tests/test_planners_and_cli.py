from types import SimpleNamespace

import pytest

from wingsuit import local_commands
from wingsuit.cli import main
from wingsuit.desktop.base import Element, Observation
from wingsuit.desktop.virtual import VirtualDesktop
from wingsuit.planners import PlanContext, make_planner, render_user_message
from wingsuit.planners.anthropic_planner import FALLBACK_BETA, AnthropicPlanner
from wingsuit.planners.offline import OfflinePlanner, detect_intent
from wingsuit.planners.openai_planner import OpenAIPlanner
from wingsuit.actions import parse_all


def ctx(with_image=False):
    o = Observation(800, 600, "Mail", [Element("send", "button", "Send", (1, 2, 3, 4))],
                    b"\x89PNG fake" if with_image else None)
    return PlanContext("send it", o, ["click To -> ok"], ["user: faster please"])


# ----------------------------------------------------------------------------- local commands
@pytest.mark.parametrize("text,kind", [
    ("open Mail", "open_app"), ("打开 Notes", "open_app"), ("scroll down", "scroll"), ("向下滚动", "scroll"),
    ("press ctrl+s", "key"), ("copy", "key"), ("撤销", "key"), ('type "hello"', "type"),
])
def test_local_commands(text, kind):
    acts = local_commands.match(text)
    assert acts and acts[0].kind == kind


def test_compound_requests_go_to_the_planner():
    assert local_commands.match("open the number game and play it") is None
    assert local_commands.match("打开邮件然后写给bob") is None
    assert local_commands.match("") is None


def test_stop_words():
    for w in ("stop", "Stop!", "停", "取消", "やめて"):
        assert local_commands.is_stop(w)
    assert not local_commands.is_stop("stop the music in spotify")


# ----------------------------------------------------------------------------- offline planner
def test_intents():
    assert detect_intent("Play the number game") == "number"
    assert detect_intent("给小王写一封邮件") == "email"
    assert detect_intent("Sketch a diagram") == "sketch"
    assert detect_intent("pay alice 3") == "pay"
    assert detect_intent("what's the weather") is None


def test_email_parsing():
    assert OfflinePlanner.parse_email("email to Ann about Q3 plans saying numbers look good") == \
        ("ann@example.com", "Q3 plans", "numbers look good")


def test_sketch_label_parsing():
    assert OfflinePlanner.parse_labels("draw a diagram of A -> B -> C") == ["A", "B", "C"]
    assert OfflinePlanner.parse_labels("sketch something") == ["Plan", "Build", "Ship"]


def test_offline_stream_is_valid_json_actions():
    o = VirtualDesktop().observe()
    text = "".join(OfflinePlanner().stream(PlanContext("Play the number game", o)))
    assert [a.kind for a in parse_all(text)] == ["say", "open_app", "observe"]


# ----------------------------------------------------------------------------- LLM planners (fake clients)
def test_prompt_contains_task_notes_history_and_screen():
    msg = render_user_message(ctx())
    for needle in ("Task: send it", "user: faster please", "click To -> ok", 'button "Send"'):
        assert needle in msg


def test_openai_planner_streams_and_sends_image():
    captured = {}

    def create(**kw):
        captured.update(kw)
        chunks = ['{"action":"cli', 'ck","target":"Send"}', None, '{"action":"done"}']
        return [SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=c))]) for c in chunks] + \
            [SimpleNamespace(choices=[])]

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    p = OpenAIPlanner(model="test-model", client=client)
    out = "".join(p.stream(ctx(with_image=True)))
    assert [a.kind for a in parse_all(out)] == ["click", "done"]
    assert captured["stream"] is True and captured["model"] == "test-model"
    user = captured["messages"][1]["content"]
    assert user[1]["image_url"]["url"].startswith("data:image/png;base64,")


class FakeAnthropicStream:
    def __init__(self, texts, stop_reason="end_turn"):
        self.text_stream = iter(texts)
        self.stop_reason = stop_reason

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return SimpleNamespace(stop_reason=self.stop_reason)


def test_anthropic_planner_request_shape():
    captured = {}

    def stream(**kw):
        captured.update(kw)
        return FakeAnthropicStream(['{"action":"click",', '"target":"Send"}'])

    client = SimpleNamespace(messages=SimpleNamespace(stream=stream))
    p = AnthropicPlanner(client=client)
    out = "".join(p.stream(ctx(with_image=True)))
    assert parse_all(out)[0].args == {"target": "Send"}
    assert captured["model"] == "claude-opus-5-5"
    assert captured["extra_body"] == {"output_config": {"effort": "low"}, "fallbacks": "default"}
    assert captured["extra_headers"] == {"anthropic-beta": FALLBACK_BETA}
    content = captured["messages"][0]["content"]
    assert content[0]["type"] == "image" and content[0]["source"]["media_type"] == "image/png"
    assert content[1]["type"] == "text"


def test_anthropic_refusal_becomes_done():
    client = SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: FakeAnthropicStream([], "refusal")))
    out = "".join(AnthropicPlanner(client=client, fallbacks=False).stream(ctx()))
    assert [a.kind for a in parse_all(out)] == ["say", "done"]


def test_make_planner():
    assert isinstance(make_planner("offline"), OfflinePlanner)
    with pytest.raises(ValueError):
        make_planner("skynet")


# ----------------------------------------------------------------------------- CLI
def test_cli_headless_demo(capsys):
    assert main(["demo", "--headless", "--yes", "--speed", "fastest"]) == 0
    out = capsys.readouterr().out
    assert out.count("■ done") == 3
    assert "Correct!" in out and "Sent to sam@example.com" in out and "diagram drawn" in out


def test_cli_run_virtual(capsys, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda *a: "y")
    assert main(["run", "--virtual", "--provider", "offline", "--speed", "fastest", "Take a note: hi"]) == 0
    assert "Saved (1)" in capsys.readouterr().out
