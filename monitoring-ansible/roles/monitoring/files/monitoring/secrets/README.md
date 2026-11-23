# secrets (Git에 올리지 않음)
이 폴더의 README 외 파일은 .gitignore로 제외됨. analyzer 컨테이너에는 /run/secrets 로 마운트됨.

| 파일 | 누가 채움 | 내용 |
|---|---|---|
| `discord_webhook` | 진호 | 디스코드 웹후크 주소 한 줄 |
| `openstack.json` | 홍석 | VM3 생성용 OpenStack 접속 정보 (아래 예시) |
| `vm3-user-data` | 준백 | VM3가 부팅하면서 K3s에 자동 합류하는 cloud-init 스크립트 |
| `k3s.json` | 준백 | VM3 회수(cordon·파드 내보내기·노드 삭제)용 K3s API 정보 |
| `console_password` | 진호 | 시연 콘솔 로그인 비밀번호 한 줄 |
| `k3s_console_token` | 진호 | 시연 콘솔용 K3s 토큰 (`k8s/demo-console/console-rbac.yaml` 적용 후 꺼낸 값) |

## openstack.json
```json
{
  "auth_url": "http://<OpenStack 호스트>:5000/v3",
  "application_credential_id": "openstack application credential create beet-analyzer 로 만든 ID",
  "application_credential_secret": "위에서 나온 secret",
  "compute_url": "",
  "image_id": "K3s 에이전트가 들어 있는 VM3용 이미지 ID",
  "flavor_id": "w1·w2와 같은 flavor ID",
  "network_id": "w1·w2가 붙은 네트워크 ID",
  "security_group": "default",
  "key_name": ""
}
```
- `compute_url`: 비우면 Keystone 카탈로그에서 찾음. 카탈로그 주소가 EC2에서 안 닿으면 `http://<호스트>:8774/v2.1` 직접 적기

## vm3-user-data (예시 — 준백님이 확정)
```bash
#!/bin/bash
curl -sfL https://get.k3s.io | K3S_URL=https://<K3s 서버>:6443 K3S_TOKEN=<노드 토큰> \
  sh -s - agent --node-name beet-k3s-w3
```
- 노드 이름은 반드시 `beet-k3s-w3` (BEET가 이 이름으로 VM3를 찾고 셈)
- 이미지에 K3s를 미리 설치해두면 합류가 훨씬 빨라짐 → 리드타임 단축

## k3s.json
```json
{ "api_url": "https://<K3s 서버>:6443", "token": "BEET 전용 서비스어카운트 토큰", "ca_file": "" }
```
- 필요한 권한: nodes get/patch/delete, pods list, pods/eviction create
