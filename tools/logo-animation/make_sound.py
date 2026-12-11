"""ロゴの作図アニメーションの音 (BGM と効果音) を合成する。

使い方: uv run --with numpy make_sound.py   (先に node render.mjs で out/cues.json を作っておく)
out/cues.json の時刻に合わせて、補助線のクリック、コンパスの上がる音、塗りの木琴のような音、最後の鐘を鳴らし、
下に静かな和音 (D の長九の和音) を敷く。出力は out/sound.wav (48kHz、ステレオ)。
"""
import json
import wave
from pathlib import Path

import numpy as np

SR = 48_000
OUT = Path(__file__).resolve().parent / "out"
rng = np.random.default_rng(7)


def hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def place(buf: np.ndarray, sound: np.ndarray, t: float, pan: float, gain: float) -> None:
    """モノラルの音を、時刻 t、左右の位置 pan (-1〜1) に、等しい音量の法則で置く"""
    start = int(t * SR)
    end = min(len(buf), start + len(sound))
    if end <= start:
        return
    angle = (pan + 1) * np.pi / 4
    seg = sound[: end - start] * gain
    buf[start:end, 0] += seg * np.cos(angle)
    buf[start:end, 1] += seg * np.sin(angle)


def lowpass(x: np.ndarray, cutoff: float) -> np.ndarray:
    a = np.exp(-2 * np.pi * cutoff / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc = (1 - a) * v + a * acc
        y[i] = acc
    return y


def tick(freq: float, length=0.06) -> np.ndarray:
    t = np.arange(int(length * SR)) / SR
    tone = np.sin(2 * np.pi * freq * t) * np.exp(-t / 0.012)
    click = rng.standard_normal(len(t)) * np.exp(-t / 0.0015)
    return tone + 0.35 * click


def swell(length: float) -> np.ndarray:
    """枠を引くときの、やわらかい風のような音"""
    n = int(length * SR)
    t = np.arange(n) / SR
    env = np.sin(np.pi * t / length) ** 2
    return lowpass(rng.standard_normal(n), 900) * env


def glide(start_midi: float, end_midi: float, length: float) -> np.ndarray:
    """コンパスで円をなぞるあいだ、少しずつ上がる音"""
    n = int(length * SR)
    t = np.arange(n) / SR
    p = t / length
    f = hz(start_midi) * (hz(end_midi) / hz(start_midi)) ** (p * p * (3 - 2 * p))
    phase = 2 * np.pi * np.cumsum(f) / SR
    env = np.sin(np.pi * p) ** 1.5
    return (np.sin(phase) + 0.25 * np.sin(2 * phase)) * env


def pluck(midi: float, length=1.4) -> np.ndarray:
    """木琴のような音 (基音と、早く消える高い倍音)"""
    t = np.arange(int(length * SR)) / SR
    f = hz(midi)
    attack = np.minimum(1, t / 0.003)
    body = np.sin(2 * np.pi * f * t) * np.exp(-t / 0.45)
    over = 0.35 * np.sin(2 * np.pi * f * 4 * t) * np.exp(-t / 0.08) + 0.08 * np.sin(2 * np.pi * f * 9.9 * t) * np.exp(-t / 0.03)
    return (body + over) * attack


def chime(midis=(74, 78, 81, 86), length=3.6) -> np.ndarray:
    """鐘のような和音 (倍音が整数倍からずれる)"""
    t = np.arange(int(length * SR)) / SR
    out = np.zeros_like(t)
    for k, m in enumerate(midis):
        f = hz(m)
        delay = int(k * 0.035 * SR)  # 低い音から少しずつ鳴らす
        part = np.zeros_like(t)
        for ratio, amp, decay in [(1, 1, 2.2), (2.76, 0.3, 0.9), (5.4, 0.12, 0.35)]:
            part += amp * np.sin(2 * np.pi * f * ratio * t) * np.exp(-t / decay)
        out[delay:] += part[: len(t) - delay] * np.minimum(1, t[: len(t) - delay] / 0.004)
    return out / len(midis)


def pad(duration: float, lockup: float) -> np.ndarray:
    """下に敷く静かな和音。初めはゆっくり立ち上がり、ロゴがそろうところで高い音を足して少し開く"""
    n = int(duration * SR)
    t = np.arange(n) / SR
    out = np.zeros((n, 2))
    voices = [(50, 1.0, -0.3), (57, 0.8, 0.3), (64, 0.55, -0.2), (66, 0.45, 0.2)]
    late = [(71, 0.35, -0.4), (74, 0.3, 0.4)]
    fade_out = np.clip((duration - t) / 1.6, 0, 1)
    for i, (m, amp, pan) in enumerate(voices + late):
        is_late = i >= len(voices)
        begin = lockup if is_late else 0.3
        env = np.clip((t - begin) / (1.5 if is_late else 3.0), 0, 1) ** 2 * fade_out
        tremolo = 1 + 0.12 * np.sin(2 * np.pi * (0.13 + 0.03 * i) * t + i)
        f = hz(m)
        wave_ = sum(np.sin(2 * np.pi * f * (1 + d) * t + i) for d in (-0.0016, 0.0016)) / 2
        wave_ += 0.15 * np.sin(2 * np.pi * f * 2 * t)
        mono = wave_ * env * tremolo * amp
        angle = (pan + 1) * np.pi / 4
        out[:, 0] += mono * np.cos(angle)
        out[:, 1] += mono * np.sin(angle)
    return out


def reverb(x: np.ndarray, length=2.2, wet=0.28) -> np.ndarray:
    """減衰する雑音をたたみ込む、簡単な残響"""
    n = int(length * SR)
    t = np.arange(n) / SR
    out = np.empty_like(x)
    for ch in range(2):
        ir = lowpass(rng.standard_normal(n), 5000) * np.exp(-t / (length / 6.9))
        ir /= np.sqrt((ir**2).sum())
        size = len(x) + n
        conv = np.fft.irfft(np.fft.rfft(x[:, ch], size) * np.fft.rfft(ir, size), size)[: len(x)]
        out[:, ch] = x[:, ch] + wet * conv
    return out


def main() -> None:
    spec = json.loads((OUT / "cues.json").read_text(encoding="utf-8"))
    duration = spec["duration"]
    fx = np.zeros((int(duration * SR), 2))
    lockup = next(c["t"] for c in spec["cues"] if c["kind"] == "chime") - 0.75
    for c in spec["cues"]:
        kind, t, pan = c["kind"], c["t"], c.get("pan", 0)
        if kind == "tick":
            place(fx, tick(2300), t, pan, 0.10)
        elif kind == "tickSoft":
            place(fx, tick(3400, 0.04), t, pan, 0.05)
        elif kind == "frame":
            place(fx, swell(1.1), t, pan, 0.05)
        elif kind == "compass":
            place(fx, glide(74, 81, c["dur"]), t, pan, 0.045)
        elif kind == "pluck":
            place(fx, pluck(c["note"]), t, pan, 0.22)
        elif kind == "chime":
            place(fx, chime(), t, pan, 0.42)

    mix = reverb(fx) + 0.05 * pad(duration, lockup)
    # 最後の 0.3 秒で無音へ
    mix *= np.clip((duration - np.arange(len(mix)) / SR) / 0.3, 0, 1)[:, None]
    mix *= 0.75 / np.abs(mix).max()  # ピークを -2.5 dBFS に

    pcm = (np.clip(mix, -1, 1) * 32767).astype("<i2")
    with wave.open(str(OUT / "sound.wav"), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    print(f"out/sound.wav を書き出しました ({duration} 秒)")


if __name__ == "__main__":
    main()
