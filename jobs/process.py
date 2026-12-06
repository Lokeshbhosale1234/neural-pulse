"""Read Telegram replies (approve / rewrite / reject / edits / commands) and publish anything that's due.

Run: python -m jobs.process

Telegram commands you can send the bot:
  /status   - queue and schedule
  /draft    - make a new draft right now
  /pause    - stop drafting and publishing
  /resume   - start again
  /report   - learner summary (what's working)
"""
import traceback

from np.config import CFG

from np import learner, store, telegram as tg
from np.config import IST, now_utc
from np.pipeline import make_draft, publish_due, queue_text, schedule, send_for_approval


def handle_callback(state, ldata, cb):
    data = cb.get("data", "")
    action, _, vid = data.partition(":")
    video = store.find(state, vid)
    msg_id = (cb.get("message") or {}).get("message_id")
    if not video:
        tg.answer_callback(cb["id"], "Unknown video")
        return
    if action == "approve" and video["status"] == "pending":
        when = schedule(state, video)
        tg.answer_callback(cb["id"], "Approved")
        tg.edit_buttons(msg_id, f"✅ Approved. Will post at <b>{when[:16].replace('T', ' ')} IST</b>.")
    elif action == "reject" and video["status"] == "pending":
        video["status"] = "rejected"
        tg.answer_callback(cb["id"], "Rejected")
        tg.edit_buttons(msg_id, "❌ Rejected. The learner will avoid repeating this topic.")
    elif action == "rewrite" and video["status"] == "pending":
        tg.answer_callback(cb["id"], "Rewriting...")
        tg.edit_buttons(msg_id)
        rewrite(state, ldata, video, None)
    elif action == "retry" and video["status"] == "failed":
        video["status"] = "approved"
        video["publish_after"] = now_utc().astimezone(IST).isoformat(timespec="minutes")
        tg.answer_callback(cb["id"], "Retrying in this run")
    else:
        tg.answer_callback(cb["id"], f"Already {video['status']}")


def rewrite(state, ldata, video, note):
    video["status"] = "replaced"
    try:
        new = make_draft(state, ldata, video["topic"], edit_note=note, previous=video)
        send_for_approval(new)
    except Exception as e:
        video["status"] = "pending"
        traceback.print_exc()
        tg.send(f"⚠️ Rewrite failed: {tg.esc(str(e))[:800]}")


def handle_message(state, ldata, msg):
    text = (msg.get("text") or "").strip()
    reply_to = (msg.get("reply_to_message") or {}).get("message_id")
    if reply_to:
        target = next((v for v in state["videos"] if v.get("telegram_message_id") == reply_to), None)
        if target and target["status"] == "pending" and text:
            tg.send(f"✍️ Rewriting <code>{target['id']}</code> with your note…")
            rewrite(state, ldata, target, text)
            return
    cmd = text.split()[0].lower() if text else ""
    if cmd == "/status":
        tg.send(queue_text(state))
    elif cmd == "/pause":
        state["paused"] = True
        tg.send("⏸ Paused. Nothing will be drafted or posted until /resume.")
    elif cmd == "/resume":
        state["paused"] = False
        tg.send("▶️ Resumed.")
    elif cmd == "/report":
        tg.send("<b>What the learner thinks is working</b> (avg score, n = videos)\n" + learner.summary(ldata))
    elif cmd == "/draft":
        store.save(state)
        from jobs import draft
        draft.main(1)
        state.update(store.load())
    elif cmd in ("/start", "/help"):
        tg.send("Neural Pulse bot. Commands: /status /draft /pause /resume /report.\n"
                "Approve drafts with the buttons, or reply to a draft with changes.")


def main() -> None:
    state, ldata = store.load(), learner.load()
    me = str(tg.chat_id())
    try:
        print("bot:", tg._api("getMe").get("username"), "webhook:", tg._api("getWebhookInfo"))
    except Exception as e:
        print("telegram diag failed:", e)
    off = state.get("telegram_offset", 0)
    peek = tg.updates(0)  # offset 0 never confirms anything, so this is a safe look at what's waiting
    if peek and off and max(u["update_id"] for u in peek) < off:
        print(f"Telegram offset {off} is ahead of waiting updates {[u['update_id'] for u in peek]}; resetting.")
        off = 0
    ups = tg.updates(off)
    print(f"offset={off} waiting={[u['update_id'] for u in peek]} got={[u['update_id'] for u in ups]}")
    for u in ups:
        state["telegram_offset"] = u["update_id"] + 1
        try:
            if "callback_query" in u:
                cb = u["callback_query"]
                if str((cb.get("message") or {}).get("chat", {}).get("id")) == me:
                    handle_callback(state, ldata, cb)
            elif "message" in u and str(u["message"]["chat"]["id"]) == me:
                handle_message(state, ldata, u["message"])
        except Exception as e:
            traceback.print_exc()
            tg.send(f"⚠️ Error handling a message: {tg.esc(str(e))[:500]}")
        store.save(state)
    if CFG.get("auto_approve") and not state.get("paused"):
        for v in [v for v in state["videos"] if v["status"] == "pending"]:
            when = schedule(state, v)
            print(f"auto-approved {v['id']} for {when}")
            try:
                tg.edit_buttons(v.get("telegram_message_id"), f"✅ Auto-approved. Will post at <b>{when[:16].replace('T', ' ')} IST</b>.")
            except Exception:
                pass
        store.save(state)
    if not state.get("paused"):
        publish_due(state)
    store.save(state)
    print(f"Processed {len(ups)} update(s).")


if __name__ == "__main__":
    main()
