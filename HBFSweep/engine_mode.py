"""엔진 단독 모드: FlashLab HBFSim 참조 실행기(hbfsim-reference)로 디코드 단계를 트레이스로 재생한다.

ServeLoop의 스케줄러·배치 정책을 거치지 않으므로 all-hbf(가중치와 KV 모두 FTL 경유 HBF) 같은
엔진 시나리오를 그대로 쓸 수 있다. 실행 중 KV가 HBF에 쓰여 쓰기 시간·쓰기 에너지·지우기가 결과에 들어간다.

트레이스(한 디코드 단계 = 층마다 phase 하나, 앞 phase가 끝나야 다음 phase 시작):
  층 l:  가중치 읽기(그 층 attention + ffn 바이트)
         시퀀스 b마다: KV 읽기(문맥 c_b 토큰 x 층당 KV) + 새 토큰 KV 쓰기(층당 KV 1토큰)
         compute_ns = (배치 x 층 선형 FLOPs/토큰 + 문맥 합 x 어텐션 FLOPs/문맥토큰) / (peak x 효율)  (ServeLoop roofline과 같은 FLOPs 표)
  마지막: lm_head 읽기.
초기 상태(엔진 규칙: 쓰기 전에 읽히는 페이지 = 초기 이미지, 그래서 R 줄로 적는다): 가중치와 각 시퀀스의 기존 문맥 KV를 --initial-image-trace로 채운다(시간 측정 안 함).
시퀀스 문맥 길이는 정상 상태처럼 입력 + 출력 x (b+0.5)/B 로 고르게 퍼뜨린다.
"""
import json
from pathlib import Path

PAGE = 4096
GiB = 1 << 30


def _align(v, a):
    return (v + a - 1) // a * a


def model_shape(model_json):
    """ServeLoop 모델 설명 파일에서 층별 가중치 바이트, 임베딩/lm_head, KV/토큰, 층 수를 읽는다."""
    import sys
    from pathlib import Path as P
    sl = P(model_json).resolve().parent.parent
    if str(sl) not in sys.path:
        sys.path.insert(0, str(sl))
    from serveloop.catalog import load_model_any
    m = load_model_any(P(model_json))
    layers = {}
    head = 0
    for o in m.memory_objects:
        if o.mutable:
            continue
        if o.layer is None:
            if o.kind == "lm_head":
                head += o.bytes
            continue
        layers[o.layer] = layers.get(o.layer, 0) + o.bytes
    n = max(layers) + 1 if layers else 0
    lf = [int(getattr(ly, "flops_per_token", 0) or 0) for ly in m.layers]
    af = [int(getattr(ly, "attention_flops_per_context_token", 0) or 0) for ly in m.layers]
    return {"model_id": m.model_id, "layers": [layers.get(i, 0) for i in range(n)], "lm_head": head,
            "layer_flops": lf, "attn_flops_ctx": af, "lm_head_flops": int(m.lm_head_flops_per_token),
            "kv_per_token": m.kv_bytes_per_token, "num_layers": n, "moe": any(o.expert is not None for o in m.memory_objects)}


def write_traces(shape, workload, batch, steps, peak_tflops, efficiency, out_dir):
    """디코드 트레이스와 초기 KV 이미지를 쓴다. 반환: 요약(바이트·줄 수·주소 범위)."""
    out = Path(out_dir)
    L = shape["num_layers"]
    kv_layer_tok = shape["kv_per_token"] // L               # 층당 1토큰 KV 바이트
    prompt, output = workload["prompt"], workload["output"]
    ctx = [prompt + int(output * (b + 0.5) / batch) for b in range(batch)]
    max_ctx = prompt + output + steps + 16
    # 주소 배치: 가중치(층 순서) → lm_head → KV(시퀀스 x 층, 최대 문맥만큼 연속)
    w_off, a = [], 0
    for wb in shape["layers"]:
        w_off.append(a); a = _align(a + wb, PAGE)
    head_off = a; a = _align(a + shape["lm_head"], GiB)
    kv_base = a
    kv_stride = _align(max_ctx * kv_layer_tok, PAGE)          # (시퀀스, 층) 한 칸
    kv_at = lambda b, l: kv_base + (b * L + l) * kv_stride
    top = kv_at(batch, 0)
    rate = peak_tflops * 1e12 * efficiency
    lines, wbytes, rbytes = [], 0, 0
    phase = 0
    for s in range(steps):
        for l in range(L):
            phase += 1
            fl = batch * shape["layer_flops"][l] + sum(ctx[b] + s for b in range(batch)) * shape["attn_flops_ctx"][l]
            cns = int(fl / rate * 1e9)
            lines.append(f"0x{w_off[l]:x} R {shape['layers'][l]} model_weights phase={phase} layer={phase} compute_ns={cns}")
            rbytes += shape["layers"][l]
            for b in range(batch):
                c = ctx[b] + s
                lines.append(f"0x{kv_at(b, l):x} R {c * kv_layer_tok} generated_context phase={phase} layer={phase}")
                lines.append(f"0x{kv_at(b, l) + c * kv_layer_tok:x} W {kv_layer_tok} generated_context phase={phase} layer={phase}")
                rbytes += c * kv_layer_tok; wbytes += kv_layer_tok
        phase += 1
        cns = int(batch * shape["lm_head_flops"] / rate * 1e9)
        lines.append(f"0x{head_off:x} R {shape['lm_head']} model_weights phase={phase} layer={phase} compute_ns={cns}")
        rbytes += shape["lm_head"]
    (out / "trace.txt").write_text("\n".join(lines) + "\n")
    init = [f"0x{w_off[l]:x} R {shape['layers'][l]} model_weights" for l in range(L)]
    init.append(f"0x{head_off:x} R {shape['lm_head']} model_weights")
    for b in range(batch):
        for l in range(L):
            init.append(f"0x{kv_at(b, l):x} R {ctx[b] * kv_layer_tok} generated_context")
    (out / "initial.txt").write_text("\n".join(init) + "\n")
    info = {"steps": steps, "batch": batch, "layers": L, "ctx_min": min(ctx), "ctx_max": max(ctx),
            "trace_lines": len(lines), "read_bytes": rbytes, "write_bytes": wbytes,
            "kv_bytes_initial": sum(ctx) * shape["kv_per_token"], "address_top": top,
            "weights_bytes": sum(shape["layers"]) + shape["lm_head"]}
    (out / "trace_info.json").write_text(json.dumps(info, indent=1))
    return info


