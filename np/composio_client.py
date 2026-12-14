"""Thin wrapper around the Composio SDK.

Secrets used:
  COMPOSIO_API_KEY      - from https://dashboard.composio.dev (Settings -> API keys)
  COMPOSIO_USER_ID      - the Composio user id that owns your YouTube/Instagram connections
                          (run `python -m jobs.check_setup` to list them)
  COMPOSIO_YOUTUBE_ACCOUNT_ID / COMPOSIO_INSTAGRAM_ACCOUNT_ID - optional, pin specific
                          connected accounts (ca_...) if you have more than one.
"""
import time
from functools import lru_cache

from .config import OUT, env


class ComposioError(RuntimeError):
    pass


@lru_cache(maxsize=1)
def client():
    from composio import Composio

    return Composio(
        api_key=env("COMPOSIO_API_KEY"),
        dangerously_allow_auto_upload_download_files=True,
        file_upload_dirs=[str(OUT)],
    )


# Neural Pulse's own channel. Used to find the right YouTube connection when more than one
# channel is connected (e.g. the Wealth Bytes clip channel), so uploads never go to the wrong one.
NEURAL_PULSE_CHANNEL_ID = "UCdPZSQKZPx4HjLdt9cTonFQ"


@lru_cache(maxsize=1)
def _youtube_account() -> str:
    pinned = env("COMPOSIO_YOUTUBE_ACCOUNT_ID", required=False)
    want = env("COMPOSIO_YOUTUBE_CHANNEL_ID", required=False) or NEURAL_PULSE_CHANNEL_ID
    uid = env("COMPOSIO_USER_ID", required=False) or "default"
    res = client().connected_accounts.list(user_ids=[uid], toolkit_slugs=["youtube"], statuses=["ACTIVE"])
    ids = [pinned] if pinned else [getattr(a, "id", None) or a.get("id") for a in (getattr(res, "items", None) or res or [])]
    for ca in ids:
        try:
            r = client().tools.execute("YOUTUBE_LIST_CHANNELS", {"part": "id", "mine": True}, user_id=uid,
                                       connected_account_id=ca, dangerously_skip_version_check=True)
        except Exception as e:
            print(f"[composio] couldn't check YouTube account {ca}: {e}")
            continue
        if want in str(r.get("data")) and "UCCnNQGWtVj7wpwcD1aySeOw" not in str(r.get("data")):  # never the Wealth Bytes channel
            print(f"[composio] using YouTube account {ca} for channel {want}")
            return ca
    raise ComposioError(f"No connected YouTube account owns channel {want} (checked {ids}). "
                        "Refusing to upload so the video can't land on another channel.")


# Neural Pulse's own Instagram. A second account (@wealthbytes.clips) is connected for the clip channel,
# so uploads must pick this one by username, or reels can land on the wrong account.
NEURAL_PULSE_INSTAGRAM = "neural_pulse.in"


@lru_cache(maxsize=1)
def _instagram_account() -> str:
    pinned = env("COMPOSIO_INSTAGRAM_ACCOUNT_ID", required=False)
    uid = env("COMPOSIO_USER_ID", required=False) or "default"
    res = client().connected_accounts.list(user_ids=[uid], toolkit_slugs=["instagram"], statuses=["ACTIVE"])
    ids = [pinned] if pinned else [a.id for a in (getattr(res, "items", None) or [])]
    for ca in ids:
        try:
            r = client().tools.execute("INSTAGRAM_GET_USER_INFO", {"ig_user_id": "me", "fields": "id,username"},
                                       user_id=uid, connected_account_id=ca, dangerously_skip_version_check=True)
        except Exception as e:
            print(f"[composio] couldn't check Instagram account {ca}: {e}")
            continue
        if "wealthbytes.clips" not in str(r.get("data")) and f"'{NEURAL_PULSE_INSTAGRAM}'" in str(r.get("data")) or f'"{NEURAL_PULSE_INSTAGRAM}"' in str(r.get("data")):
            print(f"[composio] using Instagram account {ca} for @{NEURAL_PULSE_INSTAGRAM}")
            return ca
        print(f"[composio] Instagram account {ca} is not @{NEURAL_PULSE_INSTAGRAM}: {str(r)[:300]}")
    raise ComposioError(f"No connected Instagram account is @{NEURAL_PULSE_INSTAGRAM} (checked {ids}). "
                        "Refusing to post so the reel can't land on another account.")


def _account_for(slug: str) -> str | None:
    if slug.startswith("YOUTUBE_"):
        return _youtube_account()
    if slug.startswith("INSTAGRAM_"):
        return _instagram_account()
    return None


def run(slug: str, arguments: dict, *, instant: bool = False, retries: int = 2) -> dict:
    """Execute a Composio tool and return its `data` dict. Raises ComposioError on failure."""
    kwargs = {"user_id": env("COMPOSIO_USER_ID", required=False) or "default",
              "dangerously_skip_version_check": True}
    if instant:
        kwargs["connected_account_id"] = "instant_account"
    elif _account_for(slug):
        kwargs["connected_account_id"] = _account_for(slug)

    last = None
    for attempt in range(retries + 1):
        try:
            res = client().tools.execute(slug, arguments, **kwargs)
        except Exception as e:  # network / SDK errors
            last = str(e)
        else:
            if res.get("successful"):
                return res.get("data") or {}
            last = res.get("error") or "unknown error"
            # don't retry obvious caller errors
            if any(s in str(last) for s in ("400", "invalid", "Invalid", "required")):
                break
        time.sleep(3 * (attempt + 1))
    raise ComposioError(f"{slug} failed: {last}")


def dig(d, *keys, default=None):
    """Safely walk nested dicts/lists: dig(x, 'data', 0, 'id')."""
    cur = d
    for k in keys:
        try:
            cur = cur[k]
        except (KeyError, IndexError, TypeError):
            return default
    return cur
