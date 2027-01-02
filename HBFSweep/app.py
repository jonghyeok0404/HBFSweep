#!/usr/bin/env python3
"""FlashLab HBFSim + ServeLoop 파라미터 스윕 앱 (원본 소스 무수정, 표준 라이브러리만 사용).

실행:  python3 app.py [--port 8781] [--workers 4]
브라우저: http://127.0.0.1:8781
"""
import argparse, runtimes, plot, engine_mode, export, counts, jobqueue, updater, csv, hashlib, io, itertools, json, os, platform, re, signal, socket, shutil, subprocess, sys, tempfile, threading, time, uuid
import export_fields  # noqa: E402
import cpu_load  # noqa: E402  (화면의 CPU 부하율)
import run_progress  # noqa: E402  (0.8.8)
import early_stop  # noqa: E402  (0.8.21)
import lifetime  # noqa: E402  (0.8.23)
import sampled  # noqa: E402  (0.8.20: 일부 반복만 정밀 계산한 실행의 읽기·에너지 추정)
import engine_dates  # noqa: E402  (0.8.19: FlashLab 업데이트 날짜)
import engine_select  # noqa: E402  (0.8.15: 엔진 고르기)
import shared, share_save  # noqa: E402  (0.8.11: 공유 저장소 보기, 0.8.12: 저장)
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

HERE = Path(__file__).resolve().parent
HOME = Path.home()
SERVELOOP = Path(os.environ.get("HBFSWEEP_SERVELOOP", HERE / "engines/ServeLoop"))
SIMULATOR = Path(os.environ.get("HBFSWEEP_SIMULATOR", HERE / "engines/HBFSim/build/hbfsim"))
# 엔진 단독 모드: 같은 HBFSim 빌드의 참조 실행기(CMake 대상 hbfsim_reference)와 그 정책 cfg
REFERENCE = Path(os.environ.get("HBFSWEEP_REFERENCE", SIMULATOR.parent / "hbfsim-reference"))
# 0.7.11: 페이지별 횟수 집계용 엔진 = 같은 커밋의 사본 + patches/hbfsim-page-counts.patch. 원본 엔진은 고치지 않고, 이 옵션을 켠 실행만 사용
COUNT_SIM = Path(os.environ.get("HBFSWEEP_COUNT_SIMULATOR", SIMULATOR.parent.parent.parent / "HBFSim-pagecount" / "build" / SIMULATOR.name))
COUNT_REF = COUNT_SIM.parent / REFERENCE.name
REF_POLICY = Path(os.environ.get("HBFSWEEP_REF_POLICY", SIMULATOR.parent.parent / "configs/policies/reference/server-hbm128-hbf512.cfg"))
OLD_TOOLS = engine_select.Tools(SIMULATOR, REFERENCE, COUNT_SIM, COUNT_REF, REF_POLICY)
BASE_CFG = Path(os.environ.get("HBFSWEEP_BASE_CFG", SERVELOOP / "configs/systems/2hbm-6hbf.cfg"))   # 개발자 모드 기준 = 논문 2H6F
RUNS = HERE / "runs"
STORE = Path(os.environ.get("HBFSWEEP_STORE", HERE / "store"))   # 결과 저장소: store/<기기>/<스윕id>.json
APP_VERSION = "0.8.24"
SERVER_MODE = os.environ.get("HBFSWEEP_SERVER", "").strip() == "1"     # 0.8.13: 여럿이 함께 쓰는 서버용. 기본 꺼짐 (개인 설치본은 전과 같음)
ADMIN_ONLY = {"/api/update/apply": "업데이트는", "/api/shared/repo": "공유 저장소 주소는", "/api/shared/save/mode": "저장 방식은", "/api/shared/login": "GitHub 로그인은"}
TRIM_LOGS = True      # 횟수 기록 뒤 집계용 중간 로그 지우기의 기본값 (spec "trim_logs"로 바꿈)
APP_NAME = "HBFSweep"          # 배포 저장소의 폴더 이름
GiB = 1 << 30

# ---- 스윕 인자: 사용자 단위 -> cfg 키 ----------------------------------------------
PARAMS = {   # 개발자 모드. 기본값 = FlashLab 논문 2H6F (HBM4 48 GiB·2.0 TB/s, HBF 512 GiB·Grade 2)
    "hbm_stacks":        {"label": "HBM 스택 수", "unit": "개", "default": 2},
    "hbm_cap_gib":       {"label": "HBM 용량 (스택당)", "unit": "GiB", "default": 48},
    "hbm_bw_gbs":        {"label": "HBM 대역폭 (스택당)", "unit": "GB/s", "default": 2048},
    "hbf_stacks":        {"label": "HBF 스택 수", "unit": "개", "default": 6},
    "hbf_cap_gib":       {"label": "HBF 용량 (스택당)", "unit": "GiB", "default": 512},
    "hbf_dies_per_stack": {"label": "HBF die 수 (스택당)", "unit": "개", "default": 16},
    "hbf_die_bw_gbs":    {"label": "HBF 대역폭 (die당)", "unit": "GB/s", "default": 101.25},
    "hbf_read_us":       {"label": "HBF 읽기 지연 tR", "unit": "µs", "default": 4},
    "hbf_program_us":    {"label": "HBF 쓰기 지연 tPROG", "unit": "µs", "default": 75},
    "hbf_erase_ms":      {"label": "HBF 지우기 지연 tBERS", "unit": "ms", "default": 2},
    "hbf_read_pj_bit":   {"label": "HBF 읽기 에너지", "unit": "pJ/bit", "default": 8},
    "hbf_program_pj_bit": {"label": "HBF 쓰기 에너지", "unit": "pJ/bit", "default": 150},
    "hbf_erase_uj_block": {"label": "HBF 지우기 에너지", "unit": "µJ/블록", "default": 131},
    # 0.8.9. "opt" = 값을 바꾸거나 스윕 축으로 골랐을 때만 기록에 남음 (안 쓰면 기록·CSV·실험 키가 전과 같음)
    "hbf_thermal_r":     {"label": "HBF 열저항 (스택→냉각수)", "unit": "°C/W", "default": 2.0, "opt": "r"},
    "hbm_thermal_r":     {"label": "HBM 열저항 (스택→냉각수)", "unit": "°C/W", "default": 2.0, "opt": "r"},
}
OPT_PARAMS = {k for k, v in PARAMS.items() if v.get("opt")}
# FlashLab 논문(RACS '26, arXiv 2610.23503) 4장 기본 설정: 스택 자리 8개, HBM4 48 GiB/스택, HBF 512 GiB/스택(Grade 2),
# FTL 변환 페이지 캐시 = HBF 용량의 0.1 % (overlays/hbf/cached-l2p-1-over-1000.cfg)
L2P = "overlays/hbf/cached-l2p-1-over-1000.cfg"
BASIC_MODES = [
    {"id": "1h7f", "label": "1 HBM + 7 HBF", "system": "2hbm-6hbf.cfg", "policy": "kv-first",
     "overrides": {"hbm-stacks": 1, "hbm-capacity-bytes": 48 * (1 << 30), "hbf-stacks": 7}, "overlays": [L2P]},
    {"id": "2h6f", "label": "2 HBM + 6 HBF", "system": "2hbm-6hbf.cfg", "policy": "kv-first", "overlays": [L2P]},
    {"id": "4h4f", "label": "4 HBM + 4 HBF", "system": "4hbm-4hbf.cfg", "policy": "kv-first", "overlays": [L2P]},
    {"id": "6h2f", "label": "6 HBM + 2 HBF", "system": "6hbm-2hbf.cfg", "policy": "kv-first", "overlays": [L2P]},
    # hbf-stacks=0은 엔진이 거부 → 저장소 all-hbm 실험처럼 eight-stack-baseline(HBM 8 × 48 GiB)에 all-hbm 배치, HBF는 안 씀
    {"id": "8h",   "label": "8 HBM (HBF 미사용, 384 GiB)", "system": "eight-stack-baseline.cfg", "policy": "all-hbm"},
]
# 논문 워크로드 (4장): 요청당 8K 토큰, 동시 32 시퀀스, 정상 상태 디코드 단계를 snapshot으로 설치 → 16토큰 suffix + 8토큰 출력, TPOT = 7 디코드 평균
WORKLOADS = {"long_output": {"label": "Long OUTPUT (입력 2K / 출력 6K)", "prompt": 2048, "output": 6144},
             "balanced":    {"label": "Balanced (4K / 4K)", "prompt": 4096, "output": 4096},
             "long_input":  {"label": "Long INPUT (6K / 2K)", "prompt": 6144, "output": 2048}}
PAPER_BATCH, PAPER_STREAM_REQUESTS, REPLAY_ITER_S = 32, 128, 0.05
# 요청 방식: snapshot = 논문 측정(정상 상태 디코드 단계만), full = 같은 워크로드 스트림을 처음부터 끝까지 물리 실행
# (sample-rate로 일부 반복만 정밀 계산, 쓰기는 전부 실행 → HBF 쓰기·지우기·분포가 나옴), simple = 합성 요청 직접 지정
REQUEST_MODES = {"snapshot": "스냅샷 (논문 측정: 정상 상태 디코드 단계)", "full": "전체 구동 (워크로드 스트림 처음부터 끝까지)",
                 "simple": "간단 (합성 요청 직접 지정)",
                 "engine": "엔진 단독 (HBFSim 참조 실행기로 디코드 단계 재생: all-hbf 등, KV 쓰기 포함)"}
# 엔진 단독 모드의 시나리오 (hbfsim-reference --scenarios). ServeLoop를 거치지 않으므로 KV를 HBF에 둘 수 있다
ENGINE_SCENARIOS = {"all-hbf": "all-hbf: 가중치·KV 모두 HBF(FTL 경유), HBM은 FTL 매핑 캐시만",
                    "flat": "flat: 주소 앞부분은 HBM, 나머지 HBF (고정 분할)",
                    "direct-read": "direct-read: HBF 직접 읽기, 쓰기는 HBF",
                    "demand-fill": "demand-fill: 읽은 HBF 페이지를 HBM 캐시에 채움",
                    "reuse-filtered": "reuse-filtered: 두 번 이상 쓰인 페이지만 HBM 캐시에",
                    "hbf-streaming": "hbf-streaming: 층 단위로 HBF에서 HBM 버퍼로 스트리밍",
                    "all-hbm": "all-hbm: 전부 HBM (비교 기준)"}
# HBM 배치: 논문 peer 모드 2개(paper_place.py) + ServeLoop 프리셋 3개
POLICIES = {"kv-first": "KV 우선 (논문 peer: HBM을 실행 중 KV에 먼저, 남는 HBM에 가중치)",
            "weights-first": "가중치 우선 (논문 peer: 가중치를 HBM에 먼저, 남는 HBM에 KV)",
            "weights-hbf-kv-hbm": "ServeLoop 프리셋: 가중치 전부 HBF, KV HBM",
            "weights-hbf-kv-hbf-cold": "ServeLoop 프리셋: 가중치 HBF, 차가운 KV는 HBF로",
            "all-hbm": "ServeLoop 프리셋: 전부 HBM"}
KV_MARGIN = 1.25   # KV 우선 예산 여유 (1.1에서는 replay가 선점 후 'decode frontier is inconsistent'로 실패)
# GPU: 논문은 H200 NVL 측정 연산 프로파일(미배포). 대신 roofline을 H200 NVL BF16 dense 835 TFLOPS(1,671 sparse의 절반) x 0.6으로 근사
PAPER_GPU = {"peak_tflops": 835.0, "efficiency": 0.6}
INT_PARAMS = {"hbf_dies_per_stack", "hbf_stacks", "hbm_stacks"}
# 기본 실행에서 스윕할 수 있는 인자 (1차원만): 사용자 단위 -> cfg 키 변환
BASIC_SWEEP = {"hbf_read_us": ("hbf-read-ns", lambda v: int(round(v * 1000))),
               "hbf_program_us": ("hbf-program-ns", lambda v: int(round(v * 1000))),
               "hbf_program_pj_bit": ("hbf-thermal-program-energy-pj-per-bit", lambda v: f"{v:g}")}
# 시뮬레이션 종류 x 코스트. 스냅샷: replay 스트림 요청 수, 측정 출력 토큰(디코드 단계 = 출력-1). 전체 구동: 요청 수, 정밀 계산 비율
SIM_COSTS = {
    "snapshot": {"fast": {"label": "빠름", "stream": 64, "output": 4, "suffix": 16},
                 "normal": {"label": "보통 (논문)", "stream": 128, "output": 8, "suffix": 16},
                 "precise": {"label": "정밀", "stream": 256, "output": 16, "suffix": 16}},
    "full": {"fast": {"label": "빠름", "requests": 32, "sample_rate": 0.02},
             "normal": {"label": "보통", "requests": 64, "sample_rate": 0.05},
             "precise": {"label": "정밀", "requests": 128, "sample_rate": 0.2}},
    # 엔진 단독: 동시 32 시퀀스의 디코드 단계 수 (70B 2단계 ≈ 3분/점, Apple M5 Max 18코어 기준)
    "engine": {"fast": {"label": "빠름", "steps": 1}, "normal": {"label": "보통", "steps": 2},
               "precise": {"label": "정밀", "steps": 4}},
}


def apply_cost(spec):
    """종류·코스트 프리셋을 spec의 세부 값으로 펼친다 (개발자 모드의 직접 입력값이 있으면 그것이 우선)."""
    kind, cost = spec["request_mode"], spec.get("sim_cost", "normal")
    if kind not in SIM_COSTS:
        return
    if cost not in SIM_COSTS[kind]:
        raise ValueError("알 수 없는 시뮬레이션 코스트")
    c = SIM_COSTS[kind][cost]
    if kind == "engine":
        spec.setdefault("engine_steps", c["steps"])
    elif kind == "snapshot":
        spec.setdefault("stream_requests", c["stream"]); spec.setdefault("snap_output_tokens", c["output"])
        spec.setdefault("snap_suffix_tokens", c["suffix"])
    else:
        spec.setdefault("full_requests", c["requests"]); spec.setdefault("sample_rate", c["sample_rate"])
        if spec.get("early_stop"):
            spec["sample_rate"] = 1             # 일찍 멈춤은 멈추기 전까지 모든 반복을 정밀 계산


def read_base_cfg():
    kv, order = {}, []
    for line in BASE_CFG.read_text().splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        kv[k.strip()] = v.strip()
        order.append(k.strip())
    return kv, order


# 열저항 인자 → cfg 키. 기준 cfg와 같으면 cfg에 쓰지 않음(기본 결과 그대로)
R_CFG = {"hbf_thermal_r": "hbf-thermal-resistance-c-per-w", "hbm_thermal_r": "hbm-thermal-resistance-c-per-w"}


def resistance_overrides(p, base, ambient):
    """열저항 값 검사 → 바뀐 것만 cfg 키 값으로."""
    out = {}
    for k, key in R_CFG.items():
        r = p.get(k, PARAMS[k]["default"])
        if not 0 < r < float("inf"):
            raise ValueError(f"{PARAMS[k]['label'].split(' (')[0]}은 0보다 커야 함")
        if float(base.get(key, r)) != r:
            out[key] = f"{r:g}"
    r, w, rel = p.get("hbf_thermal_r", PARAMS["hbf_thermal_r"]["default"]), float(base.get("hbf-thermal-static-power-w", 0)), base.get("hbf-thermal-release-c")
    if rel is not None and ambient + w * r >= float(rel):      # 엔진도 같은 조건으로 거부함
        raise ValueError(f"HBF 열저항이 너무 큼: 읽기·쓰기가 없어도 {ambient + w * r:g} °C라 스로틀 해제 온도 {float(rel):g} °C보다 낮아지지 않음")
    return out


