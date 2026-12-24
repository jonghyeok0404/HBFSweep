#!/usr/bin/env python3
"""FlashLab 논문(RACS '26) 4장의 peer 배치를 ServeLoop placement JSON으로 만든다.

- kv-first      : HBM을 실행 중 시퀀스의 KV에 먼저 주고(kv 예산), 남은 HBM에 가중치를 앞에서부터 둔다.
- weights-first : 가중치를 HBM에 먼저(앞에서부터) 두고, 남은 HBM을 KV가 쓴다.
HBM에 못 들어간 가중치는 HBF에 둔다. ServeLoop 원본은 고치지 않고, 공개된 placement JSON
(model_weight_tiers + object_tier_overrides)만 쓴다. ServeLoop 디렉터리를 cwd/PYTHONPATH로 두고 실행.
"""
import argparse, json, sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from hbfsim_client.simulation_session import ResolvedSystemConfig  # noqa: E402
from serveloop.catalog import load_model_any  # noqa: E402
from serveloop.run import derive_placement  # noqa: E402
from serveloop.placement import KvPlacement  # noqa: E402

ALIGN_SLACK = 1.01   # HBM 객체 정렬·스트라이프 여유


def reserve_for_controller(raw, reserve, app_cap):
    """프리셋의 실행 여유(5 %). 컨트롤러 예약분(raw - app_cap)이 여유보다 크면 KV 풀이 예약 영역과 겹치므로 예약분을 더한다."""
    ctrl = raw - app_cap
    return reserve + ctrl if ctrl > reserve else reserve


def preset(a, model, system):
    """ServeLoop 프리셋 배치. 겹치지 않으면 파일을 만들지 않고 adjusted=false만 알려 원래 프리셋을 그대로 쓰게 함 (결과 동일)."""
    spec = derive_placement(system=system, models={model.model_id: model}, preset=a.preset)
    raw = spec.hbm_capacity_bytes
    app_cap = system.hbm_application_capacity(enable_hbf=spec.hbf_capacity_bytes > 0)
    r = reserve_for_controller(raw, spec.hbm_runtime_reserve_bytes, app_cap)
    r = -(-r // spec.hbm_alignment_bytes) * spec.hbm_alignment_bytes
    adjusted = r != spec.hbm_runtime_reserve_bytes
    if adjusted:
        spec = replace(spec, hbm_runtime_reserve_bytes=r)
        Path(a.out).write_text(json.dumps(spec.canonical(), indent=1))
    print(json.dumps({"preset": a.preset, "adjusted": adjusted, "hbm_controller": raw - app_cap, "hbm_usable": raw - r}))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--system", required=True)
    ap.add_argument("--simulator", required=True)
    ap.add_argument("--preset", help="ServeLoop 프리셋 이름. 컨트롤러 예약분이 실행 여유보다 클 때만 고친 배치를 씀 (--policy 대신)")
    ap.add_argument("--policy", choices=["kv-first", "weights-first"])
    ap.add_argument("--kv-budget-bytes", type=int, default=0, help="kv-first에서 KV에 먼저 줄 HBM")
    ap.add_argument("--kv-budget-tokens", type=int, default=0, help="이 토큰 수 x 모델 KV/토큰 x margin 을 KV 예산으로")
    ap.add_argument("--margin", type=float, default=1.25)
    ap.add_argument("--kv-cold", choices=["none", "hbf"], default="none",
                    help="hbf: HBM KV 풀이 차면 차가운 KV를 HBF로 옮김(쓰기·지우기 발생). none: 선점·재계산")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    if bool(a.preset) == bool(a.policy):
        ap.error("--policy와 --preset 중 하나만")
    model = load_model_any(Path(a.model))
    system = ResolvedSystemConfig.load([Path(a.system)]).resolve(Path(a.simulator))
    if a.preset:
        return preset(a, model, system)
    has_hbf = (system.logical_hbf_capacity_bytes or 0) > 0
    spec = derive_placement(system=system, models={model.model_id: model},
                            preset="weights-hbf-kv-hbm" if has_hbf else "all-hbm")
    # HBF 컨트롤러가 HBM 위쪽(변환 캐시·쓰기 버퍼 등)을 예약한다. ServeLoop 프리셋은 원시 용량을 쓰므로
    # KV 풀이 HBM을 다 채우면 "controller HBM is reserved"로 거부됨(실측) → 응용 가용 용량으로 줄여 둔다.
    app_cap = system.hbm_application_capacity(enable_hbf=has_hbf)
    raw_cap = spec.hbm_capacity_bytes
    if app_cap < spec.hbm_capacity_bytes:
        spec = replace(spec, hbm_capacity_bytes=app_cap // spec.hbm_alignment_bytes * spec.hbm_alignment_bytes)
    usable = spec.hbm_capacity_bytes - spec.hbm_runtime_reserve_bytes
    # ServeLoop은 배치의 HBM 용량에서 컨트롤러 예약분을 한 번 더 뺀다. 예약분이 실행 여유(5 %)보다 크면(HBM 1스택 등)
    # KV 풀 끝이 엔진 한도를 넘어 거부되므로, 이때만 원래 용량을 넘기고 예약분은 실행 여유 쪽에 더한다 (KV 풀 크기·주소는 그대로).
    if app_cap < raw_cap and usable > app_cap - (raw_cap - app_cap):
        spec = replace(spec, hbm_capacity_bytes=raw_cap, hbm_runtime_reserve_bytes=raw_cap - usable)
    if a.kv_budget_tokens:
        a.kv_budget_bytes = int(a.kv_budget_tokens * model.kv_bytes_per_token * a.margin)
    weight_room = usable - (a.kv_budget_bytes if a.policy == "kv-first" else 0)
    weights = [o for o in model.memory_objects if not o.mutable]
    total_w = sum(o.bytes for o in weights)
    overrides, used = {}, 0
    if has_hbf:
        for o in weights:                     # 모델 앞쪽(임베딩·앞 층)부터 HBM에
            if (used + o.bytes) * ALIGN_SLACK > weight_room:
                break
            overrides[o.id] = "hbm"; used += o.bytes
        if used == total_w:                   # 전부 들어가면 모델 단위로 HBM
            spec = replace(spec, model_weight_tiers={model.model_id: "hbm"}, object_tier_overrides={})
        else:
            spec = replace(spec, object_tier_overrides=overrides)
    else:
        used = total_w
    if a.kv_cold == "hbf" and has_hbf:
        spec = replace(spec, kv_placement=KvPlacement(hot="hbm", cold="hbf"))
    doc = spec.canonical()
    Path(a.out).write_text(json.dumps(doc, indent=1))
    print(json.dumps({"policy": a.policy, "hbm_app_capacity": min(app_cap, spec.hbm_capacity_bytes), "hbm_usable": usable, "kv_budget": a.kv_budget_bytes,
                      "weights_total": total_w, "weights_hbm": used, "weights_hbf": total_w - used,
                      "kv_pool_hbm": usable - used, "kv_bytes_per_token": model.kv_bytes_per_token,
                      "model_id": model.model_id, "has_hbf": has_hbf, "kv_cold": a.kv_cold if has_hbf else "none"}))


if __name__ == "__main__":
    main()
