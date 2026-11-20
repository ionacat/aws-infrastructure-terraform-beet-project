"""Prometheus에서 판단에 쓸 현재 값을 읽어온다. 예측값은 forecast.py가 직접 계산한 걸 받아서 씀."""
import json
import urllib.parse
import urllib.request
from typing import List, Optional

import config
import forecast
from decide import Metrics


def _query(expr: str) -> list:
    url = f"{config.PROMETHEUS_URL}/api/v1/query?" + urllib.parse.urlencode({"query": expr})
    with urllib.request.urlopen(url, timeout=5) as resp:
        body = json.load(resp)
    if body.get("status") != "success":
        raise RuntimeError(f"쿼리 실패: {expr}")
    return body["data"]["result"]


def _scalar(expr: str) -> Optional[float]:
    result = _query(expr)
    return float(result[0]["value"][1]) if result else None


def node_ready(node: str) -> bool:
    """K3s 노드가 Ready인지 (kube-state-metrics 기준)."""
    v = _scalar(f'max(kube_node_status_condition{{node="{node}", condition="Ready", status="true"}})')
    return v == 1.0


def read_metrics(forecasts: List["forecast.Forecast"]) -> Metrics:
    steal = {
        r["metric"].get("vm", "unknown"): float(r["value"][1])
        for r in _query("beet:vm_cpu_steal:ratio")
    }
    # 포화 시점 범위 = CPU·메모리 예약률 중 "가장 빠른 포화"가 더 이른 쪽
    sats = [dict(f.saturation, resource=name, current=f.current)
            for name, f in (("CPU", forecast.get(forecasts, "cluster_cpu_requests_ratio")),
                            ("메모리", forecast.get(forecasts, "cluster_mem_requests_ratio")))
            if f and f.saturation and f.saturation.get("earliest") is not None]
    sat = min(sats, key=lambda s: s["earliest"]) if sats else None
    return Metrics(
        steal_by_vm=steal,
        requests_saturation=sat,
        cpu_requests_now=_scalar("beet:cluster_cpu_requests:ratio"),
        openstack_quota_used=_scalar("beet:openstack_quota_used:ratio"),
        aws_nodes=int(_scalar("beet:aws_node:count") or 0),
        vm3_nodes=int(_scalar("beet:vm3_node:count") or 0),
        host_cpu=_scalar('1 - avg(rate(node_cpu_seconds_total{layer="physical", mode="idle"}[2m]))'),
        host_mem=_scalar('1 - sum(node_memory_MemAvailable_bytes{layer="physical"})'
                         ' / sum(node_memory_MemTotal_bytes{layer="physical"})'),
        host_mem_avail_gb=_scalar('sum(node_memory_MemAvailable_bytes{layer="physical"}) / 1024^3'),
    )
