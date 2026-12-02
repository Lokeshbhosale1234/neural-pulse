"""Claude helpers for writing scripts, picking topics and reading comments.

Two ways to reach Claude, chosen by `llm.provider` in config.yaml:
  claude_code   - runs the Claude Code CLI headless with your Claude subscription.
                  Secret: CLAUDE_CODE_OAUTH_TOKEN (create it locally with `claude setup-token`).
  anthropic_api - the pay-as-you-go Claude API. Secret: ANTHROPIC_API_KEY.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile

from .config import CFG, env

JSON_FIX = "Return ONLY the valid JSON contained in / implied by this text, no prose:\n\n"


def extract_json(text: str):
    """Pull the last JSON object/array out of a model response."""
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", text, re.S)
    candidates = fenced[::-1] or []
    if not candidates:
        start = min([i for i in (text.find("{"), text.find("[")) if i != -1], default=-1)
        if start != -1:
            end = max(text.rfind("}"), text.rfind("]"))
            candidates = [text[start:end + 1]]
    for c in candidates:
        try:
            return json.loads(c)
        except json.JSONDecodeError:
            continue
    raise ValueError("No valid JSON found in model output:\n" + text[-1500:])


# ------------------------------------------------------------------ Claude Code (subscription)
def _claude_code(system: str, prompt: str, web_search: bool) -> str:
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("Claude Code CLI not found. Install it with: npm install -g @anthropic-ai/claude-code")
    env("CLAUDE_CODE_OAUTH_TOKEN")  # fail early with a clear message if the secret is missing
    lcfg = CFG["llm"]
    cmd = [exe, "-p", prompt,
           "--output-format", "json",
           "--model", lcfg.get("claude_code_model", "sonnet"),
           "--append-system-prompt", system,
           "--max-turns", str(lcfg.get("claude_code_max_turns", 20)),
           # read-only: it may search the web, but never touch files or run commands
           "--disallowedTools", "Bash,Edit,Write,NotebookEdit,Task"]
    if web_search and lcfg.get("use_web_search", True):
        cmd += ["--allowedTools", "WebSearch,WebFetch"]
    run_env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}  # make sure the subscription is used
    with tempfile.TemporaryDirectory() as cwd:  # empty folder: no repo files in its context
        proc = subprocess.run(cmd, cwd=cwd, env=run_env, capture_output=True, text=True,
                              timeout=lcfg.get("claude_code_timeout", 900))
    out = proc.stdout.strip()
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        raise RuntimeError(f"Claude Code failed (exit {proc.returncode}): {(proc.stderr or out)[-800:]}")
    if data.get("is_error") or data.get("subtype") not in (None, "success"):
        raise RuntimeError(f"Claude Code error: {str(data.get('result') or data)[:800]}")
    return data.get("result") or ""


# ------------------------------------------------------------------ Claude API (pay-as-you-go)
def _anthropic_api(system: str, prompt: str, web_search: bool, max_tokens: int) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=env("ANTHROPIC_API_KEY"))
    lcfg = CFG["llm"]
    kwargs = dict(model=lcfg["model"], max_tokens=max_tokens, system=system,
                  messages=[{"role": "user", "content": prompt}])
    if web_search and lcfg.get("use_web_search", True):
        kwargs["tools"] = [{"type": lcfg.get("web_search_tool", "web_search_20250305"),
                            "name": "web_search", "max_uses": 6}]
    try:
        msg = client.messages.create(**kwargs)
    except Exception as e:
        if "tools" not in kwargs:
            raise
        print(f"[llm] web search failed ({e}); retrying without it")
        kwargs.pop("tools")
        msg = client.messages.create(**kwargs)
    turns, messages = 0, kwargs["messages"]
    while getattr(msg, "stop_reason", "") == "pause_turn" and turns < 3:  # web search can pause mid-turn
        messages = messages + [{"role": "assistant", "content": msg.content}]
        msg = client.messages.create(**{**kwargs, "messages": messages})
        turns += 1
    return "".join(getattr(b, "text", "") for b in msg.content if getattr(b, "type", "") == "text")


# ------------------------------------------------------------------ public
def ask(system: str, prompt: str, *, web_search: bool = False, max_tokens: int | None = None) -> str:
    lcfg = CFG["llm"]
    if lcfg.get("provider", "claude_code") == "anthropic_api":
        return _anthropic_api(system, prompt, web_search, max_tokens or lcfg["max_tokens"])
    return _claude_code(system, prompt, web_search)


def ask_json(system: str, prompt: str, *, web_search: bool = False, max_tokens: int | None = None):
    """Ask Claude for a JSON answer. With web_search=True it verifies facts online first."""
    text = ask(system, prompt, web_search=web_search, max_tokens=max_tokens)
    try:
        return extract_json(text)
    except ValueError:
        return extract_json(ask("Output JSON only.", JSON_FIX + text, max_tokens=max_tokens))
