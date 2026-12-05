"""Text-to-speech + word timings.

Returns (mp3_path, words) where words = [(text, start_sec, end_sec), ...] aligned to the SCRIPT text,
so captions always show the script's exact spelling (names, numbers) even if recognition differs.
"""
import asyncio
import difflib
import re
import subprocess
import time
from pathlib import Path

import requests

from .config import CFG


def _norm(w: str) -> str:
    return re.sub(r"[^a-z0-9]", "", w.lower())


# ---------------- providers ----------------
async def _edge(text: str, mp3: Path) -> list[tuple[str, float, float]]:
    import edge_tts

    vc = CFG["voice"]
    com = edge_tts.Communicate(text, vc["edge_voice"], rate=vc.get("edge_rate", "+0%"), boundary="WordBoundary")
    words = []
    with open(mp3, "wb") as f:
        async for chunk in com.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                s = chunk["offset"] / 1e7
                words.append((chunk["text"], s, s + chunk["duration"] / 1e7))
    return words


def _elevenlabs(text: str, mp3: Path) -> list[tuple[str, float, float]]:
    from .composio_client import run

    data = run("ELEVENLABS_TEXT_TO_SPEECH", {
        "voice_id": CFG["voice"]["elevenlabs_voice_id"], "model_id": "eleven_multilingual_v2",
        "output_format": "mp3_44100_128", "text": text,
        "voice_settings": CFG["voice"].get("elevenlabs_settings") or
                          {"stability": 0.45, "similarity_boost": 0.8, "style": 0, "use_speaker_boost": True},
    }, instant=True)
    f = data.get("file") or {}
    url = f.get("s3url") if isinstance(f, dict) else None
    if url:
        mp3.write_bytes(requests.get(url, timeout=60).content)
    elif isinstance(f, str) and Path(f).exists():          # SDK auto-download returns a local path
        mp3.write_bytes(Path(f).read_bytes())
    else:
        raise RuntimeError(f"Unexpected ElevenLabs response: {str(data)[:300]}")
    return _whisper_words(mp3)


def _elevenlabs_direct(text: str, mp3: Path) -> list[tuple[str, float, float]]:
    """Your own ElevenLabs account (secret ELEVENLABS_API_KEY). Returns word timings from the API itself."""
    import base64
    import os

    key = os.environ.get("ELEVENLABS_API_KEY")
    if not key:
        raise RuntimeError("ELEVENLABS_API_KEY not set")
    vc = CFG["voice"]
    r = requests.post(f"https://api.elevenlabs.io/v1/text-to-speech/{vc['elevenlabs_voice_id']}/with-timestamps",
                      headers={"xi-api-key": key, "Content-Type": "application/json"}, timeout=180,
                      json={"text": text, "model_id": vc.get("elevenlabs_model", "eleven_multilingual_v2"),
                            "voice_settings": vc.get("elevenlabs_settings")})
    if not r.ok:
        raise RuntimeError(f"ElevenLabs HTTP {r.status_code}: {r.text[:300]}")
    data = r.json()
    mp3.write_bytes(base64.b64decode(data["audio_base64"]))
    al = data.get("alignment") or data.get("normalized_alignment") or {}
    chars, st, en = al.get("characters", []), al.get("character_start_times_seconds", []), al.get("character_end_times_seconds", [])
    words, cur, s0, e0 = [], "", None, 0.0
    for c, s, e in zip(chars, st, en):
        if c.isspace():
            if cur:
                words.append((cur, s0, e0))
            cur, s0 = "", None
        else:
            if s0 is None:
                s0 = s
            cur += c
            e0 = e
    if cur:
        words.append((cur, s0, e0))
    return words


def _whisper_words(mp3: Path) -> list[tuple[str, float, float]]:
    import numpy as np
    from faster_whisper import WhisperModel

    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp3), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    audio = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    model = WhisperModel("base.en", device="cpu", compute_type="int8")
    segs, _ = model.transcribe(audio, word_timestamps=True)
    return [(w.word.strip(), float(w.start), float(w.end)) for s in segs for w in s.words]


# ---------------- alignment ----------------
def align(script: str, heard: list[tuple[str, float, float]]) -> list[tuple[str, float, float]]:
    """Map script tokens onto recognised word timings; interpolate any unmatched tokens."""
    tokens = script.split()
    # split recognised words that contain spaces/hyphen joins so lists are comparable
    a = [_norm(t) for t in tokens]
    b = [_norm(w) for w, _, _ in heard]
    times: list[tuple[float, float] | None] = [None] * len(tokens)
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            _, s, e = heard[blk.b + k]
            times[blk.a + k] = (s, e)
    # handle replaced ranges (e.g. "93,000" vs "93" ",000") proportionally
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "replace" and j2 > j1:
            s0, e0 = heard[j1][1], heard[j2 - 1][2]
            n = i2 - i1
            for k in range(n):
                times[i1 + k] = (s0 + (e0 - s0) * k / n, s0 + (e0 - s0) * (k + 1) / n)
    # interpolate remaining gaps
    end_all = heard[-1][2] if heard else len(tokens) * 0.35
    for i, tm in enumerate(times):
        if tm is None:
            prev_end = next((times[j][1] for j in range(i - 1, -1, -1) if times[j]), 0.0)
            nxt = next(((j, times[j][0]) for j in range(i + 1, len(times)) if times[j]), (len(times), end_all))
            gap = (nxt[1] - prev_end) / max(1, nxt[0] - i + 1)
            times[i] = (prev_end, prev_end + max(gap, 0.12))
    return [(tok, round(s, 3), round(e, 3)) for tok, (s, e) in zip(tokens, times)]


def synthesize(text: str, out_dir: Path, provider: str | None = None) -> tuple[Path, list[tuple[str, float, float]]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    mp3 = out_dir / "voice.mp3"
    heard = None
    provider = provider or CFG["voice"]["provider"]
    if provider == "elevenlabs_direct":
        try:
            heard = _elevenlabs_direct(text, mp3)
            print("[tts] ElevenLabs voice used")
        except Exception as e:  # out of free credits / key missing -> never block a post, use the free voice
            print(f"[tts] ElevenLabs failed ({e}); falling back to the free voice")
    if heard is None and provider == "elevenlabs":
        try:
            heard = _elevenlabs(text, mp3)
        except Exception as e:  # e.g. ElevenLabs not enabled/paid -> never block a post, use the free voice
            print(f"[tts] ElevenLabs failed ({e}); falling back to the free voice")
    if heard is None:
        heard, last = None, None
        for attempt in range(4):  # the free service occasionally drops connections; retry, then fall back
            try:
                heard = asyncio.run(_edge(text, mp3))
                break
            except Exception as e:
                last = e
                time.sleep(5 * (attempt + 1))
        if heard is None:
            print(f"[tts] edge failed ({last}); falling back to ElevenLabs")
            heard = _elevenlabs(text, mp3)
        elif not heard:                     # some voices don't emit boundaries -> fall back to whisper
            heard = _whisper_words(mp3)
    return mp3, align(text, heard)
