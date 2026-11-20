"""디스코드 알림 카드 — 🎶 BEET에 몸을 맡겨라! 🎶

맨 윗줄만 흥겹게, 그 아래 3계층 근거(물리 호스트 · VM · 컨테이너)는 바로 읽히게.
외부 연결 없음 → 테스트하기 쉬움.
"""
import random
from typing import Optional

import config
from decide import Action, Decision

AUTHOR = "🎶 BEET에 몸을 맡겨라! 🎶"

# 상황별 한 줄 (매번 하나 골라서 씀)
PUNCHLINES = {   # 루시우 톤 (대사 인용 아님, 말투·소재만 빌린 자작 문구)
    Action.ADD_VM: ["예아~ 분위기 달아오른다! 무대 하나 더 깔자고! 🎧",
                    "호우! 비트 쌓이는 소리 들리지? 스피커 추가! 🔈"],
    Action.ADD_AWS: ["앵콜 폭주! 클라우드 무대까지 열어버리자! 🎤"],
    Action.SATURATED: ["볼륨 MAX! 더는 못 키워, 조금만 버텨줘! 🔊"],
    Action.RELOCATE: ["워우, 박자 꼬였어! 볼륨 말고 자리를 바꾸자고 🔄"],
    Action.REMOVE_AWS: ["오늘 공연 끝내줬다! 장비 챙겨서 퇴근하자고 😎"],
    Action.REMOVE_VM: ["오늘 공연 끝내줬다! 장비 챙겨서 퇴근하자고 😎"],
}
ICONS = {Action.ADD_VM: "🟧", Action.ADD_AWS: "🟧", Action.SATURATED: "🟥",
         Action.RELOCATE: "🔀", Action.REMOVE_AWS: "🟩", Action.REMOVE_VM: "🟩"}
COLORS = {Action.ADD_VM: 0xF0A030, Action.ADD_AWS: 0xF0A030, Action.SATURATED: 0xE04040,
          Action.RELOCATE: 0x5865F2, Action.REMOVE_AWS: 0x40B060, Action.REMOVE_VM: 0x40B060}
TODO = {Action.ADD_VM: "VM3 추가", Action.ADD_AWS: "AWS 노드 합류", Action.SATURATED: "알림만 (AWS 확장 꺼짐)",
        Action.REMOVE_AWS: "AWS 노드 drain → 회수", Action.REMOVE_VM: "VM3 drain → 삭제"}


def _pct(x: Optional[float]) -> str:
    return "-" if x is None else f"{x:.0%}"


def _mark(x: Optional[float], warn: float, bad: float, ok_text: str, warn_text: str, bad_text: str) -> str:
    if x is None:
        return "❔ 확인 불가"
    if x >= bad:
        return f"🔥 {bad_text}"
    if x >= warn:
        return f"⚠️ {warn_text}"
    return f"✅ {ok_text}"


def _host_line(m) -> str:
    worst = max([v for v in (m.host_cpu, m.host_mem) if v is not None], default=None)
    avail = f" (남은 {m.host_mem_avail_gb:.1f}GB)" if m.host_mem_avail_gb is not None else ""
    return (f"🖥 **물리 호스트** · CPU {_pct(m.host_cpu)} · 메모리 {_pct(m.host_mem)}{avail} · "
            + _mark(worst, 0.80, 0.90, "여유", "빡빡", "과밀"))


def _vm_line(m) -> str:
    if not m.steal_by_vm:
        return "💻 **VM** · steal 확인 불가 · ❔"
    vm, steal = max(m.steal_by_vm.items(), key=lambda kv: kv[1])
    mark = _mark(steal, 0.05, config.STEAL_THRESHOLD, "과밀 없음", "조금 뺏기는 중", "CPU 뺏기는 중")
    return f"💻 **VM** · steal 최대 {steal:.0%} ({vm}) · {mark}"


def _container_line(m) -> str:
    sat = m.requests_saturation
    if sat:
        res = sat.get("resource", "CPU")
        cur = sat.get("current")
        speed = f" · 분당 +{sat['slope_per_min']:.0%}" if sat.get("slope_per_min") else ""
        early, exp = sat.get("earliest"), sat.get("expected")
        th = f"{config.SCALE_OUT_THRESHOLD:.0%}"
        if early is None:
            tail = "✅ 여유"
        elif exp is not None:   # 판단 기준은 '빠르면' (그라파나 패널과 같은 값)
            tail = f"⚠️ {th}까지 빠르면 {early:.0f}분 · 예상 {exp:.0f}분"
        else:
            tail = f"⚠️ {th}까지 빠르면 {early:.0f}분"
        return f"📦 **컨테이너** · {res} 예약률 {_pct(cur)}{speed} · {tail}"
    return f"📦 **컨테이너** · CPU 예약률 {_pct(m.cpu_requests_now)} · ✅ 여유"


def _quota_line(m) -> str:
    return "☁️ **할당량** · vCPU " + _pct(m.openstack_quota_used) + " · " + \
        _mark(m.openstack_quota_used, config.QUOTA_LIMIT - 0.1, config.QUOTA_LIMIT, "여유", "빡빡", "부족")


