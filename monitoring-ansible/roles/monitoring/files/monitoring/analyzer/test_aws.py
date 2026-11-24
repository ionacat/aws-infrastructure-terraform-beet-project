"""AWS 확장: 사내 포화 → EventBridge 요청, AWS부터 회수, 노드 목록으로 완료 확인."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import actions
import aws_bridge
import card
import config
import decide
from test_worker_roles import metrics, GIB

A = decide.Action


def saturated(workers=("beet-k3s-w2", "beet-k3s-w3"), aws=()):
    m = metrics(workers)
    for name in aws:
        m.capacity["nodes"][name] = {"cpu": 2, "memory": 4 * GIB, "used_memory": .5 * GIB, "ready": True}
    m.capacity["demand"]["cpu"] = 7.5
    return m


class DecideTests(unittest.TestCase):
    def test_saturated_without_aws_stays_alert_only(self):
        with patch.object(config, "AWS_ENABLED", False):
            d = decide.decide(saturated(), decide.State(), time.time())
        self.assertEqual(d.action, A.SATURATED)

    def test_onprem_limit_requests_aws_node(self):
        with patch.object(config, "AWS_ENABLED", True):
            d = decide.decide(saturated(), decide.State(), time.time())
        self.assertEqual(d.action, A.ADD_AWS)
        self.assertEqual(d.target, "beet-aws-1")
        self.assertEqual(d.request["action"], "add")
        self.assertEqual(d.request["node"], "beet-aws-1")
        self.assertEqual(d.lead_min, config.LEAD_TIME_AWS_MIN)

    def test_host_safety_line_also_goes_to_aws(self):
        m = saturated(workers=("beet-k3s-w2",))
        m.capacity["host"]["free_memory"] = 4.6 * GIB
        with patch.object(config, "AWS_ENABLED", True):
            d = decide.decide(m, decide.State(), time.time())
        self.assertEqual(d.action, A.ADD_AWS)
        self.assertIn("안전 여유", d.reason)

    def test_aws_limit_reached_is_saturated(self):
        with patch.object(config, "AWS_ENABLED", True):
            m = saturated(aws=("beet-aws-1",))
            m.capacity["demand"]["cpu"] = 9.5     # AWS 노드까지 합친 용량(10코어)의 85% 초과
            d = decide.decide(m, decide.State(), time.time())
        self.assertEqual(d.action, A.SATURATED)
        self.assertIn("AWS", d.reason)

    def test_aws_node_does_not_stop_decisions(self):
        m = metrics(("beet-k3s-w2",))
        m.capacity["nodes"]["beet-aws-1"] = {"cpu": 2, "memory": 4 * GIB, "used_memory": 0, "ready": False}
        d = decide.decide(m, decide.State(), time.time())
        self.assertNotEqual(d.action, A.NO_DATA)
        self.assertEqual(m.aws_nodes, 0)   # NotReady는 용량에서 뺌

    def test_scale_in_removes_aws_first(self):
        m = metrics(("beet-k3s-w2", "beet-aws-1"))
        m.capacity["demand"] = {"cpu": .3, "memory": 1 * GIB}
        s, now = decide.State(), time.time()
        s.low_load_since = now - config.SCALE_IN_HOLD_SEC - 1
        s.capacity_nodes, s.capacity_seen = tuple(sorted(m.capacity["nodes"])), now
        d = decide.decide(m, s, now)
        self.assertEqual(d.action, A.REMOVE_AWS)
        self.assertEqual(d.target, "beet-aws-1")
        self.assertEqual(d.request["action"], "remove")


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = str(Path(self.tmp.name) / "aws-job.json")

    def tearDown(self):
        self.tmp.cleanup()

    def request(self, action="add"):
        return {"request_id": "r1", "action": action, "node": "beet-aws-1", "demand": {"cpu": 7.5}, "reason": "x"}

    def test_event_entry_format(self):
        e = aws_bridge.build_entry(self.request())
        self.assertEqual(e["Source"], config.AWS_EVENT_SOURCE)
        self.assertEqual(e["DetailType"], "BEET AWS Scale Out")
        detail = json.loads(e["Detail"])
        self.assertEqual((detail["action"], detail["node_name"], detail["request_id"]), ("add", "beet-aws-1", "r1"))

    def test_put_event_failure_raises(self):
        client = Mock()
        client.put_events.return_value = {"FailedEntryCount": 1, "Entries": [{"ErrorCode": "AccessDenied"}]}
        with self.assertRaises(RuntimeError):
            aws_bridge.put_event(self.request(), client=client)

    def test_add_completes_when_node_ready(self):
        t = aws_bridge.AwsTracker(self.file, sender=lambda r: "ev-1")
        t.start(1000, self.request())
        self.assertTrue(t.busy)
        self.assertIsNone(t.tick(1100, set(), {"beet-aws-1"}))        # 붙었지만 아직 NotReady
        ev = t.tick(1200, {"beet-aws-1"}, {"beet-aws-1"})
        self.assertEqual((ev.kind, ev.elapsed_sec, ev.worker), ("aws_add_done", 200, "beet-aws-1"))
        self.assertFalse(t.busy)

    def test_remove_completes_when_node_gone(self):
        t = aws_bridge.AwsTracker(self.file, sender=lambda r: "ev-2")
        t.start(0, self.request("remove"))
        self.assertIsNone(t.tick(60, set(), {"beet-aws-1"}))
        self.assertEqual(t.tick(90, set(), set()).kind, "aws_remove_done")

    def test_timeout_reports_failure(self):
        t = aws_bridge.AwsTracker(self.file, sender=lambda r: "ev-3")
        t.start(0, self.request())
        ev = t.tick(config.AWS_JOB_TIMEOUT_MIN * 60 + 1, set(), set())
        self.assertEqual(ev.kind, "aws_add_failed")
        self.assertFalse(t.busy)

    def test_job_survives_restart(self):
        aws_bridge.AwsTracker(self.file, sender=lambda r: "ev-4").start(0, self.request())
        again = aws_bridge.AwsTracker(self.file)
        self.assertTrue(again.busy)
        self.assertEqual(again.tick(30, {"beet-aws-1"}, {"beet-aws-1"}).kind, "aws_add_done")

    def test_result_cards_render(self):
        for kind in ("aws_add_done", "aws_add_failed", "aws_remove_done", "aws_remove_failed"):
            embed = card.result(aws_bridge.Event(kind, 300, "detail", worker="beet-aws-1"))
            self.assertIn("AWS 노드 beet-aws-1", embed["description"])


class ExecuteTests(unittest.TestCase):
    def test_live_add_aws_sends_event_once(self):
        tracker = Mock(busy=False)
        d = decide.Decision(A.ADD_AWS, "사내 포화", target="beet-aws-1", request={"action": "add", "node": "beet-aws-1"},
                            metrics=decide.Metrics(), lead_min=10)
        with patch.object(config, "AWS_ENABLED", True), patch.object(config, "LIVE_WORKER_SCALING", True), \
             patch.object(actions, "notify_discord"):
            self.assertTrue(actions.execute(d, Mock(busy=False), 100, tracker))
        tracker.start.assert_called_once_with(100, d.request)

    def test_busy_tracker_holds_new_request(self):
        tracker = Mock(busy=True, job={"op": "add", "node": "beet-aws-1"})
        d = decide.Decision(A.REMOVE_AWS, "회수", target="beet-aws-1", request={"action": "remove", "node": "beet-aws-1"})
        with patch.object(config, "AWS_ENABLED", True), patch.object(config, "LIVE_WORKER_SCALING", True), \
             patch.object(actions, "notify_discord") as notify:
            self.assertFalse(actions.execute(d, Mock(busy=False), 100, tracker))
        notify.assert_not_called()
        tracker.start.assert_not_called()

    def test_aws_disabled_is_alert_only(self):
        with patch.object(config, "AWS_ENABLED", False), patch.object(config, "LIVE_WORKER_SCALING", True):
            self.assertFalse(actions.is_live(A.ADD_AWS))


if __name__ == "__main__":
    unittest.main()
