import json
import random

import pytest

from wingsuit.actions import Action, ActionError, ActionStreamParser, parse_action, parse_all


def test_parse_basic_kinds():
    assert parse_action({"action": "click", "target": "Send"}) == Action("click", {"target": "Send"})
    a = parse_action({"action": "click", "x": "10.6", "y": 20})
    assert a.point == (11, 20)
    assert parse_action({"action": "key", "keys": "Ctrl + S"}).args["keys"] == ("ctrl", "s")
    assert parse_action({"action": "key", "keys": ["alt", "F4"]}).args["keys"] == ("alt", "f4")
    assert parse_action({"action": "wait", "seconds": 99}).args["seconds"] == 10.0
    assert parse_action({"action": "DONE"}).kind == "done"


def test_extra_fields_are_ignored():
    a = parse_action({"action": "type", "text": "hi", "reason": "because", "confidence": 0.9})
    assert a.args == {"text": "hi"}


@pytest.mark.parametrize("bad", [
    {"x": 1},
    {"action": "teleport"},
    {"action": "click"},
    {"action": "type"},
    {"action": "drag", "x": 1, "y": 2},
    {"action": "key", "keys": ""},
    {"action": "click", "x": "left", "y": 3},
    {"action": "click", "target": "a", "button": "turbo"},
])
def test_invalid_actions_raise(bad):
    with pytest.raises(ActionError):
        parse_action(bad)


STREAM = (
    'Sure! ```json\n[{"action":"click","target":"To"},\n'
    '{"action":"type","text":"he said \\"hi {there}\\""},'
    '{"action":"say","text":"nested {\\"braces\\"} and } in strings"}\n'
    '{"action":"bogus"}\n'
    '{"action":"observe"}]```'
)


def test_stream_handles_fences_arrays_escapes_and_bad_objects():
    p = ActionStreamParser()
    acts = p.feed(STREAM)
    assert [a.kind for a in acts] == ["click", "type", "say", "observe"]
    assert acts[1].args["text"] == 'he said "hi {there}"'
    assert len(p.errors) == 1 and "bogus" in p.errors[0]
    assert not p.pending


@pytest.mark.parametrize("seed", range(25))
def test_stream_is_chunking_invariant(seed):
    """Any split of the stream must yield exactly the same actions."""
    rng = random.Random(seed)
    expected = parse_all(STREAM)
    chunks, i = [], 0
    while i < len(STREAM):
        n = rng.randint(1, 9)
        chunks.append(STREAM[i:i + n])
        i += n
    assert parse_all(chunks) == expected


def test_actions_are_emitted_as_soon_as_their_brace_closes():
    p = ActionStreamParser()
    assert p.feed('{"action":"click","tar') == []
    assert p.pending
    out = p.feed('get":"Send"}\n{"action":"obs')
    assert [a.kind for a in out] == ["click"]
    assert p.feed('erve"}') == [Action("observe", {})]


def test_unicode_roundtrip():
    a = parse_all('{"action":"type","text":"こんにちは 你好"}')[0]
    assert a.args["text"] == "こんにちは 你好"
    assert json.loads(a.to_json())["text"] == "こんにちは 你好"


def test_describe_is_human_readable():
    assert parse_action({"action": "click", "target": "Send"}).describe() == "click Send"
    assert parse_action({"action": "drag", "x": 1, "y": 2, "x2": 3, "y2": 4}).describe() == "drag (1,2) -> (3,4)"
    assert "..." in parse_action({"action": "type", "text": "x" * 80}).describe()
