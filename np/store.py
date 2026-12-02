"""Tiny JSON-file state store. Files live in data/ and are committed back by the workflows."""
import json
import uuid
from typing import Any

from .config import DATA, now_iso

STATE_FILE = DATA / "state.json"

DEFAULT_STATE: dict[str, Any] = {
    "telegram_offset": 0,
    "videos": [],          # list of video records (see new_video)
    "requests": [],        # topic requests mined from comments
}


def load() -> dict:
    if STATE_FILE.exists():
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        for k, v in DEFAULT_STATE.items():
            state.setdefault(k, v if not isinstance(v, (list, dict)) else type(v)())
        return state
    return json.loads(json.dumps(DEFAULT_STATE))


def save(state: dict) -> None:
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATE_FILE)


def new_video(topic: dict, script: dict, choices: dict) -> dict:
    """Status flow: pending -> approved -> published | rejected | failed"""
    return {
        "id": uuid.uuid4().hex[:8],
        "created_at": now_iso(),
        "status": "pending",
        "topic": topic,
        "script": script,
        "choices": choices,            # learner arms used: hook_type, length, category, slot
        "telegram_message_id": None,
        "publish_after": None,
        "youtube_id": None,
        "instagram_id": None,
        "published_at": None,
        "metrics": {},                 # latest metrics snapshot
        "metrics_history": [],
        "score": None,
        "scored": False,
        "notes": [],
    }


def find(state: dict, vid: str) -> dict | None:
    return next((v for v in state["videos"] if v["id"] == vid), None)
