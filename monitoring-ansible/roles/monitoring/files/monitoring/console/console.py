"""BEET 무대 콘솔 — 시연용 부하 버튼 모음 (모니터링 EC2에서 실행, Cloudflare 도메인으로 접속)

지금 있는 시나리오
  📦 컨테이너 부하: pause 파드로 CPU 예약률만 올리고 내림 → BEET가 VM 추가 / 회수 판단
    (pause 파드는 실제 CPU·메모리를 거의 안 씀. 노드 '자리'만 차지)

나중에 추가: VM 과밀(재배치), 호스트 과밀, 실제 VM3 생성 확인

외부 라이브러리 없음.
  - K3s API: EC2 → Tailscale → cp:6443, beet-demo 네임스페이스 전용 토큰 (k8s/demo-console/console-rbac.yaml)
  - 로그인: secrets/console_password 비밀번호 (도메인이 외부에 열리므로 필수)
"""
import base64
import hashlib
import hmac
import json
import os
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NS = os.getenv("LOAD_NAMESPACE", "beet-demo")
NAME = os.getenv("LOAD_NAME", "beet-load")
IMAGE = os.getenv("LOAD_IMAGE", "registry.k8s.io/pause:3.9")
CPU_REQ = os.getenv("LOAD_CPU", "100m")
BASE = int(os.getenv("LOAD_BASE", "4"))         # 준비 상태 파드 수
MAX = int(os.getenv("LOAD_MAX", "30"))          # 최대 파드 수 (안전 상한)
STEP_SEC = int(os.getenv("STEP_SEC", "10"))     # 한 단계 간격
PROM_URL = os.getenv("PROM_URL", "http://prometheus:9090").rstrip("/")
GRAFANA_URL = os.getenv("GRAFANA_URL", "https://grafana.monittoring.co.kr/d/beet-decision")
K8S_URL = os.getenv("K8S_URL", "https://kubernetes.default.svc").rstrip("/")
TOKEN_FILE = os.getenv("TOKEN_FILE", "/run/secrets/k3s_console_token")
CA_FILE = os.getenv("K8S_CA_FILE", "")                  # 비우면 인증서 검사 안 함 (Tailscale IP는 K3s 인증서에 없어서)
PASSWORD_FILE = os.getenv("CONSOLE_PASSWORD_FILE", "/run/secrets/console_password")
PORT = int(os.getenv("PORT", "8080"))

LOG = deque(maxlen=300)
_job = {"name": None, "stop": threading.Event(), "thread": None}
_lock = threading.Lock()


def log(msg: str) -> None:
    LOG.append(f"[{time.strftime('%H:%M:%S')}] {msg}")


# ── Kubernetes API ─────────────────────────────────────────
def _k8s(method: str, path: str, body=None, ctype="application/json"):
    try:
        token = open(TOKEN_FILE).read().strip()
    except FileNotFoundError:
        token = os.getenv("K8S_TOKEN", "")
        if not token:
            raise RuntimeError(f"K3s 토큰 파일 없음 ({TOKEN_FILE})")
    ctx = ssl.create_default_context(cafile=CA_FILE) if CA_FILE else ssl._create_unverified_context()
    req = urllib.request.Request(K8S_URL + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=10, context=ctx) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise RuntimeError(f"Kubernetes {e.code}: {e.read().decode(errors='replace')[:200]}")


DEPLOY = f"/apis/apps/v1/namespaces/{NS}/deployments"


def get_deploy():
    return _k8s("GET", f"{DEPLOY}/{NAME}")


def replicas() -> int:
    d = get_deploy()
    return 0 if d is None else d["spec"].get("replicas", 0)


def scale(n: int) -> None:
    n = max(0, min(MAX, n))
    _k8s("PATCH", f"{DEPLOY}/{NAME}/scale", {"spec": {"replicas": n}}, "application/merge-patch+json")


