# Terraform CI

2026-11-25 추가. 기존 AWS를 변경하지 않고 저장소의 정적 오류를 검사한다.

## 실행

main push, main 대상 Pull Request, Actions 수동 실행에서 GitHub Ubuntu runner를 사용한다.
Terraform CLI는 1.14.0, Python 정적 검사는 3.12로 고정했다.
기존 Terraform 파일과 provider lock 파일은 변경하지 않았다.

| 단계 | 실행 내용 |
|---|---|
| Formatting | `terraform fmt -check -recursive -diff` |
| Initialization | `terraform init -backend=false -input=false -lockfile=readonly -no-color` |
| Validation | `terraform validate -no-color` |
| Static syntax | Python AST, YAML/JSON 파싱, shell `bash -n` |
| Terraform CI gate | 위 검사들의 성공 여부 확인 |

init은 registry에서 provider를 설치하지만 state backend를 연결하지 않는다.
validate는 구성을 검사하며 AWS 자원과의 일치 여부를 확인하지 않는다.
AWS credentials, OIDC 클라우드 역할, 운영 SSH 키를 추가하지 않았다.
plan/apply/destroy/import와 실제 Ansible 실행은 없다.

## 확인과 수정

PR Checks 또는 저장소 Actions에서 실패한 단계를 확인한다.
fmt 오류는 해당 파일의 `terraform fmt` 결과를 검토한 뒤 반영한다.
lock 파일 오류는 provider 버전 조건과 lock을 함께 확인하며 CI에서 자동 upgrade하지 않는다.
validate 오류는 참조·속성·타입 등을 수정하고 다시 push한다.
YAML 검사는 Ansible 사용자 태그를 허용하는 BaseLoader로 문법만 확인한다.
Kubernetes 스키마·IAM 정책 의미·배포 성공을 확인하는 검사는 아니다.

처음 확인한 PR CI:
https://github.com/kt-beet-infra/aws-infrastructure-terraform/actions/runs/45555964070

최종 gate는 작업 하나라도 실패·취소되면 실패한다. main 병합 자체를 강제 차단하려면
조직 관리자가 branch protection/ruleset의 required checks를 별도로 설정해야 한다.
이번 작업에서 조직의 접근 제어 설정은 변경하지 않았다.
