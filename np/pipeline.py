"""Shared steps used by the jobs."""
import traceback
from pathlib import Path

from . import learner, script as scriptmod, store, telegram as tg
from .config import CFG, IST, OUT, now_iso, now_utc, parse_iso
from .render.video import Renderer
from .tts import align, synthesize

BUTTONS = lambda vid: [[("✅ Approve", f"approve:{vid}"), ("\U0001F501 Rewrite", f"rewrite:{vid}"),
                        ("❌ Reject", f"reject:{vid}")]]


def make_draft(state: dict, ldata: dict, topic: dict, *, edit_note: str | None = None,
               previous: dict | None = None) -> dict:
    choices = {
        "hook_type": learner.choose(ldata, "hook_type"),
        "length": learner.choose(ldata, "length"),
        "slot": learner.choose(ldata, "slot"),
        "category": topic.get("category") if topic.get("category") in CFG["categories"] else learner.choose(ldata, "category"),
    }
    if previous:  # keep the same experiment arms when rewriting
        choices = {**choices, **{k: v for k, v in previous["choices"].items() if k in choices}}
    writer = scriptmod.write_pickle if CFG.get("style") == "pickle" else scriptmod.write
    sc = writer(topic, choices, learner.examples(state), edit_note=edit_note,
                         previous=previous["script"] if previous else None)
    video = store.new_video(topic, sc, choices)
    state["videos"].append(video)
    return video


def storyboard(video: dict) -> Path:
    """Quick visual preview using estimated timings (real timings come from the voiceover at render time)."""
    words = align(video["script"]["script"], [])
    r = Renderer(video["script"], words)
    ends = r.tl.starts[1:] + [r.dur]
    times = [max(s + 0.8, e - 0.3) for s, e in zip(r.tl.starts, ends)]  # each scene fully revealed
    d = OUT / video["id"]
    d.mkdir(parents=True, exist_ok=True)
    return r.preview(times[:8], d / "storyboard.jpg")


def preview_video(video: dict) -> Path:
    """Full draft video in the cartoon style, voiced with the free voice (saves ElevenLabs credits for posts)."""
    from .render.pickle import PickleRenderer
    d = OUT / video["id"] / "preview"
    mp3, words = synthesize(video["script"]["script"], d, provider="edge")
    return PickleRenderer(video["script"], words, work_dir=OUT / video["id"]).render(mp3, d / "preview.mp4")


def send_for_approval(video: dict) -> None:
    s, c = video["script"], video["choices"]
    if s.get("style") == "pickle":
        try:
            tg.send_video(preview_video(video), caption=f"\U0001F3AC Draft <code>{video['id']}</code> (preview voice; "
                                                       f"the posted video uses Brian)")
        except Exception as e:
            traceback.print_exc()
            tg.send(f"⚠️ Preview render failed for <code>{video['id']}</code>: {tg.esc(str(e))[:500]}")
        words = len(s["script"].split())
        src = "\n".join(f"• <a href=\"{tg.esc(x.get('url'))}\">{tg.esc(x.get('title', 'source'))}</a>"
                        for x in s.get("sources", [])[:4]) or "• (none listed)"
        text = (f"\U0001F3AC <b>New draft</b> <code>{video['id']}</code>\n<b>{tg.esc(s['title'])}</b>\n"
                f"<i>{tg.esc(c['category'])} · {words} words (~{round(words / 2.6)}s)</i>\n\n"
                f"{tg.esc(s['script'])}\n\n<b>Sources</b>\n{src}\n\n"
                f"Reply to this message with changes to get a rewrite.")
        video["telegram_message_id"] = tg.send(text, BUTTONS(video["id"]))
        return
    words = len(s["script"].split())
    src = "\n".join(f"• <a href=\"{tg.esc(x.get('url'))}\">{tg.esc(x.get('title', 'source'))}</a>"
                    for x in s.get("sources", [])[:4]) or "• (none listed)"
    text = (f"\U0001F3AC <b>New draft</b> <code>{video['id']}</code>\n"
            f"<b>{tg.esc(s['title'])}</b>\n"
            f"<i>{tg.esc(c['category'])} · hook: {tg.esc(c['hook_type'])} · {words} words (~{round(words / 2.6)}s)</i>\n\n"
            f"{tg.esc(s['script'])}\n\n<b>Sources</b>\n{src}\n\n"
            f"Reply to this message with changes (e.g. “make the hook stronger”) to get a rewrite.")
    try:
        tg.send_photo(storyboard(video), caption=f"Storyboard for <code>{video['id']}</code>")
    except Exception as e:
        print(f"[pipeline] storyboard failed: {e}")
    video["telegram_message_id"] = tg.send(text, BUTTONS(video["id"]))


