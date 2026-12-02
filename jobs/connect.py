"""Link YouTube and Instagram to your Composio *project* (the one your ak_ API key belongs to).

Run from GitHub: Actions -> Connect accounts -> Run workflow.
For each platform that isn't connected yet, it sends you a sign-in link on Telegram.
Open the link, approve, then run "Check setup" again.
"""
import os

from np import telegram as tg
from np.composio_client import client

TOOLKITS = {"youtube": "YouTube (sign in with the Google account that owns the Neural Pulse channel)",
            "instagram": "Instagram (log in as @neural_pulse.in)"}


def main() -> None:
    user_id = os.environ.get("COMPOSIO_USER_ID") or "default"
    c = client()
    lines = []
    for slug, label in TOOLKITS.items():
        active = c.connected_accounts.list(user_ids=[user_id], toolkit_slugs=[slug], statuses=["ACTIVE"])
        items = getattr(active, "items", []) or []
        if items:
            lines.append(f"✅ {label.split(' (')[0]} is already connected ({items[0].id})")
            continue
        auth_config_id = c.toolkits._get_auth_config_id(toolkit=slug)  # finds or creates Composio-managed auth
        req = c.connected_accounts.link(user_id, auth_config_id)        # Connect Link (replaces the old initiate)
        lines.append(f"\U0001F517 <b>Connect {tg.esc(label)}</b>\n{tg.esc(req.redirect_url)}")
    msg = "<b>Composio connections</b> (links expire in about 10 minutes)\n\n" + "\n\n".join(lines)
    msg += "\n\nWhen both show as connected, run <b>Check setup</b> again."
    print(msg)
    tg.send(msg)


if __name__ == "__main__":
    main()
