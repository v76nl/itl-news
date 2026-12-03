"""narration.json の各行を Irodori-TTS (v4.1-Small) で読み上げ、wav にする。声は voices.json の caption (声の説明文) で決める。

1行目を説明文だけで作り、残りの行はその1行目をお手本 (参照音声) にして声をそろえる。
Irodori-TTS のリポジトリの infer.py を1行ずつ呼ぶ。

使い方 (GPU のあるマシンで): python tts_irodori.py narration.json voices.json 声の名前 出力先フォルダ --repo Irodori-TTSのフォルダ [--tries 5]
"""
import argparse
import json
import subprocess
from pathlib import Path

import soundfile as sf

from speech_check import GOOD_ENOUGH, load_whisper, score

CHECKPOINT = "Aratako/Irodori-TTS-v4.1-Small"


def synthesize(repo: Path, text: str, caption: str, ref: Path | None, seed: int, out: Path) -> None:
    command = [
        "uv", "run", "--no-sync", "python", "infer.py", "--hf-checkpoint", CHECKPOINT,
        "--text", text, "--caption", caption, "--seed", str(seed), "--output-wav", str(out.resolve()),
    ]
    command += ["--ref-wav", str(ref.resolve())] if ref else ["--no-ref"]
    subprocess.run(command, cwd=repo, check=True, capture_output=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("narration")
    parser.add_argument("voices")
    parser.add_argument("voice")
    parser.add_argument("out_dir")
    parser.add_argument("--repo", required=True, help="Irodori-TTS のリポジトリ (uv sync 済み)")
    parser.add_argument("--tries", type=int, default=5, help="1行あたり最大何回作るか")
    args = parser.parse_args()

    lines = json.loads(Path(args.narration).read_text(encoding="utf-8"))["lines"]
    voice = next(v for v in json.loads(Path(args.voices).read_text(encoding="utf-8"))["voices"] if v["name"] == args.voice)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    whisper = load_whisper()
    repo = Path(args.repo)
    ref = None

    for i, line in enumerate(lines):
        path = out / f"line{i:02d}.wav"
        trial = out / "trial.wav"
        best = None
        for attempt in range(1, args.tries + 1):
            synthesize(repo, line["speech"], voice["caption"], ref, seed=1000 * i + attempt, out=trial)
            wav, sr = sf.read(trial, dtype="float32")
            s, heard = score(whisper, wav, sr, line["text"])
            if best is None or s > best[0]:
                best = (s, heard, attempt)
                trial.replace(path)
            if s >= GOOD_ENOUGH:
                break
        s, heard, attempt = best
        print(f"line{i:02d}: {sf.info(path).duration:.1f} 秒 / 一致度 {s:.2f} ({attempt} 回) / {line['scene']}\n   書き起こし: {heard}", flush=True)
        if i == 0:
            ref = path
    trial.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
