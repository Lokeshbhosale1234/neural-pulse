"""Find trending topics, write scripts, send them to Telegram for approval.

Run: python -m jobs.draft [--count N]
"""
import argparse
import subprocess
import sys
import time
import traceback

from np import learner, store, telegram as tg, trends
from np.config import CFG
from np.pipeline import make_draft, send_for_approval

MAX_PENDING = 6
BUDGET_MIN = 25  # don't start another draft after this many minutes (job limit is set in draft.yml)


def checkpoint(msg: str) -> None:
    """Commit data/ right away, so a job timeout can't lose drafts already sent to Telegram."""
    cmds = [["git", "add", "data/"], ["git", "-c", "user.name=neural-pulse-bot", "-c", "user.email=bot@users.noreply.github.com", "commit", "-qm", msg],
            ["git", "-c", "user.name=neural-pulse-bot", "-c", "user.email=bot@users.noreply.github.com", "pull", "-q", "--rebase", "-X", "theirs"], ["git", "push", "-q"]]
    for c in cmds:
        r = subprocess.run(c, capture_output=True, text=True)
        if r.returncode and "commit" not in c:
            print(f"[checkpoint] {' '.join(c)} failed: {r.stderr[:200]}")
            return


def main(count: int | None = None) -> None:
    sys.stdout.reconfigure(line_buffering=True)
    t0 = time.time()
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
        mins = (time.time() - t0) / 60
        if made and mins > BUDGET_MIN:
            print(f"Stopping after {made} draft(s): {mins:.0f} min used.")
            break
        print(f"[{mins:.1f} min] drafting: {topic.get('headline')}")
        try:
            video = make_draft(state, ldata, topic)
            send_for_approval(video)
            made += 1
        except Exception as e:
            traceback.print_exc()
            tg.send(f"⚠️ Couldn't draft <i>{tg.esc(topic.get('headline'))}</i>: {tg.esc(str(e))[:800]}")
        store.save(state)
        checkpoint(f"state: draft {made}")
    print(f"Drafted {made} video(s).")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=None)
    main(ap.parse_args().count)
