"""실행기 테스트 — SSH 대신 파이썬을 띄워서 cp 응답(종료 코드·출력)을 흉내낸다.

실행: cd monitoring/analyzer && python3 -m unittest -v
"""
import json
import sys
import tempfile
import unittest

import executor

ADD = {"version": 1, "request_id": "a" * 32, "observed_at": 0, "action": "add",
       "worker": "beet-k3s-w2", "demand": {"cpu": 1, "memory": 1}, "host": {}}
REMOVE = dict(ADD, action="remove", worker="beet-k3s-w3")


class ExecutorTest(unittest.TestCase):
    def fake_ssh(self, code: int, output: str = ""):
        """ssh 대신 파이썬을 띄움 — 보낸 명령과 stdin(JSON 요청)을 기록하고, 정해둔 출력·종료 코드로 끝남."""
        self.sent, self.stdin_file = [], tempfile.NamedTemporaryFile(delete=False).name

        def make(remote):
            self.sent.append(remote)
            script = (f"import sys; open({self.stdin_file!r}, 'w').write(sys.stdin.read()); "
                      f"print({output!r}); sys.exit({code})")
            return [sys.executable, "-c", script]
        return make

    def run_with(self, code, output="", request=ADD, flavor=None):
        ex = executor.Executor(ssh=self.fake_ssh(code, output))
        if request["action"] == "add":
            ex.start_add(0, flavor, request=request)
        else:
            ex.start_remove(0, request=request)
        ex._add_process.wait()
        return ex, ex.tick(200)

    # ── 증설 ──
    def test_증설은_scale_명령에_JSON_요청을_실어_보냄(self):
        ex, ev = self.run_with(0, json.dumps({"action": "add", "flavor": "t3.medium-6g"}))
        self.assertEqual(self.sent, ["scale"])
        with open(self.stdin_file) as f:
            self.assertEqual(json.load(f)["worker"], "beet-k3s-w2")
        self.assertEqual((ev.kind, ev.elapsed_sec), ("add_done", 200))
        self.assertEqual(ev.flavor, "t3.medium-6g")      # cp가 고른 사양을 결과 카드에 표시
        self.assertEqual(ex.last_lead_sec, 200)
        self.assertFalse(ex.busy)

    def test_요청_없이_증설하면_거부(self):
        with self.assertRaises(ValueError):
            executor.Executor().start_add(0)

    def test_관리_대상이_아닌_워커는_거부(self):
        with self.assertRaises(ValueError):
            executor.Executor().start_add(0, request=dict(ADD, worker="beet-k3s-w1"))

    def test_cp에서_다른_작업이_진행_중이면_그렇게_알려줌(self):
        _, ev = self.run_with(executor.EXIT_BUSY)
        self.assertEqual(ev.kind, "add_failed")
        self.assertIn("이미 진행 중", ev.detail)

    def test_cp가_요청을_거절하면_이유를_보여줌(self):
        _, ev = self.run_with(executor.EXIT_REJECTED, "Invalid scaling request")
        self.assertIn("거절", ev.detail)
        self.assertIn("Invalid scaling request", ev.detail)

    def test_실패하면_마지막_출력을_붙여줌(self):
        _, ev = self.run_with(2, "Selected flavor no longer fits physical-host safety budgets")
        self.assertIn("종료 코드 2", ev.detail)
        self.assertIn("physical-host", ev.detail)

    def test_끝나기_전엔_진행_중(self):
        ex = executor.Executor(ssh=lambda r: [sys.executable, "-c", "import time; time.sleep(5)"])
        ex.start_add(0, request=ADD)
        self.assertIsNone(ex.tick(10))
        self.assertTrue(ex.busy)
        ev = ex.tick(executor.ADD_TIMEOUT_SEC + 1)      # 시간 초과 → 강제 종료
        self.assertEqual(ev.kind, "add_failed")
        self.assertIn("안 끝남", ev.detail)

    def test_진행_중이면_새_작업을_안_받음(self):
        ex = executor.Executor(ssh=lambda r: [sys.executable, "-c", "import time; time.sleep(5)"])
        ex.start_add(0, request=ADD)
        with self.assertRaises(RuntimeError):
            ex.start_remove(1, request=REMOVE)
        ex.tick(executor.ADD_TIMEOUT_SEC + 1)

    # ── 회수 ──
    def test_회수도_cp에_요청하고_결과를_알려줌(self):
        _, ev = self.run_with(0, request=REMOVE)
        self.assertEqual(self.sent, ["scale"])
        with open(self.stdin_file) as f:
            self.assertEqual(json.load(f)["action"], "remove")
        self.assertEqual(ev.kind, "remove_done")

    def test_SSH_명령은_cp_스크립트_하나만_부름(self):
        cmd = executor.ssh_command("scale")
        self.assertEqual(cmd[0], "ssh")
        self.assertIn("BatchMode=yes", cmd)
        self.assertIn("StrictHostKeyChecking=yes", cmd)
        self.assertEqual(cmd[-1], "scale")


if __name__ == "__main__":
    unittest.main()
