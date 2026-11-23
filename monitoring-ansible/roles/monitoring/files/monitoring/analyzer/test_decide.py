"""판단 로직 테스트 — 실행: cd monitoring/analyzer && python3 -m unittest -v"""
import unittest

import config
from decide import Action, Decision, Metrics, State, decide, is_repeat, remember_dry

T0 = 1_000_000.0


SOON = {"earliest": 4.0, "expected": 8.0, "latest": 12.0}      # 4분 뒤 포화 → 리드타임+여유(6분)보다 빠름
LATER = {"earliest": 40.0, "expected": 45.0, "latest": 50.0}   # 40분 뒤 포화 → 아직 여유


def m(**kw) -> Metrics:
    base = dict(steal_by_vm={"w1": 0.02, "w2": 0.03}, requests_saturation=None,
                cpu_requests_now=0.60, openstack_quota_used=0.50,
                host_mem_avail_gb=9.0)   # 호스트 여유 9GB (못 읽으면 증설 보류)
    base.update(kw)
    return Metrics(**base)


class DecideTest(unittest.TestCase):
    def setUp(self):
        config.AWS_ENABLED = False

    def test_정상(self):
        self.assertEqual(decide(m(), State(), T0).action, Action.NONE)

    def test_지표없음은_아무것도_안함(self):
        d = decide(Metrics(), State(), T0)
        self.assertEqual(d.action, Action.NO_DATA)

    def test_과밀이면_증설보다_재배치가_먼저(self):
        d = decide(m(steal_by_vm={"w1": 0.25, "w2": 0.02}, requests_saturation=SOON), State(), T0)
        self.assertEqual((d.action, d.target), (Action.RELOCATE, "w1"))

    def test_사내여유있으면_VM추가(self):
        self.assertEqual(decide(m(requests_saturation=SOON), State(), T0).action, Action.ADD_VM)

    def test_VM3가_이미_있으면_AWS로(self):
        config.AWS_ENABLED = True
        d = decide(m(requests_saturation=SOON, vm3_nodes=1), State(), T0)
        self.assertEqual(d.action, Action.ADD_AWS)

    def test_사내포화_AWS꺼짐이면_알림만(self):
        d = decide(m(requests_saturation=SOON, openstack_quota_used=0.85), State(), T0)
        self.assertEqual(d.action, Action.SATURATED)

    def test_포화가_멀면_대기하고_남은_시간을_알려줌(self):
        d = decide(m(requests_saturation=LATER), State(), T0)
        self.assertEqual(d.action, Action.NONE)
        self.assertIn(f"{40 - config.LEAD_TIME_VM_MIN - config.SAFETY_MIN:.0f}분 뒤까지는", d.reason)        # 40 − 리드타임 3 − 여유 3 = 34분

    def test_AWS는_리드타임이_길어서_더_일찍_시작(self):
        # 10분 뒤 포화: VM(3+3=6분)이면 아직 대기, AWS(10+3=13분)면 지금 시작
        config.AWS_ENABLED = True
        sat = {"earliest": 10.0, "expected": 14.0, "latest": 18.0}
        self.assertEqual(decide(m(requests_saturation=sat), State(), T0).action, Action.NONE)
        self.assertEqual(decide(m(requests_saturation=sat, vm3_nodes=1), State(), T0).action, Action.ADD_AWS)

    def test_쿨다운중엔_증설안함(self):
        s = State(last_action_at=T0 - 60)
        self.assertEqual(decide(m(requests_saturation=SOON), s, T0).action, Action.NONE)

    def test_회수는_10분_지속돼야(self):
        s = State()
        low = m(cpu_requests_now=0.30, aws_nodes=1)
        self.assertEqual(decide(low, s, T0).action, Action.NONE)                    # 막 낮아짐
        self.assertEqual(decide(low, s, T0 + 5 * 60).action, Action.NONE)           # 5분
        self.assertEqual(decide(low, s, T0 + 10 * 60).action, Action.REMOVE_AWS)    # 10분

    def test_부하가_다시_오르면_회수_시간_초기화(self):
        s = State()
        decide(m(cpu_requests_now=0.30, aws_nodes=1), s, T0)
        decide(m(cpu_requests_now=0.70, aws_nodes=1), s, T0 + 10 * 60)             # 다시 올라감
        d = decide(m(cpu_requests_now=0.30, aws_nodes=1), s, T0 + 16 * 60)
        self.assertEqual(d.action, Action.NONE)

    def test_회수는_AWS부터_그다음_VM3(self):
        s = State(low_load_since=T0 - 20 * 60)
        self.assertEqual(decide(m(cpu_requests_now=0.3, aws_nodes=1, vm3_nodes=1), s, T0).action,
                         Action.REMOVE_AWS)
        s = State(low_load_since=T0 - 20 * 60)
        self.assertEqual(decide(m(cpu_requests_now=0.3, aws_nodes=0, vm3_nodes=1), s, T0).action,
                         Action.REMOVE_VM)


