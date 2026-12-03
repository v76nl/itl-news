"""読み上げた音声を Whisper で書き起こし、原稿とどれだけ一致するかを測る。tts_qwen.py と tts_irodori.py で使う。

TTS はまれに原稿と違う文を読んだり読み間違えたりするため、一致度が低い行は作り直す。
"""
import difflib
import re
import unicodedata

import librosa
from faster_whisper import WhisperModel

# この一致度を超えたら、それ以上作り直さない
GOOD_ENOUGH = 0.95


def load_whisper() -> WhisperModel:
    # Whisper (CTranslate2) は CUDA 12 のライブラリを要し、TTS 側の torch と合わないことがあるため CPU で動かす。短い音声なので十分速い
    return WhisperModel("large-v3", device="cpu", compute_type="int8")


def normalize(text: str) -> str:
    """表記の揺れ (全角半角・大文字小文字・句読点・ひらがなとカタカナ・英字の読み) を除いて比べられるようにする。"""
    text = unicodedata.normalize("NFKC", text).lower()
    for spelled, read in [("グーグル", "google"), ("ニュースキュレーター", "newscurator"), ("アイティーエル", "itl"), ("仕組み", "しくみ")]:
        text = text.replace(spelled, read)
    text = re.sub(r"[\s、。,.・「」『』!?！？]", "", text)
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


def score(whisper: WhisperModel, wav, sr: int, expected: str) -> tuple[float, str]:
    """(一致度, 書き起こし) を返す。"""
    segments, _ = whisper.transcribe(librosa.resample(wav, orig_sr=sr, target_sr=16000), language="ja")
    heard = "".join(s.text for s in segments)
    return difflib.SequenceMatcher(None, normalize(expected), normalize(heard)).ratio(), heard
