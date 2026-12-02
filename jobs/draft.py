"""Find trending topics, write scripts, send them to Telegram for approval.

Run: python -m jobs.draft [--count N]
"""
import argparse
import traceback

from np import learner, store, telegram as tg, trends
from np.config import CFG
from np.pipeline import make_draft, send_for_approval

MAX_PENDING = 6


def main(count: int | None = None) -> None:
    state, ldata = store.load(), learner.load()
    if state.get("paused"):
        print("Paused — skipping draft.")
        return
    pending = [v for v in state["videos"] if v["status"] == "pending"]
    if len(pending) >= MAX_PENDING:
        tg.send(f"⏸ {len(pending)} drafts are still waiting for your review, so I skipped making new ones. "
                f"Approve or reject some and I'll continue.")
        return
    n = min(count or CFG["drafting"]["candidates_per_run"], MAX_PENDING - len(pending))
    topics = trends.pick_topics(state, n, learner.category_weights(ldata))
    made = 0
    for topic in topics:
        try:
            video = make_draft(state, ldata, topic)
            send_for_approval(video)
            made += 1
        except Exception as e:
            traceback.print_exc()
            tg.send(f"⚠️ Couldn't draft <i>{tg.esc(topic.get('headline'))}</i>: {tg.esc(str(e))[:800]}")
        store.save(state)
    print(f"Drafted {made} video(s).")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=None)
    main(ap.parse_args().count)