class FlavorTest(unittest.TestCase):
    """VM3 사양 고르기 — 호스트에 안전선(2GB)을 남기고 들어가는 것만."""
    def setUp(self):
        config.AWS_ENABLED = False

    def test_CPU가_먼저_차면_작은_사양(self):
        d = decide(m(requests_saturation=dict(SOON, resource="CPU"), host_mem_avail_gb=10.0), State(), T0)
        self.assertEqual((d.action, d.flavor), (Action.ADD_VM, "t3.medium"))

    def test_메모리가_먼저_차면_큰_사양(self):
        d = decide(m(requests_saturation=dict(SOON, resource="메모리"), host_mem_avail_gb=10.0), State(), T0)
        self.assertEqual(d.flavor, "t3.medium-6g")
        self.assertIn("띄운 뒤 4.0GB 남음", d.reason)

    def test_큰_사양이_안_들어가면_작은_사양으로(self):
        # 7GB − 6GB = 1GB < 안전선 2GB → 4GB짜리 (7 − 4 = 3GB 남음)
        d = decide(m(requests_saturation=dict(SOON, resource="메모리"), host_mem_avail_gb=7.0), State(), T0)
        self.assertEqual(d.flavor, "t3.medium")

    def test_어떤_사양도_안_들어가면_증설_안_하고_알림만(self):
        d = decide(m(requests_saturation=SOON, host_mem_avail_gb=5.0), State(), T0)
        self.assertEqual(d.action, Action.SATURATED)
        self.assertIn("안전선", d.reason)

    def test_호스트_여유를_못_읽으면_증설_보류(self):
        d = decide(m(requests_saturation=SOON, host_mem_avail_gb=None), State(), T0)
        self.assertIsNone(d.flavor)
        self.assertNotEqual(d.action, Action.ADD_VM)


class RepeatTest(unittest.TestCase):
    """알림만 하는 모드에서 같은 판단이 10분마다 반복 알림되지 않게."""

    def test_같은_판단_같은_VM3_수면_반복(self):
        s = State()
        d = decide(Metrics(cpu_requests_now=0.14, vm3_nodes=1), s, T0)
        remember_dry(s, d, 1)
        self.assertTrue(is_repeat(s, d, 1))

    def test_VM3_수가_바뀌면_기억을_지워서_다시_알림(self):
        s = State()
        d = Decision(Action.REMOVE_VM, "회수")
        remember_dry(s, d, 1)
        decide(Metrics(cpu_requests_now=0.14, vm3_nodes=0), s, T0)     # VM3가 지워짐
        decide(Metrics(cpu_requests_now=0.14, vm3_nodes=1), s, T0 + 60)  # 다시 생김
        self.assertFalse(is_repeat(s, d, 1))

    def test_다른_판단이면_반복_아님(self):
        s = State()
        remember_dry(s, Decision(Action.ADD_VM, "추가"), 0)
        self.assertFalse(is_repeat(s, Decision(Action.REMOVE_VM, "회수"), 0))


if __name__ == "__main__":
    unittest.main()
