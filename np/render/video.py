"""Generic 9:16 motion-graphics renderer.

Takes a script dict (with "scenes") and aligned word timings, and renders an MP4 with
animated data scenes, word-by-word captions, a progress bar and the voiceover.
"""
import math
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..config import CFG, FONTS

W, H = CFG["render"]["width"], CFG["render"]["height"]
FPS = CFG["render"]["fps"]
BRAND = CFG["channel"]["name"].upper()

YEL = (255, 210, 63); WHITE = (245, 247, 250); GREY = (130, 140, 165)
RED = (255, 92, 92); GREEN = (80, 220, 140); INK = (10, 14, 26); BASE = (12, 16, 30)
MUTED = (70, 80, 108)

_fonts: dict = {}
_FONT_DIRS = [FONTS, Path("/usr/share/fonts/truetype/dejavu")]  # repo copy, else system (apt: fonts-dejavu-core)


def F(size: int, bold: bool = True):
    key = (int(size), bold)
    if key not in _fonts:
        name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
        path = next((d / name for d in _FONT_DIRS if (d / name).exists()), None)
        if path is None:
            raise FileNotFoundError(f"{name} not found; install fonts-dejavu-core")
        _fonts[key] = ImageFont.truetype(str(path), int(size))
    return _fonts[key]


def ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def fade(c, a):
    return tuple(int(BASE[i] + (c[i] - BASE[i]) * a) for i in range(3))


def ctext(d, y, txt, font, fill, cx=W // 2):
    w = d.textlength(txt, font=font)
    d.text((cx - w / 2, y), txt, font=font, fill=fill)


def fit(d, txt, max_w, size, bold=True, min_size=26):
    s = size
    while s > min_size and d.textlength(txt, font=F(s, bold)) > max_w:
        s -= 2
    return F(s, bold)


def rr(d, box, r, fill=None, outline=None, width=0):
    d.rounded_rectangle(box, r, fill=fill, outline=outline, width=width)


def _background() -> Image.Image:
    bg = Image.new("RGB", (W, H), BASE)
    d = ImageDraw.Draw(bg)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=(int(9 + 10 * t), int(12 + 8 * t), int(26 + 14 * t)))
    glow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glow).ellipse([90, 250, 990, 1150], fill=70)
    glow = glow.filter(ImageFilter.GaussianBlur(170))
    bg = Image.composite(Image.new("RGB", (W, H), (45, 75, 170)), bg, glow)
    d = ImageDraw.Draw(bg)
    for y in range(240, 1240, 60):
        for x in range(30, W, 60):
            d.ellipse([x - 2, y - 2, x + 2, y + 2], fill=(28, 36, 60))
    return bg


# ---------------------------------------------------------------- timing
def _n(w: str) -> str:
    return re.sub(r"[^a-z0-9]", "", w.lower())


class Timeline:
    def __init__(self, words: list[tuple[str, float, float]], scenes: list[dict]):
        self.words = words
        self.norm = [_n(w) for w, _, _ in words]
        self.dur = (words[-1][2] if words else 10.0) + 0.6
        self.scenes = scenes
        self.starts = self._scene_starts()

    def find(self, phrase: str | None, after: float = 0.0) -> float | None:
        if not phrase:
            return None
        toks = [t for t in (_n(x) for x in str(phrase).split()) if t]
        if not toks:
            return None
        n = len(toks)
        for i in range(len(self.norm) - n + 1):
            if self.words[i][1] + 0.05 < after:
                continue
            if self.norm[i:i + n] == toks:
                return self.words[i][1]
        # fuzzy: match first token only
        for i, w in enumerate(self.norm):
            if self.words[i][1] + 0.05 >= after and w == toks[0]:
                return self.words[i][1]
        return None

    def _scene_starts(self) -> list[float]:
        n = len(self.scenes)
        starts, last = [], 0.0
        for i, sc in enumerate(self.scenes):
            if i == 0:
                starts.append(0.0)
                continue
            t = self.find(sc.get("start"), after=last + 0.5)
            if t is None:
                t = self.dur * i / n
            t = max(t, last + 1.0)
            starts.append(t)
            last = t
        return starts

    def scene_at(self, t: float) -> int:
        idx = 0
        for i, s in enumerate(self.starts):
            if t >= s:
                idx = i
        return idx