def build_overrides(p, base, stack=None):
    """사용자 값 -> cfg 키 값. 실패하면 ValueError(한국어 이유). stack = 새 엔진에서 고른 스택 (engine_select)."""
    new = engine_select.overlay(stack, max(1, int(round(p["hbf_stacks"]))))
    base = {**base, **{k: str(v) for k, v in new.items()}}
    stacks = int(round(p["hbf_stacks"])); hstacks = int(round(p["hbm_stacks"]))
    dies = int(round(p["hbf_dies_per_stack"]))
    if stacks < 1 or hstacks < 1:
        raise ValueError("HBM·HBF 스택 수는 1 이상 (HBF 0은 엔진이 거부)")
    if dies < 1:
        raise ValueError("die 수는 1 이상")
    if dies <= 16:
        ch, dpc = dies, 1
    elif dies % 16 == 0:
        ch, dpc = 16, dies // 16
    else:
        raise ValueError("die 수가 16 초과면 16의 배수여야 함 (채널 16 x 채널당 die)")
    chbw = p["hbf_die_bw_gbs"] * dpc       # 채널 버스 = die 대역폭 x 채널당 die (뱅크가 늘어도 버스는 그대로)
    if new:                                # die마다 16뱅크 조각 4개, 조각마다 다른 채널
        if ch < engine_select.SLICES:
            raise ValueError(f"1,024 뱅크 스택은 die 하나가 채널 {engine_select.SLICES}개를 쓰므로 die 수가 {engine_select.SLICES} 이상이어야 함")
        dpc *= engine_select.SLICES
        new["hbf-channels-per-die"] = engine_select.SLICES
    planes = int(base["hbf-planes-per-die"]); pages = int(base["hbf-pages-per-block"]); psz = int(base["hbf-page-size"])
    bytes_per_bpp = ch * dpc * planes * pages * psz      # 스택 하나에서 blocks-per-plane 1개당 용량
    bpp = int(round(p["hbf_cap_gib"] * GiB / bytes_per_bpp))
    if bpp < 8:
        raise ValueError(f"HBF 용량이 너무 작음 (plane당 블록 {bpp}개)")
    hbm_ch = int(base["hbm-channels"]); hbm_w = int(base["hbm-channel-width-bits"])
    pin = p["hbm_bw_gbs"] * 8.0 / (hbm_ch * hbm_w)
    if min(p["hbf_read_us"], p["hbf_program_us"], p["hbf_erase_ms"], p["hbm_cap_gib"], p["hbm_bw_gbs"]) <= 0:
        raise ValueError("용량·대역폭·지연은 0보다 커야 함")
    ov = {
        **new, "hbm-stacks": hstacks, "hbm-capacity-bytes": int(round(p["hbm_cap_gib"] * GiB)) * hstacks, "hbm-pin-rate-gbps": f"{pin:g}",
        "hbf-stacks": stacks, "hbf-channels": ch, "hbf-dies-per-channel": dpc, "hbf-blocks-per-plane": bpp,
        "hbf-channel-bw": f"{chbw:g}", "hbf-ecc-decode-raw-bw": f"{chbw:g}", "hbf-ecc-encode-raw-bw": f"{chbw:g}",
        "hbf-read-ns": int(round(p["hbf_read_us"] * 1000)), "hbf-program-ns": int(round(p["hbf_program_us"] * 1000)),
        "hbf-erase-ns": int(round(p["hbf_erase_ms"] * 1e6)),
        "hbf-thermal-read-energy-pj-per-bit": f"{p['hbf_read_pj_bit']:g}",
        "hbf-thermal-program-energy-pj-per-bit": f"{p['hbf_program_pj_bit']:g}",
        "hbf-thermal-erase-energy-uj-per-block": f"{p['hbf_erase_uj_block']:g}",
        **resistance_overrides(p, base, float(base.get("hbf-thermal-ambient-c", 45))),
    }
    actual = {"hbf_stacks": stacks, "hbm_stacks": hstacks,
              "hbf_static_w": float(base.get("hbf-thermal-static-power-w", 0)), "hbm_static_w": float(base.get("hbm-thermal-static-power-w", 0)),
              "hbf_capacity_gib_actual": stacks * bpp * bytes_per_bpp / GiB, "hbf_total_pages": stacks * bpp * bytes_per_bpp // psz,
              "hbf_total_blocks": stacks * ch * dpc * planes * bpp, "hbf_channels": ch, "hbf_dies_per_channel": dpc}
    return ov, actual


