"""Piper in its own process. Reads one JSON request per line on stdin, answers with one JSON line on stdout.
Before the answer it sends {"progress": 0 to 1} after each sentence.

Kept apart from the app because Piper is GPL-3.0-or-later. This file is offered under the same licence.
"""

import json
import sys
import wave
from collections.abc import Callable

import numpy as np
from piper_tts import PiperVoice, SynthesisConfig

voices: dict[str, PiperVoice] = {}


def synthesize(q: dict, tell: Callable[[dict], None]) -> dict:
    voice = voices.get(q["model"])
    if voice is None:
        voices.clear()  # one model in memory at a time
        voice = voices[q["model"]] = PiperVoice.load(q["model"])
    config = SynthesisConfig(
        speaker_id=q.get("speaker"),
        length_scale=q["length_scale"],
        noise_scale=q.get("noise_scale"),
        noise_w_scale=q.get("noise_w_scale"),
    )
    pcm, times, at, rate = [], [], 0, voice.config.sample_rate
    for n, sentence in enumerate(q["sentences"]):
        if n:
            gap = np.zeros(int(q["gap"] * rate), "float32")
            pcm.append(gap)
            at += len(gap)
        start = at
        for chunk in voice.synthesize(sentence, config):
            pcm.append(chunk.audio_float_array)
            at += len(chunk.audio_float_array)
        times.append([start / rate, at / rate])
        tell({"progress": sum(map(len, q["sentences"][: n + 1])) / sum(map(len, q["sentences"]))})
    audio = np.concatenate(pcm) if pcm else np.zeros(0, "float32")
    with wave.open(q["out"], "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
    return {"ok": True, "sentences": times}


def main() -> None:
    sys.stdin.reconfigure(encoding="utf-8")
    out = sys.stdout
    out.reconfigure(encoding="utf-8")
    sys.stdout = sys.stderr  # nothing but answers may reach the app

    def tell(message: dict) -> None:
        print(json.dumps(message), file=out, flush=True)

    tell({"ok": True, "ready": True})
    for line in sys.stdin:
        try:
            answer = synthesize(json.loads(line), tell)
        except Exception as e:
            answer = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        tell(answer)


if __name__ == "__main__":
    main()
