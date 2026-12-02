"""Verify every connection, then render a test video and send it to Telegram (nothing is posted publicly).

Run: python -m jobs.check_setup [--no-render]
"""
import argparse
import json
import os
import traceback

import requests

from np.config import ROOT

OK, BAD = "✅", "❌"
results: list[str] = []


def check(name, fn):
    try:
        msg = fn()
        results.append(f"{OK} {name}: {msg}")
    except Exception as e:
        results.append(f"{BAD} {name}: {e}")
        traceback.print_exc()


def telegram():
    tok = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not tok:
        raise RuntimeError("TELEGRAM_BOT_TOKEN missing")
    me = requests.get(f"https://api.telegram.org/bot{tok}/getMe", timeout=20).json()
    if not me.get("ok"):
        raise RuntimeError(f"bad token: {me}")
    if not os.environ.get("TELEGRAM_CHAT_ID"):
        ups = requests.get(f"https://api.telegram.org/bot{tok}/getUpdates", timeout=20).json().get("result", [])
        chats = {str(u.get("message", {}).get("chat", {}).get("id")): u.get("message", {}).get("chat", {}).get("first_name")
                 for u in ups if "message" in u}
        raise RuntimeError(f"TELEGRAM_CHAT_ID missing. Send any message to @{me['result']['username']}, re-run, "
                           f"and use your chat id from: {chats or 'no messages yet'}")
    from np import telegram as tg
    tg.send("\U0001F44B Neural Pulse setup check is running…")
    return f"bot @{me['result']['username']} can message you"


def anthropic_key():
    from np import llm
    out = llm.ask_json("Output JSON only.", 'Reply with {"ok": true}', max_tokens=50)
    if not out.get("ok"):
        raise RuntimeError(out)
    return "Claude writes scripts (via your subscription)"


def composio_accounts():
    from np.composio_client import client
    res = client().connected_accounts.list(limit=50)
    items = getattr(res, "items", []) or []
    rows = []
    for it in items:
        d = it.model_dump() if hasattr(it, "model_dump") else dict(it)
        tk = (d.get("toolkit") or {}).get("slug") if isinstance(d.get("toolkit"), dict) else d.get("toolkit")
        rows.append(f"{tk}: id={d.get('id')} user_id={d.get('user_id')} status={d.get('status')}")
    print("Composio connected accounts:\n  " + "\n  ".join(rows))
    if not rows:
        raise RuntimeError("no connected accounts found for this API key")
    return "; ".join(rows)


def youtube():
    from np.composio_client import run
    from np.publish import find_key
    data = run("YOUTUBE_LIST_CHANNELS", {"part": "snippet,statistics", "mine": True})
    title = find_key(data, "title")
    if not title:
        raise RuntimeError("connected Google account has no YouTube channel yet (create it at youtube.com, then reconnect)")
    return f"channel '{title}'"


def instagram():
    from np.composio_client import run
    data = run("INSTAGRAM_GET_USER_INFO", {"ig_user_id": "me", "fields": "id,username,account_type"})
    d = data.get("data", data)
    return f"@{d.get('username')} ({d.get('account_type')})"


def render_test():
    from np import telegram as tg
    from np.config import OUT
    from np.render.video import Renderer
    from np.tts import synthesize
    s = json.loads((ROOT / "tests" / "sample_script.json").read_text())
    mp3, words = synthesize(s["script"], OUT / "check")
    mp4 = Renderer(s, words).render(mp3, OUT / "check" / "final.mp4")
    tg.send_video(mp4, "Test render (not posted anywhere)")
    return f"rendered {mp4.stat().st_size // 1024} KB video and sent it to Telegram"


def main(render: bool = True):
    check("Telegram", telegram)
    check("Claude API", anthropic_key)
    check("Composio accounts", composio_accounts)
    check("YouTube via Composio", youtube)
    check("Instagram via Composio", instagram)
    if render:
        check("Voice + render", render_test)
    report = "\n".join(results)
    print("\n" + report)
    try:
        from np import telegram as tg
        tg.send("<b>Setup check</b>\n" + tg.esc(report))
    except Exception:
        pass
    if any(r.startswith(BAD) for r in results):
        raise SystemExit(1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-render", action="store_true")
    main(not ap.parse_args().no_render)
