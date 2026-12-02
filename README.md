# Neural Pulse

An automated Shorts/Reels channel about tech news for Indian students and young developers.

It runs itself on GitHub Actions. Each day it finds trending tech topics, writes fact-checked scripts and sends them
to you on Telegram. You approve one with a tap. It then renders the video (motion graphics, Indian-English voice,
word-by-word captions), posts it to **YouTube Shorts + Instagram Reels** at the best time, and reads the views and
comments afterwards. It learns from those numbers which hooks, lengths, posting times and topics work best.

```
 07:00 IST daily       every hour                         09:00 IST daily
 ┌──────────────┐     ┌──────────────────────────────┐   ┌───────────────────────────┐
 │ jobs.draft   │ ──▶ │ jobs.process                 │──▶│ jobs.analytics            │
 │ trends →     │     │ your Telegram taps →         │   │ views/likes/comments →    │
 │ Claude writes│     │ render → publish at its slot │   │ score → learner updates → │
 │ + fact-checks│     │                              │   │ next drafts get better    │
 └──────────────┘     └──────────────────────────────┘   └───────────────────────────┘
```

**You only do one thing day to day:** tap ✅ / 🔁 / ❌ on drafts in Telegram, or reply to a draft with changes
("make the hook stronger"). That takes about 2 minutes a day.

---

## One-time setup (≈45 minutes)

### 1. YouTube channel
The Google account connected in Composio **has no YouTube channel yet**.
1. Go to <https://www.youtube.com/account> and sign in with **that same Google account**, then choose **Create a channel**. Name it **Neural Pulse**.
2. Upload the logo/banner later. Leave the channel's "made for kids" setting as **No**.
3. If you'd rather make it a separate *Brand Account*, reconnect YouTube in Composio afterwards and pick the Neural Pulse channel on the consent screen.

### 2. Instagram
1. Create the Instagram account (for example **@neuralpulse.in**).
2. Switch it to a professional account: **Settings → Account type and tools → Switch to professional account → Creator** (category: *Science & Technology*).
3. Connect it in Composio. Ask Claude for a fresh link, or go to <https://dashboard.composio.dev> → Connect apps → Instagram.

### 3. Telegram bot (your approval inbox)
1. In Telegram, message **@BotFather** → `/newbot` → name it *Neural Pulse Studio*. Copy the **token**.
2. Send any message (e.g. "hi") to your new bot.
3. Open `https://api.telegram.org/bot<TOKEN>/getUpdates` in a browser and copy `"chat":{"id": ...}`. That number is your **chat id**.

### 4. API keys
| Secret | Where to get it | Cost |
|---|---|---|
| `CLAUDE_CODE_OAUTH_TOKEN` | On your laptop: install Claude Code, run `claude setup-token`, log in, copy the token (valid 1 year) | included in your Claude subscription |
| `COMPOSIO_API_KEY` | <https://dashboard.composio.dev> → Settings → API keys | free tier is enough to start |
| `COMPOSIO_USER_ID` | Composio dashboard → Connected accounts → the *User ID* column for your YouTube/Instagram connections (often `default`) | — |
| `TELEGRAM_BOT_TOKEN` | step 3 | free |
| `TELEGRAM_CHAT_ID` | step 3 | free |

Scripts are written by Claude Code running on your **Claude subscription**, so no API credit is needed. To switch to the pay-as-you-go
API instead, set `llm.provider: anthropic_api` in `config.yaml` and add an `ANTHROPIC_API_KEY` secret.

Optional: `COMPOSIO_YOUTUBE_ACCOUNT_ID` and `COMPOSIO_INSTAGRAM_ACCOUNT_ID` (the `ca_...` ids). Use them only if you have more than one account connected.

The voice is Microsoft's free Indian-English neural voice (`en-IN-PrabhatNeural`). If that service is ever down, the pipeline switches to ElevenLabs through Composio automatically (≈ ₹5 per video).

### 5. Put the code on GitHub
```bash
cd neural-pulse
git init && git add . && git commit -m "Neural Pulse pipeline"
git branch -M main
git remote add origin https://github.com/<you>/neural-pulse.git
git push -u origin main
```
**Public repo is recommended.** GitHub Actions minutes are unlimited for public repos, and your secrets stay hidden either way.
A private repo also works on the free plan's 2,000 minutes/month, but it's close to the limit.

Then go to **Settings → Secrets and variables → Actions → New repository secret** and add each secret from step 4.

### 6. Check everything
Go to **Actions → Check setup → Run workflow**. It tests Telegram, Claude, Composio, the YouTube channel and Instagram.
It then renders a test video and sends it to your Telegram (nothing is posted publicly). Fix anything marked ❌ and run it again.

### 7. Go live
Go to **Actions → Draft videos → Run workflow**. Within a few minutes, a storyboard and script arrive on Telegram. Tap ✅.
The scheduled workflows take over from there.

---

## Daily control (Telegram)
| Action | How |
|---|---|
| Approve a draft | ✅ button → scheduled for the next good slot (12:30 / 18:30 / 21:00 IST) |
| Ask for a different version | 🔁 button |
| Ask for specific changes | **Reply** to the draft message with your instructions |
| Kill a draft | ❌ button |
| See the queue | `/status` |
| Make a draft right now | `/draft` |
| Stop everything | `/pause` · `/resume` |
| What the learner has found | `/report` |

You also get: a copy of every published video with its links, a daily list of scored videos, warnings when viewers point out an error,
and a weekly report every Monday.

## How it avoids getting flagged or demonetized
- **Original content only.** Trending items are used as *topics*. No other creator's footage or audio is reused. Each video has its own
  script with an opinion or takeaway, its own motion graphics, and its own narration.
- **Facts are verified** with web search before writing. Sources go in the description, and you review every script.
- **Variety.** Hook styles, lengths and scene types rotate, so it doesn't look like a template farm.
- **Human in the loop.** Nothing posts without your tap.
- The description says the narration is AI text-to-speech. YouTube and Meta ask creators to be open about synthetic media.

## How the learning works
Every video records the "arms" it used: **hook type** (question, shock stat, contrarian, mistake, news flash), **length**,
**posting slot** and **topic category**. After 72 hours, it gets a score from 0 to 1 (0.5 = channel average). The score is 70% views
compared with your channel's median, and 30% engagement rate (likes, comments ×2, shares/saves ×3).
Thompson sampling then favours arms that score well, while 20% of choices still explore. The best and worst scripts are shown to Claude as
examples when it writes the next ones. Comment requests are fed into topic selection.

## Tuning
Everything lives in `config.yaml`: topics, categories, posting slots, voice, model and exploration rate.

## Local development
```bash
pip install -r requirements.txt
python -m tests.test_offline          # full pipeline with all services mocked (renders a real video)
python -m jobs.check_setup            # needs the env vars from step 4
```

## Files
```
config.yaml            channel settings
np/trends.py           Google News + YouTube + Hacker News (+Reddit) → Claude picks topics
np/script.py           fact-checked script + scene plan (Claude with web search)
np/tts.py              Indian-English voice + word timings, aligned to the script text
np/render/video.py     motion-graphics renderer (stat, bars, ratio, compare, checklist, statement, cta scenes)
np/publish.py          YouTube Shorts + Instagram Reels via Composio
np/analytics.py        metrics + comment mining
np/learner.py          scoring + Thompson-sampling bandit + posting schedule
jobs/                  draft / process / analytics / check_setup entry points
.github/workflows/     schedules
data/                  state (committed back by the bot)
```
