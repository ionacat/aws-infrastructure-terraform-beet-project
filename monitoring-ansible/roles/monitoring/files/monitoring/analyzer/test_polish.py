"""카드 문구·작업 진행 속도 테스트 (11/21 통합 시험 후 정리) — 실행: cd monitoring/analyzer && python3 -m unittest -v"""
import time
import unittest
from pathlib import Path
import tempfile
from unittest.mock import Mock, patch

import card
import config
import decide
import executor
import main
from test_ec2_orchestration import FakeCP, observation, request
from test_safety import GIB, capacity


def saturated(reason, workers=None):
    m = decide.Metrics(cpu_requests_now=.39, openstack_quota_used=.15, host_cpu=.09, host_mem=.75,
                       host_mem_avail_gb=7.7, capacity=capacity(7.7, workers or {"beet-k3s-w2": 2.7}))
    return decide.Decision(decide.Action.SATURATED, reason, metrics=m)


class CardTest(unittest.TestCase):
    def test_안전선_포화_카드는_물리_호스트_원인과_실질_여유(self):
        text = str(card.build(saturated("물리 호스트 CPU·메모리 안전 여유 부족")))
        self.assertIn("🖥 물리 호스트 (안전선)", text)
        self.assertIn("실질 5.0GB", text)
        self.assertIn("안전선 미만", text)

    def test_한도_포화_카드는_워커_한도_원인(self):
        self.assertIn("증설 워커 한도", str(card.build(saturated("w2·w3 확장 한도 도달"))))

    @patch.object(config, "DRY_RUN", True)
    def test_포화_알림은_DRY_RUN이_아니라_알림만(self):
        embed = card.build(saturated("물리 호스트 CPU·메모리 안전 여유 부족"))
        self.assertEqual(embed["footer"]["text"], "알림만")

    def test_대상에_워커_이름(self):
        d = decide.Decision(decide.Action.ADD_VM, "x", target="beet-k3s-w2", metrics=decide.Metrics(), request={"a": 1})
        self.assertIn("대상: **w2 (증설 1번째)**", card.build(d)["description"])

    def test_증설_워커가_없으면_실질_여유_계산_안_보임(self):
        d = saturated("물리 호스트 CPU·메모리 안전 여유 부족", workers={})
        d.metrics.capacity = capacity(9.0, {})
        self.assertNotIn("실질", card.build(d)["description"])


class AlreadyOverTest(unittest.TestCase):
    def test_이미_85퍼_넘었으면_0분_대신_넘음_표시(self):
        d = saturated("물리 호스트 CPU·메모리 안전 여유 부족")
        d.metrics.requests_saturation = {"earliest": 0.0, "expected": 0.0, "resource": "CPU", "current": .89}
        text = card.build(d)["description"]
        self.assertIn("🔥 이미 85% 넘음", text)
        self.assertNotIn("0분", text)


class SpeedTest(unittest.TestCase):
    def test_단계가_끝나면_다음_주문서를_바로_보냄(self):
        cp = FakeCP(observation())
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(executor.subprocess, "Popen", side_effect=cp.popen):
            ex = executor.Executor(state_file=Path(directory) / "job.json",
                                   capacity_reader=lambda: {"host": request()["host"]})
            start = time.time()
            ex.start_add(start, request=request())
            ex.tick(start + 5)                          # observe 결과 확인
            self.assertEqual([r["step"] for r in cp.orders], ["observe", "reserve_port"])   # 바로 다음 단계
            ex._output.close()
            ex._lock.close()

    def test_작업_중엔_판단_주기_사이에도_진행(self):
        ex = Mock(busy=True)
        ex.tick.return_value = None
        with patch.object(config, "WORKER_POLL_SEC", 0.01):
            main.wait_next_cycle(ex, decide.State(), time.time() + 0.05)
        self.assertGreaterEqual(ex.tick.call_count, 3)          # 50ms 동안 10ms마다 진행 확인

    def test_작업이_없으면_한_번만_잠(self):
        ex = Mock(busy=False)
        with patch.object(main.time, "sleep") as sleep:
            main.wait_next_cycle(ex, decide.State(), time.time() + 30)
        self.assertEqual(sleep.call_count, 1)
        ex.tick.assert_not_called()


if __name__ == "__main__":
    unittest.main()