def schedule(state: dict, video: dict) -> str:
    taken = [v["publish_after"] for v in state["videos"] if v["status"] == "approved" and v.get("publish_after")]
    when = learner.next_slot(video["choices"].get("slot", CFG["publishing"]["slots_ist"][0]), taken)
    video["publish_after"] = when
    video["choices"]["slot"] = when[11:16]  # learn from the slot actually used
    video["status"] = "approved"
    return when


def produce(video: dict) -> Path:
    d = OUT / video["id"]
    mp3, words = synthesize(video["script"]["script"], d)
    video["words"] = words
    if video["script"].get("style") == "pickle":
        from .render.pickle import PickleRenderer
        return PickleRenderer(video["script"], words, work_dir=d).render(mp3, d / "final.mp4")
    return Renderer(video["script"], words).render(mp3, d / "final.mp4")


def publish_due(state: dict) -> None:
    from .publish import publish  # imported lazily so drafting works without Composio configured

    # YouTube's upload limit is shared with Wealth Bytes, so the channels take turns:
    # odd days (by date, India time) are Neural Pulse days, even days are Wealth Bytes days.
    if now_utc().astimezone(IST).date().toordinal() % 2 == 0:
        print("Wealth Bytes' day; not publishing Neural Pulse today")
        return

    due = sorted([v for v in state["videos"] if v["status"] == "approved" and v.get("publish_after")
                  and parse_iso(v["publish_after"]) <= now_utc().astimezone(IST)], key=lambda v: v["publish_after"])
    for v in due[:2]:  # at most 2 per run to stay inside the job's time limit
        try:
            mp4 = produce(v)
            res = publish(mp4, v["script"])
            v["youtube_id"], v["instagram_id"] = res["youtube_id"], res["instagram_id"]
            if v["youtube_id"] or v["instagram_id"]:
                v["status"] = "published"
                v["published_at"] = now_iso()
            else:
                v["status"] = "failed"
            v["notes"] += res["errors"]
            links = []
            if v["youtube_id"]:
                links.append(f"YouTube: https://youtube.com/shorts/{v['youtube_id']}")
            if v["instagram_id"]:
                links.append(f"Instagram: posted (media {v['instagram_id']})")
            msg = (f"\U0001F4E4 <b>{'Published' if v['status'] == 'published' else 'FAILED to publish'}</b> "
                   f"<code>{v['id']}</code>\n{tg.esc(v['script']['title'])}\n" + "\n".join(links))
            if res["errors"]:
                msg += "\n\n⚠️ " + tg.esc(" | ".join(res["errors"]))[:1500]
            try:
                tg.send_video(mp4, msg)
            except Exception:
                tg.send(msg)
            if v["status"] == "failed":
                tg.send(f"Retry <code>{v['id']}</code>?", [[("\U0001F501 Retry publish", f"retry:{v['id']}")]])
            elif not v["youtube_id"] and "youtube" in CFG["publishing"]["platforms"]:
                youtube_manual(v)
        except Exception as e:
            v["status"] = "failed"
            v["notes"].append(f"produce/publish error: {e}")
            traceback.print_exc()
            tg.send(f"⚠️ Render/publish failed for <code>{v['id']}</code>: {tg.esc(str(e))[:1500]}",
                    [[("\U0001F501 Retry publish", f"retry:{v['id']}")]])
        store.save(state)


def youtube_manual(v: dict) -> None:
    """Fallback when the automatic YouTube upload fails (e.g. API quota): send copy-ready text for a manual post.
    The video itself was already sent to Telegram just above, so it can be saved and uploaded from the phone."""
    s = v["script"]
    v["youtube_manual"] = True
    sources = "\n".join(f"- {x.get('title', '')}: {x.get('url', '')}" for x in s.get("sources", [])[:4])
    desc = (f"{s.get('description', '')}\n\nSources:\n{sources}\n\n{CFG['channel']['disclosure']}\n\n"
            + " ".join(s.get("hashtags", [])) + " #Shorts")
    tg.send("\U0001F4F2 <b>Post this one to YouTube yourself</b> (the automatic upload didn't go through).\n"
            "Save the video above → YouTube app → ➕ → Short → pick the video, then paste:")
    tg.send(f"<b>Title</b>\n<code>{tg.esc(s['title'][:95])}</code>")
    tg.send(f"<b>Description</b>\n<code>{tg.esc(desc[:3800])}</code>")


def queue_text(state: dict) -> str:
    pend = [v for v in state["videos"] if v["status"] == "pending"]
    appr = sorted([v for v in state["videos"] if v["status"] == "approved"], key=lambda v: v["publish_after"])
    pub = [v for v in state["videos"] if v["status"] == "published"]
    lines = [f"<b>Paused</b>" if state.get("paused") else "<b>Running</b>",
             f"Waiting for your review: {len(pend)}", f"Scheduled: {len(appr)}"]
    lines += [f"  • {v['publish_after'][5:16].replace('T', ' ')} IST — {tg.esc(v['script']['title'][:60])}" for v in appr[:6]]
    lines.append(f"Published so far: {len(pub)}")
    return "\n".join(lines)
