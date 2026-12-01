import json
import os
import time
import urllib.request
import boto3

ec2 = boto3.client("ec2", region_name="ap-northeast-2")
ssm = boto3.client("ssm", region_name="ap-northeast-2")

USER_DATA_TEMPLATE = """#!/bin/bash
set -ex

export K3S_CP_IP="__CP_IP__"
export K3S_NODE_NAME="__NODE_NAME__"
export K3S_TOKEN_PARAM_NAME="__K3S_TOKEN_PARAM_NAME__"
export OS_SECRET_PARAM_NAME="__OS_SECRET_PARAM_NAME__"
export OS_AUTH_URL="__OS_AUTH_URL__"
export OS_OCTAVIA_URL="__OS_OCTAVIA_URL__"
export OS_APP_CRED_ID="__OS_APP_CRED_ID__"
export OCTAVIA_POOL_ID="__OCTAVIA_POOL_ID__"
export PRIVATE_IP=$(hostname -I | awk '{print $1}')

# 0. boto3 확인 후 없으면 설치하고, SSM Parameter Store(SecureString)에서 자격 증명 런타임 조회
python3 -c "import boto3" 2>/dev/null || (apt-get update -y && apt-get install -y python3-boto3)
export K3S_TOKEN=$(python3 -c 'import boto3, os; print(boto3.client("ssm", region_name="ap-northeast-2").get_parameter(Name=os.environ["K3S_TOKEN_PARAM_NAME"], WithDecryption=True)["Parameter"]["Value"])')
export OS_APP_CRED_SECRET=$(python3 -c 'import boto3, os; print(boto3.client("ssm", region_name="ap-northeast-2").get_parameter(Name=os.environ["OS_SECRET_PARAM_NAME"], WithDecryption=True)["Parameter"]["Value"])')

# 1. K3s Agent 설치 및 클러스터 합류
curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION="v1.36.6+k3s1" K3S_URL="https://${K3S_CP_IP}:6443" K3S_TOKEN="${K3S_TOKEN}" \
  INSTALL_K3S_EXEC="agent --node-name ${K3S_NODE_NAME} --node-ip=${PRIVATE_IP}" sh -

# 2. 온프레미스 OpenStack Octavia 풀에 현재 EC2 IP 자동 등록
python3 - <<'EOF'
import json, os, time, urllib.request

auth_url = os.environ["OS_AUTH_URL"].rstrip("/")
octavia_url = os.environ["OS_OCTAVIA_URL"].rstrip("/")
pool_id = os.environ["OCTAVIA_POOL_ID"]
node_name = os.environ["K3S_NODE_NAME"]
private_ip = os.environ["PRIVATE_IP"]

def req(method, url, token=None, body=None):
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["X-Auth-Token"] = token
    r = urllib.request.Request(url, method=method, headers=headers,
                               data=json.dumps(body).encode() if body else None)
    with urllib.request.urlopen(r, timeout=15) as resp:
        raw = resp.read()
        return resp.headers, (json.loads(raw) if raw else {})

auth_body = {"auth": {"identity": {
    "methods": ["application_credential"],
    "application_credential": {
        "id": os.environ["OS_APP_CRED_ID"],
        "secret": os.environ["OS_APP_CRED_SECRET"]
    }
}}}
headers, _ = req("POST", f"{auth_url}/auth/tokens", body=auth_body)
token = headers["X-Subject-Token"]

_, data = req("GET", f"{octavia_url}/v2.0/lbaas/pools/{pool_id}/members", token=token)
existing = [m for m in data.get("members", []) if m["address"] == private_ip and m["protocol_port"] == 80]

if not existing:
    _, created = req("POST", f"{octavia_url}/v2.0/lbaas/pools/{pool_id}/members", token=token, body={
        "member": {
            "name": node_name,
            "address": private_ip,
            "protocol_port": 80,
            "admin_state_up": True
        }
    })
    member_id = created["member"]["id"]
else:
    member_id = existing[0]["id"]

for _ in range(40):
    _, m_data = req("GET", f"{octavia_url}/v2.0/lbaas/pools/{pool_id}/members/{member_id}", token=token)
    if m_data["member"]["provisioning_status"] == "ACTIVE":
        print(f"Octavia member registered: {member_id} ({private_ip}:80)")
        break
    time.sleep(3)
EOF
"""


def _get_ssm_secret(param_name):
    resp = ssm.get_parameter(Name=param_name, WithDecryption=True)
    return resp["Parameter"]["Value"]


