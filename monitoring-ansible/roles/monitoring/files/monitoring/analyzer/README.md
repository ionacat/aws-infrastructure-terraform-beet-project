# BEET에 몸을 맡겨라! — Beet팀 분석 프로그램

(폴더·컨테이너 이름은 `analyzer`)

30초마다 Prometheus 지표를 읽고 **재배치 / VM3 추가 / AWS 확장 / 회수**를 판단한다.
기준값은 `prometheus/rules/scaling.yml`과 같게 맞춰 둠 (`config.py`).

| 파일 | 역할 | 담당 |
| --- | --- | --- |
| `saturation.py` | **포화 시점 예측 코어** — ① Hampel 필터(스파이크 제거) ② 선형회귀 신뢰구간으로 포화 시점 범위(가장 빠름·예상·가장 늦음) ③ 리드타임 역산 | 진호 |
| `forecast.py` | **예측** — NumPy로 직선 예측(최소제곱) + 급증(계단) 필터. 디스크·메모리는 필터 켬, 트래픽·예약률은 끔 | 진호 |
| `exporter.py` | 예측값을 `:8000/metrics`로 내보냄 → Prometheus 수집 → Grafana·KEDA·알림에서 사용 | 진호 |
| `decide.py` | 판단 로직 (지표 → 조치) | 진호 |
| `prom.py` | Prometheus 조회 | 진호 |
| `actions.py` | 디스코드 알림 + 실행 시작 (`is_live`: 실제 실행인지 알림만인지) | 진호 |
| `executor.py` | VM3 증설: SSH로 cp에 `add <flavor>` → cp의 Ansible이 생성·합류·검증·Octavia 등록 / 회수: K3s·OpenStack API | 준백·진호 |
| `config.py` | 기준값, DRY_RUN·AWS_ENABLED 스위치 | 진호 |
| `test_decide.py` | 판단 로직 테스트 | 진호 |

## 판단 순서
1. 특정 VM CPU steal > 10% → **재배치** (증설해도 안 풀리는 상황)
2. **리드타임 역산**: 클러스터 예약률이 85%에 닿는 가장 빠른 시점 − 확장 리드타임 − 안전 여유(5분) ≤ 0 → 지금 확장 시작
   - OpenStack 할당량 < 80% → **VM3 추가** (리드타임 6분, 가정값)
   - **사양(flavor) 선택**: 메모리가 먼저 차면 `t3.medium-6g`(6GB), CPU면 `t3.medium`(4GB)부터.
     VM을 띄운 뒤에도 물리 호스트에 2GB가 남아야 함 → 안 되면 한 단계 작게, 그래도 안 되면 증설 안 하고 알림만
3. 사내 포화 → **AWS 확장** (리드타임 10분, 가정값 / `AWS_ENABLED=false`면 알림만)
4. CPU 예약률 < 50%가 15분 지속 → **회수** (AWS부터, 그다음 VM3)

증설·회수 후 10분은 쿨다운. 지표를 못 읽으면 아무것도 안 함.
알림만 하는 모드에서는 같은 판단을 한 번만 알림 (VM3 수가 바뀌면 다시 알림) — 쿨다운마다 같은 카드가 반복되던 문제 수정.

## VM3 증설 경로
```
분석 프로그램(EC2) ──SSH "add t3.medium-6g"──▶ cp: analyzer-ssh-command.sh ──▶ Ansible provision.yml
                                                  (허용 목록 밖 명령은 거절, 동시 실행 잠금)     VM 생성 → K3s 합류 → 검증 → Octavia 등록
```
- 증설용 VM 이름: `beet-k3s-w2` (cp 스크립트에 고정)
- cp 쪽 코드: `openstack/worker-automation/`
- 종료 코드 0 성공 / 75 다른 증설 진행 중 / 64 거절

## 실행
```bash
docker compose up -d --build analyzer
docker logs -f analyzer
```
| 설정 | 동작 |
| --- | --- |
| `DRY_RUN=true` (기본) | 판단 결과를 디스코드로만 보내고 실제 실행은 안 함 |
| `LIVE_ADD_VM=true` | **VM3 추가만** 실제 실행, 나머지(회수 등)는 알림만 |
| `DRY_RUN=false` | 전부 실제 실행 |
| `DEMO_MODE=true` | 시간만 짧게, 실행은 안 함 |

## 포화 시점 예측 시뮬레이션 (`test_saturation.py`)
메모리 50%에서 분당 0.4% 증가, 노이즈 ±1.5%, 스파이크 4회 → 100분 뒤 90% 도달
- 포화 11.5분 전에 확장 시작 → 확장 완료 후 5.5분 여유 (데이터 20가지에서 10.5~13.5분 전)
- 포화에 가까워질수록 범위가 좁아짐, 스파이크 필터가 없으면 범위가 넓어짐
- 리드타임·여유값은 가정값이라 실제 VM3 생성·EC2 합류 시간을 측정한 뒤 `config.py`에서 수정

## 테스트
```bash
cd monitoring/analyzer && python3 -m unittest -v
```
