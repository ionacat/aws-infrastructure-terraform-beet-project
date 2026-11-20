# secrets (Git에 올리지 않음)
이 폴더의 README 외 파일은 .gitignore로 제외됨. analyzer 컨테이너에는 /run/secrets 로 마운트됨.

| 파일 | 누가 채움 | 내용 |
|---|---|---|
| `discord_webhook` | 진호 | 디스코드 웹후크 주소 한 줄 |
| `beet-worker-ssh` | 준백 | VM3 증설 요청용 SSH 개인 키 (cp에서 `analyzer-ssh-command.sh`만 실행 가능) |
| `beet-cp-known-hosts` | 준백 | cp(10.0.0.193) 호스트 키 — 엉뚱한 서버에 접속 안 하게 |
| `openstack.json` | 홍석 | VM3 회수 시 VM 삭제용 OpenStack 접속 정보 (아래 예시) |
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
  "flavor_id": "(회수만 쓰면 비워도 됨)",
  "network_id": "w1·w2가 붙은 네트워크 ID",
  "security_group": "default",
  "key_name": ""
}
```
- `compute_url`: 비우면 Keystone 카탈로그에서 찾음. 카탈로그 주소가 EC2에서 안 닿으면 `http://<호스트>:8774/v2.1` 직접 적기

## VM3 증설 (SSH → cp)
분석 프로그램은 OpenStack을 직접 부르지 않고 cp에 SSH로 `add <flavor>`만 보낸다.
VM 생성 → K3s 합류 → 검증 → Octavia 등록은 cp의 Ansible이 함 → `openstack/worker-automation/`
- 증설용 VM 이름은 `beet-k3s-w2` (cp 스크립트에 고정)
- 보낼 수 있는 flavor는 `analyzer-ssh-command.sh` 허용 목록과 `config.FLAVORS`가 같아야 함

## k3s.json
```json
{ "api_url": "https://<K3s 서버>:6443", "token": "BEET 전용 서비스어카운트 토큰", "ca_file": "" }
```
- 필요한 권한: nodes get/patch/delete, pods list, pods/eviction create
