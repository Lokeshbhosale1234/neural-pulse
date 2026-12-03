"""Telegram bot used as the approval inbox. Secrets: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID."""
import html
import json
import time
from pathlib import Path

import requests

from .config import env


def _api(method: str, **kwargs):
    url = f"https://api.telegram.org/bot{env('TELEGRAM_BOT_TOKEN')}/{method}"
    for attempt in range(4):  # Telegram occasionally drops connections; retry before failing the run
        try:
            for f in (kwargs.get("files") or {}).values():
                f.seek(0)  # rewind uploads on retry
            r = requests.post(url, timeout=120, **kwargs)
            break
        except (requests.ConnectionError, requests.Timeout):
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram {method} failed: {data}")
    return data["result"]


def chat_id() -> str:
    return env("TELEGRAM_CHAT_ID")


def esc(s) -> str:
    return html.escape(str(s or ""))


def send(text: str, buttons: list[list[tuple[str, str]]] | None = None, reply_to: int | None = None) -> int:
    payload = {"chat_id": chat_id(), "text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": True}
    if buttons:
        payload["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in buttons]})
    if reply_to:
        payload["reply_to_message_id"] = reply_to
    return _api("sendMessage", data=payload)["message_id"]


def send_video(path: Path, caption: str) -> int:
    with open(path, "rb") as f:
        return _api("sendVideo", data={"chat_id": chat_id(), "caption": caption[:1000], "parse_mode": "HTML",
                                        "supports_streaming": "true"}, files={"video": f})["message_id"]


def send_photo(path: Path, caption: str = "") -> int:
    with open(path, "rb") as f:
        return _api("sendPhoto", data={"chat_id": chat_id(), "caption": caption[:1000], "parse_mode": "HTML"},
                    files={"photo": f})["message_id"]


def edit_buttons(message_id: int, text_suffix: str | None = None):
    try:
        _api("editMessageReplyMarkup", data={"chat_id": chat_id(), "message_id": message_id,
                                              "reply_markup": json.dumps({"inline_keyboard": []})})
    except Exception:
        pass
    if text_suffix:
        send(text_suffix, reply_to=message_id)


def answer_callback(cb_id: str, text: str = ""):
    try:
        _api("answerCallbackQuery", data={"callback_query_id": cb_id, "text": text[:190]})
    except Exception:
        pass


def updates(offset: int) -> list[dict]:
    return _api("getUpdates", data={"offset": offset, "timeout": 0,
                                    "allowed_updates": json.dumps(["message", "callback_query"])})
