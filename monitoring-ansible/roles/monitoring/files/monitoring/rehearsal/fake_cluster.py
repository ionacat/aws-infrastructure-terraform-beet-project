"""리허설 모드 — 가짜 클러스터 지표

실제 K3s·OpenStack이 꺼져 있을 때, 그것들이 내보내는 것과 같은 이름의 지표를 흘려보내서
Prometheus → BEET 예측 → 리드타임 역산 → 디스코드 알림까지 전체 흐름을 리허설한다.

흉내 내는 지표 (scaling.yml 기록 규칙이 쓰는 원본 이름 그대로)
  kube_node_status_allocatable      노드 2대, CPU 2코어·메모리 4GiB씩
  kube_pod_container_resource_requests  CPU 예약량이 시간이 지나며 상승 (노이즈·스파이크 포함)
  kube_node_info                    노드 이름 (VM3·AWS 노드 수 계산용)
  openstack_nova_limits_*           OpenStack 할당량 30% 사용 → "사내 여유 있음"

⚠️ 실제 클러스터 지표와 합산되므로, 실제 K3s가 켜져 있을 때는 띄우지 말 것.

환경 변수
  RAMP_PCT_PER_MIN  1분에 오르는 예약률 (기본 1.5%)
  FLAT_MIN          상승 전 평평한 구간 (기본 5분)
  START_PCT         시작 예약률 (기본 11%)
"""
import hashlib
import os
import random
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NODES = ["rehearsal-cp", "rehearsal-w1"]
CPU_PER_NODE = 2.0
MEM_PER_NODE = 4 * 1024 ** 3
TOTAL_CPU = CPU_PER_NODE * len(NODES)

RAMP = float(os.getenv("RAMP_PCT_PER_MIN", "1.5")) / 100
FLAT_MIN = float(os.getenv("FLAT_MIN", "5"))
START = float(os.getenv("START_PCT", "11")) / 100
NOISE = 0.01                 # 예약률 ±1%
SPIKE = 0.12                 # 스파이크 크기 (예약률 +12%)
SPIKE_EVERY_SEC = 9 * 60     # 대략 9분에 한 번, 15초 동안

T0 = time.time()


def cpu_ratio(now: float) -> float:
    minutes = (now - T0) / 60
    ratio = START + max(0.0, minutes - FLAT_MIN) * RAMP
    ratio += random.uniform(-NOISE, NOISE)
    # 스파이크: 정해진 15초 구간에만 튐 (같은 구간을 여러 번 긁어도 같은 값)
    bucket = int((now - T0) // 15)
    if int(hashlib.md5(str(bucket).encode()).hexdigest(), 16) % (SPIKE_EVERY_SEC // 15) == 0 and bucket > 4:
        ratio += SPIKE
    return min(max(ratio, 0.0), 1.5)


def render() -> str:
    now = time.time()
    lines = []
    for n in NODES:
        lines.append(f'kube_node_info{{node="{n}"}} 1')
        lines.append(f'kube_node_status_allocatable{{node="{n}",resource="cpu",unit="core"}} {CPU_PER_NODE}')
        lines.append(f'kube_node_status_allocatable{{node="{n}",resource="memory",unit="byte"}} {MEM_PER_NODE}')
    cpu_requested = cpu_ratio(now) * TOTAL_CPU
    lines.append(f'kube_pod_container_resource_requests{{pod="rehearsal-load",container="load",resource="cpu",unit="core"}} {cpu_requested}')
    lines.append(f'kube_pod_container_resource_requests{{pod="rehearsal-load",container="load",resource="memory",unit="byte"}} {MEM_PER_NODE * 0.25}')
    # OpenStack 할당량 30% 사용
    lines += ["openstack_nova_limits_vcpus_used 6", "openstack_nova_limits_vcpus_max 20",
              "openstack_nova_limits_memory_used 12288", "openstack_nova_limits_memory_max 40960"]
    lines.append(f"beet_rehearsal_elapsed_minutes {(now - T0) / 60}")
    return "\n".join(lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = render().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"리허설 시작 — {START:.0%}에서 {FLAT_MIN:.0f}분 평평, 이후 분당 {RAMP:.1%} 상승", flush=True)
    ThreadingHTTPServer(("0.0.0.0", 9101), Handler).serve_forever()
