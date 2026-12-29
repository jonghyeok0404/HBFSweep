"""분석용 내보내기 필드: 이미 저장된 원본(system.cfg, requests.json, result.json, summary.json)에서 값을 읽기만 한다.

- CSV: 기존 열 뒤에, 아직 없는 열만 붙인다. JSON: 점마다 "analysis"(기존 JSON에 없던 값)와 "batch_stats"를 붙인다.
- 원본이나 통계 객체가 없으면 None (JSON null, CSV 빈칸). 0으로 채우지 않는다.
- 배치 배열이 엑셀 한 칸(32,767자)보다 길면 CSV의 batch_stats는 비우고, 전체 배열은 JSON에만 둔다. 합계 열은 항상 낸다.
공식판과 연구판이 같은 파일을 쓴다.
"""
import json, threading
from pathlib import Path

import hbf_bandwidth, sampled
from engine_dates import date, dated

CELL_MAX = 32767

# system.cfg 키 (내보내는 이름은 -를 _로)
CFG = ("hbf-page-size", "hbf-channel-bw", "hbf-ecc-decode-raw-bw", "hbf-ecc-encode-raw-bw",
       "hbm-thermal-read-energy-pj-per-bit", "hbm-thermal-write-energy-pj-per-bit",
       "hbf-thermal-throttle-c", "hbf-thermal-release-c", "hbf-thermal-severe-c", "hbf-thermal-shutdown-c", "hbf-thermal-throttle-power-w",
       "hbm-thermal-refresh-double-c", "hbm-thermal-limit-c",
       "hbf-thermal-enable", "hbf-thermal-ambient-c", "hbf-thermal-resistance-c-per-w", "hbf-thermal-capacitance-j-per-c", "hbf-thermal-static-power-w",
       "hbm-thermal-enable", "hbm-thermal-ambient-c", "hbm-thermal-resistance-c-per-w", "hbm-thermal-capacitance-j-per-c", "hbm-thermal-static-power-w")
SUMMARY = ("output_tokens", "preemptions", "requests", "mean_tpot_ns", "timing_model")      # result.json serveloop.summary
# (장치, 원본 키). 이름은 장치_키. STATE는 ServeLoop에서만 state 아래에 있다
STATS = (("hbm", "read_bytes"), ("hbm", "write_bytes"), ("hbm", "thermal_above_limit_span_ns"), ("hbm", "thermal_above_refresh_span_ns"),
         ("hbf", "write_buffer_slot_wait_ops"), ("hbf", "write_buffer_flushes"),
         ("hbf", "thermal_throttle_engagements"), ("hbf", "thermal_throttled_media_ops"), ("hbf", "thermal_severe_engagements"),
         ("hbf", "thermal_peak_temperature_c"), ("hbm", "thermal_peak_temperature_c"),
         ("hbf", "thermal_throttled_span_ns"), ("hbf", "thermal_throttle_wait_work_ns"), ("hbf", "thermal_pacing_busy_ns"),
         ("hbf", "thermal_severe_halted_media_ops"), ("hbf", "thermal_severe_span_ns"), ("hbf", "thermal_severe_wait_work_ns"),
         ("hbf", "thermal_media_energy_j"), ("hbm", "thermal_energy_j"), ("hbm", "thermal_imported_energy_j"),
         ("hbf", "thermal_final_temperature_c"), ("hbm", "thermal_final_temperature_c"))
STATE = {"thermal_peak_temperature_c", "thermal_final_temperature_c"}
REQUESTS = ("seed", "prompt_lognormal_sigma", "output_lognormal_sigma", "first_arrival_policy")
METRICS = ("tpot_ms", "tpot_decode_ms", "throughput_tok_s", "duration_s", "hbf_page_reads", "hbf_page_programs", "hbf_block_erases",
           "hbf_energy_j", "hbm_energy_j", "static_power_w", "energy_per_token_mj", "ttft_ms", "tpot_p95_ms", "step_drain_ms", "sanity",
           "hbm_dyn_power_w", "hbf_dyn_power_w", "total_power_w", "decode_steps", "hbf_accesses", "hbm_accesses", "hbm_accesses_ftl_map",
           "waf", "ttft_p95_ms")
TOTALS = ("batch_max", "steps", "compute_s", "prefill_s", "mixed_s", "decode_s")
SPEC = ("sweep_id", "model", "request_mode", "counts", "sim_cost", "policy", "kv_cold", "peak_tflops", "efficiency",
        "request_count", "prompt_tokens", "output_tokens_per_request", "arrival_rate_req_s", "scenario", "workload", "engine_batch", "engine_steps")
RAW = (*(k.replace("-", "_") for k in CFG), *("summary_requests" if k == "requests" else k for k in SUMMARY),
       "kv_swap_out_bytes", "trace_digest", "scenario_name", *(f"{d}_{k}" for d, k in STATS), *REQUESTS)