def create(n: int) -> None:
    labels = {"app": NAME, "beet/demo": "load"}
    _k8s("POST", DEPLOY, {
        "apiVersion": "apps/v1", "kind": "Deployment",
        "metadata": {"name": NAME, "namespace": NS, "labels": labels},
        "spec": {"replicas": n, "selector": {"matchLabels": {"app": NAME}},
                 "template": {"metadata": {"labels": labels}, "spec": {
                     "terminationGracePeriodSeconds": 0,
                     "containers": [{"name": "pause", "image": IMAGE,
                                     "resources": {"requests": {"cpu": CPU_REQ}}}]}}}})


def pod_counts() -> dict:
    sel = urllib.parse.quote(f"app={NAME}")
    data = _k8s("GET", f"/api/v1/namespaces/{NS}/pods?labelSelector={sel}") or {"items": []}
    c = {"Running": 0, "Pending": 0}
    for p in data["items"]:
        if p["metadata"].get("deletionTimestamp"):
            continue
        ph = p.get("status", {}).get("phase", "")
        if ph in c:
            c[ph] += 1
    return c


# ── 동작 ───────────────────────────────────────────────────
def _ramp(target: int, step: int, stop: threading.Event) -> None:
    cur = replicas()
    while not stop.is_set() and cur != target:
        cur = min(target, cur + step) if step > 0 else max(target, cur + step)
        scale(cur)
        log(f"파드 {cur}개")
        if cur != target and stop.wait(STEP_SEC):
            break


def _run(name: str, fn) -> str:
    with _lock:
        if _job["thread"] and _job["thread"].is_alive():
            return f"'{_job['name']}' 진행 중이에요. 끝나거나 '중지'를 누른 뒤 다시 해주세요."
        stop = threading.Event()

        def wrap():
            try:
                fn(stop)
                log(f"✅ {name} 끝" if not stop.is_set() else f"⏹ {name} 중지됨")
            except Exception as e:
                log(f"❌ {name} 실패: {e}")
        t = threading.Thread(target=wrap, daemon=True)
        _job.update(name=name, stop=stop, thread=t)
        t.start()
    return f"{name} 시작"


def act_prepare(stop):
    if get_deploy() is None:
        create(BASE)
        log(f"부하 파드 {BASE}개 생성 (파드당 CPU {CPU_REQ} 예약)")
    else:
        scale(BASE)
        log(f"부하 파드 {BASE}개로 맞춤")
    log("👉 3분 정도 기다렸다가 '천천히 올리기'를 누르세요 (평소 구간이 있어야 '갑자기 오른다'를 잡음)")


def act_ramp_up(stop):
    if get_deploy() is None:
        raise RuntimeError("먼저 '준비'를 눌러주세요")
    log(f"{STEP_SEC}초마다 +1개씩 {MAX}개까지 올림")
    _ramp(MAX, +1, stop)


def act_spike(stop):
    if get_deploy() is None:
        raise RuntimeError("먼저 '준비'를 눌러주세요")
    scale(MAX)
    log(f"한 번에 {MAX}개로 올림")


def act_ramp_down(stop):
    if get_deploy() is None:
        raise RuntimeError("부하 파드가 없어요")
    log(f"{STEP_SEC}초마다 -3개씩 {BASE}개까지 내림")
    _ramp(BASE, -3, stop)
    if not stop.is_set():
        log("👉 2~3분 뒤 🟩 회수 알림이 와요")


def act_cleanup(stop):
    if get_deploy() is None:
        log("정리할 부하 파드가 없어요")
        return
    _k8s("DELETE", f"{DEPLOY}/{NAME}")
    log("부하 파드 전부 삭제")


ACTIONS = {
    "prepare": ("준비", act_prepare),
    "ramp_up": ("천천히 올리기", act_ramp_up),
    "spike": ("한 번에 올리기", act_spike),
    "ramp_down": ("천천히 내리기", act_ramp_down),
    "cleanup": ("정리", act_cleanup),
}


