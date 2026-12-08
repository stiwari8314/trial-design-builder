"""Downloads the local speech models into ./models: four Piper voices and the Whisper base.en model (about 300 MB in all).

    python tools/download_models.py              # base.en
    python tools/download_models.py small.en     # also a larger, more accurate Whisper model
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
VOICES = ["en_US-lessac-medium", "en_US-ryan-medium", "en_US-amy-medium", "en_US-joe-medium"]


def main(sizes):
    MODELS.mkdir(exist_ok=True)
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    for v in VOICES:
        if not (MODELS / f"{v}.onnx").exists():
            print("Piper voice", v)
            subprocess.run([sys.executable, "-m", "piper.download_voices", v, "--data-dir", str(MODELS)], check=True)
    from faster_whisper import WhisperModel

    for s in sizes or ["base.en"]:
        print("Whisper", s)
        WhisperModel(s, device="cpu", compute_type="int8", download_root=str(MODELS / "whisper"))
    print("Models are in", MODELS)


if __name__ == "__main__":
    main(sys.argv[1:])
