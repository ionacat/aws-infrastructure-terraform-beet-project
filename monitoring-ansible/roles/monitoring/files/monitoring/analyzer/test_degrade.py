"""용량 지표가 끊기거나 호스트가 과밀할 때의 판단 — 실행: cd monitoring/analyzer && python3 -m unittest -v"""
import time
import unittest
from unittest.mock import patch

import card
import config
import decide
import prom
from test_worker_roles import metrics

SOON = {"earliest": 3.0, "expected": 5.0, "latest": 7.0, "resource": "CPU"}


class DegradeTest(unittest.TestCase):
    def test_용량_지표를_못_읽어도_주기는_계속(self):
        with patch.object(prom, "capacity_context", side_effect=RuntimeError("Physical host or cloud exporter is down")):
            self.assertIsNone(prom._capacity_or_none([]))

    @patch.object(config, "LIVE_WORKER_SCALING", True)
    def test_용량_지표_없이_증설이_필요하면_보류_알림(self):
        m = decide.Metrics(requests_saturation=SOON, cpu_requests_now=0.8, openstack_quota_used=0.3,
                           host_mem_avail_gb=9.0)
        d = decide.decide(m, decide.State(), time.time())
        self.assertEqual(d.action, decide.Action.SATURATED)
        self.assertIn("용량 지표를 못 읽어", d.reason)
        self.assertIn("용량 지표를 못 읽어", card.build(d)["description"])

    @patch.object(config, "LIVE_WORKER_SCALING", True)
    def test_용량_지표_없이는_회수도_보류(self):
        s, t0 = decide.State(), time.time()
        m = decide.Metrics(cpu_requests_now=0.1, vm3_nodes=1, steal_by_vm={"w1": 0.01})
        decide.decide(m, s, t0)
        d = decide.decide(m, s, t0 + config.SCALE_IN_HOLD_SEC + 1)
        self.assertEqual(d.action, decide.Action.NONE)
        self.assertIn("회수 보류", d.reason)

    def test_용량_지표가_있어도_과밀이면_재배치(self):
        m = metrics()
        m.steal_by_vm = {"beet-k3s-w1": 0.25}
        d = decide.decide(m, decide.State(), time.time())
        self.assertEqual((d.action, d.target), (decide.Action.RELOCATE, "beet-k3s-w1"))
        self.assertIn("물리 호스트", card.build(d)["description"])

    @patch.object(config, "LIVE_WORKER_SCALING", True)
    @patch.object(config, "DRY_RUN", True)
    def test_실제_실행하는_증설_카드에는_DRY_RUN_표시_안_함(self):
        m = metrics()
        m.requests_saturation = {"earliest": 5}
        d = decide.decide(m, decide.State(), time.time())
        text = str(card.build(d))
        self.assertIn("워커 자동 추가", text)
        self.assertNotIn("DRY-RUN", text)
        self.assertIn("EC2가", text)

    def test_한도_도달_카드는_실제_이유를_보여줌(self):
        m = metrics(["beet-k3s-w2", "beet-k3s-w3"])
        m.requests_saturation = {"earliest": 5}
        d = decide.decide(m, decide.State(), time.time())
        self.assertEqual(d.action, decide.Action.SATURATED)
        self.assertIn("w2·w3 확장 한도 도달", card.build(d)["description"])


if __name__ == "__main__":
    unittest.main()
