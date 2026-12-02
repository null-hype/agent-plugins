import unittest
from unittest.mock import Mock, call

from lifecycle import calibrate


class LifecycleTest(unittest.TestCase):
    def test_starts_and_confirms_shutdown(self):
        tool = Mock(side_effect=[
            {"status": "TERMINATED"}, {},
            {"status": "RUNNING", "ready": True},
            {"status": "RUNNING"}, {}, {"status": "TERMINATED"},
        ])
        record = {}
        calibrate(tool, record)
        self.assertEqual(tool.call_args_list, [
            call("host_status"), call("host_start"), call("host_status"),
            call("host_status"), call("host_stop"), call("host_status"),
        ])
        self.assertIn("ready_at", record)
        self.assertIn("terminated_at", record)

    def test_leaves_active_host_alone(self):
        tool = Mock(return_value={"status": "RUNNING"})
        with self.assertRaisesRegex(RuntimeError, "active host"):
            calibrate(tool, {})
        tool.assert_called_once_with("host_status")

    def test_cleans_up_after_readiness_failure(self):
        tool = Mock(side_effect=[
            {"status": "TERMINATED"}, {}, OSError("readiness check failed"),
            {"status": "RUNNING"}, {}, {"status": "TERMINATED"},
        ])
        record = {}
        with self.assertRaises(OSError):
            calibrate(tool, record)
        self.assertIn(call("host_stop"), tool.call_args_list)
        self.assertIn("terminated_at", record)


    def test_pause_holds_between_ready_and_stop(self):
        from unittest.mock import Mock as M
        tool = M(side_effect=[
            {"status": "TERMINATED"}, {},
            {"status": "RUNNING", "ready": True},
            {"status": "RUNNING"}, {}, {"status": "TERMINATED"},
        ])
        sleep = M()
        record = {}
        calibrate(tool, record, sleep=sleep, pause_seconds=120)
        # the only sleep in this path is the steering pause
        sleep.assert_called_once_with(120)
        self.assertEqual(record["pause_seconds"], 120)
        self.assertIn("resumed_at", record)
        # host is still torn down afterwards
        self.assertIn(call("host_stop"), tool.call_args_list)
        self.assertIn("terminated_at", record)


    def test_workspace_up_brings_runner_online_before_dwell(self):
        from unittest.mock import Mock as M
        tool = M(side_effect=[
            {"status": "TERMINATED"}, {},
            {"status": "RUNNING", "ready": True},
            {},                                   # workspace_up
            {"state": "Running"},                 # workspace_status
            {"status": "RUNNING"}, {}, {"status": "TERMINATED"},
        ])
        sleep = M()
        record = {}
        calibrate(tool, record, sleep=sleep, pause_seconds=180, workspace="delta-runner")
        # runner is brought up and confirmed Running, then we dwell, then tear down
        self.assertIn(call("workspace_up", {"name": "delta-runner"}), tool.call_args_list)
        self.assertIn(call("workspace_status", {"name": "delta-runner"}), tool.call_args_list)
        self.assertIn("workspace_up_at", record)
        self.assertIn("workspace_running_at", record)
        sleep.assert_called_once_with(180)
        self.assertIn(call("host_stop"), tool.call_args_list)
        self.assertIn("terminated_at", record)
