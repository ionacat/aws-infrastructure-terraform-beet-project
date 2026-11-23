"""안전선·카드 이름 테스트 (11/21 통합 시험에서 발견) — 실행: cd monitoring/analyzer && python3 -m unittest -v"""
import time
import unittest
from unittest.mock import patch

import card
import config
import decide
import executor
import prom

GIB = 1024 ** 3


def fake_prometheus(host_avail_gb, workers):
    """capacity_context가 읽는 지표를 흉내. workers = {이름: 게스트 MemAvailable(GB)}."""
    now = time.time()
    vms = {"beet-k3s-cp": 2.0, "beet-k3s-w1": 2.5, **workers}
    host = {"host": "beet-host1"}

    def rows(values, label=None):
        return [{"metric": ({label: k} if label else dict(host)), "value": [now, str(v)]} for k, v in values.items()]

    table = {
        'node_memory_MemAvailable_bytes{layer="physical"}': rows({"h": host_avail_gb * GIB}),
        'node_filesystem_avail_bytes{layer="physical",mountpoint="/"}': rows({"h": 200 * GIB}),
        "openstack_nova_memory_available_bytes": rows({"h": 48 * GIB}),
        "openstack_nova_memory_used_bytes": rows({"h": 20 * GIB}),
        "openstack_nova_vcpus_available": rows({"h": 32}),
        "openstack_nova_vcpus_used": rows({"h": 10}),
        "openstack_nova_free_disk_bytes": rows({"h": 300 * GIB}),
        'up{job="node-host"}': rows({"h": 1}),
        'up{job="openstack"}': rows({"h": 1}),
        'node_cpu_seconds_total{layer="physical",mode="idle"}': rows({"h": 1}),
        'kube_node_status_allocatable{resource="cpu"}': rows({k: 2 for k in vms}, "node"),
        'kube_node_status_allocatable{resource="memory"}': rows({k: 4 * GIB for k in vms}, "node"),
        'kube_node_status_condition{condition="Ready",status="true"}': rows({k: 1 for k in vms}, "node"),
        'node_memory_MemAvailable_bytes{job="node-vm",layer="vm"}': rows({k: v * GIB for k, v in vms.items()}, "vm"),
        'node_memory_MemTotal_bytes{job="node-vm",layer="vm"}': rows({k: 4 * GIB for k in vms}, "vm"),
    }
    return (lambda expr: (table[expr], now),
            lambda expr: [{"metric": dict(host), "value": [now, "0.1"]}],
            lambda expr: 0.3)


def capacity(host_avail_gb, workers):
    fresh, query, scalar = fake_prometheus(host_avail_gb, workers)
    with patch.object(prom, "fresh", fresh), patch.object(prom, "_query", query), patch.object(prom, "_scalar", scalar):
        return prom.capacity_context([])


class SafetyLineTest(unittest.TestCase):
    def test_증설_워커가_없으면_실제_남은_메모리_그대로(self):
        c = capacity(9.0, {})
        self.assertAlmostEqual(c["host"]["free_memory"] / GIB, 9.0)

    def test_w2가_아직_안_쓴_메모리는_약속된_메모리로_뺌(self):
        # 11/21 상황: w2(4GB 받음, 1.3GB만 사용) 뜬 뒤 호스트 실제 여유 7.6GB → w3가 생겨버림
        c = capacity(7.6, {"beet-k3s-w2": 2.7})
        self.assertAlmostEqual(c["host"]["free_memory"] / GIB, 4.9)
        self.assertAlmostEqual(c["host"]["committed_memory"] / GIB, 2.7)

    def test_w2가_있을_때_w3_증설은_안전선에_막힘(self):
        m = decide.Metrics(cpu_requests_now=.89, openstack_quota_used=.3, capacity=capacity(7.6, {"beet-k3s-w2": 2.7}))
        m.capacity["demand"]["cpu"] = 7.0       # 예약 89% 상황
        d = decide.decide(m, decide.State(), time.time())
        self.assertEqual(d.action, decide.Action.SATURATED)
        self.assertIn("안전 여유 부족", d.reason)

    def test_cp가_안_쓴_메모리는_빼지_않음(self):
        # 기본 노드(cp·w1)까지 빼면 w2도 못 띄움 → 증설 워커만 뺌
        c = capacity(9.0, {})
        self.assertGreaterEqual(c["host"]["free_memory"], 6 * GIB)


class WorkerNameTest(unittest.TestCase):
    def test_증설_카드에_실제_워커_이름(self):
        d = decide.Decision(decide.Action.ADD_VM, "x", target="beet-k3s-w3", metrics=decide.Metrics(), request={"a": 1})
        text = str(card.build(d))
        self.assertIn("w3 (증설 2번째) 추가", text)
        self.assertNotIn("VM3", text)

    def test_회수_카드에_실제_워커_이름(self):
        d = decide.Decision(decide.Action.REMOVE_VM, "x", target="beet-k3s-w2", metrics=decide.Metrics(cpu_requests_now=.1))
        self.assertIn("w2 (증설 1번째) drain", str(card.build(d)))

    def test_결과_카드에_실제_워커_이름과_한국어_사유(self):
        ev = executor.Event("add_done", 455, "모든 단계 완료", "t3.medium-4c", "beet-k3s-w3")
        text = str(card.result(ev))
        self.assertIn("w3 (증설 2번째)가 K3s 노드로 합류", text)
        self.assertIn("모든 단계 완료", text)
        self.assertNotIn("VM3", text)


if __name__ == "__main__":
    unittest.main()
