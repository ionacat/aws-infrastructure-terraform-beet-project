"""VM3 증설(SSH → cp Ansible)과 회수(가짜 OpenStack·K3s 서버, 실제 HTTP) 흐름 확인."""
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import executor
import k8s_api
import openstack_api


class Fake:
    """서버 상태 (테스트마다 새로)."""
    def __init__(self):
        self.servers = {}          # id → {"name", "status"}
        self.status_calls = 0
        self.fail_build = False
        self.pods_on_w3 = 2
        self.calls = []


class Handler(BaseHTTPRequestHandler):
    fake: Fake = None
    base = ""

    def log_message(self, *a):
        pass

    def _send(self, code, body=None, headers=None):
        raw = json.dumps(body).encode() if body is not None else b""
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n)) if n else None

    def do_POST(self):
        f = self.fake
        f.calls.append(("POST", self.path))
        if self.path == "/v3/auth/tokens":
            body = self._body()
            assert body["auth"]["identity"]["methods"] == ["application_credential"]
            return self._send(201, {"token": {"catalog": [{"type": "compute", "endpoints": [
                {"interface": "public", "url": self.base + "/compute"}]}]}}, {"X-Subject-Token": "tok"})
        if self.path == "/compute/servers":
            assert self.headers["X-Auth-Token"] == "tok"
            s = self._body()["server"]
            assert "user_data" not in s or s["user_data"]
            f.servers["srv1"] = {"name": s["name"], "status": "BUILD"}
            return self._send(202, {"server": {"id": "srv1"}})
        if self.path.endswith("/eviction"):
            f.pods_on_w3 = 0
            return self._send(201, {})
        self._send(404)

    def do_GET(self):
        f = self.fake
        f.calls.append(("GET", self.path))
        if self.path.startswith("/compute/servers?name="):
            name = self.path.split("^")[1].rstrip("$")
            found = [{"id": i, "name": s["name"]} for i, s in f.servers.items() if s["name"] == name]
            return self._send(200, {"servers": found})
        if self.path.startswith("/compute/servers/"):
            sid = self.path.rsplit("/", 1)[1]
            f.status_calls += 1
            st = "ERROR" if f.fail_build else ("ACTIVE" if f.status_calls >= 2 else "BUILD")
            return self._send(200, {"server": {"id": sid, "status": st}})
        if self.path.startswith("/api/v1/pods"):
            items = [{"metadata": {"name": f"p{i}", "namespace": "default",
                                   "ownerReferences": [{"kind": "ReplicaSet"}]}, "status": {"phase": "Running"}}
                     for i in range(f.pods_on_w3)]
            items.append({"metadata": {"name": "ds", "namespace": "kube-system",
                                       "ownerReferences": [{"kind": "DaemonSet"}]}, "status": {"phase": "Running"}})
            return self._send(200, {"items": items})
        self._send(404)

    def do_PATCH(self):
        self.fake.calls.append(("PATCH", self.path))
        assert self._body() == {"spec": {"unschedulable": True}}
        self._send(200, {})

    def do_DELETE(self):
        f = self.fake
        f.calls.append(("DELETE", self.path))
        if self.path.startswith("/compute/servers/"):
            f.servers.pop(self.path.rsplit("/", 1)[1], None)
            return self._send(204)
        self._send(200, {})


