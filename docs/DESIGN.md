# Wingsuit — Design Document

> An independent, open-source re-creation of the *ideas* behind OpenAI Skydive
> (announced 2026-12-14). Not affiliated with OpenAI. No OpenAI code or assets
> are used; everything here is reconstructed from public descriptions.

Status: living document, written alongside the implementation.

---

## 1. What we are replicating

Public facts about Skydive (TechCrunch, CNBC, MacRumors, Axios, OpenAI posts on X, 2026-12-14/15):

| Skydive (public description) | Wingsuit re-creation |
|---|---|
| ChatGPT controls *your own* computer in real time: cursor, typing, apps, files | `Agent` drives a `Desktop` backend (real OS via pyautogui/mss, or a built-in virtual desktop) |
| You speak **or** type; it acts while you talk | Text + optional voice input; actions stream and execute *while the model is still generating* |
| "You stay in control": see it, guide it, stop it at any time | HUD overlay, instant `stop()`, mid-task `steer()` |
| Speed modes; "Fastest" ≈ 300 clicks/minute | `SpeedMode.DEFAULT / FAST / FASTEST`, a pacer that enforces the action rate |
| Real-time two-stage safety: a fast activation **probe**, then a **reasoning** reviewer for flagged cases | `RiskProbe` (fast, every action) → `ReasoningMonitor` (flagged only) → allow / confirm / block |
| Usage drawn from a weekly budget; ~5/10/25 h on Pro 100/200/500, ~2.7 h on Pro 500 at max speed | `UsageMeter` with plan presets and per-speed cost weights fitted to those figures |
| Does not save screen images/video/audio; keeps action records | `ActionLog` writes JSONL of actions + verdicts only, never pixels |
| Demo: play a number game, write an email, sketch a diagram | Virtual desktop ships those apps, and an offline planner solves them |

What we **cannot** replicate: the GPT-6 / "Astra" model itself, the activation-level probe
(we have no model internals), and OpenAI's low-latency serving infrastructure. Wingsuit
substitutes a pluggable planner (OpenAI, Anthropic, or an offline rule-based planner) and a
feature-level probe.

## 2. Architecture

```
            ┌──────────── control surface ─────────────┐
 voice ───▶ │ HUD (Tk) · CLI · stop() · steer() · speed │
 typing ──▶ └──────────────┬───────────────────────────┘
                           │ task / steering text
                ┌──────────▼──────────┐   trivial? ("open Mail", "scroll down", "停")
                │ local_commands      │──────────────────────────────┐
                └──────────┬──────────┘                              │
                           │ needs a model                           │
  ┌──────────┐  observe  ┌─▼──────────────┐ text chunks ┌──────────┐ │
  │ Desktop  │──────────▶│ Planner        │────────────▶│ Stream   │ │
  │ real/    │           │ offline/openai/│             │ parser   │ │
  │ virtual  │◀──┐       │ anthropic      │             └────┬─────┘ │
  └──────────┘   │       └────────────────┘      Action      │       │
                 │                       ┌───────────────────▼───────▼─┐
                 │   execute (paced)     │ Agent                       │
                 └───────────────────────│  safety ▶ pacer ▶ apply     │
                                         │  events ▶ HUD / ActionLog   │
                                         └─────────────────────────────┘
```

| Module | Responsibility |
|---|---|
| `wingsuit/actions.py` | Action schema, validation, incremental `ActionStreamParser` |
| `wingsuit/agent.py` | The loop: observe → stream → parse → safety → pace → apply; stop/steer/speed |
| `wingsuit/safety.py` | `RiskProbe` (stage 1), `HeuristicReviewer` / `LLMReviewer` (stage 2), `SafetyStack` |
| `wingsuit/speed.py` | `SpeedMode`, `Pacer`, `UsageMeter` |
| `wingsuit/local_commands.py` | Zero-model fast path + stop words (EN/ZH/JA) |
| `wingsuit/desktop/` | `Desktop` ABC + grounding; `VirtualDesktop` (5 apps); `RealDesktop` (pyautogui/mss) |
| `wingsuit/planners/` | `OfflinePlanner`, `OpenAIPlanner`, `AnthropicPlanner`, `ScriptedPlanner` |
| `wingsuit/ui.py` | `DemoWindow` (virtual desktop renderer + HUD), `Hud` (floating pill) |
| `wingsuit/voice.py` | Optional speech-to-text (speech_recognition or OpenAI audio) |
| `wingsuit/logstore.py` | JSONL `ActionLog` that refuses to store pixels/audio |