# ---- 돌린 기기·걸린 시간·버전 (스윕마다 하나). st = 결과 저장소 기록 ----
def run_fields(st):
    """기록과 같은 이름으로. 컴퓨터의 네트워크 이름(hostname)은 뺌. 기록에 없는 값은 None. *_date는 FlashLab이 그 커밋을 올린 날짜 (engine_dates)."""
    m, e = st.get("machine") or {}, st.get("engines") or {}
    return {"device": st.get("device"), "machine": {k: m.get(k) for k in ("cpu", "cpus", "memory_gb", "os")},
            "wall_s": st.get("wall_s"), "workers": st.get("workers"), "engines": {**{k: e.get(k) for k in ("app", "hbfsim", "serveloop")}, **{f"{k}_date": date(e.get(k)) for k in ("hbfsim", "serveloop")}}}


def run_csv(r):
    """CSV 열 → 값. 새 엔진을 고른 스윕의 hbfsim 열과 겹치지 않게 _version을 붙임."""
    e = r["engines"]
    return {"device": r["device"], "cpu": r["machine"]["cpu"], "sweep_wall_s": r["wall_s"], **{f"{k}_version": e[k] for k in ("app", "hbfsim", "serveloop")},
            **{k: e[k] for k in ("hbfsim_date", "serveloop_date")}}


def run_note(r):
    """한 줄 설명 (기기 이름은 따로 적으므로 뺌)."""
    e = r["engines"]
    return " · ".join(x for x in (r["machine"]["cpu"], f"걸린 시간 {r['wall_s']:g} s" if r["wall_s"] is not None else None,
                                  f"앱 {e['app']}" if e["app"] else None,
                                  *(f"{n} {dated(e[k])}" for n, k in (("HBFSim", "hbfsim"), ("ServeLoop", "serveloop")) if e[k])) if x)


def get(d, *path):
    for k in path:
        d = d.get(k) if isinstance(d, dict) else None
    return d


def scalar(s):
    """cfg 글자 → bool / 정수 / 실수 / 글자."""
    if s in ("true", "false"):
        return s == "true"
    for f in (int, float):
        try:
            return f(s)
        except (TypeError, ValueError):
            pass
    return s


def read_cfg(path):
    kv = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        t = line.strip()
        if t and not t.startswith("#") and "=" in t:
            k, v = t.split("=", 1); kv[k.strip()] = scalar(v.strip())
    return {k.replace("-", "_"): kv.get(k) for k in CFG}


def read_requests(path):
    d = json.loads(path.read_text(encoding="utf-8"))
    return {k: d.get(k) for k in REQUESTS}


def batch_row(b):
    sl = get(b, "schedule", "slices")
    return {"batch_id": b.get("batch_id"), "kind": b.get("kind"), "batch_origin_ns": b.get("batch_origin_ns"), "finish_ns": b.get("finish_ns"),
            "modeled_compute_duration_ns": get(b, "canonical_workload", "modeled_compute_duration_ns"),
            "blocking_finish_ns": get(b, "physical_completion", "blocking_finish_ns"),
            "active_request_count": len({s.get("request_id") for s in sl}) if isinstance(sl, list) else None}


def read_result(path):
    """ServeLoop result.json → (필드, 배치 배열, 일부 반복만 정밀 계산했으면 장치 합계에 빠진 HBF 페이지 읽기 수)."""
    d = json.loads(path.read_text(encoding="utf-8"))
    s, t = get(d, "serveloop", "summary"), get(d, "final_execution", "session", "final_measurement", "device_workload_totals")
    out = {("summary_requests" if k == "requests" else k): get(s, k) for k in SUMMARY}
    out["kv_swap_out_bytes"] = get(d, "final_execution", "placement", "cumulative", "kv_swap_out_bytes")
    out.update({f"{dev}_{k}": get(t, dev, "state", k) if k in STATE else get(t, dev, k) for dev, k in STATS})
    bs = get(d, "serveloop", "batches")
    return out, [batch_row(b) for b in bs] if isinstance(bs, list) else None, (sampled.missing_reads(d) or {}).get("hbf")


def read_summary(path, name):
    """엔진 단독 summary.json에서 이름이 같은 시나리오 → (필드, 배치 없음, 전부 계산)."""
    d = json.loads(path.read_text(encoding="utf-8"))
    sc = next((s for s in d.get("scenarios") or [] if s.get("name") == name), None)
    return {"trace_digest": get(d, "workload", "trace_digest", "value"), "scenario_name": get(sc, "name"),
            **{f"{dev}_{k}": get(sc, f"{dev}_stats", k) for dev, k in STATS}}, None, None


CACHE, LOCK = {}, threading.Lock()


