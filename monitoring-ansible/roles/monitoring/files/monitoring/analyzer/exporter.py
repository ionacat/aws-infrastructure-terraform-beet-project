"""예측 결과를 Prometheus 형식(/metrics)으로 내보낸다.
→ Prometheus가 수집해서 Grafana·KEDA·알림 규칙이 프로그램 예측값을 그대로 쓴다.

내보내는 지표
  beet_forecast_value{target, horizon, ...원본 라벨}       예측값 (horizon 초 뒤)
  beet_forecast_lower / beet_forecast_upper{...}           예측 범위 하한·상한 (95%)
  beet_forecast_slope_per_second{target, ...}               추세 기울기
  beet_forecast_steps_removed{target, ...}                  급증 필터가 뺀 계단 수 (최근 기간 기준)
  beet_analyzer_last_run_timestamp_seconds                  마지막으로 판단한 시각
  beet_decision{action}                                     지금 판단 (해당 action만 1)
  beet_actions_total{action}                                실제로 조치(알림·실행)한 횟수
  beet_scaleout_lead_seconds                                실측 VM3 증설 시간
  beet_departure_line_minutes                               출발선 = VM 리드타임 + 안전 여유 (분)
"""
import threading

import config
from decide import ACTIONS_FOR_EXPORT
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import List

from forecast import Forecast

_lock = threading.Lock()
_body = b""
_lead_sec = None   # 마지막으로 잰 실제 VM3 증설 시간 (생성 요청 → K3s Ready)


_decision = "none"
_actions = {}      # action → 조치 횟수


def set_decision(action: str) -> None:
    global _decision
    _decision = action


def count_action(action: str) -> None:
    _actions[action] = _actions.get(action, 0) + 1


def set_lead_time(sec) -> None:
    global _lead_sec
    _lead_sec = sec


def _fmt_labels(labels: dict) -> str:
    def esc(v: str) -> str:
        return str(v).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')
    return "{" + ",".join(f'{k}="{esc(v)}"' for k, v in sorted(labels.items())) + "}"


def update(results: List[Forecast], last_run: float) -> None:
    lines = [
        "# HELP beet_forecast_value 분석 프로그램 예측값 (horizon 초 뒤)",
        "# TYPE beet_forecast_value gauge",
    ]
    for f in results:
        lb = dict(f.labels, target=f.target, horizon=str(f.horizon_sec))
        lines.append(f"beet_forecast_value{_fmt_labels(lb)} {f.predicted}")
    for metric, attr, desc in (("beet_forecast_lower", "lower", "예측 범위 하한 (95%)"),
                               ("beet_forecast_upper", "upper", "예측 범위 상한 (95%)")):
        lines += [f"# HELP {metric} {desc}", f"# TYPE {metric} gauge"]
        for f in results:
            lb = dict(f.labels, target=f.target, horizon=str(f.horizon_sec))
            lines.append(f"{metric}{_fmt_labels(lb)} {getattr(f, attr)}")
    lines += ["# HELP beet_saturation_minutes 기준값 도달까지 남은 시간 (분) — bound: earliest/expected/latest",
              "# TYPE beet_saturation_minutes gauge"]
    for f in results:
        if not f.saturation:
            continue
        for bound in ("earliest", "expected", "latest"):
            v = f.saturation.get(bound)
            if v is not None:
                lb = dict(f.labels, target=f.target, bound=bound)
                lines.append(f"beet_saturation_minutes{_fmt_labels(lb)} {v}")
    lines += ["# HELP beet_forecast_spikes_removed 스파이크 필터가 걸러낸 점 수",
              "# TYPE beet_forecast_spikes_removed gauge"]
    for f in results:
        lines.append(f"beet_forecast_spikes_removed{_fmt_labels(dict(f.labels, target=f.target))} {f.spikes_removed}")
    lines += ["# HELP beet_forecast_slope_per_second 추세 기울기",
              "# TYPE beet_forecast_slope_per_second gauge"]
    for f in results:
        lines.append(f"beet_forecast_slope_per_second{_fmt_labels(dict(f.labels, target=f.target))} {f.slope_per_sec}")
    lines += ["# HELP beet_forecast_steps_removed 급증 필터가 뺀 계단 수",
              "# TYPE beet_forecast_steps_removed gauge"]
    for f in results:
        lines.append(f"beet_forecast_steps_removed{_fmt_labels(dict(f.labels, target=f.target))} {f.steps_removed}")
    if _lead_sec is not None:
        lines += ["# HELP beet_scaleout_lead_seconds 실측 VM3 증설 시간 (생성 요청 → K3s Ready)",
                  "# TYPE beet_scaleout_lead_seconds gauge", f"beet_scaleout_lead_seconds {_lead_sec}"]
    lines += ["# HELP beet_decision 지금 판단 (해당 action만 1)", "# TYPE beet_decision gauge"]
    for a in ACTIONS_FOR_EXPORT:
        lines.append(f'beet_decision{{action="{a}"}} {1 if a == _decision else 0}')
    lines += ["# HELP beet_actions_total 실제로 조치한 횟수", "# TYPE beet_actions_total counter"]
    for a in ACTIONS_FOR_EXPORT:
        lines.append(f'beet_actions_total{{action="{a}"}} {_actions.get(a, 0)}')
    lines += ["# HELP beet_departure_line_minutes 출발선: VM 리드타임 + 안전 여유 (분)",
              "# TYPE beet_departure_line_minutes gauge",
              f"beet_departure_line_minutes {config.LEAD_TIME_VM_MIN + config.SAFETY_MIN}"]
    lines += ["# TYPE beet_analyzer_last_run_timestamp_seconds gauge",
              f"beet_analyzer_last_run_timestamp_seconds {last_run}", ""]
    global _body
    with _lock:
        _body = "\n".join(lines).encode()


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_response(404)
            self.end_headers()
            return
        with _lock:
            body = _body
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def start(port: int) -> None:
    server = ThreadingHTTPServer(("0.0.0.0", port), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
