"""AWS 확장 연동.

분석 프로그램(EC2)은 판단만 하고 EventBridge에 '증설/회수 요청' 이벤트를 보낸다.
EC2 생성 → K3s 합류 → LB 등록, 회수 시 노드 정리 → EC2 종료는 EventBridge → Lambda → Step Functions가 한다.

완료 확인은 콜백 없이 K3s 노드 목록으로 한다.
  증설: 요청한 이름(beet-aws-N)의 노드가 Ready로 나타나면 완료
  회수: 그 노드가 노드 목록에서 사라지면 완료
정해진 시간(AWS_JOB_TIMEOUT_MIN) 안에 안 되면 실패 알림을 보내고 작업을 비운다.
"""
import json
import logging
import time
from pathlib import Path
from typing import Callable, Optional

import config
from executor import Event

log = logging.getLogger("beet")

DETAIL_TYPE = {"add": "BEET AWS Scale Out", "remove": "BEET AWS Scale In"}


def build_entry(request: dict) -> dict:
    """EventBridge PutEvents 한 건. detail 형식은 docs의 이벤트 명세와 같다."""
    detail = {
        "version": 1,
        "request_id": request["request_id"],
        "action": request["action"],            # "add" | "remove"
        "node_name": request["node"],           # 증설: 이 이름으로 K3s에 합류 / 회수: 이 노드를 정리
        "reason": request.get("reason", ""),
        "demand": request.get("demand", {}),    # 예측 수요 (cpu 코어, memory 바이트)
        "observed_at": request.get("observed_at"),
        "sent_at": time.time(),
    }
    return {"Source": config.AWS_EVENT_SOURCE, "DetailType": DETAIL_TYPE[request["action"]],
            "Detail": json.dumps(detail, ensure_ascii=False), "EventBusName": config.AWS_EVENT_BUS}


def put_event(request: dict, client=None) -> str:
    """이벤트를 보내고 EventId를 돌려준다. 실패하면 예외."""
    if client is None:
        import boto3   # 이미지에만 설치돼 있으면 됨 (테스트는 가짜 client)
        client = boto3.client("events", region_name=config.AWS_REGION)
    res = client.put_events(Entries=[build_entry(request)])
    entry = res["Entries"][0]
    if res.get("FailedEntryCount") or "EventId" not in entry:
        raise RuntimeError(f"EventBridge 전송 실패: {entry.get('ErrorCode')} {entry.get('ErrorMessage')}")
    return entry["EventId"]


class AwsTracker:
    """진행 중인 AWS 증설·회수 하나를 기억 (재시작해도 파일에서 이어서 확인)."""

    def __init__(self, job_file: Optional[str] = None, sender: Callable[[dict], str] = put_event):
        self.path = Path(job_file or config.AWS_JOB_FILE)
        self.sender = sender
        self.job = self._load()

    @property
    def busy(self) -> bool:
        return self.job is not None

    def _load(self):
        try:
            return json.loads(self.path.read_text())
        except (FileNotFoundError, ValueError):
            return None

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.job is None:
                self.path.unlink(missing_ok=True)
            else:
                self.path.write_text(json.dumps(self.job))
        except OSError as e:
            log.warning("AWS 작업 상태 저장 실패: %s", e)

    def start(self, now: float, request: dict) -> str:
        if self.busy:
            raise RuntimeError(f"AWS 작업 진행 중: {self.job['op']} {self.job['node']}")
        event_id = self.sender(request)
        self.job = {"op": request["action"], "node": request["node"], "request_id": request["request_id"],
                    "event_id": event_id, "started": now}
        self._save()
        log.info("AWS %s 요청 전송: %s (event %s)", request["action"], request["node"], event_id)
        return event_id

    def tick(self, now: float, ready: set, present: set) -> Optional[Event]:
        """ready: Ready인 AWS 노드 이름, present: 목록에 있는 AWS 노드 이름 (NotReady 포함)."""
        if not self.job:
            return None
        op, node, elapsed = self.job["op"], self.job["node"], now - self.job["started"]
        done = node in ready if op == "add" else node not in present
        if done:
            self.job = None
            self._save()
            return Event(f"aws_{op}_done", elapsed, "모든 단계 완료", worker=node)
        if elapsed > config.AWS_JOB_TIMEOUT_MIN * 60:
            self.job = None
            self._save()
            what = "Ready 노드로 나타나지 않음" if op == "add" else "노드 목록에서 빠지지 않음"
            return Event(f"aws_{op}_failed", elapsed, f"{config.AWS_JOB_TIMEOUT_MIN:.0f}분 안에 {what} (Step Functions 확인 필요)",
                         worker=node)
        return None
