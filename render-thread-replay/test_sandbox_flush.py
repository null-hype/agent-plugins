import unittest
from unittest.mock import Mock

from sandbox_flush import SandboxRunner


def _event(text):
    e = Mock()
    e.data = text
    return e


def _render(online_after, *, created_id="sbx-test"):
    """A fake Render whose exec returns WAITING until the Nth call, then ONLINE."""
    render = Mock()
    created = Mock()
    created.id = created_id
    render.sandboxes.create.return_value = created
    calls = {"n": 0}

    def fake_exec(sid, command, owner_id=None):
        if "runner serve" in command:
            return [_event("launched")]
        calls["n"] += 1
        return [_event("ONLINE") if calls["n"] >= online_after else _event("WAITING")]

    render.sandboxes.exec.side_effect = fake_exec
    return render


class SandboxFlushTest(unittest.TestCase):
    def test_comes_online_then_terminates(self):
        render = _render(online_after=2)
        record = {}
        clock = iter([0, 0, 3, 6, 9, 12])
        with SandboxRunner(render, record, owner="own", snapshot="snp", name="render-sandbox-runner",
                           clock=lambda: next(clock), sleep=Mock()):
            pass
        self.assertEqual(record["sandbox_id"], "sbx-test")
        self.assertIn("runner_online_at", record)
        self.assertIn("sandbox_terminated_at", record)
        render.sandboxes.terminate.assert_called_once_with("sbx-test", owner_id="own")

    def test_terminates_even_if_never_online(self):
        render = _render(online_after=999)
        record = {}
        clock = iter([0, 0, 200, 400])  # blow past the 120s online_timeout
        with self.assertRaises(TimeoutError):
            with SandboxRunner(render, record, owner="own", snapshot="snp", name="r",
                               clock=lambda: next(clock), sleep=Mock()):
                pass
        # the sandbox is still torn down on the way out
        render.sandboxes.terminate.assert_called_once_with("sbx-test", owner_id="own")
        self.assertIn("sandbox_terminated_at", record)

    def test_serve_started_with_the_pinned_runner_name(self):
        render = _render(online_after=1)
        with SandboxRunner(render, {}, owner="own", snapshot="snp", name="render-sandbox-runner",
                           clock=lambda: 0, sleep=Mock()):
            pass
        serve_cmds = [c.args[1] for c in render.sandboxes.exec.call_args_list
                      if "runner serve" in c.args[1]]
        self.assertTrue(serve_cmds)
        self.assertIn("--name render-sandbox-runner", serve_cmds[0])


if __name__ == "__main__":
    unittest.main()
