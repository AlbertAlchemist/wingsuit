from wingsuit.actions import Action
from wingsuit.desktop.base import GroundingError
from wingsuit.desktop.virtual import VirtualDesktop

import pytest


def test_open_and_observe():
    d = VirtualDesktop()
    assert d.observe().active_app == ""
    d.open_app("mail")
    o = d.observe()
    assert o.active_app == "Mail"
    assert {"To", "Subject", "Body", "Send"} <= {e.label for e in o.elements}
    assert "taskbar" in {e.app for e in o.elements}
    assert 'textbox "To"' in o.to_text()


def test_taskbar_click_switches_app():
    d = VirtualDesktop()
    d.apply(Action("click", {"target": "Sketch"}))
    assert d.active.name == "Sketch"


def test_typing_focus_select_all_and_backspace():
    d = VirtualDesktop(start_app="Notes")
    d.apply(Action("type", {"target": "Note", "text": "hello"}))
    assert d.app("Notes").w("note").value == "hello"
    d.press(("backspace",))
    assert d.app("Notes").w("note").value == "hell"
    d.press(("ctrl", "a"))
    d.type_text("bye")
    assert d.app("Notes").w("note").value == "bye"
    d.type_text("\nline2")
    assert d.app("Notes").w("note").value == "bye\nline2"


def test_number_game_feedback_is_consistent():
    d = VirtualDesktop(seed=1, start_app="Number Game")
    g = d.app("Number Game")
    for n in (g.secret - 1, g.secret + 1, g.secret):
        d.apply(Action("type", {"target": "Your guess", "text": str(n)}))
        d.press(("enter",))
    fb = [e["feedback"] for e in d.events if e.get("event") == "guess"]
    assert fb[0] == "Higher" and fb[1] == "Lower" and fb[2].startswith("Correct")
    assert g.won and g.tries == 3


def test_mail_send_requires_address():
    d = VirtualDesktop(start_app="Mail")
    d.apply(Action("click", {"target": "Send"}))
    assert "Error" in d.app("Mail").w("status").value
    d.apply(Action("type", {"target": "To", "text": "a@b.co"}))
    d.apply(Action("click", {"target": "Send"}))
    assert d.app("Mail").sent[0]["to"] == "a@b.co"


def test_sketch_drag_and_labels():
    d = VirtualDesktop(start_app="Sketch")
    d.apply(Action("drag", {"x": 100, "y": 100, "x2": 300, "y2": 100}))
    d.apply(Action("click", {"x": 150, "y": 150}))
    d.apply(Action("type", {"text": "Box"}))
    s = d.app("Sketch")
    assert s.strokes == [(100, 100, 300, 100)] and s.texts == [(150, 150, "Box")]
    assert d.observe().find("Canvas").value == "1 strokes, 1 labels"


def test_grounding_error_for_missing_target():
    d = VirtualDesktop(start_app="Mail")
    with pytest.raises(GroundingError):
        d.apply(Action("click", {"target": "Launch missiles"}))


def test_listeners_receive_app_events():
    d = VirtualDesktop(start_app="Notes")
    seen = []
    d.listeners.append(seen.append)
    d.apply(Action("click", {"target": "Save"}))
    assert any(e["event"] == "save" for e in seen)
