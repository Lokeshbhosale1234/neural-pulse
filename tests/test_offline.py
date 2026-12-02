"""Offline end-to-end test: every external service is mocked.

Run: python -m tests.test_offline
Exercises draft -> Telegram approval -> scheduled publish (real render) -> analytics -> learner scoring.
"""
import json
import shutil
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import np.config as config  # noqa: E402

tmp = Path(tempfile.mkdtemp())
config.DATA = tmp  # isolate state
import np.store as store  # noqa: E402
import np.learner as learner  # noqa: E402
store.STATE_FILE = tmp / "state.json"
learner.LEARN_FILE = tmp / "learner.json"

from np import analytics, pipeline, script as scriptmod, telegram as tg, trends, tts  # noqa: E402

SAMPLE = json.loads((ROOT / "tests" / "sample_script.json").read_text())
sent: list = []
_pending_updates: list = []

# ---- mocks
tg.send = lambda text, buttons=None, reply_to=None: (sent.append(("msg", text, buttons)), len(sent))[1]
tg.send_photo = lambda path, caption="": (sent.append(("photo", str(path), caption)), len(sent))[1]
tg.send_video = lambda path, caption: (sent.append(("video", str(path), caption)), len(sent))[1]
tg.edit_buttons = lambda mid, suffix=None: sent.append(("edit", mid, suffix))
tg.answer_callback = lambda cid, text="": None
tg.chat_id = lambda: "42"
tg.updates = lambda offset: [u for u in _pending_updates if u["update_id"] >= offset]
trends.pick_topics = lambda state, n, w: [{"headline": "India tech openings hit record", "category": "jobs_careers",
                                           "angle": "freshers need proof", "source_links": []}][:n]
scriptmod.write = lambda topic, choices, examples, edit_note=None, previous=None: scriptmod.validate(
    json.loads(json.dumps(SAMPLE)), choices)

demo_words = [tuple(x) for x in json.loads((ROOT / "tests" / "sample_words.json").read_text())]


def fake_synth(text, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    mp3 = out_dir / "voice.mp3"
    import subprocess
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=48",
                    "-c:a", "libmp3lame", str(mp3)], check=True)
    return mp3, tts.align(text, demo_words)


pipeline.synthesize = fake_synth
published = []
import np.publish as pub  # noqa: E402
pub.publish = lambda mp4, script: (published.append(str(mp4)), {"youtube_id": "yt123", "instagram_id": "ig456", "errors": []})[1]

from jobs import analytics as analytics_job, draft, process  # noqa: E402


def step(name):
    print(f"\n=== {name}")


step("draft")
draft.main(1)
state = store.load()
assert len(state["videos"]) == 1 and state["videos"][0]["status"] == "pending", state
vid = state["videos"][0]["id"]
assert any(k == "photo" for k, *_ in sent), "storyboard not sent"
print("draft ok:", vid, state["videos"][0]["choices"])

step("reply-to-edit -> rewrite")
msg_id = state["videos"][0]["telegram_message_id"]
_pending_updates.append({"update_id": 1, "message": {"chat": {"id": 42}, "text": "make the hook punchier",
                                                       "reply_to_message": {"message_id": msg_id}}})
process.main()
state = store.load()
assert state["videos"][0]["status"] == "replaced" and state["videos"][1]["status"] == "pending"
vid2 = state["videos"][1]["id"]
print("rewrite ok:", vid2)

step("approve")
_pending_updates.append({"update_id": 2, "callback_query": {"id": "c1", "data": f"approve:{vid2}",
                                                            "message": {"message_id": 99, "chat": {"id": 42}}}})
process.main()
state = store.load()
v = store.find(state, vid2)
assert v["status"] == "approved" and v["publish_after"], v
print("approved, scheduled at", v["publish_after"])

step("publish when due (real render)")
v["publish_after"] = (config.now_utc() - timedelta(minutes=1)).astimezone(config.IST).isoformat(timespec="minutes")
store.save(state)
process.main()
state = store.load()
v = store.find(state, vid2)
assert v["status"] == "published" and published, v
mp4 = Path(published[0])
print("published ok; video:", mp4, mp4.stat().st_size // 1024, "KB")
shutil.copy(mp4, ROOT / "out" / "test_render.mp4")

step("analytics + learner")
v["published_at"] = (config.now_utc() - timedelta(hours=80)).isoformat(timespec="seconds")
store.save(state)
analytics.refresh = lambda st: [(x, ["Please cover Java backend jobs", "Great explanation!"]) for x in st["videos"]
                                if x["status"] == "published" and not x["metrics"].update(
                                    {"yt_views": 1200, "yt_likes": 80, "yt_comments": 9, "ig_views": 900, "ig_likes": 60})]
analytics.mine_comments = lambda pairs: {"requests": ["Java backend jobs"], "corrections": [], "insights": ["likes data visuals"]}
analytics_job.main(weekly=True)
state = store.load()
v = store.find(state, vid2)
ld = learner.load()
assert v["scored"] and 0 <= v["score"] <= 1, v
assert state["requests"] and state["requests"][0]["text"] == "Java backend jobs"
print("score:", v["score"], "| hook arm:", ld["hook_type"][v["choices"]["hook_type"]])

step("commands")
_pending_updates.append({"update_id": 3, "message": {"chat": {"id": 42}, "text": "/status"}})
_pending_updates.append({"update_id": 4, "message": {"chat": {"id": 99}, "text": "/pause"}})  # stranger: ignored
process.main()
assert not store.load().get("paused"), "stranger was able to pause the bot"
print("commands ok")

print("\nALL OFFLINE TESTS PASSED")
print(f"Telegram messages sent: {len(sent)}")
