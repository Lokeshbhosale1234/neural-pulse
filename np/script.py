"""Write a fact-checked Short script plus a scene plan the renderer can draw."""
import json
import re

from . import llm
from .config import CFG

HOOK_TYPES = {
    "question": "Open with a sharp question the viewer wants answered (e.g. 'So why can't freshers get hired?').",
    "shock_stat": "Open with the single most surprising number, stated plainly.",
    "contrarian": "Open by challenging a common belief ('Everyone says X. The data says otherwise.').",
    "mistake": "Open by naming a mistake the viewer is probably making.",
    "news_flash": "Open like breaking news: what happened, in one punchy line.",
}
LENGTHS = {"short": (90, 110), "medium": (120, 145)}

SCENE_SPEC = """
SCENES — the video is a sequence of animated graphic scenes (no stock footage). Every scene has:
  "type": one of stat | bars | ratio | compare | checklist | statement | cta
  "start": the EXACT first 2-4 words of the narration where this scene begins (copy them verbatim from "script")
Inside scenes, any "at" field is an EXACT short phrase (1-4 words) from the narration; that element appears
when the phrase is spoken. Keep all on-screen text short (max ~28 characters per line).

Scene types and their fields:
- stat:      {"kicker": "RECORD HIGH", "value_text": "1.3 LAKH", "count_to": 130000 (optional number to animate),
              "label": "tech job openings in India", "callout": {"lines": ["So why can't", "freshers get hired?"], "at": "So why"} (optional)}
- bars:      {"title": "Active tech job openings", "bars": [{"label": "JUNE", "value": 93000, "display": "93,000", "at": "93,000"}, ...2-4 bars],
              "badge": {"text": "+40% in 5 months", "at": "June"} (optional), "source": "Source: Xpheno"}
- ratio:     {"title": "October 2026", "subtitle": "1.23 lakh openings", "total": 8, "highlight": 1, "icon": "person"|"block",
              "labels": ["SR","JR"] (optional, for block icons: label for normal / highlighted), "at": "only about",
              "caption": ["Only ~15,000 entry-level", "roughly 1 in 8"], "source": "..." (optional)}   total <= 15
- compare:   {"good": {"text": "HIRING", "at": "..."}, "bad": {"text": "TRAINING", "at": "..."}, "footer": {"text": "...", "at": "..."} (optional)}
- checklist: {"title": "What actually gets you hired", "hero": "1 REAL PROJECT", "items": [{"text": "deployed & live", "at": "..."}],
              "footer": {"text": "beats 5 course badges", "at": "..."} (optional)}   max 3 items
- statement: {"lines": ["AI won't take", "your job."], "highlight": "your job.", "sub": "optional smaller line", "at": "..."(optional)}
- cta:       {"text": "FOLLOW", "lines": ["Tech news that matters", "for your career"]}   — always the last scene
Use 5-7 scenes. First scene = the hook. Last scene = cta. Prefer data scenes (stat/bars/ratio) whenever there are numbers.
"""


def _examples(examples: list[dict]) -> str:
    if not examples:
        return "No performance data yet — this channel is new."
    lines = []
    for ex in examples:
        lines.append(f"[score {ex['score']:.2f} | {ex['label']}] hook_type={ex['hook_type']} | title: {ex['title']}\n  script: {ex['script'][:400]}")
    return "\n".join(lines)


