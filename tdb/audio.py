"""Aural input and output, all running locally on the CPU.

Speech to text: OpenAI Whisper through faster-whisper. ffmpeg pulls the audio track out of a video first.
Text to speech: Piper neural voices (.onnx files).

    lines = transcribe("meeting.mp4")                  # "[00:14] add a two-week safety follow-up ..."
    wav = speak(["Study CDISCPILOT01."], "voices/en_US-lessac-medium.onnx")
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

VIDEO = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
MODELS_DIR = Path(os.environ.get("TDB_MODELS", Path(__file__).resolve().parent.parent / "models"))
_whisper = {}


def stamp(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"


def ffmpeg() -> str:
    exe = shutil.which("ffmpeg") or os.environ.get("FFMPEG")
    if not exe:
        raise RuntimeError("ffmpeg was not found. Install it and add it to PATH (see README).")
    return exe


def to_wav(path: str | Path, out: str | Path | None = None) -> Path:
    """Extract or convert any audio or video file to 16 kHz mono WAV, which is what Whisper uses."""
    out = Path(out or tempfile.mkstemp(suffix=".wav")[1])
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", str(out)], check=True)
    return out


def whisper_model(size: str | None = None):
    """Load (once) a faster-whisper model. `size` is base.en, small.en, ..., or a local folder."""
    from faster_whisper import WhisperModel

    size = size or os.environ.get("TDB_WHISPER", "base.en")
    if size not in _whisper:
        os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
        _whisper[size] = WhisperModel(size, device="cpu", compute_type="int8", download_root=str(MODELS_DIR / "whisper"))
    return _whisper[size]


def load_audio(path: str | Path):
    """Decode any audio or video file to 16 kHz mono float32 samples with ffmpeg (the format Whisper expects)."""
    import numpy as np

    raw = subprocess.run([ffmpeg(), "-nostdin", "-loglevel", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.float32)


def transcribe_segments(path: str | Path, size: str | None = None, prompt: str | None = None, gap: float = 0.6) -> list[dict]:
    """[{start, end, text}] for each spoken segment. ffmpeg decodes the file first, so video works too."""
    # Jargon goes in as hotwords, not as an initial prompt: on short clips Whisper tends to repeat a prompt back as speech.
    # condition_on_previous_text stays on: with it off, later segments lost their punctuation and turns ran together.
    segs, _ = whisper_model(size).transcribe(load_audio(path), beam_size=5, vad_filter=True, hotwords=prompt or None, word_timestamps=True,
                                             condition_on_previous_text=True)
    out, cur = [], None
    for s in segs:  # Whisper's segments can run across speakers; start a new line at each pause after a sentence or a long pause
        for w in s.words or []:
            if cur and (w.start - cur["end"] > gap * 1.3 or (w.start - cur["end"] > gap and cur["text"].rstrip()[-1:] in ".?!")):
                out.append(cur)
                cur = None
            cur = cur or {"start": w.start, "end": w.end, "text": ""}
            cur["text"] += w.word
            cur["end"] = w.end
    if cur:
        out.append(cur)
    return [x | {"text": x["text"].strip()} for x in out]


# Study jargon that can be passed as hotwords. Off by default: in testing, Whisper often spoke prompt words back on short clips
# ("Show TE. CDISC. SDTM, CDISC ..."), and the voice parser's sound-alike list handled the jargon better.
JARGON = None


def transcribe(path: str | Path, size: str | None = None, speakers: list[str] | None = None) -> str:
    """A time-stamped transcript, one line per segment: "[mm:ss] text". With `speakers`, one label per segment is added."""
    segs = transcribe_segments(path, size, JARGON)
    return "\n".join(f"[{stamp(s['start'])}] {speakers[i] + ': ' if speakers and i < len(speakers) else ''}{s['text']}" for i, s in enumerate(segs))


def transcribe_bytes(data: bytes, suffix: str = ".wav", size: str | None = None) -> str:
    """Plain text of a short recording, such as a spoken command from the browser microphone."""
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        f.write(data)
    try:
        return " ".join(s["text"] for s in transcribe_segments(f.name, size, None)).strip()
    finally:
        os.unlink(f.name)


# ---------------- text to speech ----------------
_voices = {}


def voice_path(name: str = "en_US-lessac-medium") -> Path:
    p = Path(name)
    if p.suffix == ".onnx" and p.exists():
        return p
    p = MODELS_DIR / f"{name}.onnx"
    if not p.exists():
        # First use on a fresh server (for example Streamlit Community Cloud): fetch the voice once.
        import subprocess
        import sys
        MODELS_DIR.mkdir(parents=True, exist_ok=True)
        subprocess.run([sys.executable, "-m", "piper.download_voices", name, "--data-dir", str(MODELS_DIR)], check=False)
    if not p.exists():
        raise RuntimeError(f"Piper voice {name} is missing. Run: python -m piper.download_voices {name} --data-dir models")
    return p


def _voice(name):
    try:
        from piper_tts import PiperVoice
    except ImportError:
        from piper import PiperVoice

    if name not in _voices:
        _voices[name] = PiperVoice.load(str(voice_path(name)))
    return _voices[name]


def speak(lines: list[str] | str, voice: str = "en_US-lessac-medium", pause: float = 0.35) -> bytes:
    """Speak one or more lines with a Piper voice. Returns WAV bytes."""
    lines = [lines] if isinstance(lines, str) else lines
    return speak_turns([(voice, t) for t in lines], pause)


def speak_turns(turns: list[tuple[str, str]], pause: float = 0.9) -> bytes:
    """[(voice, text), ...] spoken in order into one WAV, such as a meeting with a different voice per speaker."""
    buf, rate = io.BytesIO(), None
    frames = []
    for k, (name, text) in enumerate(turns):
        if k:  # silence between lines only: trailing silence makes Whisper "hear" words such as "Thank you."
            frames.append(b"\0\0" * int((rate or 22050) * pause))
        for chunk in _voice(name).synthesize(text):
            rate = rate or chunk.sample_rate
            frames.append(chunk.audio_int16_bytes)
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate or 22050)
        w.writeframes(b"".join(frames))
    return buf.getvalue()


def wav_seconds(data: bytes) -> float:
    with wave.open(io.BytesIO(data)) as w:
        return w.getnframes() / w.getframerate()
