"""Conservative, opt-in SportsMatrix application updater.

A dedicated systemd oneshot runs this as the unprivileged scoreboard user.
The only privileged operations are fixed service restarts through sudoers.
No branch, path, or shell command comes from a web request.
"""
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHANNEL = "refs/heads/channel/preview"
TRACKING = "refs/remotes/origin/channel/preview"
STATE = ROOT / "output" / "update_status.json"
LOCK = ROOT / "output" / "update.lock"
LOG = ROOT / "output" / "update.log"
EXPECTED_REMOTE = re.compile(
    r"^(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
    r"haynesbroadcast/sportsmatrixv2(?:\.git)?/?$"
)
WORKER_RESTART = ["sudo", "-n", "/usr/bin/systemctl", "restart",
                  "sportsmatrix-v2-worker.service"]
WEB_RESTART = ["sudo", "-n", "/usr/bin/systemctl", "restart",
               "sportsmatrix-v2-web.service"]


class UpdateError(Exception):
    pass


def run(args, timeout=45):
    """No shell, no user-controlled arguments; bound command execution."""
    result = subprocess.run(args, cwd=ROOT, capture_output=True,
                            text=True, timeout=timeout, check=False)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()[-1200:]
        raise UpdateError("{} failed: {}".format(args[0], detail or result.returncode))
    return result.stdout.strip()


def write_status(phase, message, **extra):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    payload = {"phase": phase, "message": message, "updated_at": time.time()}
    payload.update(extra)
    temp = STATE.with_suffix(".tmp")
    temp.write_text(json.dumps(payload) + "\n")
    os.replace(temp, STATE)


def read_status():
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError, TypeError):
        return {"phase": "idle", "message": "No update has run yet"}


def check_remote():
    remote = run(["git", "remote", "get-url", "origin"], timeout=5)
    if not EXPECTED_REMOTE.fullmatch(remote):
        raise UpdateError("Git origin is not the approved SportsMatrix repository")
    return remote


def check_latest():
    """Read-only availability check; never modify the working tree."""
    check_remote()
    current = run(["git", "rev-parse", "HEAD"], timeout=5)
    result = run(["git", "ls-remote", "--exit-code", "origin", CHANNEL],
                 timeout=12)
    parts = result.split()
    if not parts:
        raise UpdateError("Update channel returned no commit")
    target = parts[0]
    if not re.fullmatch(r"[0-9a-f]{40,64}", target):
        raise UpdateError("Invalid update channel response")
    return {"current_commit": current[:12], "latest_commit": target[:12],
            "available": current != target, "channel": "preview"}


def _record(message):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as out:
        out.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")


def apply_update():
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCK.open("a+") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 1
        old = None
        moved = False
        try:
            write_status("running", "Checking repository and local changes")
            check_remote()
            # Generated frames were tracked by some early revisions.
            # Ignore those routine pixel changes, but never overwrite them:
            # git merge --ff-only will still refuse a conflicting file.
            dirty = run(["git", "status", "--porcelain", "--untracked-files=no",
                         "--", ".", ":(exclude)output/**"])
            if dirty:
                raise UpdateError("Local tracked files have changes; update stopped to protect them")
            old = run(["git", "rev-parse", "HEAD"], timeout=5)
            write_status("running", "Downloading approved update")
            run(["git", "fetch", "--no-tags", "origin",
                 "+" + CHANNEL + ":" + TRACKING], timeout=90)
            target = run(["git", "rev-parse", TRACKING], timeout=5)
            if target == old:
                write_status("current", "Already running the latest approved build",
                             commit=old[:12])
                return 0
            # Never jump to an unrelated branch or silently discard local commits.
            write_status("running", "Installing approved update")
            run(["git", "merge", "--ff-only", TRACKING], timeout=30)
            moved = True
            write_status("testing", "Installing dependencies and running tests")
            run([str(ROOT / ".venv/bin/python"), "-m", "pip", "install",
                 "-r", "requirements.txt"], timeout=150)
            run([str(ROOT / ".venv/bin/python"), "-m", "unittest",
                 "discover", "-s", "tests", "-v"], timeout=240)
            write_status("restarting", "Tests passed; restarting scoreboard worker")
            run(WORKER_RESTART, timeout=30)
            # Mark complete before restarting the web process so polling
            # resumes with the correct result after its brief interruption.
            write_status("success", "Update installed; services restarting",
                         previous_commit=old[:12], commit=target[:12])
            run(WEB_RESTART, timeout=30)
            _record("Updated {} -> {}".format(old[:12], target[:12]))
            return 0
        except (UpdateError, subprocess.TimeoutExpired, OSError) as exc:
            message = str(exc)
            _record("Update failed: " + message)
            if moved and old:
                try:
                    run(["git", "reset", "--hard", old], timeout=30)
                    run(WORKER_RESTART, timeout=30)
                    run(WEB_RESTART, timeout=30)
                    message += "; previous code restored"
                except (UpdateError, subprocess.TimeoutExpired, OSError) as rollback:
                    message += "; rollback needs attention: " + str(rollback)
            write_status("failed", message[:400])
            return 1


if __name__ == "__main__":
    if sys.argv[1:] == ["apply"]:
        sys.exit(apply_update())
    raise SystemExit("Usage: python -m sportsmatrix.updater apply")
