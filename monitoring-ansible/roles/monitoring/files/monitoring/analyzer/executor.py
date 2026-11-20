"""VM3 증설·회수 실행기 — 한 번에 끝나지 않는 작업을 매 주기 조금씩 진행한다.

  증설  SSH로 cp에 "add <flavor>" 요청 → cp의 Ansible(provision.yml)이
        VM 생성 → K3s 합류 → 검증 → Octavia 등록까지 하고 끝나면 종료 코드로 알려줌
        → ✅ 완료 알림 + 실제 걸린 시간
  회수  cordon → 파드 내보내기 → 파드가 다 빠지면 노드 삭제 → VM3 삭제 → ✅ 완료 알림
        (cp 쪽 회수 명령이 생기기 전까지 K3s·OpenStack API 직접 호출)

진행 중에는 busy=True → 다음 증설·회수를 시작하지 않음 (뜨는 중인데 "또 띄워" 방지).
cp 쪽 명령: openstack/worker-automation 의 analyzer-ssh-command.sh (check · add · add <flavor>)
"""
import logging
import subprocess
import tempfile
from dataclasses import dataclass
from typing import Callable, List, Optional

import config

import openstack_api
from openstack_api import VM3_NAME

log = logging.getLogger("analyzer")

ADD_TIMEOUT_SEC = 15 * 60     # 이 안에 노드가 Ready 안 되면 실패로 봄
DRAIN_TIMEOUT_SEC = 3 * 60    # 파드가 이 안에 안 빠지면 그냥 지움 (시연에서 멈추지 않게)

EXIT_BUSY = 75                # cp의 flock: 다른 증설이 이미 진행 중
EXIT_REJECTED = 64            # cp가 모르는 명령 (예: 허용 안 된 flavor)


def ssh_command(remote: str) -> List[str]:
    """cp에 보내는 SSH 명령. cp 쪽 authorized_keys가 analyzer-ssh-command.sh 만 실행하게 막아둠."""
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
            "-o", "StrictHostKeyChecking=yes",
            "-o", f"UserKnownHostsFile={config.CP_SSH_KNOWN_HOSTS}",
            "-o", "IdentitiesOnly=yes",
            "-i", config.CP_SSH_KEY,
            config.CP_SSH_TARGET, remote]


@dataclass
class Job:
    kind: str            # "add" / "remove"
    started: float
    server_id: Optional[str] = None
    stage: str = ""
    flavor: Optional[str] = None


@dataclass
class Event:
    """실행기가 알려줄 일 → card.result() 가 알림 카드로 만듦."""
    kind: str            # add_done / add_failed / remove_done / remove_failed
    elapsed_sec: float
    detail: str = ""
    flavor: Optional[str] = None


class Executor:
    def __init__(self, nova_factory: Callable = None, k8s_factory: Callable = None,
                 node_ready: Callable[[str], bool] = None,
                 ssh: Callable[[str], List[str]] = ssh_command):
        # 접속 객체는 실제로 쓸 때 만듦 (설정 파일이 없어도 프로그램은 뜨게)
        self._nova_factory = nova_factory or openstack_api.Nova
        self._k8s_factory = k8s_factory or (lambda: __import__("k8s_api").K8s())
        self._node_ready = node_ready
        self._ssh = ssh               # 테스트에서 가짜 명령으로 바꿔 끼움
        self._add_process = None
        self._add_log = None          # Ansible 출력 (실패 이유를 알림에 붙이려고). 파이프 대신 파일 → 출력이 많아도 안 멈춤
        self.job: Optional[Job] = None
        self.last_lead_sec: Optional[float] = None   # 마지막으로 잰 실제 증설 시간

    @property
    def busy(self) -> bool:
        return self.job is not None

    # ── 시작 ──────────────────────────────────────────
    def start_add(self, now: float, flavor: Optional[str] = None) -> None:
        remote = f"add {flavor}" if flavor else "add"
        self._add_log = tempfile.TemporaryFile()
        self._add_process = subprocess.Popen(self._ssh(remote), stdin=subprocess.DEVNULL,
                                             stdout=self._add_log, stderr=subprocess.STDOUT)
        self.job = Job("add", now, stage="Ansible 실행 중", flavor=flavor)
        log.info("VM3 증설 요청 → cp (%s)", remote)

    def start_remove(self, now: float) -> None:
        k8s = self._k8s_factory()
        k8s.cordon(VM3_NAME)
        n = k8s.evict_all(VM3_NAME)
        self.job = Job("remove", now, stage="파드 내보내는 중")
        log.info("VM3 회수 시작 — 파드 %d개 내보냄", n)

    # ── 매 주기 진행 ──────────────────────────────────
    def tick(self, now: float) -> Optional[Event]:
        if not self.job:
            return None
        j = self.job
        elapsed = now - j.started
        try:
            return self._tick_add(j, elapsed) if j.kind == "add" else self._tick_remove(j, elapsed)
        except Exception as e:      # 접속 실패 등 — 다음 주기에 다시 시도, 시간 넘으면 실패 처리
            log.warning("실행 진행 확인 실패: %s", e)
            if elapsed > ADD_TIMEOUT_SEC:
                self.job = None
                return Event(f"{j.kind}_failed", elapsed, str(e))
            return None

    def _output_tail(self, lines: int = 3) -> str:
        """Ansible 출력 마지막 몇 줄 (실패 알림용)."""
        if not self._add_log:
            return ""
        self._add_log.seek(0)
        text = self._add_log.read().decode(errors="replace").strip().splitlines()
        self._add_log.close()
        self._add_log = None
        return " / ".join(t.strip() for t in text[-lines:] if t.strip())[:300]

    def _tick_add(self, j: Job, elapsed: float) -> Optional[Event]:
        process = self._add_process
        result = process.poll()
        if result is None and elapsed <= ADD_TIMEOUT_SEC:
            return None

        self.job = None
        if result is None:
            process.kill()
            process.wait()
            self._output_tail()
            return Event("add_failed", elapsed, f"{ADD_TIMEOUT_SEC // 60}분 안에 Ansible이 안 끝남", j.flavor)
        tail = self._output_tail()
        if result == EXIT_BUSY:
            return Event("add_failed", elapsed, "cp에서 다른 증설이 이미 진행 중 (중복 실행 잠금)", j.flavor)
        if result == EXIT_REJECTED:
            return Event("add_failed", elapsed, f"cp가 요청을 거절함 — {tail or '허용 안 된 명령'}", j.flavor)
        if result != 0:
            return Event("add_failed", elapsed, f"SSH/Ansible 종료 코드 {result}" + (f" — {tail}" if tail else ""), j.flavor)

        self.last_lead_sec = elapsed
        return Event("add_done", elapsed, flavor=j.flavor)

    def _tick_remove(self, j: Job, elapsed: float) -> Optional[Event]:
        k8s = self._k8s_factory()
        left = len(k8s.movable_pods(VM3_NAME))
        if left and elapsed < DRAIN_TIMEOUT_SEC:
            return None
        k8s.delete_node(VM3_NAME)
        nova = self._nova_factory()
        server = nova.find(VM3_NAME)
        if server:
            nova.delete(server["id"])
        self.job = None
        note = f"파드 {left}개는 시간 초과로 강제 정리" if left else ""
        return Event("remove_done", elapsed, note)