def _remove_octavia_member(private_ip):
    auth_url = os.environ.get("OS_AUTH_URL", "").rstrip("/")
    octavia_url = os.environ.get("OS_OCTAVIA_URL", "").rstrip("/")
    pool_id = os.environ.get("OCTAVIA_POOL_ID", "e87440df-3f2d-4479-9d00-db8f31b021b0")
    app_id = os.environ.get("OS_APP_CRED_ID", "")
    secret_param = os.environ.get("OS_SECRET_PARAM_NAME", "/beet/openstack/app-cred-secret")
    app_secret = _get_ssm_secret(secret_param)

    if not (auth_url and octavia_url and app_id and app_secret and private_ip):
        return

    def req(method, url, token=None, body=None):
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if token:
            headers["X-Auth-Token"] = token
        r = urllib.request.Request(url, method=method, headers=headers,
                                   data=json.dumps(body).encode() if body else None)
        with urllib.request.urlopen(r, timeout=15) as resp:
            raw = resp.read()
            return resp.headers, (json.loads(raw) if raw else {})

    headers, _ = req("POST", f"{auth_url}/auth/tokens", body={
        "auth": {"identity": {
            "methods": ["application_credential"],
            "application_credential": {"id": app_id, "secret": app_secret}
        }}
    })
    token = headers["X-Subject-Token"]
    _, data = req("GET", f"{octavia_url}/v2.0/lbaas/pools/{pool_id}/members", token=token)
    for m in data.get("members", []):
        if m["address"] == private_ip and m["protocol_port"] == 80:
            req("DELETE", f"{octavia_url}/v2.0/lbaas/pools/{pool_id}/members/{m['id']}", token=token)


def lambda_handler(event, context):
    print("Received event:", json.dumps(event, ensure_ascii=False))
    detail = event.get("detail", event)
    action = detail.get("action")
    node_name = detail.get("node_name", "beet-aws-1")
    request_id = detail.get("request_id", "manual-test")

    if action == "remove":
        resp = ec2.describe_instances(
            Filters=[
                {"Name": "tag:beet:node-name", "Values": [node_name]},
                {"Name": "instance-state-name", "Values": ["pending", "running"]},
            ]
        )
        instance_ids = []
        for res in resp["Reservations"]:
            for inst in res["Instances"]:
                instance_ids.append(inst["InstanceId"])
                try:
                    _remove_octavia_member(inst.get("PrivateIpAddress"))
                except Exception as e:
                    print("Octavia member cleanup warning:", e)
        if instance_ids:
            ec2.terminate_instances(InstanceIds=instance_ids)
        return {"status": "removed", "node_name": node_name, "terminated_ids": instance_ids}

    if action == "add":
        dup = ec2.describe_instances(
            Filters=[
                {"Name": "tag:beet:request-id", "Values": [request_id]},
                {"Name": "instance-state-name", "Values": ["pending", "running"]},
            ]
        )
        existing_ids = [
            inst["InstanceId"]
            for res in dup["Reservations"]
            for inst in res["Instances"]
        ]
        if existing_ids:
            return {"status": "already_exists", "node_name": node_name, "instance_id": existing_ids[0]}

        cp_ip = os.environ.get("K3S_CP_IP", "10.0.0.193")
        token_param_name = os.environ.get("K3S_TOKEN_PARAM_NAME", "/beet/k3s/node-token")
        secret_param_name = os.environ.get("OS_SECRET_PARAM_NAME", "/beet/openstack/app-cred-secret")
        worker_profile = os.environ.get("WORKER_INSTANCE_PROFILE", "beet-aws-worker-role")

        user_data = (
            USER_DATA_TEMPLATE
            .replace("__CP_IP__", cp_ip)
            .replace("__NODE_NAME__", node_name)
            .replace("__K3S_TOKEN_PARAM_NAME__", token_param_name)
            .replace("__OS_SECRET_PARAM_NAME__", secret_param_name)
            .replace("__OS_AUTH_URL__", os.environ["OS_AUTH_URL"])
            .replace("__OS_OCTAVIA_URL__", os.environ["OS_OCTAVIA_URL"])
            .replace("__OS_APP_CRED_ID__", os.environ["OS_APP_CRED_ID"])
            .replace("__OCTAVIA_POOL_ID__", os.environ.get("OCTAVIA_POOL_ID", "e87440df-3f2d-4479-9d00-db8f31b021b0"))
        )

        run_kwargs = dict(
            ImageId=os.environ["AMI_ID"],
            InstanceType="t3.small",
            KeyName="beet-monitoring-key",
            MinCount=1,
            MaxCount=1,
            SubnetId=os.environ["PRIVATE_SUBNET_ID"],
            SecurityGroupIds=[os.environ["SECURITY_GROUP_ID"]],
            IamInstanceProfile={"Name": worker_profile},
            UserData=user_data,
            TagSpecifications=[
                {
                    "ResourceType": "instance",
                    "Tags": [
                        {"Key": "Name", "Value": node_name},
                        {"Key": "Project", "Value": "Beet-AutoScaling"},
                        {"Key": "beet:node-name", "Value": node_name},
                        {"Key": "beet:request-id", "Value": request_id},
                    ],
                },
                {
                    "ResourceType": "volume",
                    "Tags": [{"Key": "Project", "Value": "Beet-AutoScaling"}],
                },
            ],
        )

        resp = ec2.run_instances(**run_kwargs)
        instance_id = resp["Instances"][0]["InstanceId"]

        for _ in range(6):
            time.sleep(5)
            check = ec2.describe_instances(InstanceIds=[instance_id])
            state = check["Reservations"][0]["Instances"][0]["State"]["Name"]
            if state == "running":
                break

        return {"status": "created", "node_name": node_name, "instance_id": instance_id, "state": state}

    return {"status": "ignored", "reason": f"Unknown action: {action}"}