def write(topic: dict, choices: dict, examples: list[dict], edit_note: str | None = None,
          previous: dict | None = None) -> dict:
    lo, hi = LENGTHS[choices["length"]]
    revision = ""
    if previous:
        revision = f"""
This is a REVISION. Previous script:
{previous.get('script')}
Reviewer's instruction: {edit_note or 'Write a clearly different, stronger version.'}
"""
    prompt = f"""Write one YouTube Short / Instagram Reel for "{CFG['channel']['name']}".
Audience: {CFG['channel']['audience']}. Language: {CFG['channel']['language']}.

TOPIC: {topic['headline']}
ANGLE / takeaway: {topic.get('angle', '')}
Leads: {json.dumps(topic.get('source_links', []))}
Suggested searches: {json.dumps(topic.get('search_queries', []))}

FIRST use web search to verify every fact and number you will use. Only state facts you found in a
reliable source (official sites, major publications, original reports). If a number can't be verified, drop it.
Never invent quotes or statistics. Date-sensitive facts must be current.

STYLE
- {lo}-{hi} words of narration. Talk like a smart friend explaining it over chai, not a news anchor:
  conversational openers ("Okay, so...", "Here's the thing.", "Wait, it gets better."), "you" a lot,
  short punchy lines, the occasional rhetorical question, and natural pauses written as "..." .
  Energy and curiosity, never hype. No filler ("in today's video", "guys", "smash that like").
- Hook type to use: {choices['hook_type']} — {HOOK_TYPES[choices['hook_type']]}
- Structure: hook (first sentence) -> 2-4 facts with numbers -> an original takeaway/opinion that helps the viewer
  (this is what makes the content ours, not a repost) -> end with: "Follow for tech news that actually matters for your career."
- Write numbers as digits the way they should be displayed ("1.3 lakh", "93,000", "40%"). Mention the source
  by name once in the narration (e.g. "according to Xpheno").
- No clickbait that the video doesn't pay off. Title must be truthful.

WHAT HAS WORKED ON THIS CHANNEL (learn from the high scorers, avoid what low scorers did):
{_examples(examples)}
{revision}
{SCENE_SPEC}

Return ONLY JSON:
{{"title": "<= 70 chars, includes a strong keyword", "hook_type": "{choices['hook_type']}",
 "script": "full narration text", "scenes": [...],
 "description": "2-3 sentence YouTube description (no links)", "hashtags": ["#tech", "...max 6"],
 "caption": "Instagram caption, 1-2 lines + hashtags",
 "sources": [{{"title": "...", "url": "https://..."}}],
 "fact_check": ["each fact used -> which source supports it"]}}"""
    data = llm.ask_json(
        "You are the head writer of a fast, trustworthy tech news Shorts channel. You verify facts with web search before writing.",
        prompt, web_search=True)
    return validate(data, choices)


def validate(s: dict, choices: dict) -> dict:
    for k in ("title", "script", "scenes"):
        if not s.get(k):
            raise ValueError(f"script missing '{k}'")
    s["script"] = re.sub(r"\s+", " ", s["script"]).strip()
    s["hook_type"] = choices["hook_type"]
    s.setdefault("hashtags", ["#tech", "#technews", "#shorts"])
    s.setdefault("description", s["title"])
    s.setdefault("caption", s["title"])
    s.setdefault("sources", [])
    allowed = {"stat", "bars", "ratio", "compare", "checklist", "statement", "cta"}
    scenes = [sc for sc in s["scenes"] if isinstance(sc, dict) and sc.get("type") in allowed]
    if not scenes or scenes[-1]["type"] != "cta":
        scenes.append({"type": "cta", "start": "Follow for", "text": "FOLLOW",
                       "lines": ["Tech news that matters", "for your career"]})
    s["scenes"] = scenes
    return s


# ---------------------------------------------------------------- cartoon-host ("pickle") style
PICKLE_STYLE = """VOICE & PERSONALITY
You are a tired, sarcastic, funny Indian software engineer (a cartoon character) ranting to the viewer like a
friend who has seen too much corporate nonsense. Short punchy sentences. Deadpan jokes.
SWEARING IS REQUIRED - this channel's voice is foul-mouthed like popular adult comedy-explainer Shorts:
- use 5-7 swear words spread across the whole video ("ass", "damn", "hell", "shit", "bullshit", "pissed", "crap");
- use exactly ONE strong one ("fuck" / "fucked" / "fucking"), placed on a punchline after the first 5 seconds;
- every countdown item's punchline should land with a swear word or a rude joke.
Never use slurs, never insult groups of people (by religion, caste, gender, nationality etc.), never be hateful
toward the viewer. Swear at situations, companies, bosses, HR, layoffs, bad code - not at people's identity.

FORMAT
- Prefer a countdown: "Top 5 ..." or "Top 3 ..." items, each item starting with "Number five:", "Number four:" ...
  "And number one:". If the topic doesn't fit a list, do a story rant in 4-6 beats instead (no numbers).
- FIRST LINE = a scroll-stopper: a problem, shock or dare aimed at the viewer, never a news-anchor opening.
  Good: "A recruiter just looked at your resume for 7 seconds. And rejected your ass." /
        "You got a better offer. Great. Now wait 90 days." / "Ask ChatGPT how many R's are in strawberry."
  Bad: "Infosys announced today that..." / "In this video we will discuss..."
  For countdown videos, the list is announced in the first or second sentence.
- Every item: one line of fact/situation + one sarcastic punchline.
- End with: "Follow {name}, before <a short joke tied to the topic>."
- {lo}-{hi} words total. Write numbers the way they are spoken ("five", "two lakh").
- Facts must be TRUE and verified with web search. Jokes are opinion; facts are not.
"""

