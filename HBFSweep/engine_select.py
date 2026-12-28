"""HBFSim 버전, HBF 스택 구조, ServeLoop 버전 고르기 (0.8.15, ServeLoop은 0.8.17).

spec["hbfsim"]이 없으면 이전 엔진(engines/HBFSim)이고 기록·실험 키·CSV가 전과 같다. 고른 스윕에만 두 값이 남는다:
  hbfsim    = "1d0d196"  → engines/HBFSim-1d0d196 (HBFSim 2026-12-22)
  hbf_stack = "1024"     → 새 엔진이 싣고 나온 기본 스택 (엔진 configs/systems/*.cfg와 같은 값)
              "256"      → 앱이 지금까지 쓰던 스택 (엔진 overlays/hbf/former-default-stack.cfg와 같은 값)
앱은 ServeLoop에 든 cfg(256 뱅크, 열저항 2.0)를 읽으므로 엔진만 바꾸면 스택은 그대로다. 그래서 스택을 따로 고르고 따로 적는다.

spec["serveloop"]이 없으면 원본 ServeLoop(engines/ServeLoop)이다. 고른 스윕에만 값이 남는다:
  serveloop = "7d5d7a4-mod1" → engines/ServeLoop-7d5d7a4-mod1 (원본 7d5d7a4의 사본 + patches/serveloop-recompute-target.patch)
              KV를 버리고 다시 계산하던 요청이 또 밀려날 때의 재계산 목표만 다르다.
              원본: 프롬프트 길이 (프롬프트를 넘겨 처리했으면 처리한 위치 + 1). 수정판: 프롬프트 길이 + 이미 만든 토큰 수.
"""
from collections import namedtuple
from pathlib import Path

from engine_dates import date

OLD, NEW = "2f76b46", "1d0d196"
STACKS = {"1024": "1,024 뱅크, 열저항 0.9 °C/W", "256": "256 뱅크, 열저항 2.0 °C/W"}
SLICES = 4            # 1,024 뱅크: die 하나가 16뱅크씩 채널 4개에 붙음 (die 16개 × 뱅크 64개)
WORKERS = 8           # 스택당 주소 변환 작업자 수 (엔진 새 기본값)
R_NEW = 0.9           # 새 스택의 HBF·HBM 열저항 기본값

SL_OLD, SL_MOD = "7d5d7a4", "7d5d7a4-mod1"
SL_MARK = "HBFSWEEP_VARIANT"     # 패치가 사본에 만드는 파일. 첫 줄 = 버전 이름 → 패치가 실제로 들어간 사본만 수정판으로 인정

Tools = namedtuple("Tools", "sim ref count_sim count_ref policy")


def clean(spec):
    """고른 값을 검사하고 정리. 이전 엔진·원본 ServeLoop이면 spec에서 지움 → 고른 스택("1024"/"256") 또는 None(이전 엔진)."""
    sl = spec.pop("serveloop", None) or SL_OLD
    if sl not in (SL_OLD, SL_MOD):
        raise ValueError(f"이 앱에 없는 ServeLoop 버전: {sl}")
    if sl == SL_MOD and spec.get("request_mode") != "engine":     # 엔진 단독 모드는 ServeLoop을 거치지 않음
        spec["serveloop"] = SL_MOD
    v, s = spec.pop("hbfsim", None) or OLD, spec.pop("hbf_stack", None)
    if v == OLD:
        if s and str(s) != "256":
            raise ValueError("1,024 뱅크 스택은 새 엔진에서만 됩니다 (이전 엔진은 이 구조를 거부함)")
        return None
    if v != NEW:
        raise ValueError(f"이 앱에 없는 HBFSim 버전: {v}")
    s = str(s or "1024")
    if s not in STACKS:
        raise ValueError(f"알 수 없는 HBF 스택: {s}")
    spec.update(hbfsim=NEW, hbf_stack=s)
    return s


def tools(old, spec):
    """이 스윕이 쓸 실행 파일들. old = 이전 엔진의 Tools."""
    if spec.get("hbfsim") != NEW:
        return old
    root = old.sim.parent.parent.parent / f"HBFSim-{NEW}"
    b, c = root / "build", root.parent / f"HBFSim-{NEW}-pagecount" / "build"
    return Tools(b / old.sim.name, b / old.ref.name, c / old.sim.name, c / old.ref.name, root / "configs/policies/reference" / old.policy.name)


def serveloop(old, spec):
    """이 스윕이 쓸 ServeLoop 폴더. old = 원본 폴더."""
    return old.parent / f"ServeLoop-{SL_MOD}" if spec.get("serveloop") == SL_MOD else old


def serveloop_ok(folder):
    """수정판 사본에 패치가 들어가 있는지."""
    try:
        return (Path(folder) / SL_MARK).read_text(encoding="utf-8").split()[0] == SL_MOD
    except (OSError, IndexError):
        return False


def serveloop_choices(old):
    """화면의 ServeLoop 선택지."""
    return [{"id": "", "label": f"원본 (ServeLoop {SL_OLD}, {date(SL_OLD)})", "ok": True},
            {"id": SL_MOD, "label": f"수정판 (ServeLoop {SL_MOD}, 원본 {date(SL_MOD)}) · 재계산 목표에 이미 만든 토큰 포함", "ok": serveloop_ok(serveloop(old, {"serveloop": SL_MOD}))}]


def overlay(stack, hbf_stacks):
    """새 기본 스택으로 바꾸는 cfg 값. 256 뱅크나 이전 엔진이면 빈 사전."""
    if stack != "1024":
        return {}
    return {"hbf-dies-per-channel": SLICES, "hbf-blocks-per-plane": 512, "hbf-mapping-compute-workers": WORKERS * int(hbf_stacks),
            "hbf-thermal-resistance-c-per-w": f"{R_NEW:g}", "hbm-thermal-resistance-c-per-w": f"{R_NEW:g}"}


def defaults(stack):
    """그 스택에서 기본값이 달라지는 고정값 칸."""
    return {"hbf_thermal_r": R_NEW, "hbm_thermal_r": R_NEW} if stack == "1024" else {}


def label(spec, ver=str):
    """기록 이름에 붙일 말. 이전 엔진과 원본 ServeLoop이면 빈 글자(이름이 전과 같음). ver=dated면 버전에 FlashLab 날짜를 붙임."""
    out = [f"HBFSim {ver(spec['hbfsim'])} · {'1,024' if spec.get('hbf_stack') == '1024' else spec.get('hbf_stack')}뱅크"] if spec.get("hbfsim") else []
    return " · ".join(out + ([f"ServeLoop {ver(spec['serveloop'])}"] if spec.get("serveloop") else []))


def choices(old):
    """화면의 선택지. ok = 그 엔진이 설치돼 있는지."""
    new = tools(old, {"hbfsim": NEW}); ok = new.sim.exists() and new.ref.exists()
    out = [{"id": "", "label": f"이전 엔진 {OLD} ({date(OLD)}) · {STACKS['256']}", "ok": True, "defaults": {}}]
    return out + [{"id": f"{NEW}:{s}", "label": f"새 엔진 {NEW} ({date(NEW)}) · {'새 기본 스택' if s == '1024' else '이전 스택'} {t}", "ok": ok, "defaults": defaults(s)}
                  for s, t in STACKS.items()]
