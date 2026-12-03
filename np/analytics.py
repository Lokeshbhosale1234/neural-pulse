"""Pull views/likes/comments for published videos and mine comments for topic requests and corrections."""
from datetime import timedelta

from . import llm
from .composio_client import run
from .config import now_iso, now_utc, parse_iso
from .publish import find_key


def _int(x) -> int:
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return 0


def youtube_stats(ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    data = run("YOUTUBE_GET_VIDEO_DETAILS_BATCH", {"id": ids, "parts": ["statistics", "snippet"]})
    items = data.get("items") or find_key(data, "items") or []
    if isinstance(data, dict) and not items:
        for v in data.values():
            if isinstance(v, dict) and isinstance(v.get("items"), list):
                items = v["items"]
    out = {}
    for it in items if isinstance(items, list) else []:
        st = it.get("statistics", {})
        out[it.get("id")] = {"yt_views": _int(st.get("viewCount")), "yt_likes": _int(st.get("likeCount")),
                             "yt_comments": _int(st.get("commentCount"))}
    return out


def youtube_comments(video_id: str, limit: int = 30) -> list[str]:
    try:
        data = run("YOUTUBE_LIST_COMMENT_THREADS2", {"part": "snippet", "videoId": video_id, "maxResults": limit,
                                                     "order": "relevance", "textFormat": "plainText"})
    except Exception:
        return []
    items = data.get("items") or find_key(data, "items") or []
    out = []
    for it in items if isinstance(items, list) else []:
        txt = (((it.get("snippet") or {}).get("topLevelComment") or {}).get("snippet") or {}).get("textDisplay")
        if txt:
            out.append(txt)
    return out


def instagram_stats(media_id: str) -> tuple[dict, list[str]]:
    """Likes/comments come from the media node; views/saves/shares only exist as insights."""
    data = run("INSTAGRAM_GET_IG_MEDIA", {"ig_media_id": media_id,
                                          "fields": "id,like_count,comments_count,comments{text}"})
    d = data.get("data", data) if isinstance(data, dict) else {}
    m = {"ig_views": 0, "ig_likes": _int(d.get("like_count")), "ig_comments": _int(d.get("comments_count")),
         "ig_saves": 0, "ig_shares": 0}
    try:
        ins = run("INSTAGRAM_GET_IG_MEDIA_INSIGHTS", {"ig_media_id": media_id,
                                                      "metric": ["views", "reach", "saved", "shares"]})
        rows = ins.get("data") if isinstance(ins.get("data"), list) else (find_key(ins, "data") or [])
        names = {"views": "ig_views", "reach": "ig_reach", "saved": "ig_saves", "shares": "ig_shares"}
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, dict) and row.get("name") in names:
                m[names[row["name"]]] = _int(((row.get("values") or [{}])[0]).get("value"))
    except Exception as e:
        print(f"[analytics] Instagram insights failed for {media_id}: {e}")
    comments = [c.get("text", "") for c in ((d.get("comments") or {}).get("data") or []) if isinstance(c, dict)]
    return m, comments


def refresh(state: dict, max_age_days: int = 14) -> list[tuple[dict, list[str]]]:
    """Update metrics on recent published videos. Returns [(video, comments)] for comment mining."""
    recent = [v for v in state["videos"] if v["status"] == "published" and v.get("published_at")
              and now_utc() - parse_iso(v["published_at"]) < timedelta(days=max_age_days)]
    yt = {}
    try:
        yt = youtube_stats([v["youtube_id"] for v in recent if v.get("youtube_id")])
    except Exception as e:
        print(f"[analytics] YouTube stats failed: {e}")
    out = []
    for v in recent:
        m = dict(v.get("metrics") or {})
        comments: list[str] = []
        if v.get("youtube_id"):
            m.update(yt.get(v["youtube_id"], {}))
            comments += youtube_comments(v["youtube_id"])
        if v.get("instagram_id"):
            try:
                im, ic = instagram_stats(v["instagram_id"])
                m.update(im)
                comments += ic
            except Exception as e:
                print(f"[analytics] Instagram stats failed for {v['id']}: {e}")
        m["updated_at"] = now_iso()
        v["metrics"] = m
        v.setdefault("metrics_history", []).append(m)
        v["metrics_history"] = v["metrics_history"][-30:]
        out.append((v, comments))
    return out


def mine_comments(pairs: list[tuple[dict, list[str]]]) -> dict:
    """Ask Claude to extract topic requests, corrections and recurring questions from comments."""
    blocks = [f"VIDEO: {v['script']['title']}\nCOMMENTS:\n" + "\n".join(f"- {c[:300]}" for c in cs[:30])
              for v, cs in pairs if cs]
    if not blocks:
        return {"requests": [], "corrections": [], "insights": []}
    prompt = ("Analyse these viewer comments from a tech-news Shorts channel.\n\n" + "\n\n".join(blocks)[:60000] +
              '\n\nReturn JSON: {"requests": ["topics viewers explicitly ask us to cover"], '
              '"corrections": [{"video_title": "...", "claim": "what viewers say is wrong"}], '
              '"insights": ["patterns about what viewers liked/disliked about style or content (max 5)"]}')
    return llm.ask_json("You analyse audience feedback. Output JSON only.", prompt, max_tokens=2000)