def extract(summary_path, info, actual):
    """참조 실행기 summary JSON(시나리오 1개)에서 앱 결과값을 뽑는다."""
    d = json.loads(Path(summary_path).read_text())
    sc = d["scenarios"][0]
    tb = sc.get("time_breakdown") or {}      # all-hbm처럼 HBF가 없으면 일부 묶음이 null
    wc = tb.get("wall_clock_ns") or {}
    lw = tb.get("latency_work") or {}
    hw = (tb.get("stage_work") or {}).get("hbf") or {}
    hbf = sc.get("hbf_stats", {}) or {}
    hbm = sc.get("hbm_stats", {}) or {}
    span = wc.get("last_user_completion_ns") or 0
    steps = info["steps"]
    dur = (wc.get("makespan_ns") or span) / 1e9
    e_hbf, e_hbm = hbf.get("thermal_media_energy_j") or 0.0, hbm.get("thermal_energy_j") or 0.0
    st_hbf = actual.get("hbf_static_w", 0) * actual.get("hbf_stacks", 0)
    st_hbm = actual.get("hbm_static_w", 0) * actual.get("hbm_stacks", 0)
    progs = hbf.get("page_programs") or 0
    total_pages = actual.get("hbf_total_pages") or 0
    tokens = steps * info["batch"]
    m = {
        "tpot_decode_ms": span / steps / 1e6 if steps else None, "decode_steps": steps,
        "tpot_ms": span / steps / 1e6 if steps else None, "ttft_ms": None,
        "step_drain_ms": (wc.get("makespan_ns") or 0) / steps / 1e6 if steps else None,   # 백그라운드 쓰기(program)까지 끝난 시점 기준
        "op_latency_mean_us": (lw.get("average_ns") or 0) / 1e3, "op_latency_p95_us": (lw.get("p95_ns") or 0) / 1e3,
        "hbm_accesses": sc.get("hbm_accesses"), "hbm_accesses_ftl_map": None,
        "hbf_page_reads": hbf.get("page_reads"), "hbf_page_programs": progs, "hbf_block_erases": hbf.get("block_erases"),
        "hbf_accesses": (hbf.get("page_reads") or 0) + progs + (hbf.get("block_erases") or 0),
        "hbf_avg_writes_per_page": progs / total_pages if total_pages else None,
        "erase_mean": hbf.get("mean_block_erase_count"), "erase_std": hbf.get("block_erase_count_stddev"),
        "erase_max": hbf.get("max_block_erase_count"), "erase_min": hbf.get("min_block_erase_count"),
        "erase_hist": hbf.get("block_erase_count_histogram") or {}, "waf": hbf.get("waf"),
        "hbm_read_gb": None, "hbm_write_gb": None,
        "throughput_tok_s": tokens / (span / 1e9) if span else None,
        "duration_s": dur, "hbf_energy_j": e_hbf, "hbm_energy_j": e_hbm,
        "hbf_dyn_power_w": e_hbf / dur if dur else None, "hbm_dyn_power_w": e_hbm / dur if dur else None,
        "static_power_w": st_hbf + st_hbm,
        "total_power_w": (e_hbf + e_hbm) / dur + st_hbf + st_hbm if dur else None,
        "energy_per_token_mj": (e_hbf + e_hbm + (st_hbf + st_hbm) * dur) / tokens * 1e3 if tokens else None,
        "array_program_ms": (hw.get("array_program_work_ns") or 0) / 1e6,
        "array_erase_ms": (hw.get("array_erase_work_ns") or 0) / 1e6,
        "scenario": sc.get("name"), "sanity": (d.get("sanity") or {}).get("status") if isinstance(d.get("sanity"), dict) else d.get("sanity"),
    }
    return m