def actual_from_kv(kv):
    g = lambda k: int(kv[k])
    if g("hbf-stacks") == 0:
        return {"hbf_stacks": 0, "hbm_stacks": g("hbm-stacks"), "hbf_static_w": 0.0, "hbm_static_w": float(kv.get("hbm-thermal-static-power-w", 0)),
                "hbf_capacity_gib_actual": 0, "hbf_total_pages": 0, "hbf_total_blocks": 0, "hbf_channels": 0, "hbf_dies_per_channel": 0}
    pages = g("hbf-stacks") * g("hbf-channels") * g("hbf-dies-per-channel") * g("hbf-planes-per-die") * g("hbf-blocks-per-plane") * g("hbf-pages-per-block")
    return {"hbf_stacks": g("hbf-stacks"), "hbm_stacks": g("hbm-stacks"),
            "hbf_static_w": float(kv.get("hbf-thermal-static-power-w", 0)), "hbm_static_w": float(kv.get("hbm-thermal-static-power-w", 0)),
            "hbf_capacity_gib_actual": pages * g("hbf-page-size") / GiB, "hbf_total_pages": pages,
            "hbf_total_blocks": pages // g("hbf-pages-per-block"), "hbf_channels": g("hbf-channels"), "hbf_dies_per_channel": g("hbf-dies-per-channel")}


def cfg_kv(text):
    kv = {}
    for line in text.splitlines():
        t = line.strip()
        if t and not t.startswith("#") and "=" in t:
            k, v = t.split("=", 1); kv[k.strip()] = v.strip()
    return kv


def write_cfg(path, ov, base_text):
    out, seen = [], set()
    for line in base_text.splitlines():
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k = s.split("=", 1)[0].strip()
            if k in ov:
                out.append(f"{k}={ov[k]}"); seen.add(k); continue
        out.append(line)
    for k, v in ov.items():
        if k not in seen:
            out.append(f"{k}={v}")
    path.write_text("# hbfsweep: generated from " + str(BASE_CFG) + "\n" + "\n".join(out) + "\n")


def axis_values(a):
    if "start" not in a and isinstance(a.get("values"), list):      # 이어서 하기: 저장된 축은 값 목록만 있음
        v = [float(x) for x in a["values"]]
        if not 1 <= len(v) <= 200 or v != sorted(set(v)):
            raise ValueError("스윕 값 목록이 잘못됨")
        return [int(x) for x in v] if a["param"] in INT_PARAMS else v
    s, e, st = float(a["start"]), float(a["end"]), float(a["step"])
    if st <= 0:
        raise ValueError("간격은 0보다 커야 함")
    if e < s:
        raise ValueError("끝 값이 시작 값보다 작음")
    n = int((e - s) / st + 1e-9) + 1
    if n > 200:
        raise ValueError("한 축 점이 200개를 넘음")
    vals = [round(s + i * st, 6) for i in range(n)]
    if a["param"] in INT_PARAMS:
        vals = sorted(set(int(round(v)) for v in vals))
    return vals


# ---- 결과 추출 -------------------------------------------------------------------
def extract(result_path, actual):
    r = json.loads(Path(result_path).read_text())
    s = r["serveloop"]["summary"]
    pc = s.get("latency_percentiles", {})
    t = r["final_execution"]["session"]["final_measurement"]["device_workload_totals"]
    hbm, hbf = t.get("hbm") or {}, t.get("hbf") or {}
    st = hbf.get("state") or {}
    hist = st.get("block_erase_count_histogram") or {}
    total_pages = actual["hbf_total_pages"]
    progs = hbf.get("page_programs", 0)
    ns = lambda v: None if v is None else v / 1e6
    dec = [b["finish_ns"] - b["batch_origin_ns"] for b in r["serveloop"].get("batches", []) if b.get("kind") == "decode"]
    m = {
        "tpot_decode_ms": sum(dec) / len(dec) / 1e6 if dec else None, "decode_steps": len(dec),
        "ttft_ms": ns(s.get("mean_ttft_ns")), "ttft_p95_ms": ns(pc.get("ttft_ns", {}).get("p95")),
        "tpot_ms": ns(s.get("mean_tpot_ns")), "tpot_p95_ms": ns(pc.get("tpot_ns", {}).get("p95")),
        "hbm_accesses": hbm.get("channel_transfers"),
        "hbm_accesses_ftl_map": hbm.get("controller_buffer_transfers"),
        "hbm_read_gb": (hbm.get("read_bytes") or 0) / 1e9, "hbm_write_gb": (hbm.get("write_bytes") or 0) / 1e9,
        "hbf_page_reads": hbf.get("page_reads"), "hbf_page_programs": progs, "hbf_block_erases": hbf.get("block_erases"),
        "hbf_accesses": (hbf.get("page_reads") or 0) + progs + (hbf.get("block_erases") or 0),
        "hbf_avg_writes_per_page": progs / total_pages if total_pages else None,
        "erase_mean": st.get("mean_block_erase_count"), "erase_std": st.get("block_erase_count_stddev"),
        "erase_max": st.get("max_block_erase_count"), "erase_min": st.get("min_block_erase_count"),
        "erase_hist": hist, "waf": hbf.get("waf"),
        "throughput_tok_s": s.get("output_token_throughput_per_second"),
    }
    # 에너지·전력: 시뮬레이터의 열 모델 동적 에너지(J) / 실행 구간. 정적 전력은 cfg 값 x 스택 수(가정치, 에너지 합계에는 안 들어 있음)
    dur = (s.get("duration_ns") or 0) / 1e9
    e_hbf, e_hbm = hbf.get("thermal_media_energy_j") or 0.0, hbm.get("thermal_energy_j") or 0.0
    miss = sampled.missing_reads(r)          # 일부 반복만 정밀 계산했으면 건너뛴 반복의 읽기 에너지를 추정해 더함 (횟수 항목은 센 값 그대로)
    if miss:
        a_hbf, a_hbm = sampled.missing_energy(miss, cfg_kv((Path(result_path).parents[2] / "system.cfg").read_text()))
        e_hbf += a_hbf; e_hbm += a_hbm
        m.update(hbf_page_reads_est=(m["hbf_page_reads"] or 0) + miss["hbf"], energy_estimated_pct=(a_hbf + a_hbm) / (e_hbf + e_hbm) * 100 if e_hbf + e_hbm else None)
    st_hbf = actual["hbf_static_w"] * actual["hbf_stacks"]; st_hbm = actual["hbm_static_w"] * actual["hbm_stacks"]
    m.update({"duration_s": dur, "hbf_energy_j": e_hbf, "hbm_energy_j": e_hbm,
              "hbf_dyn_power_w": e_hbf / dur if dur else None, "hbm_dyn_power_w": e_hbm / dur if dur else None,
              "static_power_w": st_hbf + st_hbm,
              "total_power_w": (e_hbf + e_hbm) / dur + st_hbf + st_hbm if dur else None,
              "energy_per_token_mj": (e_hbf + e_hbm + (st_hbf + st_hbm) * dur) / s["output_tokens"] * 1e3 if s.get("output_tokens") else None})
    return m


def peak_temps(path, engine=False):
    """엔진이 기록한 HBF·HBM 스택 최고 온도 (°C). 열저항을 바꾼 스윕에서만 결과에 넣는다."""
    d = json.loads(Path(path).read_text())
    if engine:
        sc = d["scenarios"][0]; st = [sc.get("hbf_stats") or {}, sc.get("hbm_stats") or {}]
    else:
        t = d["final_execution"]["session"]["final_measurement"]["device_workload_totals"]
        st = [(t.get(k) or {}).get("state") or {} for k in ("hbf", "hbm")]
    return {k: s.get("thermal_peak_temperature_c") for k, s in zip(("hbf_peak_c", "hbm_peak_c"), st)
            if s.get("thermal_peak_temperature_c") is not None}


METRICS = [
    ("ttft_ms", "TTFT 평균 (ms)"), ("ttft_p95_ms", "TTFT p95 (ms)"),
    ("tpot_decode_ms", "TPOT 디코드 단계 평균 (ms, 논문 정의)"), ("tpot_ms", "TPOT 요청 평균 (ms, ServeLoop)"), ("tpot_p95_ms", "TPOT p95 (ms)"),
    ("hbm_accesses", "HBM 총 접근 (채널 전송 수)"), ("hbm_accesses_ftl_map", "  └ FTL 매핑 조회분"),
    ("hbf_accesses", "HBF 총 접근 (읽기+쓰기+지우기)"), ("hbf_page_reads", "HBF 페이지 읽기"),
    ("hbf_page_programs", "HBF 페이지 쓰기"), ("hbf_block_erases", "HBF 블록 지우기"),
    ("hbf_avg_writes_per_page", "페이지당 평균 쓰기"),
    ("erase_mean", "블록당 지우기 평균"), ("erase_std", "블록당 지우기 표준편차"), ("erase_max", "블록당 지우기 최대"),
    ("total_power_w", "메모리 평균 전력 합계 (W)"), ("hbf_dyn_power_w", "HBF 동적 전력 (W)"), ("hbm_dyn_power_w", "HBM 동적 전력 (W)"),
    ("hbf_energy_j", "HBF 동적 에너지 (J)"), ("hbm_energy_j", "HBM 동적 에너지 (J)"), ("energy_per_token_mj", "출력 토큰당 메모리 에너지 (mJ)"),
    ("hbm_read_gb", "HBM 읽기 (GB)"), ("hbm_write_gb", "HBM 쓰기 (GB)"), ("throughput_tok_s", "출력 처리량 (tok/s)"),
    ("array_program_ms", "HBF 쓰기 작업 시간 합 (ms, 엔진 단독)"), ("array_erase_ms", "HBF 지우기 작업 시간 합 (ms, 엔진 단독)"),
    ("plane_read_max", "plane당 읽기 최대 (페이지, 횟수 기록)"), ("plane_read_mean", "plane당 읽기 평균 (페이지, 횟수 기록)"),
    ("plane_prog_max", "plane당 쓰기 최대 (페이지, 횟수 기록)"), ("plane_prog_mean", "plane당 쓰기 평균 (페이지, 횟수 기록)"),
    ("plane_erase_max", "plane당 지우기 최대 (블록, 횟수 기록)"), ("plane_erase_mean", "plane당 지우기 평균 (블록, 횟수 기록)"),
    ("blocks_erased", "이번 실행에서 지워진 블록 수 (횟수 기록)"), ("block_erase_max_run", "블록당 지우기 최대, 이번 실행 (횟수 기록)"),
    ("page_read_max", "페이지당 읽기 최대 (회, 페이지별 기록)"), ("page_read_mean", "읽힌 페이지당 읽기 평균 (회, 페이지별 기록)"),
    ("page_read_pages", "읽힌 페이지 수 (페이지별 기록)"), ("page_prog_max", "페이지당 쓰기 최대 (회, 페이지별 기록)"),
    ("block_prog_max", "블록당 쓰기 최대 (페이지, 페이지별 기록)"),
    ("hbf_peak_c", "HBF 최고 온도 (°C, 열저항을 바꾼 스윕)"), ("hbm_peak_c", "HBM 최고 온도 (°C, 열저항을 바꾼 스윕)"),
    ("step_drain_ms", "단계당 시간, 쓰기 완료 포함 (ms, 엔진 단독)"), ("op_latency_mean_us", "요청 지연 평균 (µs, 엔진 단독)"), ("op_latency_p95_us", "요청 지연 p95 (µs, 엔진 단독)"),
]


# ---- 스윕 실행 -------------------------------------------------------------------
def overlay_kv(paths):
    ov = {}
    for o in paths:        # ServeLoop --overlay와 같은 순서: system 다음에 덮어씀
        ov.update(cfg_kv((SERVELOOP / "configs" / o).read_text()))
    return ov


def basic_overrides(bm, base_text, stack):
    """기본 실행의 cfg 값: 구성의 overlay와 덮어쓰기, 새 스택을 골랐으면 그 값까지."""
    ov = overlay_kv(bm.get("overlays", [])); ov.update(bm.get("overrides", {}))
    ov.update(engine_select.overlay(stack, ov.get("hbf-stacks") or cfg_kv(base_text)["hbf-stacks"]))
    return ov


class Sweep:
    def __init__(self, spec, workers, dry=False):
        self.id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        self.dry = dry                    # 0.8.0: 대기열에 넣을 때 설정만 검사 (임시 폴더에 만들어 보고 실행은 안 함)
        self.dir = Path(tempfile.mkdtemp(prefix="hbfsweep_check_")) / "x" if dry else RUNS / self.id
        self.dir.mkdir(parents=True, exist_ok=False)   # 출력 폴더 재사용 금지
        self.spec, self.workers = spec, workers
        self.points, self.lock, self.cancelled = [], threading.Lock(), False
        self.procs = {}
        self.started = time.time(); self.finished = None
        self.basic = spec.get("mode") == "basic"
        self.stack = engine_select.clean(spec)
        self.tools = engine_select.tools(OLD_TOOLS, spec)
        if self.stack and not engine_select.ready(OLD_TOOLS, spec):
            raise ValueError("고른 엔진이 설치돼 있지 않음: install.sh (Windows는 install.bat)를 다시 실행하세요")
        self.serveloop = engine_select.serveloop(SERVELOOP, spec)
        if spec.get("serveloop") and not engine_select.serveloop_ok(self.serveloop):
            raise ValueError("ServeLoop 수정판이 설치돼 있지 않음: install.sh (Windows는 install.bat)를 다시 실행하세요")
        share = share_save.clean_share(spec.pop("share", None))     # 누가 돌렸는지와 공유 폴더. 넣지 않으면 기록이 전과 같음
        if share:
            spec["share"] = share
        if self.basic:
            bm = next((b for b in BASIC_MODES if b["id"] == spec.get("basic_mode")), None)
            if not bm:
                raise ValueError("알 수 없는 기본 모드")
            # 기본 모드: 논문 설정 고정 (구성·배치·GPU). 고르는 것: 모델, 워크로드, 구성, 시뮬레이션 종류·코스트,
            # 그리고 스윕(읽기 시간 / 쓰기 시간 / 쓰기 에너지): 주 변수(가로축) 하나 + 부 변수(색, 값 최대 7개) 하나까지
            kind = spec.get("request_mode") if spec.get("request_mode") in ("snapshot", "full", "engine") else "snapshot"
            spec.update({"policy": bm["policy"], **PAPER_GPU, "basic_label": bm["label"], "system": bm["system"],
                         "request_mode": kind, "kv_cold": "hbf" if kind == "full" else "none",
                         "workload": spec.get("workload") or "balanced", "sim_cost": spec.get("sim_cost") or "normal"})
            if kind == "engine":   # 8H는 HBF가 없으므로 all-hbm만
                spec["scenario"] = "all-hbm" if bm["policy"] == "all-hbm" else (spec.get("scenario") or "all-hbf")
            for k in ("stream_requests", "snap_output_tokens", "snap_suffix_tokens", "full_requests", "sample_rate", "engine_steps"):
                spec.pop(k, None)                  # 기본 모드는 프리셋 값만
            self.base_text = (SERVELOOP / "configs/systems" / bm["system"]).read_text()
            ov = basic_overrides(bm, self.base_text, self.stack)
            spec["overrides"] = {k: str(v) for k, v in ov.items()}
            kv = cfg_kv(self.base_text); kv.update({k: str(v) for k, v in ov.items()})
            actual = actual_from_kv(kv)
            if bm["policy"] == "all-hbm":   # HBF 미사용: 정적 전력에서 제외
                actual["hbf_static_w"] = 0.0
            axes = [a for a in (spec.get("axes") or []) if a and a.get("param")]
            if len(axes) > 2:
                raise ValueError("기본 실행은 주 변수 + 부 변수 2개까지")
            if any(a["param"] not in BASIC_SWEEP for a in axes):
                raise ValueError("기본 실행 스윕 인자는 읽기 시간, 쓰기 시간, 쓰기 에너지뿐입니다")
            if len(axes) == 2 and axes[0]["param"] == axes[1]["param"]:
                raise ValueError("주 변수와 부 변수가 같음")
            self.axes = [{"param": a["param"], "values": axis_values(a)} for a in axes]
            if len(self.axes) == 2 and len(self.axes[1]["values"]) > 7:
                raise ValueError(f"부 변수 값이 {len(self.axes[1]['values'])}개: 색으로 구분하므로 7개 이하로 (간격을 넓히세요)")
            spec["axes"] = self.axes
            if len(self.axes) == 2:
                spec["chart"] = "lines"          # 그래프: 가로축 = 주 변수, 색별 선 = 부 변수 값
            grid = list(itertools.product(*[a["values"] for a in self.axes])) if self.axes else [()]
            if len(grid) > 120:
                raise ValueError(f"점이 {len(grid)}개: 기본 실행은 120개 이하로 (간격을 넓히세요)")
            for i, combo in enumerate(grid):
                o = dict(ov)
                for a, v in zip(self.axes, combo):
                    key, conv = BASIC_SWEEP[a["param"]]
                    if v <= 0:
                        raise ValueError("스윕 값은 0보다 커야 함")
                    o[key] = conv(v)
                self.points.append({"i": i, "coord": list(combo), "params": {a["param"]: v for a, v in zip(self.axes, combo)},
                                    "status": "queued", "metrics": None, "error": None, "sec": None, "ov": o, "actual": dict(actual)})
        else:
            spec.setdefault("request_mode", "snapshot"); spec.setdefault("policy", "kv-first"); spec.setdefault("kv_cold", "none")
            if spec["request_mode"] == "paper":
                spec["request_mode"] = "snapshot"
            if spec["policy"] not in POLICIES:
                raise ValueError("알 수 없는 HBM 배치")
            if spec["request_mode"] not in REQUEST_MODES:
                raise ValueError("알 수 없는 요청 방식")
            self._init_sweep(spec)
        apply_cost(spec)
        if spec["request_mode"] == "engine":
            spec.setdefault("scenario", "all-hbf")
            if spec["scenario"] not in ENGINE_SCENARIOS:
                raise ValueError("알 수 없는 엔진 시나리오")
            if is_moe(spec["model"]):
                raise ValueError("엔진 단독 모드는 dense 모델만 됨 (MoE 전문가 선택을 트레이스로 아직 안 만듦)")
            if not self.tools.ref.exists():
                raise ValueError(f"참조 실행기 없음: {self.tools.ref}  (install.sh가 hbfsim_reference 대상도 빌드해야 함)")
        if spec.get("page_counts"):
            spec["counts"] = True
            if not (self.tools.count_sim.exists() and self.tools.count_ref.exists()):
                raise ValueError("페이지별 횟수 집계용 엔진이 없음: install.sh (Windows는 install.bat)를 다시 실행하세요")
        if spec["request_mode"] in ("snapshot", "full", "engine") and spec.get("workload") not in WORKLOADS:
            raise ValueError("알 수 없는 워크로드")
        if spec["request_mode"] == "snapshot" and is_moe(spec["model"]):
            raise ValueError("논문 요청 방식(snapshot 재개)은 MoE 모델에서 안 됨: ServeLoop 공개판이 MoE의 prefix 캐시를 거부함. "
                             "개발자 모드의 간단 요청으로 실행하세요")
        self._init_common(spec, workers)

    def _init_sweep(self, spec):
        self.base_text = BASE_CFG.read_text()
        base_kv = cfg_kv(self.base_text)
        l2p = overlay_kv([L2P])          # 논문 기본: FTL 변환 캐시 0.1 %
        axes = [a for a in spec["axes"] if a and a.get("param")]
        if not axes:
            raise ValueError("스윕 축을 하나 이상 지정")
        if len(axes) > 2:
            raise ValueError("스윕은 최대 2차원")
        if len(axes) == 2 and axes[0]["param"] == axes[1]["param"]:
            raise ValueError("두 축이 같은 인자")
        self.axes = [{"param": a["param"], "values": axis_values(a)} for a in axes]
        grid = list(itertools.product(*[a["values"] for a in self.axes]))
        if len(grid) > 400:
            raise ValueError(f"점이 {len(grid)}개: 400개 이하로 줄여 주세요")
        if "chart" in spec:                      # 선택: 2축을 선 그래프 합치기로 (기본 실행과 같은 모양)
            if spec["chart"] != "lines" or len(self.axes) != 2:
                spec.pop("chart")
            elif len(self.axes[1]["values"]) > 7:
                raise ValueError(f"축 2 값이 {len(self.axes[1]['values'])}개: 선 그래프 합치기는 색으로 구분하므로 7개 이하로 (간격을 넓히세요)")
        dflt = {**{k: v["default"] for k, v in PARAMS.items()}, **engine_select.defaults(self.stack)}
        fixed = {k: float(spec.get("fixed", {}).get(k, v)) for k, v in dflt.items()}
        used = {k for k in OPT_PARAMS if any(a["param"] == k for a in self.axes) or fixed[k] != dflt[k]}
        if isinstance(spec.get("fixed"), dict):
            spec["fixed"] = {k: v for k, v in spec["fixed"].items() if k not in OPT_PARAMS or k in used}
        for i, combo in enumerate(grid):
            p = dict(fixed)
            for a, v in zip(self.axes, combo):
                p[a["param"]] = v
            pt = {"i": i, "coord": list(combo), "params": {k: v for k, v in p.items() if k not in OPT_PARAMS or k in used}, "status": "queued", "metrics": None, "error": None, "sec": None}
            try:
                ov, pt["actual"] = build_overrides(p, base_kv, self.stack)
                pt["ov"] = {**l2p, **ov}
            except ValueError as e:
                pt["status"], pt["error"] = "invalid", str(e)
            self.points.append(pt)

    def _temps(self, pt, path, engine=False):
        if self.stack == "1024" or engine_select.modified(self.spec) or any(k in (pt.get("params") or {}) for k in R_CFG):
            pt["metrics"].update(peak_temps(path, engine))

    def _init_common(self, spec, workers):
        mid = model_id(spec["model"])
        if spec["request_mode"] in ("snapshot", "full", "engine"):
            w = WORKLOADS[spec["workload"]]
            life_s = (w["output"] + -(-w["prompt"] // 2048)) * REPLAY_ITER_S     # 요청 하나의 replay 수명
            self.req_json = {   # 정상 상태가 되도록 수명당 1.5배로 도착. suffix 16토큰 private id (공유 없음, 논문과 같음)
                "schema": {"name": "serveloop.synthetic_requests", "version": 1},
                "request_count": int(spec.get("stream_requests", PAPER_STREAM_REQUESTS)) if spec["request_mode"] == "snapshot"
                                 else int(spec.get("full_requests", 64)),
                "arrival_rate_per_second": round(1.5 * PAPER_BATCH / life_s, 6),
                "prompt_lognormal_mean_tokens": float(w["prompt"]), "prompt_lognormal_sigma": 0.0,
                "output_lognormal_mean_tokens": float(w["output"]), "output_lognormal_sigma": 0.0,
                "model_probabilities": {mid: 1.0}, "seed": 7, "first_arrival_policy": "zero",
                "shared_prefix_tokens": 16, "shared_prefix_groups": 1, "prefix_reuse_probability": 0.0}
            self.kv_tokens = PAPER_BATCH * (w["prompt"] + w["output"] // 2)
            scheduler = {"max_batch_requests": PAPER_BATCH, "max_batch_tokens": 8192, "prefill_chunk_tokens": 2048}
        else:
            reqs = spec["requests"]
            self.req_json = {
                "schema": {"name": "serveloop.synthetic_requests", "version": 1},
                "request_count": int(reqs["count"]), "arrival_rate_per_second": float(reqs["rate"]),
                "prompt_lognormal_mean_tokens": float(reqs["prompt"]), "prompt_lognormal_sigma": float(reqs.get("prompt_sigma", 0)),
                "output_lognormal_mean_tokens": float(reqs["output"]), "output_lognormal_sigma": float(reqs.get("output_sigma", 0)),
                "model_probabilities": {mid: 1.0}, "seed": int(reqs.get("seed", 7)), "first_arrival_policy": "zero"}
            self.kv_tokens = int(reqs["count"]) * (int(float(reqs["prompt"])) + int(float(reqs["output"])))
            scheduler = {"max_batch_requests": 256, "max_batch_tokens": 8192, "prefill_chunk_tokens": 2048}
        (self.dir / "requests.json").write_text(json.dumps(self.req_json, indent=1))
        self.run_config = {"schema": {"name": "serveloop.run_config", "version": 2}, "scheduler": scheduler,
                           "timing": {"type": "roofline", "prefetch_depth": 1},
                           "compute": {"peak_tflops": float(spec.get("peak_tflops", PAPER_GPU["peak_tflops"])),
                                       "efficiency": float(spec.get("efficiency", PAPER_GPU["efficiency"]))}}
        (self.dir / "run-config.json").write_text(json.dumps(self.run_config, indent=1))
        self.router = None
        if is_moe(spec["model"]):   # MoE 모델은 라우터가 필요: ServeLoop 합성 라우터 사용
            ro = spec.get("router") or {}
            rj = {"schema": {"name": "serveloop.synthetic_router", "version": 1}, "seed": int(ro.get("seed", 11)),
                  "hot_experts": int(ro.get("hot_experts", 2)), "hot_mass": float(ro.get("hot_mass", 0.9)), "alpha": float(ro.get("alpha", 1.2))}
            self.router = self.dir / "router.json"
            self.router.write_text(json.dumps(rj, indent=1))
        if spec["request_mode"] == "engine":   # 트레이스는 모든 점이 같다: 한 번만 만든다
            shape = engine_mode.model_shape(SERVELOOP / "models" / spec["model"])
            (self.dir / "engine").mkdir()
            self.engine_info = engine_mode.write_traces(shape, WORKLOADS[spec["workload"]], int(spec.get("engine_batch", PAPER_BATCH)),
                                                        int(spec["engine_steps"]), self.run_config["compute"]["peak_tflops"],
                                                        self.run_config["compute"]["efficiency"], self.dir / "engine")
        (self.dir / "sweep.json").write_text(json.dumps({"id": self.id, "spec": spec, "axes": self.axes,
            "base_cfg": str(BASE_CFG) if not self.basic else spec["system"], "simulator": str(self.tools.sim), "serveloop": str(self.serveloop), "workers": workers}, indent=1, ensure_ascii=False))
        if not self.dry:
            threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        self._save()                      # 시작하자마자 저장소에 기록(진행 중)
        if not getattr(self, "resumed", None):
            self.est = estimate_quiet(self)       # 첫 점이 끝나기 전의 남은 시간 표시용 (기록에는 남기지 않음)
        todo = [p for p in self.points if p["status"] == "queued"]
        with ThreadPoolExecutor(max_workers=self.workers) as ex:
            list(ex.map(self._one, todo))
        self.finished = time.time()
        self._save()
        record_runtimes()
        SAVER.finished(DEVICE, self.state())

    def _exec(self, pt, d, name, cmd, env=None):
        """하위 프로세스 하나 실행 (새 세션 = 중단 시 이 그룹 PID만 종료)."""
        with open(d / "cmds.txt", "a") as f:
            f.write(" ".join(cmd) + "\n")
        with open(d / f"{name}.out", "w") as fo, open(d / f"{name}.err", "w") as fe:
            if WINDOWS:   # 0.6.4: 새 프로세스 그룹 (중단 시 taskkill /T로 이 트리만 종료)
                pr = subprocess.Popen(cmd, cwd=str(self.serveloop), stdout=fo, stderr=fe,
                                      creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
                                      env={**os.environ, **(env or {})})
            else:
                pr = subprocess.Popen(cmd, cwd=str(self.serveloop), stdout=fo, stderr=fe, start_new_session=True,
                                      env={**os.environ, **(env or {})})
            with self.lock:
                self.procs[pt["i"]] = pr
            if WINDOWS:
                rc = pr.wait()
                cpu_s, rss_mb = win_usage(pr)              # 이 프로세스 자신의 CPU 시간·최대 메모리 (자식 제외)
            else:
                _, status, ru = os.wait4(pr.pid, 0)          # 이 하위 프로세스(와 그 자식)의 CPU 시간·최대 메모리
                rc = pr.returncode = os.waitstatus_to_exitcode(status)
                cpu_s = ru.ru_utime + ru.ru_stime
                rss_mb = ru.ru_maxrss / (1024 * 1024 if sys.platform == "darwin" else 1024)
            with self.lock:
                self.procs.pop(pt["i"], None)
        acc = pt.setdefault("usage", {"cpu_s": 0.0, "max_rss_mb": 0.0, "steps": {}})
        acc["cpu_s"] = round(acc["cpu_s"] + cpu_s, 2)
        acc["max_rss_mb"] = round(max(acc["max_rss_mb"], rss_mb), 1)
        acc["steps"][name] = {"cpu_s": round(cpu_s, 2), "max_rss_mb": round(rss_mb, 1)}
        if rc != 0:
            tail = (d / f"{name}.err").read_text(errors="replace").strip().splitlines()[-6:]
            raise RuntimeError(f"{name} rc={rc}: " + " | ".join(tail)[-700:])
        return (d / f"{name}.out").read_text(errors="replace")

    def _counts(self, fn):
        """횟수 기록 후처리. 실패해도 시뮬레이션 결과는 그대로 둠."""
        try:
            return fn()
        except Exception as e:   # noqa: BLE001
            return {"counts_error": str(e)[:300]}

    def _trim(self, pt, d):
        """횟수 파일이 만들어진 점만 집계용 중간 로그를 지움. 실패했거나 집계가 안 된 점은 확인용으로 남김."""
        if not self.spec.get("counts") or not self.spec.get("trim_logs", TRIM_LOGS) or pt["status"] != "done" or "counts_error" in (pt.get("metrics") or {}):
            return
        for x in d.parent.glob(d.name + "_stopped*"):   # 이어서 해서 끝난 점: 돌다 만 폴더의 집계용 로그도
            for y in (x, *x.glob("k[0-9]*")):
                counts.trim_logs(y)
        ds = [d, *sorted(d.glob("k[0-9]*"))]        # k0, k1 …: 연구판 열 루프의 반복 폴더
        if any((x / "plane_counts.csv").is_file() and (x / "block_erase.csv").is_file() for x in ds):
            for x in ds:
                counts.trim_logs(x)

    def _one(self, pt):
        if self.cancelled:
            pt["status"] = "cancelled"; return
        if getattr(self, "abort", None):
            pt["status"], pt["error"] = "failed", self.abort; self._save(); return
        d = self.dir / f"p{pt['i']:03d}"
        d.mkdir()
        write_cfg(d / "system.cfg", pt["ov"], self.base_text)
        sp = self.spec
        model = str(self.serveloop / "models" / sp["model"])
        pc = bool(sp.get("page_counts"))
        page_env = {"HBFSIM_PAGE_COUNTS": str(d.resolve() / counts.PAGE_BIN)} if pc else {}
        heat_env = {"HBFSIM_THERMAL_TRACE": str(d.resolve() / early_stop.TRACE)} if engine_select.modified(sp) else {}   # 수정판: 시간별 온도 기록
        pt["status"] = "running"; t0 = time.time(); pt["started"] = t0
        self._save()                      # 저장소에도 '실행 중'으로 바로 반영
        try:
            if sp["request_mode"] == "engine":
                e = self.dir / "engine"
                geom = counts.geometry(self.tools.sim, [d / "system.cfg"]) if sp.get("counts") else None
                extra = ["--address-heatmap-bins", str(geom["planes"])] if geom and geom["planes"] <= 8192 else []
                self._exec(pt, d, "reference", [str(self.tools.count_ref if pc else self.tools.ref), "--config", str(self.tools.policy), "--config", str(d / "system.cfg"),
                                                "--trace", str(e / "trace.txt"), "--initial-image-trace", str(e / "initial.txt"),
                                                "--scenarios", sp["scenario"], "--trace-mode", "off",
                                                "--summary-json", str(d / "summary.json")] + extra, env={**page_env, **heat_env})
                pt["metrics"] = engine_mode.extract(d / "summary.json", self.engine_info, pt["actual"]); pt["status"] = "done"
                self._temps(pt, d / "summary.json", True)
                if geom:
                    pt["metrics"].update(self._counts(lambda: counts.from_engine_summary(d, geom, d / "summary.json", bool(sp.get("page_group")))))
                (d / "metrics.json").write_text(json.dumps(pt["metrics"], indent=1))
                self._trim(pt, d)
                pt["sec"] = round(time.time() - t0, 1)
                self._save()
                return
            # 1) HBM 배치
            if sp["policy"] in ("kv-first", "weights-first"):
                out = self._exec(pt, d, "placement", [sys.executable, str(HERE / "paper_place.py"), "--model", model,
                                 "--system", str(d / "system.cfg"), "--simulator", str(self.tools.sim), "--policy", sp["policy"],
                                 "--kv-budget-tokens", str(self.kv_tokens), "--margin", str(KV_MARGIN),
                                 "--kv-cold", sp.get("kv_cold", "none"),
                                 "--out", str(d / "placement.json")], env={"PYTHONPATH": str(self.serveloop)})
                pt["placement"] = json.loads(out.strip().splitlines()[-1])
                pl = pt["placement"]
                need = pl.get("kv_budget", 0) / KV_MARGIN       # 32 시퀀스 KV (여유 제외)
                if (sp["request_mode"] == "snapshot" and pl.get("kv_home", "hbm") == "hbm"
                        and sp["policy"] == "kv-first" and need > pl.get("hbm_usable", 0)):
                    self.abort = (
                        f"KV가 HBM에 안 들어감: 동시 32 시퀀스 KV {need / GiB:.1f} GiB > HBM 가용 {pl['hbm_usable'] / GiB:.1f} GiB. "
                        "논문은 넘친 KV를 HBF에 두지만(1H7F 70B: HBF에서 KV 8–28 GiB 읽음) ServeLoop 원본은 실행 중 KV를 HBM에만 둬서 "
                        "선점이 생기고 스냅샷이 'decode frontier is inconsistent'로 실패함. 더 큰 HBM 구성(2H6F 이상), 작은 모델, "
                        "엔진 단독 모드, 또는 연구판을 쓰세요.")   # 같은 이유로 나머지 점도 실패: 바로 끝냄
                    raise RuntimeError(self.abort)
                placement = str(d / "placement.json")
            else:      # 0.8.8: 컨트롤러 예약분이 실행 여유(5 %)보다 큰 구성(HBM이 작을 때)만 고친 배치를 쓰고, 나머지는 프리셋 그대로
                out = self._exec(pt, d, "placement", [sys.executable, str(HERE / "paper_place.py"), "--model", model,
                                 "--system", str(d / "system.cfg"), "--simulator", str(self.tools.sim), "--preset", sp["policy"],
                                 "--out", str(d / "placement.json")], env={"PYTHONPATH": str(self.serveloop)})
                placement = str(d / "placement.json") if json.loads(out.strip().splitlines()[-1])["adjusted"] else sp["policy"]
            common = ["--model", model, "--system", str(d / "system.cfg"), "--placement", placement,
                      "--run-config", str(self.dir / "run-config.json"), "--simulator", str(self.tools.sim)]
            if self.router:
                common += ["--router", str(self.router)]
            run = [sys.executable, "-m", "serveloop", "run"] + common + ["--out", str(d / "out")]
            if sp["request_mode"] == "snapshot":
                # 2) 논리 replay로 정상 상태 디코드 단계 고르기 → 3) 그 상태에서 16토큰 suffix + 8토큰 출력만 시간 측정
                self._exec(pt, d, "snapshot", [sys.executable, "-m", "serveloop", "snapshot"] + common +
                           ["--output-tokens", str(int(sp.get("snap_output_tokens", 8))),
                            "--suffix-tokens", str(int(sp.get("snap_suffix_tokens", 16)))] +
                           ["--requests", str(self.dir / "requests.json"), "--out", str(d / "snap")])
                snap = json.loads((d / "snap" / "snapshot.json").read_text())
                minimum = snap.get("image", {}).get("minimum_prefix_cache_bytes")
                if not minimum:
                    m = re.search(r"prefix-cache-bytes >= (\d+)", (d / "snapshot.out").read_text())
                    minimum = int(m.group(1))
                pt["snapshot"] = {k: snap.get(k) for k in ("selection",) if k in snap}
                # 예산을 이미지 크기와 딱 맞추면 suffix 블록 게시 때 LRU가 한 시퀀스의 문맥을 밀어내 그 요청이 전체 재prefill됨(실측) → 여유 5 %
                minimum = int(int(minimum) * 1.05)
                run += ["--requests", str(d / "snap" / "requests.json"), "--prefix-image", str(d / "snap" / "prefix-image.json"),
                        "--prefix-cache-bytes", str(minimum)]
            else:
                run += ["--requests", str(self.dir / "requests.json")]
                rate = float(sp.get("sample_rate") or 0)
                if sp["request_mode"] == "full" and 0 < rate < 1:
                    run += ["--sample-rate", str(rate)]
            geom = counts.geometry(self.tools.sim, [d / "system.cfg"]) if sp.get("counts") else None
            if geom:   # 횟수 기록: 같은 ServeLoop 실행을 plane_count.py로 감싸 heatmap·마모 기록을 켬 (결과값은 동일)
                run = [sys.executable, str(HERE / "plane_count.py"), str(d), str(geom["planes"]), "--"] + run[3:]
                if pc:      # 이 실행만 집계용 엔진으로 (배치 계산·스냅샷은 원본 엔진)
                    run = [str(self.tools.count_sim) if x == str(self.tools.sim) else x for x in run]
            env = {"PYTHONPATH": str(self.serveloop), **page_env} if geom else None
            if sp["request_mode"] == "full":      # 0.8.8: 진행률 기록 (결과값은 동일)
                if not geom:
                    run = [sys.executable, str(HERE / "run_progress.py"), str(d), "--"] + run[3:]
                env = {"PYTHONPATH": str(self.serveloop), **(env or {}), "HBFSWEEP_PROGRESS": "1"}
            if sp.get("early_stop"):              # 0.8.21: 온도와 반복 시간이 멈추면 정밀 계산을 멈추고 외삽 (횟수 기록과는 함께 못 씀)
                run = [sys.executable, str(HERE / "early_stop.py"), str(d), *(x for k, v in sp["early_stop"].items() for x in ("--set", f"{k}={v}")), "--"] + run[run.index("run", 3):]
            if heat_env:
                env = {"PYTHONPATH": str(self.serveloop), **(env or {}), **heat_env}
            self._exec(pt, d, "run", run, env=env)
            res = sorted((d / "out").glob("*/result.json"))
            if not res:
                raise RuntimeError("result.json 없음")
            pt["metrics"] = extract(res[-1], pt["actual"]); pt["status"] = "done"
            self._temps(pt, res[-1])
            if sp.get("early_stop"):
                es = json.loads((d / early_stop.NAME).read_text(encoding="utf-8"))
                pt["metrics"].update(iterations_timed=es["timed_iterations"], iterations_extrapolated=es["extrapolated_iterations"], extrapolated_ms=es["extrapolated_ms"])
            if geom:
                def _c():
                    out = counts.from_stream(d, geom, json.loads((d / "heat_sum.json").read_text()))
                    wear = sorted((d / "wear").glob("*.json"))
                    if wear:
                        out.update(counts.from_wear(d, geom, wear[-1], bool(self.spec.get("page_group"))))
                    return out
                pt["metrics"].update(self._counts(_c))
            (d / "metrics.json").write_text(json.dumps(pt["metrics"], indent=1))
            self._trim(pt, d)
        except Exception as e:  # noqa
            pt["status"] = "cancelled" if self.cancelled else "failed"
            pt["error"] = str(e)[:900]
        pt["sec"] = round(time.time() - t0, 1)
        self._save()

    def cancel(self):
        self.cancelled = True
        with self.lock:
            for pr in list(self.procs.values()):
                try:
                    if WINDOWS:   # 이 스윕이 띄운 프로세스와 그 자식(hbfsim.exe)만 종료
                        subprocess.run(["taskkill", "/PID", str(pr.pid), "/T", "/F"], capture_output=True, timeout=30)
                    else:
                        os.killpg(pr.pid, signal.SIGTERM)   # 이 스윕이 띄운 프로세스 그룹(PID)만 종료
                except (ProcessLookupError, OSError, subprocess.SubprocessError):
                    pass

    def state(self):
        pts = [{k: p.get(k) for k in ("i", "coord", "params", "status", "metrics", "error", "sec", "actual", "placement", "usage")} for p in self.points]
        return {"id": self.id, "axes": self.axes, "spec": self.spec, "points": pts,
                "started": self.started, "finished": self.finished, "cancelled": self.cancelled, "dir": str(self.dir),
                **({"resumed": self.resumed} if getattr(self, "resumed", None) else {})}

    def _save(self):
        with self.lock:
            st = self.state()
            (self.dir / "state.json").write_text(json.dumps(st, ensure_ascii=False))
            try:
                store_write(st, self.workers)
            except OSError:
                pass

    def csv(self):
        return csv_text(self.points)


NEW_METRICS = ("hbf_peak_c", "hbm_peak_c")          # 값이 있는 스윕의 CSV에만 열이 생김


def csv_text(points, more=None):
    """점 목록 → CSV (실행 중 스윕과 저장소 기록이 같은 형식). more(기존 열 이름) → (뒤에 붙일 열, 점마다 값)."""
    if True:
        f = io.StringIO(); w = csv.writer(f)
        pk = [k for k in PARAMS if k not in OPT_PARAMS or any(k in (p.get("params") or {}) for p in points)]
        mk = [m for m, _ in METRICS if m not in NEW_METRICS or any((p["metrics"] or {}).get(m) is not None for p in points)]
        head = ["point", "status"] + pk + ["hbf_capacity_gib_actual"] + mk + ["erase_hist", "sec", "error"]
        cols, rows = more(head) if more else ([], [[]] * len(points))
        w.writerow(head + cols)
        for p, extra in zip(points, rows):
            m = p["metrics"] or {}
            w.writerow([p["i"], p["status"]] + [(p.get("params") or {}).get(k) for k in pk] + [(p.get("actual") or {}).get("hbf_capacity_gib_actual")]
                       + [m.get(k) for k in mk] + [json.dumps(m.get("erase_hist")) if m else "", p.get("sec"), p.get("error") or ""] + extra)
        return f.getvalue()


def csv_more(st, run):
    """CSV 뒤에 붙일 열: 분석용 값, 새 엔진이나 ServeLoop 수정판을 고른 스윕이면 그 값, 돌린 기기·걸린 시간·버전 (모든 줄에 같은 값), 맨 끝에 HBF 평균 대역폭과 상한 (hbf_bandwidth), 에너지 가운데 추정한 몫."""
    sp = st.get("spec") or {}; pick = [k for k in ("hbfsim", "hbf_stack", "serveloop") if sp.get(k)]
    late = ["energy_estimated_pct"] + (["iterations_timed", "iterations_extrapolated", "extrapolated_ms"] if sp.get("early_stop") else [])
    ran = export_fields.run_csv(run_info(st))
    def f(have):
        cols, rows, bws = export_fields.for_csv(st, run, have)
        return cols + pick + list(ran) + list(export_fields.hbf_bandwidth.COLUMNS) + late, [r + [sp[k] for k in pick] + list(ran.values()) + b + [(p.get("metrics") or {}).get(k) for k in late]
                                                                   for r, b, p in zip(rows, bws, st["points"])]
    return f


def model_id(fname):
    try:
        d = json.loads((SERVELOOP / "models" / fname).read_text())
        if isinstance(d.get("model"), dict) and isinstance(d["model"].get("name"), str):
            return d["model"]["name"]
        for k in ("model_id", "id", "name"):
            if isinstance(d.get(k), str):
                return d[k]
    except Exception:
        pass
    return re.sub(r"[^a-z0-9]+", "_", fname.split(".")[0].lower())


def is_moe(fname):
    try:
        d = json.loads((SERVELOOP / "models" / fname).read_text())
        return "moe" in json.dumps(d.get("model", {}).get("architecture", "")) or "moe" in json.dumps(d.get("architecture", ""))[:2000].lower()
    except Exception:
        return False



# ---- 결과 저장소 -----------------------------------------------------------------
# 기록 하나 = 기기 하나에서 돌린 스윕 하나. store/<기기>/<스윕id>.json, 다른 기기 기록은 가져오기로 같은 구조에 쌓는다.
# 같은 실험(기기·병렬 수 제외한 설정이 같음)은 experiment_key가 같아 기기끼리 비교할 수 있다.
DEVICE = None
_MACHINE = None


WINDOWS = os.name == "nt"


def win_usage(pr):
    """Windows: 끝난 하위 프로세스의 CPU 시간(초)과 최대 작업 집합(MB). 못 읽으면 (0, 0)."""
    try:
        import ctypes
        from ctypes import wintypes
        h = wintypes.HANDLE(int(pr._handle))
        ft = [wintypes.FILETIME() for _ in range(4)]
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        cpu = 0.0
        if k32.GetProcessTimes(h, *[ctypes.byref(f) for f in ft]):
            t = lambda f: ((f.dwHighDateTime << 32) | f.dwLowDateTime) / 1e7
            cpu = t(ft[2]) + t(ft[3])                      # 커널 + 사용자
        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + \
                       [(n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                                         "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                                         "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
        m = PMC(); m.cb = ctypes.sizeof(PMC)
        rss = m.PeakWorkingSetSize / (1024 * 1024) if k32.K32GetProcessMemoryInfo(h, ctypes.byref(m), m.cb) else 0.0
        return cpu, rss
    except Exception:
        return 0.0, 0.0


def _win_memory():
    try:
        import ctypes
        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + \
                       [(n, ctypes.c_ulonglong) for n in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile",
                                                            "ullAvailPageFile", "ullTotalVirtual", "ullAvailVirtual",
                                                            "ullAvailExtendedVirtual")]
        st = MS(); st.dwLength = ctypes.sizeof(MS)
        return int(st.ullTotalPhys) if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)) else None
    except Exception:
        return None


def _sh(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        return ""


def machine_info():
    global _MACHINE
    if _MACHINE is None:
        cpu, mem = platform.processor() or platform.machine(), None
        if sys.platform == "darwin":
            cpu = _sh(["sysctl", "-n", "machdep.cpu.brand_string"]) or cpu
            m = _sh(["sysctl", "-n", "hw.memsize"]); mem = int(m) if m.isdigit() else None
            model = _sh(["sysctl", "-n", "hw.model"])
        elif WINDOWS:
            mem, model = _win_memory(), ""
            cpu = os.environ.get("PROCESSOR_IDENTIFIER") or cpu
        else:
            try:
                for line in open("/proc/cpuinfo"):
                    if line.lower().startswith(("model name", "cpu model")):
                        cpu = line.split(":", 1)[1].strip(); break
                for line in open("/proc/meminfo"):
                    if line.startswith("MemTotal"):
                        mem = int(line.split()[1]) * 1024; break
            except OSError:
                pass
            model = "linux-vm" if os.path.exists("/proc/device-tree") or os.path.exists("/sys/hypervisor") else ""
        _MACHINE = {"device": DEVICE, "hostname": socket.gethostname(), "os": f"{platform.system()} {platform.release()}",
                    "arch": platform.machine(), "cpu": cpu, "cpus": os.cpu_count(), "memory_gb": round(mem / 1e9, 1) if mem else None,
                    "hw_model": model, "python": platform.python_version()}
    return _MACHINE


def engine_versions(spec=None):
    """그 스윕이 쓰는 엔진의 커밋 (spec이 없으면 이전 엔진)."""
    sim_repo = engine_select.tools(OLD_TOOLS, spec or {}).sim.parent.parent
    g = lambda d: _sh(["git", "-C", str(d), "rev-parse", "--short", "HEAD"])
    return {"app": APP_VERSION, "serveloop": (spec or {}).get("serveloop") or g(SERVELOOP), "hbfsim": spec["hbfsim"] if engine_select.modified(spec) else g(sim_repo)}


def experiment_key(spec, axes):
    keep = {k: v for k, v in spec.items() if k not in ("workers", "trim_logs", "page_group", "share")}
    return hashlib.sha256(json.dumps({"spec": keep, "axes": axes}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def store_write(st, workers):
    """진행 중에도 덮어써서 최신 상태 유지. 끝난 기록만 'final'."""
    pts = st["points"]
    secs = [p["sec"] for p in pts if p.get("sec") is not None]
    cpu = [p["usage"]["cpu_s"] for p in pts if p.get("usage")]
    rec = {"schema": "hbfsweep.record/1", "device": DEVICE, "machine": machine_info(), "engines": engine_versions(st["spec"]),
           "id": st["id"], "experiment_key": experiment_key(st["spec"], st["axes"]),
           "spec": st["spec"], "axes": st["axes"], "workers": workers,
           "started": st["started"], "finished": st["finished"], "final": st["finished"] is not None,
           "wall_s": round(active_s(st), 1), **({"resumed": st["resumed"]} if st.get("resumed") else {}),
           "counts": {k: sum(p["status"] == k for p in pts) for k in ("done", "failed", "invalid", "cancelled", "running", "queued")},
           "point_sec_sum": round(sum(secs), 1), "point_sec_mean": round(sum(secs) / len(secs), 1) if secs else None,
           "cpu_s_sum": round(sum(cpu), 1), "points": pts}
    d = STORE / DEVICE
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f".{st['id']}.tmp"
    tmp.write_text(json.dumps(rec, ensure_ascii=False))
    tmp.replace(d / f"{st['id']}.json")


# ---- 0.8.7: 구동 시간 자동 기록과 예상 시간 (runtimes.py). 여기서 무엇이 실패해도 스윕과 결과에는 영향이 없어야 함 ----
def record_runtimes():
    """끝난 스윕의 옵션·병렬 수·시간을 구동 시간 모음(앱 폴더의 runtimes/)에 합침. 이 컴퓨터에만 저장."""
    try:
        runtimes.collect(STORE, log=lambda *a: print("구동 시간 기록:", *a, flush=True))
    except Exception as e:  # noqa: BLE001
        print("구동 시간 기록 실패 (결과에는 영향 없음):", e, flush=True)


RT_CACHE = {}


def runtime_rows():
    f = runtimes.folder() / "runtimes.csv"
    k = (str(f), f.stat().st_mtime_ns) if f.exists() else None
    if RT_CACHE.get("k") != k or not k:
        RT_CACHE.update(rows=list(runtimes.load(f.parent).values()), k=k)
    return RT_CACHE["rows"]


def estimate_sweep(s):
    """만들어 둔 스윕(실행 전)의 예상 시간. 점마다 조건이 비슷한 기록을 찾아 병렬 수대로 쌓음."""
    pts = [p for p in s.points if p["status"] in ("queued", "running")]
    m, e = machine_info(), engine_versions(s.spec)
    want = list(runtimes.from_record("official", {"device": DEVICE, "id": s.id, "machine": m, "engines": e, "spec": s.spec, "points": pts, "workers": s.workers}))
    return {**runtimes.estimate_rows(want, runtime_rows(), s.workers, m.get("cpu"), DEVICE), "points": len(pts)}


def estimate_quiet(s):
    try:
        return estimate_sweep(s)
    except Exception:  # noqa: BLE001
        return None


class Plan(Sweep):
    """예상 시간 계산용: 설정을 점으로 펼치기만 하고 요청·트레이스 파일은 만들지 않음."""
    def _init_common(self, spec, workers):
        pass


def full_work(sp, batch=PAPER_BATCH):
    """전체 구동 한 점의 요청·출력 토큰 수와 반복 수 범위 (0.8.8)."""
    w = WORKLOADS[sp["workload"]]
    return run_progress.work(int(sp.get("full_requests", 64)), w["prompt"], w["output"], batch)


def live_state(s):
    """화면용 상태: 도는 중인 전체 구동 점에 진행률을 붙임 (state.json과 저장소 기록에는 넣지 않음)."""
    st = s.state()
    if s.spec.get("request_mode") == "full":
        for p in st["points"]:
            r = run_progress.read(Path(s.dir) / f"p{p['i']:03d}") if p["status"] == "running" else None
            if r:
                p["progress"] = {**r, "total": full_work(s.spec)["tokens"]}
    return st


def estimate_preview(spec):
    s = Plan.__new__(Plan)
    try:
        s.__init__(spec, clamp_workers(spec), dry=True)
        return {**estimate_sweep(s), "busy": bool(running_sweeps()), **({"full": full_work(s.spec)} if s.spec["request_mode"] == "full" else {})}
    finally:
        if getattr(s, "dir", None):
            shutil.rmtree(s.dir.parent, ignore_errors=True)


def store_list():
    out = []
    for f in sorted(STORE.glob("*/*.json")):
        try:
            r = json.loads(f.read_text())
        except Exception:
            continue
        s = SWEEPS.get(r.get("id")) if r.get("device") == DEVICE else None
        out.append({"stopped": bool(not r.get("final") and s and s.finished), **store_row(r)})
    out.sort(key=lambda x: x["started"] or 0, reverse=True)
    return out


def store_row(r):
    """결과 저장소 표의 한 줄."""
    sp = r.get("spec", {})
    who = (sp.get("share") or {}).get("owner")
    return {**({"from": f"{r.get('device')} · {who}"} if who else {}), "device": r.get("device"), "id": r.get("id"), "experiment_key": r.get("experiment_key"),
            "started": r.get("started"), "final": r.get("final"), "wall_s": r.get("wall_s"), "workers": r.get("workers"),
            "counts": r.get("counts"), "point_sec_mean": r.get("point_sec_mean"), "cpu_s_sum": r.get("cpu_s_sum"),
            "cpu": (r.get("machine") or {}).get("cpu"), "cpus": (r.get("machine") or {}).get("cpus"),
            "model": sp.get("model"), "mode": "기본" if sp.get("mode") == "basic" else "개발자",
            "config": sp.get("basic_label") or sp.get("policy"), "request_mode": sp.get("request_mode"),
            "workload": sp.get("workload"), "axes": [(a["param"], len(a["values"])) for a in r.get("axes", [])],
            **({"engine_label": engine_select.label(sp, engine_dates.dated)} if engine_select.label(sp) else {}), "engines": r.get("engines"), "name": series_name(r), "sim_cost": sp.get("sim_cost"),
            "x_param": (r.get("axes") or [{}])[0].get("param") if len(r.get("axes") or []) == 1 else None}


def series_name(r):
    sp = r.get("spec", {})
    kind = {"snapshot": "스냅샷", "full": "전체", "simple": "간단", "engine": "엔진 " + str(sp.get("scenario", ""))}.get(sp.get("request_mode"), "")
    cost = {"fast": "빠름", "normal": "보통", "precise": "정밀"}.get(sp.get("sim_cost"), "")
    parts = [(sp.get("model") or "").replace(".json", "").replace("-kv-bf16", ""), sp.get("basic_label") or sp.get("policy"),
             sp.get("workload"), f"{kind}{'·' + cost if cost else ''}", engine_select.label(sp), r.get("device")]
    return " · ".join(p for p in parts if p)


def shared_rows(name):
    """공유 폴더의 표. device는 "@폴더/기기"라 이 컴퓨터의 기록과 섞이지 않음. unknown = 이 판에 없는 인자(열 수 없음)."""
    rows = SHARED.rows(name)
    if rows is None:
        return None
    out = [{**store_row(r), "device": d, "from": store_row(r).get("from") or r["device"], "stopped": r["stopped"],
            "unknown": sorted(({a["param"] for a in r["axes"]} | {k for p in r["points"] for k in p["params"]}) - set(PARAMS))} for d, r in rows]
    return sorted(out, key=lambda x: x["started"], reverse=True)


def store_read(device, sid):
    if device.startswith("@"):                     # 공유 저장소의 기록 (기기 이름에는 @를 쓸 수 없음)
        return SHARED.read(device, sid)
    f = STORE / re.sub(r"[^A-Za-z0-9._-]", "_", device) / (re.sub(r"[^A-Za-z0-9._-]", "_", sid) + ".json")
    return json.loads(f.read_text()) if f.is_file() else None


def run_info(st):
    """내보내는 파일에 적을 돌린 기기·걸린 시간·버전. 돌릴 때 남긴 저장소 기록에서만 읽음 (지금 설치된 버전으로 채우지 않음)."""
    if "engines" not in st:                        # 이 서버에서 돈 스윕의 상태에는 없음
        try:
            st = store_read(DEVICE, st["id"]) or {"device": DEVICE}
        except (OSError, ValueError):
            st = {"device": DEVICE}
    return export_fields.run_fields(st)


def run_info_of(device, sid):
    st, _ = state_of({"id": [str(sid or "")], "device": [str(device or "")]})
    return run_info(st) if st else None


def store_import(doc):
    """다른 기기 기록 가져오기: 기록 하나 또는 {"records": [...]} 묶음. 이미 있는 기록은 덮어쓰지 않음."""
    recs = doc.get("records") if isinstance(doc, dict) and "records" in doc else [doc]
    added, skipped = 0, 0
    for r in recs:
        if not isinstance(r, dict) or r.get("schema") != "hbfsweep.record/1" or not r.get("device") or not r.get("id"):
            skipped += 1; continue
        d = STORE / re.sub(r"[^A-Za-z0-9._-]", "_", r["device"])
        f = d / (re.sub(r"[^A-Za-z0-9._-]", "_", r["id"]) + ".json")
        if f.exists():
            skipped += 1; continue
        d.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(r, ensure_ascii=False)); added += 1
    return {"added": added, "skipped": skipped}

SWEEPS = {}
QUEUE = UPD = SERVER = None         # main()에서 만듦
SHARED = shared.Shared()


def share_files(device, sid, it):
    """공유 저장소에 올릴 파일들 (share_save.py). 원본(RAW)은 읽기만 함."""
    r = store_read(device, sid) if not device.startswith("@") else None
    if not r:
        raise ValueError("이 컴퓨터의 결과 저장소에 없는 기록입니다")
    if not r.get("final"):
        raise ValueError("아직 끝나지 않은 스윕입니다")
    if not any(p["status"] == "done" for p in r["points"]):
        raise ValueError("끝난 점이 없어 저장할 결과가 없습니다")
    f = STORE / re.sub(r"[^A-Za-z0-9._-]", "_", device) / (re.sub(r"[^A-Za-z0-9._-]", "_", sid) + ".json")
    run = raw_dir(r); raw = None
    if run:
        fs = [x.stat().st_size for x in run.rglob("*") if x.is_file()]; raw = (f"runs/{sid}", len(fs), sum(fs))
    return share_save.build(r, f.read_bytes(), csv_text(r["points"], csv_more(r, run)), export_fields.for_json(r, run), it, raw)


SAVER = share_save.Saver(SHARED, share_files)
RESTART = False


# ---- 0.8.0: 대기열 · 업데이트 -------------------------------------------------------
def clamp_workers(body):
    return max(1, min(int(body.get("workers") or ARGS.workers), ARGS.max_workers))


def running_sweeps():
    return [s for s in list(SWEEPS.values()) if not s.finished]


def spec_label(s):
    """화면에 보일 작업 이름: 모델 · 구성 · 종류 · 스윕 축."""
    sp = s.spec
    kind = {"snapshot": "스냅샷", "full": "전체", "simple": "간단", "engine": "엔진 " + str(sp.get("scenario", ""))}.get(sp.get("request_mode"), "")
    if sp.get("request_mode") == "simple":
        rq = sp.get("requests") or {}; kind += f" {rq.get('count')}요청 {rq.get('prompt')}/{rq.get('output')}"
    cost = {"fast": "빠름", "normal": "보통", "precise": "정밀"}.get(sp.get("sim_cost"), "") if sp.get("request_mode") != "simple" else ""
    ax = [f"{PARAMS[a['param']]['label'] if a['param'] in PARAMS else a['param']} {a['values'][0]:g}~{a['values'][-1]:g} ({len(a['values'])})" for a in s.axes]
    parts = [str(sp.get("model") or "").replace(".json", "").replace("-kv-bf16", ""), sp.get("basic_label") or sp.get("policy"),
             kind + ("·" + cost if cost else ""), None if sp.get("request_mode") == "simple" else sp.get("workload"), " × ".join(ax), engine_select.label(sp), (sp.get("share") or {}).get("owner")]
    return " · ".join(str(p) for p in parts if p)


CHECK_LOCK = threading.Lock()


def queue_check(spec):
    if spec.get("resume"):
        s = resume(spec["resume"], bool(spec.get("failed")), check=True)
        return "이어서: " + spec_label(s), s.todo, s.workers
    """대기열에 넣기 전 검사: 실제 시작과 같은 코드로 임시 폴더에 만들어 봄 (실행은 안 함)."""
    with CHECK_LOCK:
        return _queue_check(spec)


def _queue_check(spec):
    if str(spec.get("model")) not in {p.name for p in (SERVELOOP / "models").glob("*.json")}:
        raise ValueError(f"없는 모델: {spec.get('model')}")
    w = clamp_workers(spec); before = set(Path(tempfile.gettempdir()).glob("hbfsweep_check_*")); s = None
    try:
        s = Sweep(spec, w, dry=True)
        ok = sum(p["status"] == "queued" for p in s.points)
        if not ok:
            raise ValueError("실행할 수 있는 점이 없음: " + str(next((p["error"] for p in s.points if p.get("error")), "")))
        return spec_label(s), ok, w
    except (KeyError, TypeError) as e:
        raise ValueError(f"설정이 빠졌거나 형식이 다름: {e}") from None
    finally:
        for d in ([s.dir.parent] if s else [x for x in Path(tempfile.gettempdir()).glob("hbfsweep_check_*") if x not in before]):
            shutil.rmtree(d, ignore_errors=True)


def queue_launch(spec):
    if spec.get("resume"):
        return resume(spec["resume"], bool(spec.get("failed"))).id
    s = Sweep(spec, clamp_workers(spec))
    SWEEPS[s.id] = s
    return s.id


def queue_view():
    v = QUEUE.view()
    def st(s):
        c = lambda k: sum(p["status"] == k for p in s.points)
        return {"id": s.id, "label": spec_label(s), "total": len(s.points), "done": c("done"), "failed": c("failed") + c("invalid"),
                "cancelled": s.cancelled, "started": s.started, "finished": s.finished, "elapsed": round(active_s(vars(s)), 1)}
    v["stopped"] = []; waiting = {x["spec"].get("resume") for x in list(QUEUE.items)}
    for s in sorted(list(SWEEPS.values()), key=lambda s: s.started or 0, reverse=True)[:100]:       # 최근 중단된 작업 5개까지
        r = resumable(s) if s.id not in waiting else None
        if r and r["left"]:
            v["stopped"].append({**st(s), **r})
            if len(v["stopped"]) == 5:
                break
    v["running"] = [st(s) for s in running_sweeps()]
    v["history"] = [{**h, "sweep": st(SWEEPS[h["id"]]) if h.get("id") in SWEEPS else None} for h in v["history"]]
    v["updating"] = bool(UPD.st["applying"])
    return v


def request_restart():
    """업데이트 적용 뒤 앱 다시 시작. Windows는 start.ps1이 다시 띄워 줄 때만 가능."""
    global RESTART
    if WINDOWS and os.environ.get("HBFSWEEP_SUPERVISED") != "1":
        return False
    RESTART = True
    threading.Timer(1.5, SERVER.shutdown).start()
    return True


# ---- 0.8.4: 중단한 스윕 이어서 하기 --------------------------------------------------
RESUME_LOCK = threading.Lock()


def active_s(st):
    """실제로 돈 시간(초). 이어서 한 스윕은 멈춰 있던 동안을 뺌."""
    n, t = 0.0, st["started"]
    for r in st.get("resumed") or []:
        n += max(0.0, r["stopped"] - t); t = r["at"]
    return n + (st["finished"] or time.time()) - t


def resumable(s):
    """이어서 할 수 있으면 {"left": 중단된 점 수, "failed": 실패한 점 수}, 아니면 None."""
    if not s.finished or not (s.dir / "sweep.json").is_file():
        return None
    c = {k: sum(p["status"] == v for p in s.points) for k, v in (("left", "cancelled"), ("failed", "failed"))}
    return c if any(c.values()) else None


def _leftover(sid, kill=False):
    """앱이 갑자기 꺼졌을 때 남은 이 스윕의 계산 프로세스(이 앱이 띄운 것) PID 목록. kill이면 그 PID만 종료."""
    mark = os.sep + "runs" + os.sep + sid + os.sep; pids = []
    try:
        if WINDOWS:
            q = f"Get-CimInstance Win32_Process | Where-Object {{ $_.Name -like 'python*' -and $_.CommandLine -like '*{mark}*' }} | ForEach-Object {{ $_.ProcessId }}"
            out = subprocess.run(["powershell", "-NoProfile", "-Command", q], capture_output=True, text=True, timeout=60).stdout
            pids = [int(x) for x in out.split() if x.isdigit()]
        else:
            out = subprocess.run(["ps", "-axww", "-o", "pid=,pgid=,command="], capture_output=True, text=True, errors="replace", timeout=30).stdout
            for line in out.splitlines():
                f = line.split(None, 2)              # _exec는 새 세션으로 띄우므로 PID = 그룹 번호
                if len(f) == 3 and f[0] == f[1] and mark in f[2] and re.search(r"serveloop|plane_count\.py|paper_place\.py|run_progress\.py|hbfsim", f[2]):
                    pids.append(int(f[0]))
        for p in pids if kill else []:
            if WINDOWS:
                subprocess.run(["taskkill", "/PID", str(p), "/T", "/F"], capture_output=True, timeout=30)
            else:
                os.killpg(p, signal.SIGTERM)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return pids


class Resume(Sweep):
    """중단된 스윕을 같은 기록에 이어서 돌림. 끝난 점은 그대로 두고, 중단된 점(선택: 실패한 점도)만 처음부터 다시.

    같은 설정으로 임시 폴더에 새로 만들어 보고(Sweep dry) 원래 스윕의 입력 파일과 같을 때만 이어 감:
    앱·시뮬레이터가 바뀌어 앞뒤 점의 조건이 달라지는 일을 막음. 돌다 만 점 폴더는 pNNN_stopped1로 이름을 바꿔 남김."""
    def __init__(self, sid, failed=False, workers=None, check=False):
        old = SWEEPS.get(str(sid))
        if not old:
            raise ValueError("이 앱에서 돌린 스윕만 이어서 할 수 있습니다 (가져온 기록은 안 됨)")
        if not old.finished:
            raise ValueError("아직 도는 중인 스윕입니다. 중단을 눌렀다면 잠시 뒤 다시 누르세요")
        redo = ("cancelled", "failed") if failed else ("cancelled",)
        left = [p["i"] for p in old.points if p["status"] in redo]
        if not left or not resumable(old):
            raise ValueError("이어서 돌릴 점이 없습니다")
        sf = old.dir / "state.json"
        raw, stopped = json.loads(sf.read_text()), sf.stat().st_mtime
        if isinstance(old, Past) and old.mtime != stopped:
            raise ValueError("다른 창에서 켠 앱이 이 스윕을 돌리고 있는 것 같습니다. 그 앱을 끄고, 이 앱도 다시 켠 뒤 누르세요")
        self._same_engine(old.id)
        if not workers:
            workers = json.loads((old.dir / "sweep.json").read_text()).get("workers")
        new = None
        try:
            new = Sweep(json.loads(json.dumps(old.spec)), clamp_workers({"workers": workers}), dry=True)
            why = self._differs(old, new)
        except (KeyError, TypeError, ValueError) as e:
            why = f"설정을 다시 읽지 못함: {e}"
        finally:
            if new:
                shutil.rmtree(new.dir.parent, ignore_errors=True)
        if why:
            raise ValueError(f"이어서 할 수 없습니다 ({why}). 앱이나 설정 파일이 바뀌어 앞의 점과 조건이 달라지므로 새로 실행하세요")

        def moved(x):                                # 임시 폴더를 가리키는 경로 → 원래 스윕 폴더
            if isinstance(x, Path) and (x == new.dir or new.dir in x.parents):
                return old.dir / x.relative_to(new.dir)
            return {k: moved(v) for k, v in x.items()} if isinstance(x, dict) else x
        for k, v in vars(new).items():
            if k != "points":
                setattr(self, k, moved(v))
        self.id, self.dir, self.dry, self.started = old.id, old.dir, False, old.started
        self.points = []
        for n, o in zip(new.points, old.points):
            if o["i"] not in left:
                n.update({k: v for k, v in o.items() if k != "ov"})
            self.points.append(n)
        self.todo = len(left)
        if check:
            return
        if _leftover(old.id, kill=True):
            for _ in range(40):
                time.sleep(.25)
                if not _leftover(old.id):
                    break
            else:
                raise ValueError("앱이 꺼질 때 남은 계산 프로세스가 아직 끝나지 않았습니다. 잠시 뒤 다시 누르세요")
        for i in left:
            d = self.dir / f"p{i:03d}"
            if d.exists():
                k = 1
                while (to := self.dir / f"p{i:03d}_stopped{k}").exists():
                    k += 1
                try:
                    d.rename(to)
                except OSError as e:
                    raise ValueError(f"돌다 만 점 폴더를 옮기지 못했습니다 (다른 프로그램이 열고 있는지 확인): {e}") from None
        self.resumed = list(raw.get("resumed") or []) + [{"at": time.time(), "stopped": raw.get("finished") or stopped,
                                                          "points": len(left), "failed": bool(failed), "app": APP_VERSION}]
        SWEEPS[self.id] = self
        threading.Thread(target=self._run, daemon=True).start()

    @staticmethod
    def _same_engine(sid):
        rec = next((json.loads(f.read_text()) for f in STORE.glob(f"*/{sid}.json")), {})
        was, now = rec.get("engines") or {}, engine_versions(rec.get("spec"))
        bad = [k for k, v in was.items() if k != "app" and v and now.get(k) and v != now[k]]
        if bad:
            raise ValueError("이어서 할 수 없습니다: 시뮬레이터 버전이 바뀌었습니다 (" + ", ".join(f"{k} {was[k]} → {now[k]}" for k in bad)
                             + "). 앞뒤 점이 다른 버전으로 섞이므로 새로 실행하세요")

    @staticmethod
    def _differs(old, new):
        """원래 스윕과 다르면 이유, 같으면 None."""
        js = lambda x: json.loads(json.dumps(x))
        spec = js(new.spec)
        bad = [k for k, v in old.spec.items() if spec.get(k) != v]
        if bad:
            return "설정 " + ", ".join(bad)
        if [(p["i"], p["coord"], p["params"]) for p in js(new.points)] != [(p["i"], p["coord"], p["params"]) for p in js(old.points)]:
            return "스윕 점"
        for f in new.dir.rglob("*"):
            if f.is_file() and f.name != "sweep.json":
                g = old.dir / f.relative_to(new.dir)
                if not g.is_file() or f.read_bytes() != g.read_bytes():
                    return f"입력 파일 {f.relative_to(new.dir)}"
        if not old.spec.get("thermal_loop"):          # 열 루프는 반복마다 설정 파일을 바꿔 씀
            body = lambda p: p.read_text().split("\n", 1)[1]        # 첫 줄은 앱 폴더 경로
            for p in new.points:
                g = old.dir / f"p{p['i']:03d}" / "system.cfg"
                if g.is_file() and p.get("ov") is not None:
                    write_cfg(new.dir / "check.cfg", p["ov"], new.base_text)
                    if body(new.dir / "check.cfg") != body(g):
                        return f"점 {p['i']}의 시스템 설정"
        return None


def resume(sid, failed=False, workers=None, check=False):
    with RESUME_LOCK, CHECK_LOCK:
        return Resume(sid, failed, workers, check)


class Past(Sweep):
    """재시작 전 스윕: runs/<id>/state.json 에서 읽기만 함."""
    mtime = None

    def __init__(self, st):
        self.resumed = st.get("resumed")
        self.id, self.axes, self.spec, self.points = st["id"], st["axes"], st["spec"], st["points"]
        self.started, self.finished, self.cancelled = st["started"], st["finished"] or st["started"], st["cancelled"]
        self.dir, self.lock, self.procs, self.basic = RUNS / st["id"], threading.Lock(), {}, not st["axes"]
        for p in self.points:   # 재시작 때 끊긴 점 표시
            if p["status"] in ("queued", "running"):
                p["status"], p["error"] = "cancelled", "서버 재시작으로 중단"

    def cancel(self):
        pass


def load_past():
    for f in sorted(RUNS.glob("*/state.json")):
        try:
            st = json.loads(f.read_text())
            s = Past(st); s.mtime = f.stat().st_mtime
            if not st["finished"]:
                s.finished = max(s.mtime, s.started)     # 앱이 꺼져 끊긴 스윕: 마지막 저장 시각을 끝으로 봄
            SWEEPS.setdefault(st["id"], s)
        except Exception:
            pass


RAW_FILES = ("system.cfg", "cmds.txt", "placement.json", "metrics.json", *counts.COUNT_FILES,
             "summary.json", "run.err", "reference.err", early_stop.NAME, f"{early_stop.TRACE}.hbf.csv", f"{early_stop.TRACE}.hbm.csv")


def _name_unit(label, unit=""):
    m = re.match(r"^(.*?)\s*\(([^)]*)\)\s*$", label.strip())
    if m and not unit:
        parts = [x.strip() for x in m.group(2).split(",")]
        name = m.group(1).strip() + (f" ({', '.join(parts[1:])})" if len(parts) > 1 else "")
        return name, parts[0]
    return label.strip(), unit


def origin_text(st, metrics):
    """Origin 가져오기용 탭 구분 텍스트: 1행 Long Name, 2행 Units, 3행 Comments, 그다음 데이터 (UTF-8 BOM)."""
    names = dict(METRICS)
    axes = [a["param"] for a in st.get("axes", [])]
    ms = [m for m in metrics if m in names]
    cols = [(f"x:{a}", *_name_unit(PARAMS[a]["label"], PARAMS[a]["unit"])) if a in PARAMS else (f"x:{a}", a, "") for a in axes]
    cols += [(m, *_name_unit(names[m])) for m in ms]
    sp = st.get("spec", {}); ran = run_info(st)
    note = " · ".join(str(x) for x in (st.get("id"), ran["device"], str(sp.get("model") or "").replace(".json", ""), sp.get("basic_label") or sp.get("policy"),
                                         sp.get("workload"), sp.get("request_mode"), engine_select.label(sp), export_fields.run_note(ran)) if x)
    rows = ["\t".join(c[1] for c in cols), "\t".join(c[2] for c in cols), "\t".join([note] + [""] * (len(cols) - 1))]
    for p in st.get("points", []):
        m = p.get("metrics") or {}
        if p.get("status") != "done":
            continue
        vals = [(p.get("params") or {}).get(a) for a in axes] + [m.get(k) for k in ms]
        rows.append("\t".join("" if v is None else (f"{v:.10g}" if isinstance(v, float) else str(v)) for v in vals))
    return "\ufeff" + "\r\n".join(rows) + "\r\n"


def raw_points(sid):
    """이 기기에서 돈 스윕의 원본 파일 목록 [(폴더 이름, [파일 경로…])]: _sweep(스윕 공통) + 점마다."""
    run = RUNS / sid
    if not run.is_dir():
        return []
    out = [("_sweep", [run / f for f in ("run-config.json", "requests.json", "sweep.json", "state.json") if (run / f).is_file()])]
    for d in sorted(run.glob("p[0-9][0-9][0-9]")):
        out.append((d.name, [d / f for f in RAW_FILES if (d / f).is_file()] + sorted((d / "out").glob("*/result.json"))))
    return [x for x in out if x[1]]


def raw_dir(st):
    """이 기기에서 돈 스윕의 원본 폴더. 가져온 기록이거나 지워졌으면 None."""
    run = RUNS / st["id"]
    return run if st.get("device") in (None, DEVICE) and run.is_dir() else None


def state_of(q):
    """?id=스윕id[&device=기기]: 이 서버에서 돈 스윕이면 그 상태, 아니면 결과 저장소 기록 (내보내기용)."""
    sid = q.get("id", [""])[0]; dev = q.get("device", [""])[0]
    s = SWEEPS.get(sid)
    if s and (not dev or dev == DEVICE):
        return s.state(), s
    r = store_read(dev or DEVICE, sid) if sid else None
    return (r, None) if r else (None, None)


def server_rule(path, body):
    """서버용(HBFSWEEP_SERVER=1): 막거나 확인이 필요한 요청이면 (답, 코드). 로그인이 없어 누가 눌렀는지는 가릴 수 없음."""
    if path in ADMIN_ONLY:
        return {"error": f"{ADMIN_ONLY[path]} 이 서버의 관리자만 할 수 있습니다"}, 403
    op = body.get("op") if path == "/api/queue/op" else None
    if op == "clear":
        return {"error": "여럿이 쓰는 서버라 대기열을 한꺼번에 비울 수 없습니다. 자기 작업만 하나씩 빼세요"}, 403
    if (path == "/api/cancel" or op in ("remove", "pause")) and body.get("confirm") is not True:
        return {"error": "다른 사람의 작업일 수 있어 확인이 필요합니다", "confirm": True}, 409
    return None


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        if u.path == "/favicon.ico":   # 브라우저 자동 요청: 404 콘솔 오류 방지
            return self._send(200, '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><rect width="16" height="16" rx="3" fill="#2f5fb3"/></svg>', "image/svg+xml")
        if u.path == "/":
            return self._send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        if u.path == "/api/meta":
            models = sorted(p.name for p in (SERVELOOP / "models").glob("*.json"))
            return self._json({"params": PARAMS, "metrics": METRICS, "models": models,
                               "model_ids": {m: model_id(m) for m in models}, "moe": {m: is_moe(m) for m in models},
                               "policies": POLICIES, "request_modes": REQUEST_MODES, "device": DEVICE, "app_version": APP_VERSION, "server": SERVER_MODE, "workloads": WORKLOADS, "paper_gpu": PAPER_GPU,
                               "basic_modes": BASIC_MODES, "basic_sweep": list(BASIC_SWEEP), "engine_scenarios": ENGINE_SCENARIOS, "reference_ok": REFERENCE.exists(), "page_counts_ok": COUNT_SIM.exists() and COUNT_REF.exists(), "sim_costs": SIM_COSTS, "kv_margin": KV_MARGIN,
                               "hbfsim_choices": engine_select.choices(OLD_TOOLS), "serveloop_choices": engine_select.serveloop_choices(SERVELOOP), "engine_dates": engine_dates.DATES, "base_cfg": str(BASE_CFG), "simulator": str(SIMULATOR), "cpus": os.cpu_count(),
                               "workers": ARGS.workers, "sweeps": sorted(SWEEPS, reverse=True)})
        if u.path == "/api/queue":
            return self._json(queue_view())
        if u.path == "/api/cpu":                   # 화면 위쪽 표시용. 물어볼 때만 잼
            return self._json(cpu_load.view())
        if u.path == "/api/update":
            return self._json(UPD.view())
        if u.path == "/api/sweep":
            s = SWEEPS.get(q.get("id", [""])[0])
            return self._json({**live_state(s), "elapsed": round(active_s(vars(s)), 1), "resume": resumable(s), "est": getattr(s, "est", None)}) if s else self._json({"error": "없음"}, 404)
        if u.path == "/api/plot.svg":
            st, s = state_of(q); mk = q.get("metric", ["tpot_ms"])[0]
            ml = dict(METRICS).get(mk)
            if not st or not ml or not st.get("axes"):
                return self._json({"error": "스윕 id/결과값 확인 (기본 실행은 그래프 없음)"}, 400)
            svg = plot.render(st, mk, ml.strip(" └"), PARAMS)
            if s:
                try:
                    (s.dir / f"plot_{mk}.svg").write_text(svg)
                except OSError:
                    pass
            return self._send(200, svg, "image/svg+xml; charset=utf-8")
        if u.path == "/api/plot_grid.svg":
            # 0.6.3: 고른 결과값 그래프들을 화면 배치(cols)대로 한 장에
            st, _ = state_of(q); md = dict(METRICS)
            mks = [m for m in q.get("metrics", [""])[0].split(",") if m in md]
            if not st or not st.get("axes") or not mks:
                return self._json({"error": "스윕 id/결과값 확인 (기본 실행은 그래프 없음)"}, 400)
            try:
                cols = int(q.get("cols", ["2"])[0])
            except ValueError:
                cols = 2
            svg = plot.render_grid([plot.render(st, m, md[m].strip(" └"), PARAMS) for m in mks], cols,
                                   title=f'{series_name({**st, "device": q.get("device", [DEVICE])[0] or DEVICE})} · {st.get("id", "")}')
            return self._send(200, svg, "image/svg+xml; charset=utf-8")
        if u.path == "/api/export/settings":
            return self._json({"dir": str(export.current_dir()), "default": str(export.default_dir()), "home": str(Path.home()), "device": DEVICE})
        if u.path == "/api/plot_overlay.svg":
            # recs = "기기:스윕id,기기:스윕id", names = JSON 목록(선택), metric
            mk = q.get("metric", ["tpot_decode_ms"])[0]; ml = dict(METRICS).get(mk)
            refs = [r.split(":", 1) for r in q.get("recs", [""])[0].split(",") if ":" in r]
            try:
                names = json.loads(q.get("names", ["[]"])[0]) or []
            except ValueError:
                names = []
            series = []
            for i, (dev, sid) in enumerate(refs):
                r = store_read(dev, sid)
                if not r:
                    return self._json({"error": f"기록 없음: {dev}:{sid}"}, 404)
                series.append((names[i] if i < len(names) and names[i] else series_name(r), r))
            if not ml:
                return self._json({"error": "알 수 없는 결과값"}, 400)
            try:
                svg = plot.render_overlay(series, mk, ml.strip(" └"), PARAMS)
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            return self._send(200, svg, "image/svg+xml; charset=utf-8")
        if u.path == "/api/store":
            return self._json({"device": DEVICE, "machine": machine_info(), "records": store_list()})
        if u.path == "/api/shared":
            return self._json(SHARED.view())
        if u.path == "/api/shared/save":           # 0.8.12: 저장 방식과 저장 상태 (저장소에 접속하지 않음)
            return self._json(SAVER.view())
        if u.path == "/api/shared/folder":
            rows = shared_rows(q.get("name", [""])[0])
            return self._json({"records": rows}) if rows is not None else self._json({"error": "공유 저장소에 없는 폴더입니다"}, 404)
        if u.path == "/api/store/record":
            r = store_read(q.get("device", [""])[0], q.get("id", [""])[0])
            s = SWEEPS.get(r["id"]) if r and r["device"] == DEVICE and not q["device"][0].startswith("@") else None
            if s and s.finished:                       # 이 기기에서 멈춘 스윕: 이어서 하기 정보
                r["resume"] = resumable(s)
                if not r["final"]:
                    r["stopped"], r["points"] = True, s.state()["points"]
            return self._json(r) if r else self._json({"error": "없음"}, 404)
        if u.path == "/api/store/export":
            dev = q.get("device", [None])[0]
            recs = [json.loads(f.read_text()) for f in sorted(STORE.glob(f"{dev or '*'}/*.json"))]
            body = json.dumps({"schema": "hbfsweep.store_export/1", "exported_by": DEVICE, "exported_at": time.time(),
                               "records": recs}, ensure_ascii=False)
            return self._send(200, body, "application/json; charset=utf-8",
                              {"Content-Disposition": f'attachment; filename="hbfsweep_store_{dev or "all"}_{DEVICE}_{time.strftime("%Y%m%d-%H%M")}.json"'})
        if u.path == "/api/origin.txt":
            st, _ = state_of(q)
            if not st:
                return self._json({"error": "없음"}, 404)
            ms = [m for m in q.get("metrics", [""])[0].split(",") if m]
            return self._send(200, origin_text(st, ms), "text/plain; charset=utf-8",
                              {"Content-Disposition": f'attachment; filename="hbfsweep_{st["id"]}_origin.txt"'})
        if u.path == "/api/raw.zip":
            st, _ = state_of(q)
            pts = raw_points(st["id"]) if st else []
            if not pts:
                return self._json({"error": "원본 파일은 스윕을 돌린 기기에만 있음 (가져온 기록은 원본 없음)"}, 404)
            return self._send(200, export.raw_zip(pts, st["id"], run_info(st)), "application/zip",
                              {"Content-Disposition": f'attachment; filename="hbfsweep_{st["id"]}_raw.zip"'})
        if u.path == "/api/counts.zip":            # 0.7.11: 읽기·쓰기·지우기 횟수 파일만 (p 없으면 모든 점)
            st, _ = state_of(q); p = q.get("p", [""])[0]
            if p and not re.fullmatch(r"p\d{3}", p):
                return self._json({"error": "점 이름이 잘못됨"}, 400)
            pts = [(n, [f for f in fs if f.name in counts.COUNT_FILES]) for n, fs in (raw_points(st["id"]) if st else []) if not p or n == p]
            pts = [x for x in pts if x[1]]
            if not pts:
                return self._json({"error": "횟수 파일 없음 ('횟수 기록'을 켜고 이 기기에서 돈 스윕만)"}, 404)
            return self._send(200, export.raw_zip(pts, st["id"], run_info(st)), "application/zip",
                              {"Content-Disposition": f'attachment; filename="hbfsweep_{st["id"]}{"_" + p if p else ""}_counts.zip"'})
        if u.path in ("/api/lifetime", "/api/lifetime.csv"):   # 0.8.23: 신뢰성 모델 (끝난 결과에서 물어볼 때만 계산, 저장하지 않음)
            st, _ = state_of(q)
            if not st:
                return self._json({"error": "없음"}, 404)
            try:
                rows = lifetime.sweep(raw_dir(st), st, lifetime.options({k: v[0] for k, v in q.items()}))
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            if u.path == "/api/lifetime":
                return self._json({"rows": rows})
            text = "\ufeff" + lifetime.to_csv(rows, [a["param"] for a in st.get("axes") or []], export_fields.run_csv(run_info(st)), st["id"])
            return self._send(200, text, "text/csv; charset=utf-8", {"Content-Disposition": f'attachment; filename="hbfsweep_{st["id"]}_lifetime.csv"'})
        if u.path == "/api/pointfile":
            st, _ = state_of(q)
            f = q.get("f", [""])[0]; p = q.get("p", [""])[0]
            if not st or f not in RAW_FILES or not re.fullmatch(r"p\d{3}", p):
                return self._json({"error": "없음"}, 404)
            path = RUNS / st["id"] / p / f
            if not path.is_file():
                return self._json({"error": "파일 없음 (이 기기에서 돈 스윕만)"}, 404)
            ctype = "text/csv; charset=utf-8" if f.endswith(".csv") else "text/plain; charset=utf-8"
            return self._send(200, path.read_bytes(), ctype, {"Content-Disposition": f'attachment; filename="{st["id"]}_{p}_{f}"'})
        if u.path == "/api/export/fields":         # JSON 내보내기에 붙일 분석용 값
            st, _ = state_of(q)
            return self._json({"run": run_info(st), "points": export_fields.for_json(st, raw_dir(st))}) if st else self._json({"error": "없음"}, 404)
        if u.path == "/api/export/run":            # 돌린 기기·걸린 시간·버전만 (그래프만 받을 때)
            st, _ = state_of(q)
            return self._json(run_info(st)) if st else self._json({"error": "없음"}, 404)
        if u.path == "/api/csv":
            st, _ = state_of(q)
            if not st:
                return self._json({"error": "없음"}, 404)
            return self._send(200, csv_text(st["points"], csv_more(st, raw_dir(st))), "text/csv; charset=utf-8", {"Content-Disposition": f'attachment; filename="hbfsweep_{st["id"]}.csv"'})
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        # 다른 웹사이트가 몰래 부르지 못하게: 이 화면만 보내는 머리글을 확인. 대기열·업데이트·공유 저장소는 언제나,
        # 나머지(실행·중단·가져오기·내보내기)는 브라우저에서 온 요청이면 확인 (0.8.13. 머리글 없이 쓰던 스크립트는 그대로 됨)
        listed = self.path.startswith(("/api/queue/", "/api/update/", "/api/resume", "/api/shared/"))
        if self.headers.get("X-HBFSweep") != "1" and (listed or self.headers.get("Origin") or self.headers.get("Sec-Fetch-Site")):
            return self._json({"error": "허용되지 않은 요청 (화면을 새로 고친 뒤 다시 해 보세요)"}, 403)
        if SERVER_MODE:
            no = server_rule(self.path, body)
            if no:
                return self._json(*no)
        if listed:
            try:
                if self.path == "/api/queue/add":
                    return self._json(QUEUE.add(body))
                if self.path == "/api/queue/op":
                    QUEUE.op(body.get("op"), body.get("qid")); return self._json(queue_view())
                if self.path == "/api/resume":
                    if UPD.st["applying"]:
                        return self._json({"error": "업데이트를 적용하는 중: 다시 시작된 뒤 누르세요"}, 409)
                    if any(x["spec"].get("resume") == body.get("id") for x in list(QUEUE.items)):
                        raise ValueError("이미 대기열에 있는 작업입니다")
                    if body.get("queue") or SERVER_MODE:
                        return self._json(QUEUE.add({"resume": body.get("id"), "failed": bool(body.get("failed"))}))
                    s = resume(body.get("id"), bool(body.get("failed")), body.get("workers"))
                    return self._json({"id": s.id, "points": s.todo})
                if self.path == "/api/shared/refresh":     # 0.8.11
                    SHARED.refresh(); return self._json(SHARED.view())
                if self.path == "/api/shared/repo":
                    SHARED.set_repo(body.get("repo")); return self._json(SHARED.view())
                if self.path == "/api/shared/save":
                    if SAVER.mode()[0] == "off":
                        raise ValueError("공유 저장소에 저장하기가 꺼져 있습니다")
                    dev, sid = str(body.get("device") or DEVICE), str(body.get("id") or "")
                    if dev.startswith("@") or not (store_read(dev, sid) or {}).get("final"):
                        raise ValueError("이 컴퓨터에서 끝난 결과만 저장할 수 있습니다")
                    share = share_save.clean_share(body)
                    if not share:
                        raise ValueError("이름을 넣으세요 (누가 돌린 결과인지 구분하는 데 씁니다)")
                    SAVER.add(dev, sid, share); return self._json(SAVER.view())
                if self.path == "/api/shared/save/mode":
                    SAVER.set_mode(body.get("mode")); return self._json(SAVER.view())
                if self.path == "/api/shared/save/retry":
                    SAVER.retry(); return self._json(SAVER.view())
                if self.path == "/api/shared/key":
                    SHARED.make_key(); return self._json(SAVER.view())
                if self.path == "/api/shared/login":
                    SHARED.cancel_login() if body.get("cancel") else SHARED.start_login(); return self._json(SHARED.view())
                if self.path == "/api/update/check":
                    threading.Thread(target=UPD.check, args=(bool(body.get("interactive")),), daemon=True).start()
                    return self._json({"ok": True})
                if self.path == "/api/update/apply":
                    UPD.apply(); return self._json({"ok": True})
            except (ValueError, OSError) as e:
                return self._json({"error": str(e)[:500]}, 400)
            return self._json({"error": "not found"}, 404)
        if self.path == "/api/start":
            if UPD.st["applying"]:
                return self._json({"error": "업데이트를 적용하는 중: 다시 시작된 뒤 실행하세요"}, 409)
            try:
                if SERVER_MODE:                            # 여러 스윕이 겹쳐 돌지 않게 언제나 차례대로
                    return self._json({**QUEUE.add(body), "queued": True})
                w = max(1, min(int(body.get("workers", ARGS.workers)), ARGS.max_workers))
                s = Sweep(body, w)
            except (ValueError, KeyError) as e:
                return self._json({"error": str(e)}, 400)
            SWEEPS[s.id] = s
            return self._json({"id": s.id})
        if self.path == "/api/estimate":          # 0.8.7: 실행 전 예상 시간
            try:
                return self._json(estimate_preview(body))
            except Exception as e:  # noqa: BLE001
                return self._json({"error": str(e)[:300]})
        if self.path == "/api/check":
            try:
                return self._json(check_memory(body))
            except Exception as e:  # noqa
                return self._json({"level": "skip", "msg": "점검 실패: " + str(e)[:300]})
        if self.path == "/api/store/import":
            try:
                return self._json(store_import(body))
            except Exception as e:  # noqa
                return self._json({"error": str(e)}, 400)
        if self.path == "/api/export/settings":
            try:
                return self._json({"dir": str(export.save_settings(body.get("dir")))})
            except (ValueError, OSError) as e:
                return self._json({"error": str(e)}, 400)
        if self.path == "/api/pdf":   # 브라우저로 받기: 그린 JPEG → PDF
            try:
                if "jpeg_b64" not in body:
                    raise ValueError("jpeg_b64 없음")
                return self._send(200, export.decode(body), "application/pdf")
            except (ValueError, TypeError) as e:
                return self._json({"error": str(e)}, 400)
        if self.path == "/api/export_raw":
            try:
                st, _ = state_of({"id": [body.get("id", "")], "device": [body.get("device", "")]})
                pts = raw_points(st["id"]) if st else []
                if not pts:
                    raise ValueError("원본 파일은 스윕을 돌린 기기에만 있음 (가져온 기록은 원본 없음)")
                return self._json(export.write_raw(body, pts, st["id"], run_info(st)))
            except (ValueError, OSError, TypeError) as e:
                return self._json({"error": str(e)[:400]}, 400)
        if self.path == "/api/export_zip":        # 여러 결과를 zip 하나로 (브라우저로 받기)
            try:
                f, size, miss = export.bundle(body.get("items") or [], lambda i, d: raw_points(i) if re.fullmatch(r"[\w-]+", i) else [], run_info_of)
            except (ValueError, OSError, TypeError, KeyError) as e:
                return self._json({"error": str(e)[:400]}, 400)
            with f:
                self.send_response(200); self.send_header("Content-Type", "application/zip"); self.send_header("Content-Length", str(size))
                self.send_header("X-Missing", str(miss)); self.end_headers(); shutil.copyfileobj(f, self.wfile, 1 << 20)
            return
        if self.path == "/api/export":
            try:
                return self._json(export.write(body, run_info_of))
            except (ValueError, OSError, TypeError) as e:
                return self._json({"error": str(e)[:400]}, 400)
        if self.path == "/api/cancel":
            s = SWEEPS.get(body.get("id"))
            if s:
                s.cancel()
            return self._json({"ok": bool(s)})
        self._json({"error": "not found"}, 404)


# ---- 실행 전 메모리 점검: 선택한 설정에서 KV가 HBM에 들어가는지 ----------------------------
CHECK_CACHE = {}


def _place_numbers(model, ov, base_text, policy, kv_tokens, sim=SIMULATOR):
    """paper_place.py로 HBM 가용·가중치·KV 수치를 얻는다 (설정 해시로 캐시)."""
    key = hashlib.sha256(json.dumps([model, ov, base_text, policy, kv_tokens, str(sim)], sort_keys=True).encode()).hexdigest()
    if key in CHECK_CACHE:
        return CHECK_CACHE[key]
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        write_cfg(Path(td) / "system.cfg", ov, base_text)
        r = subprocess.run([sys.executable, str(HERE / "paper_place.py"), "--model", str(SERVELOOP / "models" / model),
                            "--system", str(Path(td) / "system.cfg"), "--simulator", str(sim), "--policy", policy,
                            "--kv-budget-tokens", str(kv_tokens), "--margin", "1", "--out", str(Path(td) / "p.json")],
                           cwd=str(SERVELOOP), env={**os.environ, "PYTHONPATH": str(SERVELOOP)}, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise ValueError("배치 계산 실패: " + (r.stderr.strip().splitlines() or ["?"])[-1][:300])
    out = json.loads(r.stdout.strip().splitlines()[-1])
    CHECK_CACHE[key] = out
    return out


def check_memory(body):
    """화면 경고용. level: danger(HBM 넘침) / info(전부 HBM에 들어감 → HBF 스윕 평평) / ok / skip."""
    spec = json.loads(json.dumps(body))
    kind = spec.get("request_mode") or "snapshot"
    model = spec.get("model")
    if not model:
        return {"level": "skip"}
    if kind == "engine":
        return {"level": "skip", "msg": "엔진 단독: 데이터 위치는 시나리오가 정함 (HBM 넘침 없음)"}
    tmpl = []
    stack = engine_select.clean(spec); sim = engine_select.tools(OLD_TOOLS, spec).sim
    if spec.get("mode") == "basic":
        bm = next((b for b in BASIC_MODES if b["id"] == spec.get("basic_mode")), None)
        if not bm:
            return {"level": "skip"}
        policy = bm["policy"]
        base_text = (SERVELOOP / "configs/systems" / bm["system"]).read_text()
        ov = basic_overrides(bm, base_text, stack)
        tmpl.append(({k: str(v) for k, v in ov.items()}, base_text, ""))
    else:
        policy = spec.get("policy") or "kv-first"
        base_text = BASE_CFG.read_text(); base_kv = cfg_kv(base_text); l2p = overlay_kv([L2P])
        fixed = {k: float((spec.get("fixed") or {}).get(k, v)) for k, v in {**{k: v["default"] for k, v in PARAMS.items()}, **engine_select.defaults(stack)}.items()}
        axes = []
        for a in spec.get("axes") or []:
            if a and a.get("param") in PARAMS:
                try:
                    vs = axis_values(a)
                except Exception:  # noqa
                    continue
                axes.append((a["param"], sorted({vs[0], vs[-1]})))
        for combo in itertools.product(*[v for _, v in axes]) if axes else [()]:
            p = dict(fixed)
            for (k, _), v in zip(axes, combo):
                p[k] = v
            try:
                ov, _ = build_overrides(p, base_kv, stack)
            except ValueError:
                continue
            tmpl.append(({**l2p, **ov}, base_text, ", ".join(f"{PARAMS[k]['label']} {v:g}" for (k, _), v in zip(axes, combo))))
    if policy in globals().get("KV_IN_HBF_POLICIES", ()):
        return {"level": "skip", "msg": "연구 배치: KV를 HBF에 둠 (HBM 넘침 없음)"}
    if kind in ("snapshot", "full"):
        w = WORKLOADS.get(spec.get("workload") or "balanced")
        if not w:
            return {"level": "skip"}
        kv_tokens, who = PAPER_BATCH * (w["prompt"] + w["output"] // 2), "동시 32 시퀀스 KV(정상 상태 평균 문맥)"
    else:
        rq = spec.get("requests") or {}
        try:
            kv_tokens = int(rq["count"]) * (int(float(rq["prompt"])) + int(float(rq["output"])))
        except (KeyError, ValueError):
            return {"level": "skip"}
        who = "전체 요청 KV"
    worst = None
    for ov, base_text, label in tmpl:
        n = _place_numbers(model, ov, base_text, "kv-first", kv_tokens, sim)
        kv = kv_tokens * n["kv_bytes_per_token"]
        r = {"kv": kv, "usable": n["hbm_usable"], "weights": n["weights_total"], "label": label}
        if worst is None or kv - r["usable"] > worst["kv"] - worst["usable"]:
            worst = r
    if worst is None:
        return {"level": "skip"}
    g = lambda b: f"{b / GiB:.1f} GiB"
    at = f" ({worst['label']})" if worst["label"] else ""
    if worst["kv"] > worst["usable"]:
        what = {"snapshot": "스냅샷은 선점 때문에 실패합니다", "full": "전체 구동은 선점·재계산이 생기고 KV→HBF는 상류 오류로 실패할 수 있습니다",
                "simple": "선점·재계산이 생깁니다"}.get(kind, "")
        return {"level": "danger", "msg": f"HBM 넘침{at}: {who} {g(worst['kv'])} > HBM 가용 {g(worst['usable'])}. {what}. "
                                          "논문은 넘친 KV를 HBF에 두지만 ServeLoop 원본은 못 함 → HBM 큰 구성, 작은 모델, 엔진 단독, 연구판.",
                "kv_gib": worst["kv"] / GiB, "hbm_usable_gib": worst["usable"] / GiB}
    if worst["kv"] + worst["weights"] <= worst["usable"]:
        return {"level": "info", "msg": f"가중치 {g(worst['weights'])} + KV {g(worst['kv'])}가 HBM 가용 {g(worst['usable'])}에 다 들어감{at}: "
                                        "HBF를 안 읽어 tR·tPROG·HBF 에너지 스윕은 평평하게 나옵니다.",
                "kv_gib": worst["kv"] / GiB, "hbm_usable_gib": worst["usable"] / GiB}
    return {"level": "ok", "msg": f"KV {g(worst['kv'])} ≤ HBM 가용 {g(worst['usable'])}, 가중치 중 약 {g(worst['kv'] + worst['weights'] - worst['usable'])}는 HBF에서 읽음{at}.",
            "kv_gib": worst["kv"] / GiB, "hbm_usable_gib": worst["usable"] / GiB}


def main():
    global ARGS
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8781)
    ap.add_argument("--workers", type=int, default=max(1, min(4, (os.cpu_count() or 2) // 2)))
    ap.add_argument("--max-workers", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--device", default=os.environ.get("HBFSWEEP_DEVICE") or socket.gethostname().split(".")[0],
                    help="결과 저장소에 남길 기기 이름 (예: lab-mac, laptop, win-desktop)")
    ARGS = ap.parse_args()
    global DEVICE
    DEVICE = re.sub(r"[^A-Za-z0-9._-]", "_", ARGS.device)
    for p, what in ((SERVELOOP, "ServeLoop"), (SIMULATOR, "HBFSim 실행 파일"), (BASE_CFG, "기본 시스템 cfg")):
        if not p.exists():
            sys.exit(f"{what} 없음: {p}  (HBFSWEEP_SERVELOOP / HBFSWEEP_SIMULATOR / HBFSWEEP_BASE_CFG 로 지정)")
    RUNS.mkdir(exist_ok=True); STORE.mkdir(parents=True, exist_ok=True)
    load_past()
    if WINDOWS:                                     # 앱 폴더 경로에 한글이 있어도 엔진이 파일을 쓰게 함 (win_utf8.py)
        import win_utf8
        for n, r in win_utf8.ensure([*OLD_TOOLS[:4], *[p for v in (engine_select.NEW, *engine_select.MODS) for p in dict.fromkeys(engine_select.tools(OLD_TOOLS, {"hbfsim": v})[:4]) if p.exists()]]):
            print(f"한글 경로 처리 {n}: {r}")
    print(f"hbfsweep {APP_VERSION}: http://{ARGS.host}:{ARGS.port}  device={DEVICE}  workers={ARGS.workers}  store={STORE}")
    import socket as _sock
    with _sock.socket() as _s:                      # 0.7.2: 같은 포트에 다른 서버가 있으면(주소만 달라 둘 다 뜨는 경우 포함) 멈춤
        _s.settimeout(1)
        if _s.connect_ex(("127.0.0.1", ARGS.port)) == 0:
            sys.exit(f"포트 {ARGS.port}을(를) 이미 다른 프로그램(또는 다른 HBFSweep)이 쓰고 있습니다. 다른 포트로: ./start.sh \"\" 8795")
    global QUEUE, UPD, SERVER
    UPD = updater.Updater(APP_NAME, APP_VERSION, busy=lambda: bool(running_sweeps()) or bool(QUEUE.starting),
                          before_restart=lambda: QUEUE.hold("update"), restart=request_restart)
    QUEUE = jobqueue.JobQueue(HERE / "queue.json", queue_check, queue_launch,
                              busy=lambda: bool(running_sweeps()) or UPD.st["applying"] or UPD.st["restart_needed"])
    SERVER = ThreadingHTTPServer((ARGS.host, ARGS.port), H)
    QUEUE.start(); UPD.start(); SAVER.retry()          # 앱을 끄기 전에 올리지 못한 것
    threading.Thread(target=record_runtimes, daemon=True).start()      # 앱이 꺼져 기록하지 못한 스윕을 켤 때 합침
    SERVER.serve_forever()
    SERVER.server_close()
    if RESTART:
        print("업데이트 적용: 앱을 다시 시작합니다", flush=True)
        if WINDOWS:
            sys.exit(75)                    # start.ps1이 이 코드를 보고 다시 띄움
        sys.stdout.flush(); sys.stderr.flush()
        os.execv(sys.executable, [sys.executable] + sys.argv)


if __name__ == "__main__":
    main()
