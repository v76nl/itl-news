"""narration.json の各行を Qwen3-TTS で読み上げ、wav にする。声は voices.json で選ぶ。

- mode=custom: Qwen3-TTS に用意された話者で読む
- mode=design: 1行目を声の説明文 (VoiceDesign モデル) で作り、残りはその1行目をお手本に Base モデルで同じ声にそろえる
話し方の指示は付けない (指示を付けると抑揚や速さが不自然になったため)。

使い方 (GPU のあるマシンで): python tts_qwen.py narration.json voices.json 声の名前 出力先フォルダ [--tries 5]
"""
import argparse
import gc
import json
from pathlib import Path

import soundfile as sf
import torch
from qwen_tts import Qwen3TTSModel

from speech_check import GOOD_ENOUGH, load_whisper, score

MODELS = {
    "custom": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
    "design": "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
    "clone": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
}


def load(kind: str) -> Qwen3TTSModel:
    return Qwen3TTSModel.from_pretrained(MODELS[kind], device_map="cuda:0", dtype=torch.bfloat16)


def unload(model) -> None:
    del model
    gc.collect()
    torch.cuda.empty_cache()


def best_of(generate, whisper, line, tries: int):
    """generate() を最大 tries 回呼び、原稿と最も一致した (一致度, 音声, サンプルレート, 書き起こし, 回数) を返す。"""
    best = None
    for attempt in range(1, tries + 1):
        wavs, sr = generate()
        s, heard = score(whisper, wavs[0], sr, line["text"])
        if best is None or s > best[0]:
            best = (s, wavs[0], sr, heard, attempt)
        if s >= GOOD_ENOUGH:
            break
    return best


def save(out: Path, i: int, line, result) -> Path:
    s, wav, sr, heard, attempt = result
    path = out / f"line{i:02d}.wav"
    sf.write(path, wav, sr)
    print(f"line{i:02d}: {len(wav) / sr:.1f} 秒 / 一致度 {s:.2f} ({attempt} 回) / {line['scene']}\n   書き起こし: {heard}", flush=True)
    return path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("narration")
    parser.add_argument("voices")
    parser.add_argument("voice")
    parser.add_argument("out_dir")
    parser.add_argument("--tries", type=int, default=5, help="1行あたり最大何回作るか")
    args = parser.parse_args()

    lines = json.loads(Path(args.narration).read_text(encoding="utf-8"))["lines"]
    voice = next(v for v in json.loads(Path(args.voices).read_text(encoding="utf-8"))["voices"] if v["name"] == args.voice)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    whisper = load_whisper()

    if voice["mode"] == "custom":
        model = load("custom")
        for i, line in enumerate(lines):
            gen = lambda: model.generate_custom_voice(text=line["speech"], language="Japanese", speaker=voice["speaker"])  # noqa: E731
            save(out, i, line, best_of(gen, whisper, line, args.tries))
        return

    # 1行目を説明文から作り、それをお手本に残りの行の声をそろえる
    model = load("design")
    first = lines[0]
    gen = lambda: model.generate_voice_design(text=first["speech"], instruct=voice["instruct"], language="Japanese")  # noqa: E731
    ref = save(out, 0, first, best_of(gen, whisper, first, args.tries))
    unload(model)

    model = load("clone")
    prompt = model.create_voice_clone_prompt(ref_audio=str(ref), ref_text=first["speech"])
    for i, line in enumerate(lines[1:], start=1):
        gen = lambda: model.generate_voice_clone(text=line["speech"], language="Japanese", voice_clone_prompt=prompt)  # noqa: E731
        save(out, i, line, best_of(gen, whisper, line, args.tries))


if __name__ == "__main__":
    main()