def stop_job() -> str:
    t = _job["thread"]
    if t and t.is_alive():
        _job["stop"].set()
        return f"'{_job['name']}' 중지 요청"
    return "진행 중인 작업이 없어요"


# ── 상태 (Prometheus + K8s) ─────────────────────────────────
def _prom(expr: str):
    url = f"{PROM_URL}/api/v1/query?" + urllib.parse.urlencode({"query": expr})
    with urllib.request.urlopen(url, timeout=5) as r:
        res = json.load(r)["data"]["result"]
    return res


def _scalar(expr: str):
    res = _prom(expr)
    return float(res[0]["value"][1]) if res else None


DECISION_KO = {"none": "정상", "no_data": "지표 없음", "relocate": "🔀 재배치", "add_vm": "🟧 VM 추가",
               "add_aws": "☁️ AWS 확장", "saturated": "🟥 사내 포화", "remove_aws": "🟩 AWS 회수",
               "remove_vm": "🟩 VM3 회수"}


def status() -> dict:
    s = {"job": _job["name"] if _job["thread"] and _job["thread"].is_alive() else None,
         "max": MAX, "base": BASE, "grafana": GRAFANA_URL, "log": list(LOG)[-120:]}
    try:
        d = get_deploy()
        s["replicas"] = None if d is None else d["spec"].get("replicas", 0)
        s["pods"] = pod_counts() if d is not None else {"Running": 0, "Pending": 0}
        s["k8s_ok"] = True
    except Exception as e:
        s["k8s_ok"], s["k8s_err"] = False, str(e)[:150]
    try:
        s["ratio"] = _scalar("beet:cluster_cpu_requests:ratio")
        s["earliest"] = _scalar('min(beet_saturation_minutes{bound="earliest", '
                                'target=~"cluster_(cpu|mem)_requests_ratio"})')
        dec = _prom("beet_decision == 1")
        s["decision"] = DECISION_KO.get(dec[0]["metric"].get("action"), "-") if dec else None
        age = _scalar("time() - beet_analyzer_last_run_timestamp_seconds")
        s["beet_age"] = age
        s["prom_ok"] = True
    except Exception as e:
        s["prom_ok"], s["prom_err"] = False, str(e)[:150]
    return s


# ── 로그인 ──────────────────────────────────────────────────
def _password() -> str:
    try:
        return open(PASSWORD_FILE).read().strip()
    except FileNotFoundError:
        return os.getenv("CONSOLE_PASSWORD", "")


def _sign(pw: str) -> str:
    return hmac.new(pw.encode(), b"beet-console", hashlib.sha256).hexdigest()


def _authed(handler) -> bool:
    pw = _password()
    if not pw:
        return True     # 비밀번호 미설정이면 열어둠 (로그에 경고)
    cookie = handler.headers.get("Cookie", "")
    token = dict(c.strip().split("=", 1) for c in cookie.split(";") if "=" in c).get("beet_s", "")
    return hmac.compare_digest(token, _sign(pw))