# ---------------------------------------------------------------- scenes
def _count_text(template: str, v: float) -> str:
    up = template.upper()
    if "CRORE" in up:
        return f"{v / 1e7:.1f} CRORE"
    if "LAKH" in up:
        return f"{v / 1e5:.1f} LAKH"
    if "%" in up:
        return f"{v:.0f}%"
    if "$" in template:
        return f"${v:,.0f}"
    return f"{int(v):,}"


def scene_stat(d, t, sc, T, at):
    lt = t - T; a = ease(lt / 0.8)
    if sc.get("kicker"):
        k = sc["kicker"].upper()
        f = fit(d, k, 700, 42)
        w = d.textlength(k, font=f) + 80
        rr(d, [W / 2 - w / 2, 300, W / 2 + w / 2, 370], 35, fill=fade((60, 45, 10), a))
        ctext(d, 312, k, f, fade(YEL, a))
    val = str(sc.get("value_text", ""))
    if sc.get("count_to") and lt < 1.8:
        try:
            val = _count_text(val, float(sc["count_to"]) * ease(lt / 1.8))
        except (TypeError, ValueError):
            pass
    ctext(d, 420, val, fit(d, str(sc.get("value_text", val)), 1000, 150), fade(WHITE, a))
    if sc.get("label"):
        ctext(d, 600, sc["label"], fit(d, sc["label"], 960, 48, bold=False), fade(GREY, a))
    co = sc.get("callout")
    if co and co.get("lines"):
        ts = at(co.get("at"), T + 2.0)
        if t > ts - 0.1:
            b = ease((t - ts + 0.1) / 0.45); y = 780 + int(50 * (1 - b))
            lines = co["lines"][:2]
            rr(d, [110, y, 970, y + 120 + 80 * len(lines)], 40, fill=fade((70, 22, 32), b), outline=fade(RED, b), width=5)
            for i, ln in enumerate(lines):
                col = WHITE if (i == 0 and len(lines) > 1) else RED
                ctext(d, y + 42 + i * 80, ln, fit(d, ln, 800, 64), fade(col, b))