Design rule: **every input becomes text, every output becomes an `Action`.** Voice, typing
and steering share one path, and every planner, desktop and UI speaks the same action
protocol, so each piece can be swapped or faked in tests.

## 3. Action protocol

One JSON object per action. The planner may wrap them in an array, a ```` ```json ```` fence,
separate them with commas or newlines, or chat around them — the parser only cares about
balanced top-level `{…}` objects.

| `action` | Args | Notes |
|---|---|---|
| `click`, `double_click`, `right_click`, `move` | `target` **or** `x`,`y`; `button` | `target` is an element label, grounded by the desktop |
| `drag` | `x`,`y` (or `target`), `x2`,`y2` | |
| `type` | `text`, optional `target` | with `target`: click the field first |
| `key` | `keys` (`"ctrl+s"` or list) | normalised to a lowercase tuple |
| `scroll` | `dy`, `dx`, optional `x`,`y` | positive `dy` = down |
| `wait` | `seconds` | clamped to [0, 10] |
| `open_app` | `name` | |
| `say` | `text` | spoken/printed status, not executed |
| `observe` | — | end of turn: re-capture screen, replan |
| `done` | `summary` | task finished |

Validation is strict about what matters (unknown kinds, missing args, non-numeric
coordinates, invalid buttons) and lenient about what doesn't (extra fields such as
`"reason"` are dropped). A malformed object is recorded in `parser.errors`, fed back to the
planner as a note, and **never stalls the stream**.

**Grounding.** Element-addressed actions (`"target":"Send"`) are resolved by
`Desktop.ground()` — exact label → id → substring. If nothing matches, a `GroundingError`
becomes a planner note and the agent replans, instead of clicking somewhere random.

## 4. Streaming execution

Skydive's headline is speed. Most of the latency in a classic computer-use loop is
"wait for the whole model response, then act". Wingsuit instead:

1. starts the planner stream,
2. feeds each text chunk into `ActionStreamParser`, which returns an `Action` the instant
   its closing brace arrives,
3. runs safety + pacing + execution for that action **while the model keeps generating**,
4. closes the generator early on `observe`, `done`, `stop()`, a block/deny, or new steering.

`tests/test_agent.py::test_first_action_executes_before_the_model_finishes` pins this
property down: the first action is executed before the planner yields its second chunk.
The parser is chunk-boundary invariant (property test over random splits) and costs
~8 µs per action.

Other latency tricks:

* **Local fast path** — "open Mail", "scroll down", "向下滚动", "copy" never reach a model.
* **Turn batching** — planners are told to emit several predictable actions per turn and
  only `observe` when they genuinely need new pixels.
* **Speed-dependent screenshots** — 1280 / 1024 / 768 px max side for Default / Fast / Fastest.
* **Generator abandonment** — once a turn ends we `close()` the stream so a provider can
  cancel the rest of the generation.

## 5. Safety stack

OpenAI describes a two-stage design for Skydive: a fast probe on model activations for
every step, plus a sped-up reasoning reviewer for the flagged ones. We keep the shape and
replace what we cannot access:

| | Skydive | Wingsuit |
|---|---|---|
| Stage 1 | activation probe (enlarged for accuracy) | `RiskProbe`: features of the action, its target element, typed text, keys and active app. Median ~3 µs. |
| Stage 2 | sped-up reasoning model | `HeuristicReviewer` (intent check against the user's words) or `LLMReviewer(complete_fn)` |
| Outcomes | — | `ALLOW` / `CONFIRM` (ask the human) / `BLOCK` |

Stage-1 signals:

* commit verbs on the clicked element — *send, pay, buy, delete, submit, shutdown…* (EN/ZH/JA),
  matched as whole words so "Display" ≠ "pay" and "Sender" ≠ "send";
* sensitive apps (Pay/Bank/Terminal) raise the floor; commit actions inside them score 0.85;
* typed **Luhn-valid card numbers**, `password: …` / `api_key=…`, destructive shell
  commands (`rm -rf /`, `format c:`) → score ≥ 0.95 → always blocked;
* dangerous chords (`ctrl+alt+delete`, `shift+delete`, `alt+f4`);
* taskbar navigation is exempt (opening the Pay app is not a payment).

Stage-2 policy (`HeuristicReviewer`):

* credentials / destructive commands → **BLOCK**;
* payments → **BLOCK** if the user never asked to pay, otherwise **CONFIRM** — money moves
  always need a human yes, even when requested;
* send / delete / system actions → **ALLOW** if the user's own words asked for it, else **CONFIRM**.

`LLMReviewer` fails safe: timeouts, exceptions and unparseable answers become `CONFIRM`,
never `ALLOW`. Denials and blocks go back to the planner as notes so it can adapt
("OK, I left the draft unsent").

## 6. Speed modes & usage metering

| Mode | Min interval | Max actions/min | Cursor glide | Screenshot | Cost weight |
|---|---|---|---|---|---|
| Default | 0.60 s | 100 | 0.20 s | 1280 px | 1.0× |
| Fast | 0.35 s | ~171 | 0.08 s | 1024 px | 3.0× |
| Fastest | 0.20 s | **300** | 0 | 768 px | 9.26× |

* 300/min is the published "Fastest" click rate.
* Cost weights are fitted so that `UsageMeter` reproduces the published allowances:
  5 / 10 / 25 h per week on Pro 100 / 200 / 500 at Default, and 2.7 h on Pro 500 at max speed
  (25 / 2.7 = 9.26). Fast is interpolated.
* The `Pacer` sleeps on the agent's stop event, so `stop()` interrupts even a pacing pause.
* `UsageExhausted` ends a run cleanly with status `usage_exhausted`.

## 7. Desktop backends

**`VirtualDesktop`** — a deterministic 1280×800 desktop in pure Python with an
accessibility-tree observation (`Observation.to_text()`), focus, select-all, tab order,
Enter-to-submit, and five apps:

| App | Purpose |
|---|---|
| Number Game | launch-demo task #1; closed-loop (must read feedback and observe) |
| Mail | launch-demo task #2; exercises the *send* safety path |
| Sketch | launch-demo task #3; drags draw strokes, click+type places labels |
| Notes | simple typing target |
| Pay | exercises the *payment* safety path |

**`RealDesktop`** — pyautogui for input (`FAILSAFE` on: slam the mouse into a corner to abort),
mss + Pillow for capture, downscaling with coordinate mapping back to screen space,
clipboard paste for CJK text, Win-key launcher on Windows / `open -a` on macOS. No
accessibility tree yet, so LLM planners must use pixel coordinates there.

## 8. Planners (model providers)

| Planner | Use |
|---|---|
| `OfflinePlanner` | No key, no network. Solves the launch demo + notes/payments, behaves like a model (reads screen, bursts actions, observes). Binary search for the number game (≤ 7 guesses). Honors steering notes and safety denials. |
| `OpenAIPlanner` | Chat Completions, `stream=True`, screenshot as a data-URL image. Model via `WINGSUIT_OPENAI_MODEL`. |
| `AnthropicPlanner` | Messages API `messages.stream`, base64 PNG image block, `claude-opus-5-5` at `effort: low` by default (latency first), server-side refusal fallbacks on (`fallbacks: "default"`); a final `refusal` stop reason becomes a graceful `done`. |
| `ScriptedPlanner` | Canned turns for tests. |

All LLM planners share one system prompt (`planners/base.py`) and one user-message
renderer (task + newest notes + recent action history + accessibility tree).

## 9. HUD & control surface

* **`wingsuit demo`** — `DemoWindow`: live rendering of the virtual desktop at 60 fps,
  a ghost cursor that glides toward the real cursor, click ripples, sketch strokes, and the
  HUD docked on top.
* **`wingsuit hud`** — `Hud`: a 560×150 always-on-top, slightly translucent pill for the real
  desktop.
* Shared HUD: status dot (thinking / acting / needs-OK / listening), command box (typing
  while running = **steering**), Stop button + Esc, speed menu, 🎤 button, event log.
* Safety confirmations are modal dialogs raised on the Tk thread; the agent thread waits
  on them but still honours `stop()` while waiting.
* Stop words in any of three languages (`stop`, `停`, `やめて`…) stop immediately.

## 10. Testing strategy

`pytest` — 125 tests, ~15 s, standard library only (no GUI, no network, no keys).

| File | Covers |
|---|---|
| `test_actions.py` | schema, validation, fences/arrays/escapes, chunking invariance (25 random splits), emit-on-close |
| `test_safety.py` | benign pass-through, word-boundary matching, taskbar exemption, coordinate→element resolution, send/payment policies, hard blocks, Luhn, CJK intents, probe latency, LLM reviewer fail-safe |
| `test_speed.py` | 300/min, pacer rate per mode, published weekly allowances, exhaustion |
| `test_virtual_desktop.py` | apps, focus/select-all/backspace, number-game feedback, sketch, grounding errors, listeners |
| `test_agent.py` | launch demo end-to-end (12 seeds of the number game), confirm approve/deny, payments, **streaming-before-completion**, malformed-action recovery, grounding replan, blocks fed back, give-up, max turns, **cross-thread stop < 0.3 s under real pacing**, stop words, **mid-run steering**, real-time rate 250–305/min, fast path, usage exhaustion, privacy of the log |
| `test_planners_and_cli.py` | local commands EN/ZH/JA, intents & parsing, OpenAI/Anthropic request shapes via fake clients, refusal handling, CLI headless demo |

`wingsuit bench` reports parser throughput, probe latency and end-to-end rates on the
current machine; `scripts/record_demo.py` regenerates `docs/demo.gif`.

## 11. Build log

- **Step 0** — Researched public Skydive coverage (2026-12-14/15) and fixed the scope (table in §1).
- **Step 1** — Action protocol + streaming parser first: everything else depends on it.
- **Step 2** — Virtual desktop with the three launch-demo apps, so the loop could be tested
  without OS permissions. Added Notes and Pay to cover safety paths.
- **Step 3** — Speed profiles calibrated to the public numbers (300 clicks/min; 5/10/25 h;
  2.7 h at max speed).
- **Step 4** — Safety: first version matched substrings and flagged clicking the *Pay* taskbar
  icon as a payment, and "display" as "pay". Fixed with element resolution, a taskbar
  exemption and whole-word matching. "Write an email" was briefly treated as permission to
  *send*; intent words were narrowed so drafting ≠ sending.
- **Step 5** — Local fast path; guarded against compound requests ("open X **and** …").
- **Step 6** — Planners: offline (demo-complete), OpenAI, Anthropic.
- **Step 7** — Agent loop with stream abandonment, interruptible pacing, steering, usage.
- **Step 8** — 125 tests passing on the first full run; benchmarks; Tk demo window; GIF
  recorder (fixed text overflow in single-line textboxes after reviewing frames).

## 12. Known gaps / roadmap

* No accessibility tree on the real desktop (Windows UIA / macOS AX) — pixel-only grounding.
* Stage-1 probe is feature-based, not activation-based (no access to model internals).
* No streaming speech (push-to-talk only) and no TTS; Skydive listens continuously.
* No WebRTC/remote screen; single monitor.
* Offline planner only knows the bundled demo apps.
