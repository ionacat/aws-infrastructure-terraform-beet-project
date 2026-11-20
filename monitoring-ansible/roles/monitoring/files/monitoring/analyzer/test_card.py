import unittest

import card
import config
from decide import Action, Metrics, State, decide

SAT = dict(earliest=9, expected=11, latest=None, slope_per_min=0.06, resource="CPU", current=0.24)


class CardTest(unittest.TestCase):
    def test_VM추가_카드는_3계층과_원인을_보여줌(self):
        m = Metrics(requests_saturation=SAT, cpu_requests_now=0.24, steal_by_vm={"w1": 0.02},
                    host_cpu=0.35, host_mem=0.6)
        d = decide(m, State(), 1e6)
        self.assertEqual(d.action, Action.ADD_VM)
        e = card.build(d)
        self.assertEqual(e["author"]["name"], card.AUTHOR)
        for word in ("원인 계층", "물리 호스트", "VM", "컨테이너", "분당 +6%"):
            self.assertIn(word, e["description"])

    def test_재배치_카드는_대상_VM을_보여줌(self):
        d = decide(Metrics(steal_by_vm={"w1": 0.25}, cpu_requests_now=0.5, host_cpu=0.94), State(), 1e6)
        e = card.build(d)
        self.assertIn("w1", e["description"])
        self.assertIn("🔥", e["description"])

    def test_값을_못_읽어도_카드는_만들어짐(self):
        d = decide(Metrics(requests_saturation=SAT, cpu_requests_now=0.24), State(), 1e6)
        self.assertIn("확인 불가", card.build(d)["description"])

    def test_회수_카드는_하락_흐름을_보여줌(self):
        s = State()
        for i, v in enumerate([0.40, 0.78, 0.70, 0.55, 0.45, 0.35] + [0.32] * 40):
            d = decide(Metrics(cpu_requests_now=v, vm3_nodes=1), s, i * 30.0)
        self.assertEqual(d.action, Action.REMOVE_VM)
        desc = card.build(d)["description"]
        self.assertIn("78% ▸", desc)
        self.assertIn("▸ 32%", desc)


class FlavorCardTest(unittest.TestCase):
    def test_VM추가_카드에_사양과_호스트_여유가_보임(self):
        m = Metrics(requests_saturation=dict(SAT, resource="메모리"), cpu_requests_now=0.24,
                    steal_by_vm={"w1": 0.02}, host_mem=0.7, host_mem_avail_gb=9.4)
        d = decide(m, State(), 1e6)
        e = card.build(d)
        todo = [f["value"] for f in e["fields"] if f["name"] == "🛠 조치"][0]
        self.assertIn("t3.medium-6g", todo)
        self.assertIn("남은 9.4GB", e["description"])

    def test_호스트_메모리_부족이면_할당량_탓을_안_함(self):
        m = Metrics(requests_saturation=SAT, cpu_requests_now=0.24, openstack_quota_used=0.3, host_mem_avail_gb=4.5)
        d = decide(m, State(), 1e6)
        self.assertEqual(d.action, Action.SATURATED)
        desc = card.build(d)["description"]
        self.assertIn("물리 호스트 메모리", desc)
        self.assertNotIn("할당량이 다 참", desc)


class LiveModeTest(unittest.TestCase):
    """서버 설정 조합별로 '실제 실행'인지 — 서버 actions.py 원래 조건과 같아야 함."""
    def setUp(self):
        self.saved = (config.DEMO_MODE, config.DRY_RUN, config.LIVE_ADD_VM)

    def tearDown(self):
        config.DEMO_MODE, config.DRY_RUN, config.LIVE_ADD_VM = self.saved

    def test_조합별_실행_여부(self):
        import actions
        cases = [  # (DEMO, DRY_RUN, LIVE_ADD_VM) → ADD_VM 실행?, REMOVE_VM 실행?
            ((False, True, False), False, False),
            ((False, True, True), True, False),
            ((False, False, True), True, False),
            ((False, False, False), True, True),
            ((True, False, False), False, False),
        ]
        for (demo, dry, live), add, remove in cases:
            config.DEMO_MODE, config.DRY_RUN, config.LIVE_ADD_VM = demo, dry, live
            self.assertEqual(actions.is_live(Action.ADD_VM), add, (demo, dry, live))
            self.assertEqual(actions.is_live(Action.REMOVE_VM), remove, (demo, dry, live))
            self.assertFalse(actions.is_live(Action.SATURATED))


if __name__ == "__main__":
    unittest.main()
