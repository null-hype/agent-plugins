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