def cached(fn, path, *a):
    """원본이 클 수 있어(전체 구동 1 GB 이상) 뽑은 값만 기억. 파일이 없거나 못 읽으면 None."""
    with LOCK:
        try:
            st = path.stat(); key = (fn.__name__, str(path), *a); sig = (st.st_mtime_ns, st.st_size)
            if CACHE.get(key, (None,))[0] != sig:
                if len(CACHE) >= 2000:
                    CACHE.clear()
                CACHE[key] = (sig, fn(path, *a))
            return CACHE[key][1]
        except (OSError, ValueError, TypeError, AttributeError):
            return None


def point_raw(run, spec, p):
    """점 하나의 원본에서 읽은 값 → (필드 전부, 배치 배열 또는 None, HBF 대역폭 열). run = 스윕 폴더, 없으면 None."""
    out, batches, miss = dict.fromkeys(RAW), None, None
    if not run:
        return out, None, hbf_bandwidth.fields(spec, p, None, None)
    d = Path(run) / f"p{p['i']:03d}"
    ks = sorted((k for k in d.glob("k[0-9]*") if k.name[1:].isdigit()), key=lambda k: int(k.name[1:]))
    if ks:                                  # 연구판 열 루프: 마지막 반복이 점의 결과
        d = ks[-1]
    out.update(cached(read_cfg, d / "system.cfg") or {})
    engine = spec.get("request_mode") == "engine"
    if not engine:
        b = get(p, "params", "batch")       # 연구판 동시 배치 축: 배치마다 요청 파일이 따로 있음
        f = Path(run) / f"batch{int(b):04d}" / "requests.json" if b else None
        out.update(cached(read_requests, f if f and f.is_file() else Path(run) / "requests.json") or {})
    if p.get("status") == "done":
        if engine:
            got = cached(read_summary, d / "summary.json", get(p, "metrics", "scenario") or spec.get("scenario"))
        else:
            res = sorted((d / "out").glob("*/result.json"))
            got = cached(read_result, res[-1]) if res else None
        if got:
            out.update(got[0]); batches, miss = got[1:]
    return out, batches, hbf_bandwidth.fields(spec, p, miss, cached(hbf_bandwidth.read_limits, d / "system.cfg"))


def spec_fields(st, p):
    """스윕 설정에서 온 값. 그 실행 방식이 쓰지 않는 설정(화면에 남아 있던 기본값)은 None."""
    sp = st.get("spec") or {}; mode = sp.get("request_mode")
    out = {"sweep_id": st.get("id"), **{k: sp.get(k) for k in ("model", "request_mode", "counts", "sim_cost")}}
    if mode == "engine":
        out.update({k: sp.get(k) for k in ("scenario", "workload", "engine_steps")})
        out["engine_batch"] = get(p, "metrics", "batch") or sp.get("engine_batch")
    else:
        out.update({k: sp.get(k) for k in ("policy", "kv_cold", "peak_tflops", "efficiency")})
        if mode == "simple":
            r = sp.get("requests")
            out.update(request_count=get(r, "count"), prompt_tokens=get(r, "prompt"), output_tokens_per_request=get(r, "output"), arrival_rate_req_s=get(r, "rate"))
        else:
            out["workload"] = sp.get("workload")
    return out


def batch_totals(bs):
    if not bs:
        return {}
    def total(vals):
        vals = list(vals)
        return None if None in vals else sum(vals) / 1e9
    span = lambda b: None if None in (b["finish_ns"], b["batch_origin_ns"]) else b["finish_ns"] - b["batch_origin_ns"]
    n = [b["active_request_count"] for b in bs]
    return {"batch_max": None if None in n else max(n), "steps": len(bs), "compute_s": total(b["modeled_compute_duration_ns"] for b in bs),
            **{f"{k}_s": total(span(b) for b in bs if b["kind"] == k) for k in ("prefill", "mixed", "decode")}}


def for_json(st, run):
    """{점 번호: {"analysis": 기존 JSON에 없던 값, "batch_stats": 배열 또는 null}}"""
    out = {}
    for p in st["points"]:
        raw, bs, bw = point_raw(run, st.get("spec") or {}, p)
        out[p["i"]] = {"analysis": {**raw, **bw}, "batch_stats": bs}
    return out


def for_csv(st, run, have):
    """(새 열 이름, 점마다 값 목록, 점마다 맨 끝에 붙일 HBF 대역폭 값). have = 기존 열 이름: 이미 있으면 넣지 않음."""
    cols = [k for k in (*SPEC, *RAW, *METRICS, "batch_stats", *TOTALS) if k not in have]
    rows, bws = [], []
    for p in st["points"]:
        raw, bs, bw = point_raw(run, st.get("spec") or {}, p)
        text = json.dumps(bs, separators=(",", ":")) if bs is not None else None
        v = {**(p.get("metrics") or {}), **raw, **spec_fields(st, p), **batch_totals(bs), "batch_stats": text if text and len(text) <= CELL_MAX else None}
        rows.append([str(x).lower() if isinstance(x, bool) else x for x in map(v.get, cols)]); bws.append(list(bw.values()))
    return cols, rows, bws
