"""내보내기에 붙이는 HBF 읽기 평균 대역폭과 상한 (0.8.20). 저장된 값에서 계산만 하고 시뮬레이션 결과는 바꾸지 않는다.

모두 스택 하나, 사용자 데이터(OOB 제외) 기준, GB/s = 1e9 B/s.
- 평균 = HBF 페이지 읽기 수 × 페이지 크기 ÷ 실행 시간 ÷ HBF 스택 수. GPU만 계산하는 시간도 들어 있어 순간 최대값이 아니다.
- 읽기 수 = 엔진이 센 값. 일부 반복만 정밀 계산한 전체 구동은 건너뛴 반복의 읽기를 추정해 더한다 (sampled.py).
- 상한 = 그 자원 하나만 있을 때 계속 낼 수 있는 값. 식은 HBFSim 1d0d196의 src/host/hbf_bandwidth_limits.cpp와 같다.
  발열 상한은 읽기만 할 때의 정상 상태 값이다. 쓰기가 섞이면 실제로는 더 낮고, 뜨거워지기 전의 짧은 실행은 이 값을 넘을 수 있다.
공식판과 연구판이 같은 파일을 쓴다.
"""
COLUMNS = ("hbf_read_bw_gbs_per_stack", "hbf_bw_page_reads", "hbf_bw_limit_nand_gbs", "hbf_bw_limit_link_gbs", "hbf_bw_limit_thermal_gbs",
           "hbf_bw_limit_gbs", "hbf_bw_limit_by", "hbf_bw_util_pct")
GRADE_GBS = {1: 48, 2: 96, 3: 192}      # 속도 등급 → 채널당 사용자 데이터 GB/s
COMMAND_BYTES = 64                      # 페이지마다 TSV로 함께 가는 명령
# cfg에 없을 때 엔진이 쓰는 값 (2f76b46과 1d0d196이 같음)
DEFAULTS = {"hbf-thermal-throttle-power-w": 0.0, "hbf-thermal-neighbor-heat-c": 0.0, "hbf-thermal-minimum-light-budget-w": 0.5}


def limits(kv):
    """system.cfg 값 → {"nand", "link", "thermal"} GB/s. 온도 계산을 껐으면 thermal은 None."""
    g = lambda k: float(kv[k] if k in kv else DEFAULTS[k])
    page, ch = g("hbf-page-size"), g("hbf-channels")
    wire, slices = page + g("hbf-oob-bytes"), ch * g("hbf-dies-per-channel")
    lane, buf = wire / g("hbf-media-lane-bw"), wire / g("hbf-page-buffer-bw")
    out = {"nand": slices * g("hbf-planes-per-die") * page
                   / max(g("hbf-read-ns"), lane / g("hbf-media-lanes-per-plane"), buf / g("hbf-page-buffer-banks-per-plane")),
           "link": min(ch * g("hbf-channel-bw") * page / wire, slices * g("hbf-ecc-decode-raw-bw") * page / wire,
                       g("hbf-tsv-bw") * page / (wire + COMMAND_BYTES), ch * GRADE_GBS[int(g("hbf-speed-grade"))]),
           "thermal": None}
    if kv["hbf-thermal-enable"] == "true":
        w = g("hbf-thermal-throttle-power-w")
        if w <= 0:
            w = max((g("hbf-thermal-throttle-c") - g("hbf-thermal-ambient-c") - g("hbf-thermal-neighbor-heat-c")) / g("hbf-thermal-resistance-c-per-w")
                    - g("hbf-thermal-static-power-w"), g("hbf-thermal-minimum-light-budget-w"))
        pj = g("hbf-thermal-read-energy-pj-per-bit")
        out["thermal"] = w / (pj * 8e-3) if pj > 0 else None
    return out


def read_limits(path):
    kv = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        t = line.strip()
        if t and not t.startswith("#") and "=" in t:
            k, v = t.split("=", 1); kv[k.strip()] = v.strip()
    try:
        return limits(kv)
    except (KeyError, ValueError, ZeroDivisionError):       # 필요한 값이 없는 cfg
        return None


def fields(spec, p, miss, lim):
    """점 하나의 열 값. miss = 장치 합계에 빠진 페이지 읽기 수(전부 계산했거나 모르면 None), lim = limits() 또는 None. 모르는 값은 None."""
    out = dict.fromkeys(COLUMNS); m, a = p.get("metrics") or {}, p.get("actual") or {}
    reads, stacks = m.get("hbf_page_reads"), a.get("hbf_stacks")
    if p.get("status") != "done" or reads is None or not stacks:      # HBF를 쓰지 않은 점 포함
        return out
    est, sec = m.get("hbf_page_reads_est"), m.get("duration_s")
    if est is None and miss is None and spec.get("request_mode") == "full" and 0 < float(spec.get("sample_rate") or 0) < 1:
        sec = None                                                    # 0.8.20 전에 돌렸고 원본도 없어 건너뛴 반복의 읽기를 모름
    reads = est if est is not None else reads + (miss or 0)
    if sec and a.get("hbf_total_pages"):
        page = a["hbf_capacity_gib_actual"] * 2**30 / a["hbf_total_pages"]
        out.update(hbf_read_bw_gbs_per_stack=reads * page / sec / stacks / 1e9, hbf_bw_page_reads=reads)
    if lim:
        by = min((k for k in lim if lim[k] is not None), key=lim.get)
        out.update({f"hbf_bw_limit_{k}_gbs": v for k, v in lim.items()}, hbf_bw_limit_gbs=lim[by], hbf_bw_limit_by=by)
        if out["hbf_read_bw_gbs_per_stack"] is not None:
            out["hbf_bw_util_pct"] = out["hbf_read_bw_gbs_per_stack"] / lim[by] * 100
    return out
