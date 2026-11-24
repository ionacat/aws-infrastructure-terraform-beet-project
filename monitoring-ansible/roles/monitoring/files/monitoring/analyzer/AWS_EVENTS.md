# AWS 확장 이벤트 명세 (분석 프로그램 ↔ EventBridge · Lambda · Step Functions)

분석 프로그램은 **판단과 요청까지만** 하고, AWS 리소스는 직접 만들지 않는다.
경계: 이벤트를 보내는 데까지는 분석 프로그램(진호), 받아서 EC2를 만들고 지우는 건 Lambda · Step Functions(경빈 · 준용).

```
분석 프로그램(모니터링 EC2) ──PutEvents──▶ EventBridge ──규칙──▶ Lambda ──▶ Step Functions
        ▲                                                                       │
        └──────── K3s 노드 목록(Prometheus)으로 완료 확인 ◀── 노드 합류 / 삭제 ──┘
```

## 1. 언제 보내나

| 이벤트 | 조건 |
| --- | --- |
| 증설 (`add`) | 증설이 필요한데 사내가 막힘 (w2·w3 한도, 할당량 80% 이상, 호스트 CPU 85% 이상 또는 실질 여유 6GB 미만) + AWS 노드가 최대 대수(기본 1) 미만 |
| 회수 (`remove`) | 예약률 50% 미만이 10분 유지 + 남는 노드로 수요 수용 가능 → **AWS 노드부터** 회수 |

한 번에 하나만 보낸다. 진행 중인 요청이 끝나거나 시간 초과(기본 20분)될 때까지 다음 요청은 보내지 않는다.

## 2. 이벤트 형식

- `Source`: `beet.analyzer`
- `DetailType`: `BEET AWS Scale Out` (증설) / `BEET AWS Scale In` (회수)
- `EventBusName`: `default` (환경변수 `AWS_EVENT_BUS`로 변경 가능)

```json
{
  "version": 1,
  "request_id": "9be120aa8d8147be8c9cbe84dca0c430",
  "action": "add",
  "node_name": "beet-aws-1",
  "reason": "물리 호스트 CPU·메모리 안전 여유 부족 → 사내 포화, AWS EC2 합류 요청",
  "demand": {"cpu": 7.5, "memory": 9663676416},
  "observed_at": 1795400000.0,
  "sent_at": 1795400003.2
}
```

| 필드 | 뜻 |
| --- | --- |
| `request_id` | 요청마다 다름. **같은 id로 두 번 오면 한 번만 처리** (EC2 태그로 중복 확인 권장) |
| `action` | `add` / `remove` |
| `node_name` | 증설: **이 이름으로 K3s에 합류** (`--node-name`). 회수: 이 노드를 정리하고 EC2 종료 |
| `demand` | 예측 수요. cpu = 코어, memory = 바이트. 인스턴스 타입 고를 때 참고용 |

EventBridge 규칙 패턴 (경빈):

```json
{"source": ["beet.analyzer"], "detail-type": ["BEET AWS Scale Out", "BEET AWS Scale In"]}
```

## 3. Step Functions가 해줘야 하는 것

**증설 (`add`)**
1. EC2 생성 (태그: `beet:node-name=<node_name>`, `beet:request-id=<request_id>`)
2. Tailscale 연결 (임시 인증키) → k3s agent 설치, `--node-name <node_name>`으로 cp에 합류
3. Octavia LB 멤버 등록 (필요 시)

**회수 (`remove`)**
1. Octavia LB에서 제외
2. 노드 cordon · drain → **`kubectl delete node <node_name>`** ← 이게 빠지면 완료로 인식 못 함
3. EC2 종료

완료 콜백은 필요 없다. 분석 프로그램이 30초마다 노드 목록을 보고 판단한다.
- 증설 완료 = `<node_name>` 노드가 **Ready**로 나타남 → ✅ 카드 + 실제 소요 시간 (AWS 리드타임 실측)
- 회수 완료 = `<node_name>` 노드가 **목록에서 사라짐** → ✅ 카드
- 20분 안에 안 되면 ❌ 카드 (Step Functions 실행 기록 확인)

## 4. 분석 프로그램 쪽 설정

| 환경변수 | 기본값 | 뜻 |
| --- | --- | --- |
| `AWS_ENABLED` | `false` | `true`면 사내 포화 시 AWS 요청. `false`면 🟥 알림만 |
| `AWS_NODE_PREFIX` | `beet-aws-` | AWS 노드 이름 접두사 (`beet-aws-1`, …) |
| `AWS_MAX_NODES` | `1` | 동시에 붙일 AWS 노드 최대 수 |
| `AWS_REGION` | `ap-northeast-2` | |
| `AWS_EVENT_BUS` | `default` | |
| `AWS_JOB_TIMEOUT_MIN` | `20` | 완료 대기 시간 |
| `LEAD_TIME_AWS_MIN` | `10` | AWS 리드타임 (실측 후 수정) |

필요 권한 (모니터링 EC2의 IAM 역할): `events:PutEvents` on `arn:aws:events:<region>:<account>:event-bus/default`

## 5. 정해야 할 것

| # | 항목 | 담당 |
| --- | --- | --- |
| 1 | AWS 노드에 올릴 파드 — Nextcloud는 업로드 파일 · config가 w1 로컬 PVC(RWO)라 EC2에서 못 뜸. KEDA 앱만 보낼지(라벨 · taint), 저장소를 Swift · NFS로 바꿀지 | 홍석 · 준백 |
| 2 | 회수 때 drain · `delete node`를 누가 하나 — Step Functions가 cp에 접근할 경로(SSM · SSH) 또는 cp 자동화 확장 | 준용 · 준백 |
| 3 | K3s 조인 토큰 · cp 주소 보관 위치 (SSM Parameter Store / Secrets Manager) | 경빈 · 준백 |
| 4 | 사내 ↔ EC2 파드 네트워크 (Tailscale 위 flannel) 확인 | 준백 · 홍석 |
| 5 | AWS 노드의 node-exporter 수집 여부 (없어도 판단은 동작, 대시보드용) | 진호 |