LOGIN = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>BEET 무대 콘솔 — 로그인</title><style>body{margin:0;height:100vh;display:grid;place-items:center;background:#0f1218;color:#e8ecf3;
font-family:system-ui,"Apple SD Gothic Neo","Malgun Gothic",sans-serif}form{background:#171c25;border:1px solid #273042;border-radius:12px;padding:28px;width:320px}
h1{font-size:18px;margin:0 0 16px}h1 span{color:#f0a030}input{width:100%;box-sizing:border-box;padding:11px;border-radius:8px;border:1px solid #273042;background:#0b0e13;color:#e8ecf3;font-size:15px}
button{margin-top:12px;width:100%;padding:11px;border:0;border-radius:8px;background:#f0a030;color:#1b1205;font-weight:700;font-size:15px;cursor:pointer}p{color:#e04848;font-size:13px;margin:10px 0 0}</style></head>
<body><form method="post" action="/login"><h1>🎶 BEET <span>무대 콘솔</span></h1><input type="password" name="pw" placeholder="비밀번호" autofocus>
<button>들어가기</button>__ERR__</form></body></html>"""


# ── 웹 ─────────────────────────────────────────────────────
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/healthz":
            return self._send(200, {"ok": True})
        if self.path == "/login":
            return self._send(200, LOGIN.replace("__ERR__", "").encode(), "text/html; charset=utf-8")
        if not _authed(self):
            if self.path.startswith("/api/"):
                return self._send(401, {"error": "로그인 필요"})
            self.send_response(302)
            self.send_header("Location", "/login")
            self.end_headers()
            return
        if self.path in ("/", "/index.html"):
            return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        if self.path == "/api/status":
            return self._send(200, status())
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path == "/login":
            n = int(self.headers.get("Content-Length") or 0)
            pw = urllib.parse.parse_qs(self.rfile.read(n).decode()).get("pw", [""])[0]
            if _password() and hmac.compare_digest(pw, _password()):
                self.send_response(302)
                self.send_header("Set-Cookie", f"beet_s={_sign(pw)}; Path=/; HttpOnly; SameSite=Lax; Max-Age=43200")
                self.send_header("Location", "/")
                self.end_headers()
                log("로그인")
                return
            time.sleep(1)   # 비밀번호 마구 넣어보기 방지
            return self._send(401, LOGIN.replace("__ERR__", "<p>비밀번호가 달라요</p>").encode(), "text/html; charset=utf-8")
        if not _authed(self):
            return self._send(401, {"error": "로그인 필요"})
        if self.path == "/api/stop":
            msg = stop_job()
        elif self.path == "/api/clear":
            LOG.clear()
            msg = "로그 지움"
        elif self.path.startswith("/api/action/"):
            key = self.path.rsplit("/", 1)[1]
            if key not in ACTIONS:
                return self._send(404, {"error": "모르는 동작"})
            name, fn = ACTIONS[key]
            msg = _run(name, fn)
        else:
            return self._send(404, {"error": "not found"})
        log(msg)
        self._send(200, {"message": msg})


PAGE = r"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>BEET 무대 콘솔</title>
<style>
:root{--bg:#0f1218;--panel:#171c25;--line:#273042;--text:#e8ecf3;--sub:#8b96a8;--accent:#f0a030;--green:#3fb06a;--red:#e04848;--blue:#4c8dff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font-family:system-ui,-apple-system,"Apple SD Gothic Neo","Malgun Gothic",sans-serif}
header{display:flex;align-items:center;gap:12px;padding:14px 28px;border-bottom:2px solid var(--accent);background:#121620}
header .logo{font-weight:800;letter-spacing:.5px}header .logo span{color:var(--accent)}
header nav{margin-left:auto;display:flex;gap:16px}header a{color:var(--accent);text-decoration:none;font-size:14px}
.hero{padding:28px 28px 8px}.chip{display:inline-block;border:1px solid var(--accent);color:var(--accent);border-radius:99px;padding:2px 10px;font-size:12px}
h1{margin:10px 0 6px;font-size:26px}.hero p{color:var(--sub);margin:0;line-height:1.6;font-size:14px}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;padding:18px 28px}
.stat{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.stat .k{color:var(--sub);font-size:12px}.stat .v{font-size:26px;font-weight:800;margin-top:6px}
.cards{display:grid;grid-template-columns:2fr 1fr;gap:16px;padding:0 28px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:18px}
.card h2{margin:0 0 4px;font-size:17px}.card .desc{color:var(--sub);font-size:13px;line-height:1.6;margin-bottom:14px}
.row{display:flex;align-items:center;gap:8px;margin:14px 0 6px;color:var(--sub);font-size:12px}
.btns{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
button{border:1px solid var(--line);background:#1d2330;color:var(--text);border-radius:8px;padding:12px;text-align:left;cursor:pointer;font-size:15px;font-weight:700}
button small{display:block;font-weight:400;color:var(--sub);font-size:12px;margin-top:3px}
button.primary{background:var(--accent);border-color:var(--accent);color:#1b1205}button.primary small{color:#3d2a0c}
button.danger{border-color:var(--red);color:#ff8a8a}button:disabled{opacity:.45;cursor:not-allowed}
button:hover:not(:disabled){filter:brightness(1.12)}
.soon{list-style:none;padding:0;margin:0}.soon li{border:1px dashed var(--line);border-radius:8px;padding:10px 12px;margin-bottom:8px;color:var(--sub);font-size:13px}
.soon b{color:var(--text)}
.dot{width:9px;height:9px;border-radius:50%;display:inline-block;background:var(--sub)}
.ok{background:var(--green)}.bad{background:var(--red)}.busy{background:var(--accent)}
.logbox{margin:16px 28px 28px;background:#0b0e13;border:1px solid var(--line);border-radius:12px}
.logbox .bar{display:flex;align-items:center;padding:10px 14px;border-bottom:1px solid var(--line);font-weight:700;font-size:14px}
.logbox .bar span{margin-left:auto;display:flex;gap:6px}.logbox .bar button{padding:4px 10px;font-size:12px}
pre{margin:0;padding:14px;height:260px;overflow:auto;color:#9fd4ff;font-size:13px;line-height:1.55;white-space:pre-wrap}
.note{color:var(--sub);font-size:12px;text-align:center;margin:-14px 0 24px}
@media(max-width:900px){.stats{grid-template-columns:repeat(2,1fr)}.cards{grid-template-columns:1fr}.btns{grid-template-columns:1fr 1fr}}
</style></head><body>
<header><div class="logo">🎶 BEET <span>무대 콘솔</span></div>
<nav><a id="g" href="#" target="_blank">Grafana 판단 현황</a></nav></header>
<section class="hero"><span class="chip">K3s · Prometheus · BEET에 몸을 맡겨라!</span>
<h1>예측형 자원 배치 시연 콘솔</h1>
<p>버튼으로 부하를 만들고, BEET가 포화 전에 VM 추가를 판단하는지 Grafana·디스코드에서 확인합니다.</p></section>
<section class="stats">
<div class="stat"><div class="k">CPU 예약률</div><div class="v" id="ratio">-</div></div>
<div class="stat"><div class="k">85% 도달까지 (빠르면)</div><div class="v" id="early">-</div></div>
<div class="stat"><div class="k">BEET 지금 판단</div><div class="v" id="dec">-</div></div>
<div class="stat"><div class="k">부하 파드 (실행 / 대기)</div><div class="v" id="pods">-</div></div>
</section>
<section class="cards">
<div class="card"><h2>📦 컨테이너 부하 — 예약률 올리기</h2>
<div class="desc">CPU를 '찜'만 하는 pause 파드(파드당 CPU 0.1개 예약)를 늘려 노드 자리를 채웁니다. 실제 CPU·메모리는 거의 쓰지 않습니다.<br>
순서: <b>준비 → 3분 대기 → 천천히 올리기</b> → 🟧 VM 추가 알림 → <b>천천히 내리기</b> → 🟩 회수 알림 → <b>정리</b></div>
<div class="row"><span class="dot" id="jobdot"></span><span id="job">대기 중</span></div>
<div class="btns">
<button data-a="prepare">준비<small>부하 파드 BASE개</small></button>
<button class="primary" data-a="ramp_up">천천히 올리기<small>10초마다 +1 → MAX개</small></button>
<button data-a="spike">한 번에 올리기<small>바로 MAX개 (급증 상황)</small></button>
<button class="primary" data-a="ramp_down">천천히 내리기<small>10초마다 −3 → BASE개</small></button>
<button id="stop">중지<small>진행 중인 동작 멈춤</small></button>
<button class="danger" data-a="cleanup">정리<small>부하 파드 전부 삭제</small></button>
</div></div>
<div class="card"><h2>🧩 추가 예정 시나리오</h2>
<div class="desc">시스템 구축이 끝나면 여기에 버튼이 생깁니다.</div>
<ul class="soon"><li><b>🔀 VM 과밀 → 재배치</b><br>시끄러운 이웃 VM으로 steal 유발</li>
<li><b>🖥 호스트 과밀</b><br>호스트 부하 → 재배치 카드에 호스트 🔥</li>
<li><b>✅ 실제 VM3 생성·합류</b><br>DRY-RUN 해제 후 노드 확장 확인</li></ul></div>
</section>
<section class="logbox"><div class="bar">실행 로그<span><button id="copy">복사</button><button id="clear">지우기</button></span></div>
<pre id="log">버튼을 누르면 여기에 결과가 나옵니다.</pre></section>
<p class="note">※ 로그인한 사람만 사용 · 부하 파드는 beet-demo 네임스페이스에만 생성 · 한 번에 하나의 동작만 실행</p>
<script>
const $=s=>document.querySelector(s);let busy=null;
async function post(u){const r=await fetch(u,{method:'POST'});if(r.status===401){location='/login';return}const j=await r.json();await tick();return j}
document.querySelectorAll('[data-a]').forEach(b=>b.onclick=async()=>{
 if(b.dataset.a==='cleanup'&&!confirm('부하 파드를 전부 삭제할까요?'))return;
 if(b.dataset.a==='spike'&&!confirm('한 번에 최대치로 올릴까요? (급증 상황)'))return;
 await post('/api/action/'+b.dataset.a)});
$('#stop').onclick=()=>post('/api/stop');$('#clear').onclick=()=>post('/api/clear');
$('#copy').onclick=()=>navigator.clipboard.writeText($('#log').textContent);
function pct(x){return x==null?'-':(x*100).toFixed(1)+'%'}
async function tick(){try{const r=await fetch('/api/status');if(r.status===401){location='/login';return}const s=await r.json();
 $('#g').href=s.grafana;
 document.querySelectorAll('small').forEach(e=>{e.textContent=e.textContent.replace('BASE',s.base).replace('MAX',s.max)});
 if(s.prom_ok){$('#ratio').textContent=pct(s.ratio);
  $('#ratio').style.color=s.ratio>=.85?'var(--red)':s.ratio>=.6?'var(--accent)':'var(--green)';
  $('#early').textContent=s.earliest==null?'추세 없음':s.earliest.toFixed(1)+'분';
  $('#early').style.color=s.earliest==null?'var(--green)':s.earliest<=11?'var(--red)':'var(--accent)';
  $('#dec').textContent=s.decision||'정상';}
 else{$('#ratio').textContent='연결 실패';$('#ratio').title=s.prom_err}
 if(s.k8s_ok){$('#pods').textContent=s.replicas==null?'없음':`${s.pods.Running} / ${s.pods.Pending}`}
 else{$('#pods').textContent='연결 실패';$('#pods').title=s.k8s_err}
 busy=s.job;$('#job').textContent=busy?`진행 중: ${busy}`:'대기 중';
 $('#jobdot').className='dot '+(busy?'busy':'ok');
 document.querySelectorAll('[data-a]').forEach(b=>b.disabled=!!busy);
 const pre=$('#log');const at=pre.scrollTop+pre.clientHeight>=pre.scrollHeight-20;
 if(s.log.length)pre.textContent=s.log.join('\n');if(at)pre.scrollTop=pre.scrollHeight;
}catch(e){$('#job').textContent='콘솔 서버 연결 끊김'}}
tick();setInterval(tick,3000);
</script></body></html>"""


if __name__ == "__main__":
    log(f"콘솔 시작 — 네임스페이스 {NS}, 최대 {MAX}개, Prometheus {PROM_URL}")
    if not _password():
        log("⚠️ 비밀번호 파일이 없어서 로그인 없이 열려 있어요 (secrets/console_password)")
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
