"""Drive a live turn on a warmed Delta thread via the signed-in personal runner.

Unlike live_rerun.py (which calls OpenRouter HTTP directly and so is metered and
cannot use subscription models), this fires `delta thread send`. The turn then
executes ON the runner the thread is bound to (app-side "warming"), using
whatever model the thread / its subagents are pinned to -- subscription models
included. Proven 2026-12-02: send from a headless box -> turn on toolbox-host;
subagent pinned to openai-subscribed/gpt-6.2-sol accepted and ran there.
"""
import json
import os
import subprocess

from replay import now  # reuse the existing ISO-8601 helper

# build.sh installs the CLI next to this file (bin/delta); fall back to PATH.
_LOCAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin", "delta")
DELTA = os.environ.get("DELTA_BIN") or (_LOCAL if os.path.exists(_LOCAL) else "delta")


def _auth():
    """Headless sign-in. DELTA_CREDENTIALS = {"user_id","access_token"} JSON."""
    creds = os.environ.get("DELTA_CREDENTIALS")
    if not creds:
        return "no_credentials"
    # Idempotent: skip if already signed in in this data dir.
    if subprocess.run([DELTA, "auth", "status"], capture_output=True).returncode == 0:
        return "already"
    done = subprocess.run([DELTA, "auth", "login", "--with-credentials"],
                          input=creds, text=True, capture_output=True)
    return "ok" if done.returncode == 0 else f"login_failed:{done.stderr.strip()[:120]}"


def continue_thread(thread_id, prompt, controller_id):
    """Fire one continuation turn. Returns the send receipt + wake status."""
    started = now()
    auth = _auth()
    if auth not in ("ok", "already"):
        return {"verdict": "fail", "auth": auth, "started_at": started, "finished_at": now()}
    done = subprocess.run(
        [DELTA, "thread", "send", thread_id, "--from", controller_id],
        input=prompt, text=True, capture_output=True, timeout=120,
    )
    try:
        receipt = json.loads(done.stdout)
    except ValueError:
        receipt = {"raw": done.stdout[:200], "stderr": done.stderr[:200]}
    wake = (receipt.get("wake") or {}).get("status")
    return {
        "verdict": "pass" if done.returncode == 0 and wake == "answering" else "fail",
        "auth": auth, "thread_id": thread_id, "controller_id": controller_id,
        "message_id": receipt.get("message_id"), "wake": receipt.get("wake"),
        "started_at": started, "finished_at": now(),
    }
