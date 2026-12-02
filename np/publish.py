"""Post a rendered video to YouTube Shorts and Instagram Reels through Composio."""
from pathlib import Path

from .composio_client import ComposioError, run
from .config import CFG


def find_key(obj, key: str):
    """Depth-first search for the first value under `key` in nested dicts/lists."""
    if isinstance(obj, dict):
        if key in obj and isinstance(obj[key], (str, int)):
            return obj[key]
        for v in obj.values():
            r = find_key(v, key)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = find_key(v, key)
            if r is not None:
                return r
    return None


def youtube(video: Path, script: dict) -> str:
    tags = [h.lstrip("#") for h in script.get("hashtags", [])][:10]
    sources = "\n".join(f"- {s.get('title', '')}: {s.get('url', '')}" for s in script.get("sources", [])[:4])
    desc = (f"{script.get('description', '')}\n\n"
            f"Sources:\n{sources}\n\n{CFG['channel']['disclosure']}\n\n"
            + " ".join(script.get("hashtags", [])) + " #Shorts")
    title = script["title"][:95]
    data = run("YOUTUBE_MULTIPART_UPLOAD_VIDEO", {
        "title": title, "description": desc[:4900], "tags": tags,
        "categoryId": CFG["channel"]["youtube_category_id"],
        "privacyStatus": CFG["publishing"]["youtube_privacy"],
        "videoFile": str(video),
    }, retries=0)  # never auto-retry uploads: a retry could create duplicates
    vid = find_key(data, "id") or find_key(data, "videoId")
    if not vid:
        raise ComposioError(f"YouTube upload returned no id: {str(data)[:300]}")
    return str(vid)


_IG_USER_ID: str | None = None


def ig_user_id() -> str:
    """Numeric Instagram Business account id of the connected account."""
    global _IG_USER_ID
    if not _IG_USER_ID:
        info = run("INSTAGRAM_GET_USER_INFO", {"ig_user_id": "me", "fields": "id,user_id,username,account_type"})
        # "user_id" is the professional-account id the publishing API expects; "id" is app-scoped
        _IG_USER_ID = str(find_key(info, "user_id") or find_key(info, "id") or "me")
    return _IG_USER_ID


def instagram(video: Path, script: dict) -> str:
    caption = script.get("caption") or script["title"]
    if "#" not in caption:
        caption += "\n\n" + " ".join(script.get("hashtags", []))
    caption = caption.replace("#", "%23")  # the Composio tool expects URL-encoded hashtags
    uid = ig_user_id()
    container = run("INSTAGRAM_POST_IG_USER_MEDIA", {
        "ig_user_id": uid, "media_type": "REELS", "video_file": str(video),
        "caption": caption[:2100], "share_to_feed": True, "thumb_offset": 1500,
    }, retries=0)
    creation_id = find_key(container, "id")
    if not creation_id:
        raise ComposioError(f"Instagram container returned no id: {str(container)[:300]}")
    pub = run("INSTAGRAM_POST_IG_USER_MEDIA_PUBLISH", {
        "ig_user_id": uid, "creation_id": str(creation_id), "max_wait_seconds": 300, "poll_interval_seconds": 5,
    }, retries=0)
    media_id = find_key(pub, "id")
    if not media_id:
        raise ComposioError(f"Instagram publish returned no id: {str(pub)[:300]}")
    return str(media_id)


def publish(video: Path, script: dict) -> dict:
    """Returns {"youtube_id": ..., "instagram_id": ..., "errors": [...]} — one platform failing doesn't block the other."""
    out = {"youtube_id": None, "instagram_id": None, "errors": []}
    if "youtube" in CFG["publishing"]["platforms"]:
        try:
            out["youtube_id"] = youtube(video, script)
        except Exception as e:
            out["errors"].append(f"YouTube: {e}")
    if "instagram" in CFG["publishing"]["platforms"]:
        try:
            out["instagram_id"] = instagram(video, script)
        except Exception as e:
            out["errors"].append(f"Instagram: {e}")
    return out
