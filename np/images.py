"""Scene background images for the cartoon ("pickle") style.

Free text-to-image via Pollinations (no key needed). Same prompt + seed gives the same picture, so the draft
preview and the final render match. If image generation fails, a soft colour gradient is used so a post is never blocked.
"""
import hashlib
import time

_last_call = [0.0]
GAP = 50  # free tier: 1 image every 45 s per IP
import urllib.parse
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter

STYLE = ("Pixar-style 3D animated cartoon render, bright saturated colours, soft studio lighting, "
         "vertical 9:16 composition, no text, no letters, no words, no logos, no watermark")
PALETTES = [((255, 140, 90), (120, 60, 200)), ((60, 180, 255), (30, 60, 160)), ((255, 205, 80), (230, 90, 60)),
            ((90, 220, 170), (30, 110, 150)), ((250, 120, 170), (100, 60, 190))]


def _seed(prompt: str) -> int:
    return int(hashlib.md5(prompt.encode()).hexdigest()[:8], 16) % 2147483647  # service max


def _gradient(k: int, size=(1080, 1920)) -> Image.Image:
    a, b = PALETTES[k % len(PALETTES)]
    im = Image.new("RGB", size)
    d = ImageDraw.Draw(im)
    for y in range(size[1]):
        f = y / size[1]
        d.line([(0, y), (size[0], y)], fill=tuple(int(a[i] * (1 - f) + b[i] * f) for i in range(3)))
    return im.filter(ImageFilter.GaussianBlur(2))


def fetch(prompt: str, out: Path, k: int = 0) -> Path:
    """Download an image for `prompt` into `out` (cached). Falls back to a gradient."""
    if out.exists() and out.stat().st_size > 10_000:
        return out
    import os
    full = f"{prompt[:220]}, {STYLE}"
    key = os.environ.get("POLLINATIONS_KEY", "")
    if key:  # optional paid key: faster, no queue
        url = ("https://gen.pollinations.ai/image/" + urllib.parse.quote(full, safe='') +
               f"?model=flux&width=768&height=1344&nologo=true&seed={_seed(prompt)}&key={key}")
    else:
        url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(full, safe='') +
               f"?width=768&height=1344&nologo=true&model=flux&seed={_seed(prompt)}")
    for attempt in range(7):
        wait = _last_call[0] + (5 if key else GAP) - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_call[0] = time.time()
        try:
            r = requests.get(url, timeout=180)
            _last_call[0] = time.time()
            if r.ok and r.headers.get("content-type", "").startswith("image") and len(r.content) > 10_000:
                out.write_bytes(r.content)
                Image.open(out).verify()
                return out
            print(f"[images] attempt {attempt + 1}: HTTP {r.status_code} {r.text[:120] if not r.ok else ''}")
            if r.status_code == 400:  # a bad request won't get better by retrying
                break
        except Exception as e:
            print(f"[images] attempt {attempt + 1} failed: {e}")
    print(f"[images] using gradient for: {prompt[:80]}")
    _gradient(k).save(out, quality=90)
    return out