def scene_bars(d, t, sc, T, at):
    lt = t - T; a = ease(lt / 0.6)
    title = sc.get("title", "")
    ctext(d, 300, title, fit(d, title, 980, 54), fade(WHITE, a))
    bars = sc.get("bars", [])[:4]
    if not bars:
        return
    vmax = max(float(b.get("value", 1) or 1) for b in bars)
    base, maxh = 1040, 480
    n = len(bars); bw = {2: 250, 3: 210, 4: 170}.get(n, 250); gap = (W - 2 * 120 - n * bw) / max(1, n - 1)
    for i, b in enumerate(bars):
        st = at(b.get("at"), T + 0.4 + i * 1.2)
        g = ease((t - st) / 1.0)
        val = float(b.get("value", 0) or 0)
        h = int(maxh * val / vmax * g)
        x = int(120 + i * (bw + gap))
        rr(d, [x, base - maxh, x + bw, base], 22, outline=fade((40, 50, 80), a), width=3)
        col = YEL if val == vmax else GREY
        if g > 0 and h > 4:
            rr(d, [x, base - h, x + bw, base], 22, fill=col)
        if g > 0:
            disp = b.get("display") or f"{val:,.0f}"
            ctext(d, base - h - 78, disp, fit(d, disp, bw + 60, 50), fade(WHITE, g), cx=x + bw // 2)
        lab = str(b.get("label", "")).upper()
        ctext(d, base + 25, lab, fit(d, lab, bw + 40, 38), fade(GREY, a), cx=x + bw // 2)
    bd = sc.get("badge")
    if bd and bd.get("text"):
        ts = at(bd.get("at"), T + 3.5)
        if t > ts:
            b = ease((t - ts) / 0.4)
            f = fit(d, bd["text"], 700, 42)
            w = d.textlength(bd["text"], font=f) + 80
            rr(d, [W / 2 - w / 2, 385, W / 2 + w / 2, 455], 35, fill=fade((20, 60, 45), b))
            ctext(d, 395, bd["text"], f, fade(GREEN, b))
    if sc.get("source"):
        ctext(d, 1130, sc["source"], fit(d, sc["source"], 980, 30, bold=False), fade(GREY, a * 0.8))


def scene_ratio(d, t, sc, T, at):
    lt = t - T; a = ease(lt / 0.6)
    if sc.get("title"):
        ctext(d, 300, sc["title"], fit(d, sc["title"], 980, 44), fade(GREY, a))
    if sc.get("subtitle"):
        ctext(d, 360, sc["subtitle"], fit(d, sc["subtitle"], 980, 62), fade(WHITE, a))
    total = max(2, min(15, int(sc.get("total", 8))))
    hl = max(1, min(total - 1, int(sc.get("highlight", 1))))
    hit = at(sc.get("at"), T + 2.5)
    icon = sc.get("icon", "person")
    labels = sc.get("labels") or ["", ""]
    if icon == "block":
        cols = 5; size = 130; step = 160
        rows = math.ceil(total / cols)
        x0 = (W - (min(cols, total) * step - (step - size))) // 2
        for i in range(total):
            r, c = divmod(i, cols); x = x0 + c * step; y = 470 + r * 165
            is_hl = i >= total - hl
            st = T + 0.4 + i * 0.08 if not is_hl else hit
            g = ease((t - st) / 0.3)
            col = YEL if is_hl else (120, 130, 158)
            if g > 0:
                rr(d, [x, y, x + size, y + size], 26, fill=fade(col, g))
                lab = labels[1] if is_hl and len(labels) > 1 else labels[0]
                if lab:
                    ctext(d, y + 44, lab[:3], F(38), fade(INK, g) if g > .5 else fade(col, g), cx=x + size // 2)
        cap_y = 470 + rows * 165 + 40
    else:
        cols = 4 if total > 4 else total
        rows = math.ceil(total / cols)
        step = 195
        x0 = (W - (cols * step - 35)) // 2
        for i in range(total):
            r, c = divmod(i, cols); x = x0 + c * step; y = 500 + r * 240
            g = ease((lt - 0.4 - i * 0.12) / 0.4)
            col = YEL if (i < hl and t > hit) else MUTED
            if g > 0:
                d.ellipse([x + 45, y, x + 115, y + 70], fill=fade(col, g))
                rr(d, [x + 20, y + 82, x + 140, y + 190], 45, fill=fade(col, g))
        cap_y = 500 + rows * 240 + 30
    cap = sc.get("caption") or []
    if cap and t > hit:
        b = ease((t - hit) / 0.45)
        ctext(d, min(cap_y, 1010), cap[0], fit(d, cap[0], 980, 58), fade(YEL, b))
        if len(cap) > 1:
            ctext(d, min(cap_y, 1010) + 80, cap[1], fit(d, cap[1], 980, 46, bold=False), fade(WHITE, b))
    if sc.get("source"):
        ctext(d, 1150, sc["source"], fit(d, sc["source"], 980, 30, bold=False), fade(GREY, a * 0.8))


def scene_compare(d, t, sc, T, at):
    good, bad, foot = sc.get("good") or {}, sc.get("bad") or {}, sc.get("footer") or {}
    ta = T
    a = ease((t - ta) / 0.45); y1 = 400 + int(40 * (1 - a))
    gt = f"{good.get('text', '').upper()}  ✓"
    rr(d, [130, y1, 950, y1 + 230], 44, fill=fade((18, 62, 46), a), outline=fade(GREEN, a), width=5)
    ctext(d, y1 + 62, gt, fit(d, gt, 760, 96), fade(GREEN, a))
    tb = at(bad.get("at"), T + 1.8)
    if t > tb:
        b = ease((t - tb) / 0.45); y2 = 700 + int(40 * (1 - b))
        bt = f"{bad.get('text', '').upper()}  ✗"
        rr(d, [130, y2, 950, y2 + 230], 44, fill=fade((72, 22, 32), b), outline=fade(RED, b), width=5)
        ctext(d, y2 + 62, bt, fit(d, bt, 760, 96), fade(RED, b))
    if foot.get("text"):
        tf = at(foot.get("at"), T + 4.0)
        if t > tf:
            ctext(d, 1000, foot["text"], fit(d, foot["text"], 980, 50), fade(WHITE, ease((t - tf) / 0.4)))


def scene_checklist(d, t, sc, T, at):
    lt = t - T; a = ease(lt / 0.45)
    if sc.get("title"):
        ctext(d, 300, sc["title"], fit(d, sc["title"], 980, 50), fade(WHITE, a))
    items = (sc.get("items") or [])[:3]
    b = ease((lt - 0.2) / 0.5); y = 470 + int(40 * (1 - b))
    hgt = 150 + 90 * max(1, len(items))
    rr(d, [140, y, 940, y + hgt], 40, fill=fade((30, 42, 78), b), outline=fade(YEL, b), width=5)
    hero = sc.get("hero", "")
    ctext(d, y + 42, hero, fit(d, hero, 720, 66), fade(YEL, b))
    for j, it in enumerate(items):
        st = at(it.get("at"), T + 1.2 + j * 1.4)
        if t > st:
            txt = "✓  " + it.get("text", "")
            ctext(d, y + 160 + j * 90, txt, fit(d, txt, 720, 46, bold=False), fade(WHITE, ease((t - st) / 0.4)))
    foot = sc.get("footer") or {}
    if foot.get("text"):
        tf = at(foot.get("at"), T + 4.5)
        if t > tf:
            ctext(d, y + hgt + 70, foot["text"], fit(d, foot["text"], 980, 56), fade(WHITE, ease((t - tf) / 0.4)))


def scene_statement(d, t, sc, T, at):
    lt = t - T
    lines = (sc.get("lines") or [])[:4]
    hl = sc.get("highlight", "")
    y0 = 640 - len(lines) * 60
    for i, ln in enumerate(lines):
        g = ease((lt - i * 0.35) / 0.4)
        col = YEL if (hl and hl.strip().lower() in ln.lower()) else WHITE
        yy = y0 + i * 125 + int(30 * (1 - g))
        ctext(d, yy, ln, fit(d, ln, 960, 96), fade(col, g))
    if sc.get("sub"):
        ts = at(sc.get("at"), T + 1.5)
        if t > ts:
            ctext(d, y0 + len(lines) * 125 + 40, sc["sub"], fit(d, sc["sub"], 960, 46, bold=False), fade(GREY, ease((t - ts) / 0.4)))


def scene_cta(d, t, sc, T, at):
    lt = t - T; a = ease(lt / 0.45); s = 1 + 0.035 * math.sin(lt * 6)
    txt = sc.get("text", "FOLLOW").upper()
    bw, bh = int(620 * s), int(190 * s)
    rr(d, [W // 2 - bw // 2, 560 - bh // 2, W // 2 + bw // 2, 560 + bh // 2], bh // 2, fill=fade(YEL, a))
    ctext(d, 560 - 52, txt, fit(d, txt, bw - 80, int(92 * s)), fade(INK, a))
    for i, ln in enumerate((sc.get("lines") or [])[:2]):
        ctext(d, 740 + i * 70, ln, fit(d, ln, 960, 54), fade(WHITE, a))


SCENES = {"stat": scene_stat, "bars": scene_bars, "ratio": scene_ratio, "compare": scene_compare,
          "checklist": scene_checklist, "statement": scene_statement, "cta": scene_cta}


# ---------------------------------------------------------------- captions
def caption_groups(words):
    groups, cur = [], []
    for wd in words:
        cur.append(wd)
        if len(cur) == 3 or wd[0][-1:] in ".,?!:;":
            groups.append(cur); cur = []
    if cur:
        groups.append(cur)
    out = []
    for i, g in enumerate(groups):
        end = groups[i + 1][0][1] if i + 1 < len(groups) else g[-1][2] + 0.6
        out.append((g, g[0][1], end))
    return out


def draw_captions(d, t, groups):
    for g, s, e in groups:
        if not (s <= t < e):
            continue
        pop = 1 + 0.10 * (1 - ease((t - s) / 0.12))
        size = int(78 * pop)
        toks = [x[0].upper() for x in g]

        def measure(f):
            ws = [d.textlength(x, font=f) for x in toks]
            sp = d.textlength(" ", font=f)
            return ws, sp, sum(ws) + sp * (len(ws) - 1)

        f = F(size); ws, sp, tot = measure(f)
        if tot > W - 100:
            f = F(int(size * (W - 100) / tot)); ws, sp, tot = measure(f)
        x = (W - tot) / 2
        nexts = [x_[1] for x_ in g[1:]] + [e]
        for (_, a, _), tok, wd, nx in zip(g, toks, ws, nexts):
            active = a <= t + 0.03 < nx + 0.03
            d.text((x, 1420), tok, font=f, fill=YEL if active else WHITE, stroke_width=9, stroke_fill=(0, 0, 0))
            x += wd + sp
        break


# ---------------------------------------------------------------- render
class Renderer:
    def __init__(self, script: dict, words: list[tuple[str, float, float]]):
        self.script = script
        self.scenes = script["scenes"]
        self.tl = Timeline(words, self.scenes)
        self.dur = self.tl.dur
        self.groups = caption_groups(words)
        self.bg = _background()

    def frame(self, t: float) -> Image.Image:
        im = self.bg.copy(); d = ImageDraw.Draw(im)
        f = fit(d, BRAND, 500, 34)
        w = d.textlength(BRAND, font=f) + 90
        rr(d, [W / 2 - w / 2, 120, W / 2 + w / 2, 192], 36, fill=(28, 36, 62))
        ctext(d, 136, BRAND, f, YEL)
        i = self.tl.scene_at(t)
        sc, T = self.scenes[i], self.tl.starts[i]

        def at(phrase, fallback):
            v = self.tl.find(phrase, after=T - 0.3)
            nxt = self.tl.starts[i + 1] if i + 1 < len(self.tl.starts) else self.dur
            return v if (v is not None and v < nxt) else min(fallback, nxt - 0.5)

        try:
            SCENES[sc["type"]](d, t, sc, T, at)
        except Exception as e:  # never let one bad scene kill the render
            print(f"[render] scene {i} ({sc.get('type')}) error: {e}")
        draw_captions(d, t, self.groups)
        rr(d, [60, 1800, W - 60, 1812], 6, fill=(40, 48, 72))
        rr(d, [60, 1800, 60 + max(12, int((W - 120) * t / self.dur)), 1812], 6, fill=YEL)
        return im

    def render(self, voice_mp3: Path, out_mp4: Path) -> Path:
        silent = out_mp4.with_name("silent.mp4")
        p = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                              "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                              "-pix_fmt", "yuv420p", str(silent)], stdin=subprocess.PIPE)
        for n in range(int(self.dur * FPS)):
            p.stdin.write(self.frame(n / FPS).tobytes())
        p.stdin.close()
        if p.wait() != 0:
            raise RuntimeError("ffmpeg video encode failed")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(silent), "-i", str(voice_mp3), "-c:v", "copy",
                        "-c:a", "aac", "-b:a", "160k", "-af", "loudnorm=I=-14:TP=-1", "-ar", "48000",
                        "-shortest", "-movflags", "+faststart", str(out_mp4)], check=True)
        silent.unlink(missing_ok=True)
        return out_mp4

    def preview(self, times: list[float], out_jpg: Path) -> Path:
        sheet = Image.new("RGB", (len(times) * 360, 640))
        for k, tt in enumerate(times):
            sheet.paste(self.frame(tt).resize((360, 640)), (k * 360, 0))
        sheet.save(out_jpg, quality=85)
        return out_jpg
