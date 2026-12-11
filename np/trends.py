"""Find trending tech topics from public sources and let Claude pick the best ones for the channel."""
import html
import re
import urllib.parse
from datetime import timedelta

import feedparser
import requests

from . import llm
from .config import CFG, now_utc, parse_iso

UA = {"User-Agent": "Mozilla/5.0 (NeuralPulseBot; +https://github.com)"}


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def google_news(query: str, limit: int = 8) -> list[dict]:
    url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(query + " when:2d")
           + "&hl=en-IN&gl=IN&ceid=IN:en")
    feed = feedparser.parse(url, request_headers=UA)
    out = []
    for e in feed.entries[:limit]:
        out.append({"source": "google_news", "title": _clean(e.get("title")),
                    "url": e.get("link"), "published": e.get("published", "")})
    return out


def hacker_news(limit: int = 15) -> list[dict]:
    try:
        ids = requests.get("https://hacker-news.firebaseio.com/v0/topstories.json", timeout=15).json()[:limit]
    except Exception:
        return []
    out = []
    for i in ids:
        try:
            it = requests.get(f"https://hacker-news.firebaseio.com/v0/item/{i}.json", timeout=10).json()
        except Exception:
            continue
        if it and it.get("title"):
            out.append({"source": "hacker_news", "title": it["title"], "url": it.get("url", ""),
                        "points": it.get("score", 0)})
    return out


def reddit(sub: str, limit: int = 10) -> list[dict]:
    try:
        r = requests.get(f"https://www.reddit.com/r/{sub}/hot.json?limit={limit}", headers=UA, timeout=15)
        posts = r.json()["data"]["children"]
    except Exception:
        return []
    return [{"source": f"reddit/{sub}", "title": p["data"]["title"],
             "url": "https://reddit.com" + p["data"]["permalink"], "points": p["data"].get("score", 0)}
            for p in posts if not p["data"].get("stickied")]


def youtube_trending(queries=("tech news", "AI news", "software jobs India"), limit: int = 10) -> list[dict]:
    """Most-viewed tech videos of the last 48h (via your connected YouTube account on Composio)."""
    try:
        from .composio_client import run
    except Exception:
        return []
    after = (now_utc() - timedelta(hours=48)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    for q in queries:
        try:
            data = run("YOUTUBE_SEARCH_YOU_TUBE", {"q": q, "part": "snippet", "type": "video", "order": "viewCount",
                                                   "publishedAfter": after, "regionCode": "IN",
                                                   "relevanceLanguage": "en", "maxResults": limit})
        except Exception as e:
            print(f"[trends] YouTube search failed for '{q}': {e}")
            continue
        items = data.get("items") or (data.get("response_data") or {}).get("items") or []
        for it in items:
            sn = it.get("snippet") or {}
            vid = (it.get("id") or {}).get("videoId") if isinstance(it.get("id"), dict) else it.get("id")
            if sn.get("title"):
                out.append({"source": f"youtube ({sn.get('channelTitle', '')})", "title": _clean(sn["title"]),
                            "url": f"https://youtube.com/watch?v={vid}" if vid else ""})
    return out


def gather() -> list[dict]:
    items = []
    for q in CFG["trend_queries"]:
        items += google_news(q)
    items += youtube_trending()
    items += hacker_news()
    for sub in ("developersIndia", "technology", "artificial", "cscareerquestions"):
        items += reddit(sub)
    # de-duplicate by title
    seen, uniq = set(), []
    for it in items:
        key = re.sub(r"[^a-z0-9]", "", it["title"].lower())[:60]
        if key and key not in seen:
            seen.add(key)
            uniq.append(it)
    return uniq


def recent_topics(state: dict) -> list[str]:
    cutoff = now_utc() - timedelta(days=CFG["drafting"]["avoid_repeat_days"])
    return [v["topic"].get("headline", "") for v in state["videos"]
            if parse_iso(v["created_at"]) > cutoff and v["status"] != "rejected"]


def pick_topics(state: dict, n: int, category_weights: dict[str, float]) -> list[dict]:
    items = gather()
    if not items:
        raise RuntimeError("No trend items found from any source")
    requests_ = [r["text"] for r in state.get("requests", [])[-15:]]
    listing = "\n".join(f"- [{it['source']}] {it['title']}" + (f" ({it.get('points')} pts)" if it.get("points") else "")
                        for it in items[:150])
    prompt = f"""You pick topics for "{CFG['channel']['name']}", a YouTube Shorts / Instagram Reels channel
for {CFG['channel']['audience']}. Tagline: {CFG['channel']['tagline']}.

Today's trending items:
{listing}

Topics viewers asked for in comments: {requests_ or 'none yet'}
Topics already covered recently (do NOT repeat): {recent_topics(state) or 'none'}
Category performance weights (higher = has performed better, prefer these but keep variety): {category_weights}
Allowed categories: {CFG['categories']}

Choose the {n} best topics. MIX: about half must be EVERGREEN "why/how" topics that stay interesting for months
(e.g. why ChatGPT can't count letters, why your resume gets rejected in 7 seconds, how notice periods trap you,
how salary negotiation works for freshers) - these do NOT need to come from the trending list, mark them "evergreen": true.
The other half: NEWS from the list - genuinely new (last ~48h), concrete facts or numbers, "evergreen": false.
Every topic must matter to Indian students/young devs and give a useful, practical takeaway (not just repeat the news).
Avoid: rumours, politics, tragedies, celebrity gossip, anything you can't verify.

Return JSON: {{"topics": [{{"headline": "...", "category": "<one allowed category>",
"angle": "the specific takeaway for our audience", "why_now": "...", "evergreen": true|false,
"search_queries": ["2-3 queries to verify facts"], "source_titles": ["matching titles from the list"]}}]}}"""
    data = llm.ask_json("You are a sharp editor for a tech news channel. Output JSON only.", prompt, max_tokens=2500)
    topics = data.get("topics", [])[:n]
    by_title = {it["title"]: it for it in items}
    for t in topics:
        t["source_links"] = [by_title[s]["url"] for s in t.get("source_titles", []) if s in by_title][:4]
    return topics
