"""The feedback loop: score published videos and choose what to try next.

Arms (each learned independently with Thompson sampling over Beta posteriors):
  hook_type  - how the video opens
  length     - short (~35s) vs medium (~50s)
  slot       - posting time (IST)
  category   - topic category (used as weights when picking topics)
Reward = score in [0, 1] from views relative to the channel's own median + engagement rate.
"""
import json
import math
import random
import statistics
from datetime import timedelta

from .config import CFG, DATA, IST, now_utc, parse_iso
from .script import HOOK_TYPES, LENGTHS

LEARN_FILE = DATA / "learner.json"

ARMS = {
    "hook_type": list(HOOK_TYPES),
    "length": list(LENGTHS),
    "slot": CFG["publishing"]["slots_ist"],
    "category": CFG["categories"],
}


def load() -> dict:
    data = json.loads(LEARN_FILE.read_text()) if LEARN_FILE.exists() else {}
    for dim, arms in ARMS.items():
        data.setdefault(dim, {})
        for a in arms:
            data[dim].setdefault(a, {"alpha": 1.0, "beta": 1.0, "n": 0})
    return data


def save(data: dict) -> None:
    LEARN_FILE.write_text(json.dumps(data, indent=2))


def choose(data: dict, dim: str) -> str:
    arms = ARMS[dim]
    if random.random() < CFG["learner"]["exploration"]:
        return random.choice(arms)
    samples = {a: random.betavariate(data[dim][a]["alpha"], data[dim][a]["beta"]) for a in arms}
    return max(samples, key=samples.get)


def category_weights(data: dict) -> dict:
    return {a: round(v["alpha"] / (v["alpha"] + v["beta"]), 2) for a, v in data["category"].items()}


def update(data: dict, choices: dict, reward: float) -> None:
    for dim in ARMS:
        arm = choices.get(dim)
        if arm in data[dim]:
            data[dim][arm]["alpha"] += reward
            data[dim][arm]["beta"] += 1 - reward
            data[dim][arm]["n"] += 1


# ------------------------------------------------------------- scoring
def _views(m: dict) -> float:
    return float(m.get("yt_views", 0) or 0) + float(m.get("ig_views", 0) or 0)


def _engagement(m: dict) -> float:
    v = max(_views(m), 1.0)
    inter = (m.get("yt_likes", 0) or 0) + (m.get("ig_likes", 0) or 0) \
        + 2 * ((m.get("yt_comments", 0) or 0) + (m.get("ig_comments", 0) or 0)) \
        + 3 * ((m.get("ig_shares", 0) or 0) + (m.get("ig_saves", 0) or 0))
    return inter / v


def _sig(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def score_video(video: dict, history: list[dict]) -> float:
    past = [v for v in history if v.get("scored") and v["id"] != video["id"]]
    med_views = statistics.median([_views(v["metrics"]) for v in past]) if len(past) >= 3 else 300.0
    med_eng = statistics.median([_engagement(v["metrics"]) for v in past]) if len(past) >= 3 else 0.04
    m = video["metrics"]
    r_views = _sig(math.log((_views(m) + 1) / (med_views + 1)))
    r_eng = _sig((_engagement(m) - med_eng) / (med_eng + 1e-3))
    return round(0.7 * r_views + 0.3 * r_eng, 3)


def score_due(state: dict, data: dict) -> list[dict]:
    """Score every published video old enough; update the bandit. Returns newly scored videos."""
    newly = []
    hours = CFG["learner"]["score_after_hours"]
    for v in state["videos"]:
        if v["status"] != "published" or v.get("scored") or not v.get("published_at"):
            continue
        if now_utc() - parse_iso(v["published_at"]) < timedelta(hours=hours) or not v.get("metrics"):
            continue
        v["score"] = score_video(v, state["videos"])
        v["scored"] = True
        update(data, v["choices"], v["score"])
        newly.append(v)
    return newly


def examples(state: dict) -> list[dict]:
    scored = sorted([v for v in state["videos"] if v.get("scored")], key=lambda v: v["score"], reverse=True)
    if len(scored) < 4:
        return []
    picks = [(v, "TOP") for v in scored[:3]] + [(v, "BOTTOM") for v in scored[-2:]]
    return [{"score": v["score"], "label": lab, "hook_type": v["choices"].get("hook_type"),
             "title": v["script"]["title"], "script": v["script"]["script"]} for v, lab in picks]


# ------------------------------------------------------------- scheduling
def next_slot(preferred: str, taken: list[str]) -> str:
    """Next future occurrence (>= 20 min from now) of the preferred IST slot that isn't already taken."""
    slots = sorted(CFG["publishing"]["slots_ist"], key=lambda s: (s != preferred, s))
    now_ist = now_utc().astimezone(IST)
    for day in range(0, 7):
        for s in slots:
            hh, mm = map(int, s.split(":"))
            cand = (now_ist + timedelta(days=day)).replace(hour=hh, minute=mm, second=0, microsecond=0)
            if cand < now_ist + timedelta(minutes=20):
                continue
            iso = cand.isoformat(timespec="minutes")
            if iso not in taken:
                return iso
    return (now_ist + timedelta(hours=1)).isoformat(timespec="minutes")


def summary(data: dict) -> str:
    lines = []
    for dim in ARMS:
        ranked = sorted(data[dim].items(), key=lambda kv: kv[1]["alpha"] / (kv[1]["alpha"] + kv[1]["beta"]), reverse=True)
        best = ", ".join(f"{a} {v['alpha'] / (v['alpha'] + v['beta']):.2f} (n={v['n']})" for a, v in ranked[:3])
        lines.append(f"<b>{dim}</b>: {best}")
    return "\n".join(lines)
