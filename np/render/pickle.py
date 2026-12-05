"""Cartoon-host renderer ("pickle" style).

Full-screen cartoon background per beat (slow zoom, white flash on cuts), the engineer avatar in the bottom-left
corner with mouth shapes driven by the voice, one big caption word at a time, a title card for the first seconds
and big "#5 ... #1" labels when a countdown item starts.
"""
import math
import re
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..config import CFG, OUT, ROOT
from ..images import fetch

W, H = CFG["render"]["width"], CFG["render"]["height"]
FPS = CFG["render"]["fps"]
AVATAR = ROOT / "assets" / "avatar"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
YEL = "#ffd400"
_fonts: dict[int, ImageFont.FreeTypeFont] = {}


def F(size: int) -> ImageFont.FreeTypeFont:
    size = max(10, int(size))
    if size not in _fonts:
        _fonts[size] = ImageFont.truetype(FONT, size)
    return _fonts[size]


def _n(w: str) -> str:
    return re.sub(r"[^a-z0-9]", "", w.lower())


def _st(d, xy, txt, f, fill="white", sw=8):
    d.text(xy, txt, font=f, fill=fill, stroke_width=sw, stroke_fill="black", anchor="mm")


def _envelope(mp3: Path | None, dur: float) -> np.ndarray:
    n = int(dur * FPS) + 1
    if not mp3 or not Path(mp3).exists():
        return np.zeros(n)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp3), "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                         capture_output=True, check=True).stdout
    a = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    env = np.array([np.sqrt((a[int(t * 16000):int(t * 16000) + 800] ** 2).mean())
                    if int(t * 16000) + 800 < len(a) else 0.0 for t in np.arange(n) / FPS])
    return np.clip(env / max(env.max(), 1e-6) * 1.6, 0, 1)


