<div align="center">

# 🪂 Wingsuit

### Talk. It clicks. At 300 actions per minute.

**The open-source answer to OpenAI Skydive — real-time, voice-driven computer use that you can read, fork, and run today.**

**English** · [简体中文](README.zh-CN.md) · [日本語](README.ja.md)

![tests](https://img.shields.io/badge/tests-125%20passing-2ecc71) ![python](https://img.shields.io/badge/python-3.10%2B-4f8cff) ![core deps](https://img.shields.io/badge/core%20dependencies-0-ff9f43) ![license](https://img.shields.io/badge/license-MIT-lightgrey) ![speed](https://img.shields.io/badge/Fastest%20mode-300%20actions%2Fmin-c56cf0)

<img src="docs/demo.gif" alt="Wingsuit playing the number game, writing an email and sketching a diagram on its virtual desktop" width="640">

*Number game → email → diagram. The three Skydive launch-demo tasks, done live by Wingsuit, with no API key.*

</div>

---

On **December 14, 2026** OpenAI showed the world **Skydive**: you talk, and ChatGPT drives your computer in real time. It's fast, it's slick, and it's **closed, macOS-only, Pro-only, and cloud-only**.

**Two days later, here is Wingsuit.** We took every public detail of Skydive — the streaming actions, the speed modes, the two-stage real-time safety stack, the usage maths, the "you can stop it at any time" promise — and **rebuilt the whole architecture in the open**, in plain Python, Windows-first, with **zero required dependencies**.

> Skydive jumps out of the plane. **Wingsuit flies.** 🪂

## ⚡ Why people are losing their minds

| | OpenAI Skydive | 🪂 **Wingsuit** |
|---|---|---|
| Source code | Closed | **100% open, MIT** |
| Platforms | macOS (Windows "soon") | **Windows today**, macOS & Linux via pyautogui |
| Price of entry | ChatGPT Pro plan | **`pip install`** |
| Model | One vendor | **Bring your own**: OpenAI, Claude, or fully offline |
| Fastest mode | ~300 clicks/min | **300 actions/min, enforced and tested** (310/min measured end-to-end) |
| Acts while the model is still talking | ✅ | ✅ **streaming executor**: action #1 runs before action #2 is even written |
| Two-stage real-time safety | ✅ activation probe + reasoner | ✅ **2.9 µs median** stage-1 probe + intent-aware stage-2 reviewer |
| Stop at any time | ✅ | ✅ **< 300 ms**, cross-thread, even mid-pause, in 🇬🇧 🇨🇳 🇯🇵 ("stop" · "停" · "やめて") |
| Steer mid-task | ✅ | ✅ type or say "actually…" and it re-plans on the next action |
| Saves your screen? | No | **No.** The log *refuses* to store pixels or audio |
| Try it with no account | ❌ | ✅ **`wingsuit demo`**: a built-in virtual desktop, no keys, no permissions |

## 🚀 60-second takeoff

```bash
git clone https://github.com/AlbertAlchemist/wingsuit && cd wingsuit
pip install -e .            # zero required deps
wingsuit demo               # live window: virtual desktop + HUD, no API key
wingsuit demo --headless --yes --speed fastest   # same thing, in your terminal
```

Ready to let it fly your **real** machine?

```bash
pip install -e ".[desktop,anthropic]"      # or [desktop,openai]
export WINGSUIT_PROVIDER=anthropic         # claude-opus-5-5 at low effort by default
wingsuit hud --speed fast                  # floating always-on-top HUD. Esc = stop.
wingsuit run "open Notepad and write a haiku about skydiving" --speed fast
```

## 🧠 How it's this fast

```
 you ─▶ text/voice ─▶ fast path? ──yes──▶ act in < 1 ms ("open Mail", "向下滚动", "copy")
                          │ no
                          ▼
              planner streams tokens ─▶ parser emits action the instant its "}" lands
                                               │
                         safety (µs) ─▶ pacer (speed mode) ─▶ execute ─▶ next action
                                               ▲
                     stop() · steer() · speed ─┘   (all thread-safe, all instant)
```

* **Streaming execution**: `ActionStreamParser` parses about **131,000 actions/second** and doesn't care how the tokens are chunked (property-tested over random splits).
* **Zero-model fast path**: trivial commands in English, Chinese and Japanese never reach an LLM.
* **Speed modes calibrated to the public numbers**: Default 100/min, Fast ~171/min, Fastest **300/min**.
* **Usage meter that matches the published allowances**: 5 / 10 / 25 h per week on Pro 100 / 200 / 500, and **2.7 h** at max speed. Yes, we reverse-engineered the cost curve.

## 🛡️ Safety that keeps up with 300 actions per minute

Skydive's safety team reported that per-prompt review is far too slow for real time. We agree, so Wingsuit copies their two-stage shape:

1. **Stage 1 · `RiskProbe`**: runs on *every* action in **~3 µs**. It scores commit verbs (send, pay, delete, 发送, 削除…), sensitive apps, **Luhn-valid card numbers**, secrets, `rm -rf /`, and dangerous key chords.
2. **Stage 2 · reviewer**: only for flagged actions. It checks the action against *what you actually asked for*. Drafting an email ≠ permission to send it. Payments **always** need a human yes. Secrets and destructive commands are **always** blocked. Plug in any LLM with `LLMReviewer`, which fails *safe*, never open.

## 🧪 Receipts, not vibes

```
$ pytest -q
125 passed in 14.41s

$ wingsuit bench
stream parser      : 131,192 actions/s  (7.6 µs/action, 7-char chunks)
safety probe       : median 2.9 µs, p99 30.9 µs
launch demo Default : 54 actions in 31.00s =   105 actions/min
launch demo Fast    : 54 actions in 18.31s =   177 actions/min
launch demo Fastest : 54 actions in 10.44s =   310 actions/min
weekly budget pro500: 25.0 h Default · 8.3 h Fast · 2.7 h Fastest
```
*(measured on the author's Windows 11 machine with the offline planner. With a cloud LLM, model latency adds on top.)*

## 📐 Read the blueprint

The whole teardown-and-rebuild is documented in **[docs/DESIGN.md](docs/DESIGN.md)**: architecture, the action protocol, the streaming executor, the safety stack, the speed and usage calibration, the test matrix, a build log of what broke and how it was fixed, and an honest list of what we *can't* replicate yet.

## 🗺️ Roadmap

- [ ] Windows UI Automation / macOS AX accessibility trees on the real desktop
- [ ] Continuous listening and streaming STT, plus spoken replies
- [ ] Multi-monitor support, and WebRTC for remote machines
- [ ] A small fine-tuned local action model

## ⚖️ Honest fine print

Wingsuit is an **independent, unofficial** project **inspired by** the public descriptions of OpenAI Skydive. It is **not affiliated with, endorsed by, or connected to OpenAI**, and it contains no OpenAI code or assets. "Skydive" and "ChatGPT" are trademarks of their owners. Skydive is powered by frontier models and serious infrastructure. Wingsuit is the open architecture around whichever model you bring. Use it on machines you own, and keep a hand near **Esc**.

<div align="center">

**If this made you say "wait, it's *open*?" ⭐ star it so the next person finds it.**

MIT © 2026 AlbertAlchemist

</div>