PICKLE_SPEC = """Also return a visual plan:
- "card": the title card shown for the first 3 seconds: {"top": "TOP 5 SIGNS", "mid": "YOUR COMPANY IS ABOUT TO", "big": "FIRE YOU"} (short, ALL CAPS ok)
- "beats": 4-7 beats in order. beat 1 starts at the first word. Each beat:
   {"start": "EXACT first 2-4 words of the narration where this beat begins (copied verbatim)",
    "label": "#5" for countdown items (or "" for none),
    "image_prompt": "a vivid, funny, concrete scene for the background, described for an image generator: who/what/where,
                     cartoon style, NO text or logos or real people's names in the image"}
   The last beat starts at "Follow".
- "shock_words": 4-8 single words from the narration where the host should look shocked (punchlines, ALL the swear words, big reveals)
- "hot_words": 4-10 single words to highlight in yellow captions
"""


def write_pickle(topic: dict, choices: dict, examples: list[dict], edit_note: str | None = None,
                 previous: dict | None = None) -> dict:
    lo, hi = LENGTHS[choices["length"]]
    revision = ""
    if previous:
        revision = f"\nThis is a REVISION. Previous script:\n{previous.get('script')}\n" \
                   f"Reviewer's instruction: {edit_note or 'Write a clearly different, funnier version.'}\n"
    prompt = f"""Write one YouTube Short / Instagram Reel for "{CFG['channel']['name']}".
Audience: {CFG['channel']['audience']}. Language: English.

TOPIC: {topic['headline']}
ANGLE / takeaway: {topic.get('angle', '')}
Leads: {json.dumps(topic.get('source_links', []))}
Suggested searches: {json.dumps(topic.get('search_queries', []))}

FIRST use web search to verify every fact you will use. Never invent quotes, numbers or events.

{PICKLE_STYLE.format(name=CFG['channel']['name'], lo=lo, hi=hi)}
WHAT HAS WORKED ON THIS CHANNEL:
{_examples(examples)}
{revision}
{PICKLE_SPEC}
Return ONLY JSON:
{{"title": "5 WORDS OR FEWER, curiosity-driven, talks to the viewer, NO colon, no 'What it means', e.g. 'Your resume dies in 7 seconds', 'Why ChatGPT can't count', 'Notice period is a trap'", "hook_type": "{choices['hook_type']}",
 "script": "full narration", "card": {{...}}, "beats": [...], "shock_words": [...], "hot_words": [...],
 "description": "2-3 sentence YouTube description", "hashtags": ["#shorts", "...max 6"],
 "caption": "Instagram caption, 1-2 lines + hashtags",
 "sources": [{{"title": "...", "url": "https://..."}}], "fact_check": ["fact -> source"]}}"""
    data = llm.ask_json("You write viral, funny, factually accurate tech/career Shorts. You verify facts with web search.",
                        prompt, web_search=True)
    return validate_pickle(data, choices)


def validate_pickle(s: dict, choices: dict) -> dict:
    for k in ("title", "script", "beats"):
        if not s.get(k):
            raise ValueError(f"script missing '{k}'")
    s["script"] = re.sub(r"\s+", " ", s["script"]).strip()
    if ":" in s["title"]:  # "X: Y" news-style titles -> keep the meatier half
        a, b = (x.strip() for x in s["title"].split(":", 1))
        s["title"] = a if len(a.split()) >= 3 else b
    if len(s["title"].split()) > 7:  # keep titles short even if the writer ignores the rule
        s["title"] = " ".join(s["title"].split()[:6])
    s["hook_type"] = choices["hook_type"]
    s["style"] = "pickle"
    beats = [b for b in s["beats"] if isinstance(b, dict) and b.get("image_prompt")]
    if not beats:
        raise ValueError("no usable beats")
    first = " ".join(s["script"].split()[:3])
    beats[0]["start"] = first
    for b in beats:
        b["label"] = str(b.get("label") or "").strip()
    s["beats"] = beats[:8]
    s.setdefault("card", {})
    s["shock_words"] = [str(w) for w in s.get("shock_words", [])][:10]
    s["hot_words"] = [str(w) for w in s.get("hot_words", [])][:12]
    s.setdefault("hashtags", ["#shorts", "#tech", "#corporatelife"])
    s.setdefault("description", s["title"])
    s.setdefault("caption", s["title"])
    s.setdefault("sources", [])
    s.setdefault("scenes", [])
    return s