class PickleRenderer:
    def __init__(self, script: dict, words: list[tuple[str, float, float]], work_dir: Path | None = None):
        self.s = script
        self.words = words
        self.norm = [_n(w) for w, _, _ in words]
        self.dur = (words[-1][2] if words else 30.0) + 0.8
        self.beats = script["beats"]
        self.starts = self._starts()
        self.work = work_dir or OUT
        self.work.mkdir(parents=True, exist_ok=True)
        self.bgs = [Image.open(fetch(b["image_prompt"], self.work / f"bg_{i}.jpg", i)).convert("RGB")
                    for i, b in enumerate(self.beats)]
        mh = int(H * 0.50)
        self.masc = {}
        for k in ("closed", "half", "wide", "o", "shock"):
            im = Image.open(AVATAR / f"{k}.png").convert("RGBA")
            self.masc[k] = im.resize((int(im.width * mh / im.height), mh), Image.LANCZOS)
        self.shock = {_n(w) for w in script.get("shock_words", [])}
        self.hot = {_n(w) for w in script.get("hot_words", [])} | self.shock
        self.labels = {self.starts[i]: b["label"] for i, b in enumerate(self.beats) if b.get("label")}
        self.env = np.zeros(int(self.dur * FPS) + 1)
        self._last = ["closed", -9]

    # ---------- timing
    def _find(self, phrase: str, after: float) -> float | None:
        toks = [t for t in (_n(x) for x in str(phrase or "").split()) if t]
        if not toks:
            return None
        n = len(toks)
        for i in range(len(self.norm) - n + 1):
            if self.words[i][1] + 0.05 >= after and self.norm[i:i + n] == toks:
                return self.words[i][1]
        for i, w in enumerate(self.norm):
            if self.words[i][1] + 0.05 >= after and w == toks[0]:
                return self.words[i][1]
        return None

    def _starts(self) -> list[float]:
        out, last = [], 0.0
        for i, b in enumerate(self.beats):
            if i == 0:
                out.append(0.0)
                continue
            t = self._find(b.get("start"), last + 0.5)
            t = self.dur * i / len(self.beats) if t is None else t
            t = max(t, last + 1.0)
            out.append(t)
            last = t
        return out

    # ---------- drawing
    def _cover(self, im: Image.Image, t0: float, t: float) -> Image.Image:
        z = 1.08 + 0.07 * ((t - t0) / 6)
        w, h = im.size
        s = max(W / w, H / h) * z
        im2 = im.resize((int(w * s), int(h * s)), Image.BILINEAR)
        dx = (im2.width - W) // 2 + int(14 * math.sin(t * .5))
        dy = (im2.height - H) // 2
        return im2.crop((dx, dy, dx + W, dy + H))

    def _mouth(self, i: int, t: float) -> str:
        if any(w[1] - 0.05 <= t < w[2] + 0.35 and _n(w[0]) in self.shock for w in self.words):
            return "shock"
        cur = [w for w in self.words if w[1] <= t < w[2]]
        e = self.env[min(i, len(self.env) - 1)]
        if not cur or e < 0.12:
            k = "closed"
        elif e < 0.45:
            k = "half"
        else:
            wl = cur[-1][0].lower()
            k = "o" if (any(c in wl for c in "owu") and (i // 3) % 2 == 0) else "wide"
        if k != self._last[0] and i - self._last[1] < 2:
            return self._last[0]
        self._last = [k, i]
        return k

    def frame(self, i: int) -> Image.Image:
        t = i / FPS
        si = max(j for j, s in enumerate(self.starts) if s <= t)
        fr = self._cover(self.bgs[si], self.starts[si], t)
        if si > 0 and t - self.starts[si] < 0.07:
            fr = Image.blend(fr, Image.new("RGB", fr.size, "white"), 0.5)
        fr = fr.convert("RGBA")
        m = self.masc[self._mouth(i, t)]
        fr.alpha_composite(m, (-40, H - m.height + 10))
        d = ImageDraw.Draw(fr)
        card = self.s.get("card") or {}
        if t < 2.8 and card:
            d.rounded_rectangle((90, 220, 990, 570), 36, fill="white")
            for y, key, size, col in ((310, "top", 66, "black"), (395, "mid", 44, "black"), (490, "big", 100, "#e11")):
                txt = str(card.get(key, "")).upper()
                if txt:
                    f = F(size)
                    while d.textlength(txt, font=f) > 860 and f.size > 20:
                        f = F(f.size - 4)
                    d.text((540, y), txt, font=f, fill=col, anchor="mm")
        for s0, lab in self.labels.items():
            if s0 <= t < s0 + 2.2:
                p = min(1, (t - s0) / 0.15)
                _st(d, (540, 450), lab, F(220 * (0.6 + 0.4 * p)), YEL, 12)
        cur = [w for w in self.words if w[1] - 0.03 <= t < w[2] + 0.12]
        if cur:
            w = cur[-1]
            txt = re.sub(r"[^\w'!?%₹$.,-]", "", w[0]).strip(".,").upper()
            p = min(1, (t - w[1]) / 0.08)
            size = min(100, 620 / max(1, len(txt)) * 1.7) * (0.85 + 0.15 * p)
            _st(d, (730, 1180), txt, F(size), YEL if _n(w[0]) in self.hot else "white", 10)
        d.text((W - 30, 60), CFG["channel"]["name"].upper(), font=F(34), fill="white", anchor="ra",
               stroke_width=3, stroke_fill="black")
        return fr.convert("RGB")

    # ---------- output
    def render(self, voice_mp3: Path, out_mp4: Path) -> Path:
        self.env = _envelope(voice_mp3, self.dur)
        self._last = ["closed", -9]
        p = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                              "-r", str(FPS), "-i", "-", "-i", str(voice_mp3), "-c:v", "libx264", "-preset", "veryfast",
                              "-crf", "21", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
                              "-af", "apad,loudnorm=I=-14:TP=-1", "-ar", "48000", "-t", f"{self.dur:.2f}",
                              "-movflags", "+faststart", str(out_mp4)], stdin=subprocess.PIPE)
        for n in range(int(self.dur * FPS)):
            p.stdin.write(self.frame(n).tobytes())
        p.stdin.close()
        if p.wait() != 0:
            raise RuntimeError("ffmpeg encode failed")
        return out_mp4

    def preview(self, times: list[float], out_jpg: Path) -> Path:
        sheet = Image.new("RGB", (len(times) * 360, 640))
        for k, tt in enumerate(times):
            sheet.paste(self.frame(int(tt * FPS)).resize((360, 640)), (k * 360, 0))
        sheet.save(out_jpg, quality=85)
        return out_jpg
