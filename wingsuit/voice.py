"""Optional voice input (``pip install wingsuit[voice]``).

Backends, in order of preference:

1. ``WINGSUIT_STT=openai`` -- record with ``sounddevice`` and transcribe with the OpenAI
   audio API (model from ``WINGSUIT_STT_MODEL``, default ``whisper-1``).
2. default -- ``speech_recognition`` with its free Google Web Speech recognizer.

Voice is deliberately thin: every utterance becomes text and goes through exactly the same
path as typed input (fast-path commands, steering, stop words).
"""

from __future__ import annotations

import io
import os
import wave


def listen_once(timeout: float = 6.0, language: str | None = None) -> str:
    backend = os.environ.get("WINGSUIT_STT", "google").lower()
    if backend == "openai":
        return _openai(timeout)
    return _speech_recognition(timeout, language or os.environ.get("WINGSUIT_LANG", "en-US"))


def _speech_recognition(timeout: float, language: str) -> str:
    try:
        import speech_recognition as sr  # type: ignore
    except ImportError as exc:
        raise RuntimeError("voice needs: pip install 'wingsuit[voice]'") from exc
    rec = sr.Recognizer()
    with sr.Microphone() as source:
        rec.adjust_for_ambient_noise(source, duration=0.3)
        audio = rec.listen(source, timeout=timeout, phrase_time_limit=timeout * 2)
    return rec.recognize_google(audio, language=language)


def _openai(seconds: float, rate: int = 16000) -> str:
    import sounddevice as sd  # type: ignore
    from openai import OpenAI  # type: ignore

    frames = sd.rec(int(seconds * rate), samplerate=rate, channels=1, dtype="int16")
    sd.wait()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames.tobytes())
    buf.name = "utterance.wav"
    buf.seek(0)
    model = os.environ.get("WINGSUIT_STT_MODEL", "whisper-1")
    return OpenAI().audio.transcriptions.create(model=model, file=buf).text
