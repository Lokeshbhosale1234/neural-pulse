"""One-off: re-render given videos and post them to Instagram only (YouTube already has them).
Usage: python -m jobs.repost_ig <id> [<id> ...]"""
import sys
from pathlib import Path
import traceback

from np import store, telegram as tg
from np.config import OUT
from np.pipeline import produce
import shutil
from np.publish import instagram


def main() -> None:
    state = store.load()
    for vid in sys.argv[1:]:
        v = store.find(state, vid)
        if not v:
            print(f"{vid}: not found")
            continue
        try:
            given = Path("repost") / f"{vid}.mp4"
            if given.exists():  # prefer an original file; Composio only uploads from out/
                mp4 = OUT / f"repost_{vid}.mp4"
                shutil.copy(given, mp4)
            else:
                mp4 = produce(v)
            old = v.get("instagram_id")
            v["instagram_id"] = instagram(mp4, v["script"])
            v["notes"].append(f"reposted to Instagram (old media {old} had gone to the wrong account)")
            print(f"{vid}: reposted as {v['instagram_id']}")
            tg.send(f"\U0001F501 Reposted to Instagram: {tg.esc(v['script']['title'])} (media {v['instagram_id']})")
        except Exception as e:
            traceback.print_exc()
            tg.send(f"⚠️ Instagram repost failed for <code>{vid}</code>: {tg.esc(str(e))[:800]}")
        store.save(state)


if __name__ == "__main__":
    main()