class ExecutorTest(unittest.TestCase):
    def setUp(self):
        self.fake = Fake()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        Handler.fake, Handler.base = self.fake, base
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.ready = False
        os_cfg = {"auth_url": base + "/v3", "application_credential_id": "id",
                  "application_credential_secret": "s", "image_id": "img", "flavor_id": "fl",
                  "network_id": "net"}
        k_cfg = {"api_url": base, "token": "t"}
        self.ex = executor.Executor(nova_factory=lambda: openstack_api.Nova(os_cfg),
                                    k8s_factory=lambda: k8s_api.K8s(k_cfg),
                                    node_ready=lambda n: self.ready)

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    # ── 증설: cp에 SSH 한 줄 보내고 종료 코드로 결과 판단 ──
    def fake_ssh(self, code: int, output: str = ""):
        """ssh 대신 파이썬을 띄움 — 보낸 명령을 기록하고, 정해둔 출력·종료 코드로 끝남."""
        def make(remote):
            self.sent.append(remote)
            return [sys.executable, "-c", f"import sys; print({output!r}); sys.exit({code})"]
        return make

    def add_with(self, code, output="", flavor=None):
        self.sent = []
        ex = executor.Executor(ssh=self.fake_ssh(code, output))
        ex.start_add(0, flavor)
        ex._add_process.wait()
        return ex, ex.tick(200)

    def test_증설_성공하면_완료와_걸린_시간을_알려줌(self):
        ex, ev = self.add_with(0, flavor="t3.medium-6g")
        self.assertEqual(self.sent, ["add t3.medium-6g"])
        self.assertEqual((ev.kind, ev.elapsed_sec, ev.flavor), ("add_done", 200, "t3.medium-6g"))
        self.assertEqual(ex.last_lead_sec, 200)
        self.assertFalse(ex.busy)

    def test_flavor를_안_정하면_add만_보냄(self):
        self.add_with(0)
        self.assertEqual(self.sent, ["add"])

    def test_cp에서_다른_증설이_진행_중이면_그렇게_알려줌(self):
        _, ev = self.add_with(executor.EXIT_BUSY)
        self.assertEqual(ev.kind, "add_failed")
        self.assertIn("이미 진행 중", ev.detail)

    def test_cp가_명령을_거절하면_이유를_보여줌(self):
        _, ev = self.add_with(executor.EXIT_REJECTED, "Allowed commands: check, add")
        self.assertIn("거절", ev.detail)
        self.assertIn("Allowed commands", ev.detail)

    def test_Ansible이_실패하면_마지막_출력을_붙여줌(self):
        _, ev = self.add_with(2, "line1\nfatal: [beet-k3s-w2]: FAILED! quota exceeded")
        self.assertEqual(ev.kind, "add_failed")
        self.assertIn("종료 코드 2", ev.detail)
        self.assertIn("quota exceeded", ev.detail)

    def test_끝나기_전엔_진행_중(self):
        self.sent = []
        ex = executor.Executor(ssh=lambda r: [sys.executable, "-c", "import time; time.sleep(5)"])
        ex.start_add(0)
        self.assertIsNone(ex.tick(30))
        self.assertTrue(ex.busy)
        ev = ex.tick(executor.ADD_TIMEOUT_SEC + 1)      # 시간 초과 → 강제 종료
        self.assertEqual(ev.kind, "add_failed")
        self.assertIn("안 끝남", ev.detail)

    def test_SSH_명령은_cp_스크립트_하나만_부름(self):
        cmd = executor.ssh_command("add t3.medium")
        self.assertEqual(cmd[0], "ssh")
        self.assertIn("BatchMode=yes", cmd)
        self.assertIn("StrictHostKeyChecking=yes", cmd)
        self.assertEqual(cmd[-1], "add t3.medium")

    # ── 회수 ──
    def test_회수는_비우고_노드와_VM을_지움(self):
        self.fake.servers["srv9"] = {"name": openstack_api.VM3_NAME, "status": "ACTIVE"}
        self.ex.start_remove(0)
        self.assertIn(("PATCH", "/api/v1/nodes/" + openstack_api.VM3_NAME), self.fake.calls)
        ev = self.ex.tick(30)                          # 파드 다 빠짐 (DaemonSet은 제외)
        self.assertEqual(ev.kind, "remove_done")
        self.assertIn(("DELETE", "/api/v1/nodes/" + openstack_api.VM3_NAME), self.fake.calls)
        self.assertNotIn("srv9", self.fake.servers)


if __name__ == "__main__":
    unittest.main()
