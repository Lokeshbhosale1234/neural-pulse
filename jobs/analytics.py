"""Daily: refresh metrics, mine comments, score settled videos, update the learner, report.

Run: python -m jobs.analytics [--weekly]
"""
import argparse
import traceback

from np import analytics, learner, store, telegram as tg
from np.config import IST, now_iso, now_utc


def main(weekly: bool = False) -> None:
    state, ldata = store.load(), learner.load()
    pairs = analytics.refresh(state)
    store.save(state)

    try:
        mined = analytics.mine_comments(pairs)
    except Exception:
        traceback.print_exc()
        mined = {"requests": [], "corrections": [], "insights": []}
    for r in mined.get("requests", [])[:10]:
        state["requests"].append({"text": r, "at": now_iso()})
    state["requests"] = state["requests"][-50:]
    if mined.get("corrections"):
        tg.send("❗ <b>Viewers flagged possible errors</b>\n" + "\n".join(
            f"• <i>{tg.esc(c.get('video_title'))}</i>: {tg.esc(c.get('claim'))}" for c in mined["corrections"][:8])
            + "\nCheck these; you can pin a correction comment on the video.")

    newly = learner.score_due(state, ldata)
    learner.save(ldata)
    store.save(state)

    if newly:
        lines = [f"• {v['score']:.2f} — {tg.esc(v['script']['title'][:70])} "
                 f"({v['metrics'].get('yt_views', 0)} YT / {v['metrics'].get('ig_views', 0)} IG views)" for v in newly]
        tg.send("\U0001F4CA <b>Scored videos</b> (0.5 = channel average)\n" + "\n".join(lines))

    if weekly or now_utc().astimezone(IST).weekday() == 0:
        pub = [v for v in state["videos"] if v["status"] == "published"]
        total_views = sum((v["metrics"].get("yt_views", 0) or 0) + (v["metrics"].get("ig_views", 0) or 0) for v in pub)
        best = sorted([v for v in pub if v.get("scored")], key=lambda v: v["score"], reverse=True)[:3]
        msg = (f"\U0001F5D3 <b>Weekly report</b>\nVideos published: {len(pub)} · total views: {total_views:,}\n\n"
               "<b>Top videos</b>\n" + ("\n".join(f"• {v['score']:.2f} {tg.esc(v['script']['title'][:70])}" for v in best) or "• not enough data yet")
               + "\n\n<b>What the learner prefers now</b>\n" + learner.summary(ldata))
        if mined.get("insights"):
            msg += "\n\n<b>From the comments</b>\n" + "\n".join(f"• {tg.esc(i)}" for i in mined["insights"][:5])
        tg.send(msg)
    print(f"Refreshed {len(pairs)} video(s); scored {len(newly)}.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--weekly", action="store_true")
    main(ap.parse_args().weekly)