def _summary_and_cause(d: Decision):
    m = d.metrics
    if d.action == Action.ADD_VM:
        return ("배치 가능 용량이 곧 부족해요. 호스트·VM은 여유 → 노드를 늘리면 해결돼요.",
                "📦 컨테이너 (파드 증가)", [_host_line(m), _vm_line(m), _container_line(m)])
    if d.action == Action.RELOCATE:
        return ("VM을 늘려도 안 풀려요. 같은 호스트에서 자원을 뺏기고 있어요.",
                "🖥 물리 호스트 (과밀)", [_host_line(m), _vm_line(m), _container_line(m)])
    if d.action in (Action.SATURATED, Action.ADD_AWS):
        if m.vm3_nodes > 0:
            why = "VM3까지 이미 쓰는 중"
        elif m.openstack_quota_used is not None and m.openstack_quota_used >= config.QUOTA_LIMIT:
            why = "OpenStack 할당량이 다 참"
        else:
            why = "물리 호스트 메모리가 모자람"
        tail = "AWS 확장은 꺼져 있어서 알림만 보내요." if d.action == Action.SATURATED else "AWS 노드를 붙일게요."
        return (f"사내 자원으로는 더 못 늘려요({why}). {tail}",
                "☁️ 사내 클라우드 (할당량)", [_host_line(m), _quota_line(m), _container_line(m)])
    # 회수
    if d.trend:
        flow = " ▸ ".join(f"{v:.0%}" for v in d.trend)
        line = f"📦 **CPU 예약률**  {flow}  (계속 하락 후 안정)"
    else:
        line = f"📦 **CPU 예약률**  {_pct(m.cpu_requests_now)}  (낮은 상태로 안정)"
    return ("파티가 끝났어요. 몰렸던 부하가 빠지고 조용해졌어요 📉", None, [line])


def build(d: Decision) -> dict:
    if d.metrics is None:   # 근거 없이 온 판단은 기본 형태로
        return {"author": {"name": AUTHOR}, "title": d.action.value, "description": d.reason}

    summary, cause, lines = _summary_and_cause(d)
    desc = [summary, ""]
    if cause:
        desc.append(f"**원인 계층:** {cause}")
    desc += lines
    if d.target:
        desc.append(f"\n🎯 대상: **{d.target}**")

    fields = []
    if d.lead_min is not None and d.action != Action.SATURATED:
        fields.append({"name": "⏱ 준비 시간", "value": f"{d.lead_min:.0f}분 + 여유 {config.SAFETY_MIN:.0f}분 → 지금 출발",
                       "inline": True})
    todo = TODO.get(d.action) or (f"{d.target} 자원 제한 + 파드 이동" if d.action == Action.RELOCATE else None)
    if d.action == Action.ADD_VM and d.flavor:
        todo = f"{todo} · 사양 {d.flavor}"
    if todo:
        fields.append({"name": "🛠 조치", "value": todo, "inline": True})

    live_add = config.LIVE_ADD_VM and d.action.name == "ADD_VM"
    tags = ["시연 모드"] if config.DEMO_MODE else []
    if live_add:
        tags.append("워커 자동 추가")
    elif config.DRY_RUN or config.LIVE_ADD_VM or config.DEMO_MODE:
        tags.append("DRY-RUN · 실제 실행 안 함")

    embed = {
        "author": {"name": AUTHOR},
        "title": f"{ICONS[d.action]} {random.choice(PUNCHLINES[d.action])}",
        "description": "\n".join(desc),
        "color": COLORS[d.action],
        "fields": fields,
    }
    if tags:
        embed["footer"] = {"text": " · ".join(tags)}
    return embed


# ── 실행 결과 카드 (판단 카드 뒤에 따라오는 알림) ─────────────────
RESULT = {
    "add_done": ("✅", "호우! 새 멤버 합류, 이제 진짜 파티다! 🎉", 0x40B060, "VM3가 K3s 노드로 합류했어요. 이제 파드가 새 무대로 올라가요."),
    "add_failed": ("❌", "어라, 드롭이 안 터졌어… 누가 좀 봐줘! 🙉", 0xE04040, "VM3를 띄우지 못했어요. 직접 확인이 필요해요."),
    "remove_done": ("✅", "앵콜까지 완벽! VM3 무대에서 내려갑니다 👋", 0x40B060, "VM3를 비우고 삭제했어요. 자원을 OpenStack에 돌려줬어요."),
    "remove_failed": ("❌", "어라, 무대 철수가 꼬였어… 누가 좀 봐줘! 🙉", 0xE04040, "VM3 회수 중 문제가 생겼어요. 직접 확인이 필요해요."),
}


def _mmss(sec: float) -> str:
    return f"{int(sec // 60)}분 {int(sec % 60):02d}초"


def result(ev) -> dict:
    """executor.Event → 알림 카드."""
    icon, title, color, desc = RESULT[ev.kind]
    lines = [desc]
    if ev.detail:
        lines.append(f"\n**사유:** {ev.detail}")
    fields = [{"name": "⏱ 실제 걸린 시간", "value": _mmss(ev.elapsed_sec), "inline": True}]
    if getattr(ev, "flavor", None):
        fields.append({"name": "🧩 사양", "value": ev.flavor, "inline": True})
    if ev.kind == "add_done":
        planned = config.LEAD_TIME_VM_MIN * 60
        diff = ev.elapsed_sec - planned
        verdict = "✅ 예상 안에 끝남" if diff <= 0 else f"⚠️ 예상보다 {_mmss(diff)} 더 걸림 → 리드타임 늘려야 함"
        fields.append({"name": "📏 예상 리드타임", "value": f"{config.LEAD_TIME_VM_MIN:.0f}분 · {verdict}", "inline": True})
    tags = ["시연 모드"] if config.DEMO_MODE else []
    embed = {"author": {"name": AUTHOR}, "title": f"{icon} {title}", "description": "\n".join(lines),
             "color": color, "fields": fields}
    if tags:
        embed["footer"] = {"text": " · ".join(tags)}
    return embed
