"""narration.json の各行を Qwen3-TTS (CustomVoice, 日本語の女性話者 ono_anna) で読み上げ、wav にする。

生成は毎回少しずつ変わり、まれに原稿と違う文を読んだり読み間違えたりする。
そのため1行ごとに Whisper で書き起こして原稿と照らし合わせ、一致度が低ければ作り直し、最も一致した回を残す。

使い方 (GPU のあるマシンで): python tts_qwen.py narration.json 出力先フォルダ [--only 0,3] [--tries 5]
"""
import argparse
import difflib
import json
import re
import unicodedata
from pathlib import Path

import librosa
import soundfile as sf
import torch
from faster_whisper import WhisperModel
from qwen_tts import Qwen3TTSModel

MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"
SPEAKER = "ono_anna"
INSTRUCT = "落ち着いた、明るく聞き取りやすいナレーション。大学の発表で、ITに詳しくない人に説明するように、はっきりと話す。"
# この一致度を超えたら、それ以上作り直さない
GOOD_ENOUGH = 0.95


def normalize(text: str) -> str:
    """表記の揺れ (全角半角・大文字小文字・句読点・ひらがなとカタカナ) を除いて比べられるようにする。"""
    text = unicodedata.normalize("NFKC", text).lower().replace("グーグル", "google")
    text = re.sub(r"[\s、。,.・「」『』!?！？]", "", text)
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


def transcribe(whisper: WhisperModel, wav, sr: int) -> str:
    segments, _ = whisper.transcribe(librosa.resample(wav, orig_sr=sr, target_sr=16000), language="ja")
    return "".join(s.text for s in segments)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("narration")
    parser.add_argument("out_dir")
    parser.add_argument("--only", help="読み上げる行の番号 (0始まり、カンマ区切り)")
    parser.add_argument("--tries", type=int, default=5, help="1行あたり最大何回作るか")
    args = parser.parse_args()

    lines = json.loads(Path(args.narration).read_text(encoding="utf-8"))["lines"]
    targets = [int(i) for i in args.only.split(",")] if args.only else range(len(lines))
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    model = Qwen3TTSModel.from_pretrained(MODEL, device_map="cuda:0", dtype=torch.bfloat16)
    # Whisper は CUDA 12 のライブラリを要するため、CPU で動かす (短い音声なので十分速い)
    whisper = WhisperModel("large-v3", device="cpu", compute_type="int8")

    for i in targets:
        line = lines[i]
        best = None
        for attempt in range(1, args.tries + 1):
            wavs, sr = model.generate_custom_voice(
                text=line["speech"], language="Japanese", speaker=SPEAKER, instruct=INSTRUCT
            )
            heard = transcribe(whisper, wavs[0], sr)
            score = difflib.SequenceMatcher(None, normalize(line["text"]), normalize(heard)).ratio()
            if best is None or score > best[0]:
                best = (score, wavs[0], sr, heard)
            if score >= GOOD_ENOUGH:
                break
        score, wav, sr, heard = best
        sf.write(out / f"line{i:02d}.wav", wav, sr)
        print(f"line{i:02d}: {len(wav) / sr:.1f} 秒 / 一致度 {score:.2f} ({attempt} 回) / {line['scene']}")
        print(f"   書き起こし: {heard}")


if __name__ == "__main__":
    main()
