"""Restore the authed render-sandbox runner from its snapshot so a turn
already queued on that runner can drain during a flush.

Uses the Render SDK (sandboxes), not the toolbox MCP. The snapshot is
filesystem-only, so `delta runner serve` is not running after a restore and
must be started here; the readiness gate greps the serve log for the online
line so a no-drain result is never confused with "the runner never came up".
"""
import time

from replay import now

# Start serve detached so it outlives the exec shell; empty the log first so
# the readiness gate cannot match a stale "online" line from an earlier run.
SERVE = (
    'export PATH="$HOME/.local/bin:$PATH"; '
    ': > /tmp/serve.log; '
    'setsid nohup delta runner serve --name {name} >/tmp/serve.log 2>&1 & '
    'disown || true; echo launched'
)
ONLINE_CHECK = 'grep -aq "Runner is online" /tmp/serve.log && echo ONLINE || echo WAITING'


def _text(events):
    out = []
    for event in events:
        for attr in ("data", "text", "output", "message", "stdout"):
            value = getattr(event, attr, None)
            if isinstance(value, str):
                out.append(value)
                break
    return "".join(out)


class SandboxRunner:
    """Context manager. Restores the sandbox from its snapshot and starts the
    runner on enter, terminates the sandbox on exit (even on error), so the
    runner that the fork is pinned to is live for the whole `with` body."""

    def __init__(self, render, record, *, owner, snapshot, name,
                 clock=time.monotonic, sleep=time.sleep,
                 online_timeout=120, lifetime_seconds=3600):
        self.render = render
        self.record = record
        self.owner = owner
        self.snapshot = snapshot
        self.name = name
        self.clock = clock
        self.sleep = sleep
        self.online_timeout = online_timeout
        self.lifetime_seconds = lifetime_seconds
        self.sandbox_id = None

    def _exec(self, command):
        return _text(self.render.sandboxes.exec(self.sandbox_id, command, owner_id=self.owner))

    def _terminate(self):
        if self.sandbox_id:
            self.render.sandboxes.terminate(self.sandbox_id, owner_id=self.owner)
            self.record["sandbox_terminated_at"] = now()
            self.sandbox_id = None

    def __enter__(self):
        sandbox = self.render.sandboxes.create(
            name=self.name, owner_id=self.owner, snapshot_id=self.snapshot,
            idle_timeout_seconds=self.lifetime_seconds,
            timeout_seconds=self.lifetime_seconds, wait=True)
        self.sandbox_id = getattr(sandbox, "id", None)
        self.record["sandbox_id"] = self.sandbox_id
        # If serve never comes online, __enter__ raises -- and Python does not
        # call __exit__ for a context whose __enter__ raised -- so tear the
        # sandbox down here rather than leak it to the lifetime backstop.
        try:
            self._exec(SERVE.format(name=self.name))
            deadline = self.clock() + self.online_timeout
            while self.clock() < deadline:
                if "ONLINE" in self._exec(ONLINE_CHECK):
                    self.record["runner_online_at"] = now()
                    return self
                self.sleep(3)
            raise TimeoutError("render-sandbox runner did not come online")
        except BaseException:
            self._terminate()
            raise

    def __exit__(self, *exc):
        self._terminate()
        return False
