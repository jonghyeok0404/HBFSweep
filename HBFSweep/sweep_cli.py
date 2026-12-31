#!/usr/bin/env python3
"""스윕을 명령 한 줄로 요청하고, 끝나면 선택한 결과값의 그래프(SVG)와 CSV를 저장한다.

예)  1차원: python3 sweep_cli.py --x stacks 1 8 1 --metric tpot,power
     2차원: python3 sweep_cli.py --x tR 2 8 2 --y e_read 4 16 4 --metric tpot
     기본: 스냅샷(논문 측정, --workload balanced, 32 시퀀스) + KV 우선 배치 + 논문 2H6F 구성.
     전체 구동: --request-mode full --kv-cold hbf --full-requests 64 --sample-rate 0.05
     결과는 실행한 기기의 결과 저장소(store/<기기>/)에도 자동 기록됨.
     빠른 확인: --request-mode simple --requests 4,256,16
     python3 sweep_cli.py --list   # 인자·결과값 이름 보기
"""
import argparse, json, sys, time, urllib.request
from pathlib import Path

PARAM_ALIAS = {"hbf_cap": "hbf_cap_gib", "die_bw": "hbf_die_bw_gbs", "dies": "hbf_dies_per_stack", "stacks": "hbf_stacks",
               "hbm_stacks": "hbm_stacks", "hbm_cap": "hbm_cap_gib", "hbm_bw": "hbm_bw_gbs", "tR": "hbf_read_us", "tPROG": "hbf_program_us",
               "tBERS": "hbf_erase_ms", "e_read": "hbf_read_pj_bit", "e_prog": "hbf_program_pj_bit", "e_erase": "hbf_erase_uj_block",
               "R_hbf": "hbf_thermal_r", "R_hbm": "hbm_thermal_r"}
METRIC_ALIAS = {"ttft": "ttft_ms", "tpot": "tpot_decode_ms", "tpot_req": "tpot_ms", "hbm": "hbm_accesses", "hbf": "hbf_accesses", "wpp": "hbf_avg_writes_per_page",
                "writes": "hbf_page_programs", "erases": "hbf_block_erases", "erase_mean": "erase_mean", "erase_std": "erase_std",
                "erase_max": "erase_max", "power": "total_power_w", "hbf_power": "hbf_dyn_power_w", "hbm_power": "hbm_dyn_power_w",
                "energy_tok": "energy_per_token_mj", "tput": "throughput_tok_s",
                "T_hbf": "hbf_peak_c", "T_hbm": "hbm_peak_c"}


def call(url, body=None):
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), method="POST" if body is not None else "GET", headers={"X-HBFSweep": "1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read()
    return data


def wait(server, sid):
    last = None
    while True:
        s = json.loads(call(f"{server}/api/sweep?id={sid}"))
        c = {k: sum(p["status"] == k for p in s["points"]) for k in ("done", "failed", "invalid", "running", "queued")}
        line = f"  완료 {c['done']}/{len(s['points'])} 실행 {c['running']} 실패 {c['failed'] + c['invalid']}"
        if line != last:
            print(line, flush=True); last = line
        if s["finished"]:
            break
        time.sleep(3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="http://127.0.0.1:8781")
    ap.add_argument("--model", default="llama31-8b")
    ap.add_argument("--policy", default="kv-first", help="kv-first | weights-first | weights-hbf-kv-hbm | weights-hbf-kv-hbf-cold | all-hbm")
    ap.add_argument("--request-mode", default="snapshot", choices=["snapshot", "full", "simple"],
                    help="snapshot=논문 측정, full=워크로드 스트림 전체 구동, simple=합성 요청 직접 지정")
    ap.add_argument("--basic", metavar="CONFIG", help="기본 실행: 1h7f | 2h6f | 4h4f | 6h2f | 8h (스윕 인자는 tR, tPROG, e_prog만, 1차원)")
    ap.add_argument("--sim-cost", default="normal", choices=["fast", "normal", "precise"], help="시뮬레이션 코스트 프리셋")
    ap.add_argument("--kv-cold", default="none", choices=["none", "hbf"], help="HBM이 차면 KV를 HBF로 옮길지")
    ap.add_argument("--full-requests", type=int, default=64, help="full: 요청 수")
    ap.add_argument("--sample-rate", type=float, default=0.05, help="full: 정밀 계산할 반복 비율(0 또는 1 = 전부)")
    ap.add_argument("--workload", default="balanced", choices=["long_output", "balanced", "long_input"])
    ap.add_argument("--x", nargs=4, metavar=("PARAM", "START", "END", "STEP"))
    ap.add_argument("--y", nargs=4, metavar=("PARAM", "START", "END", "STEP"))
    ap.add_argument("--metric", default="tpot")
    ap.add_argument("--fixed", nargs="*", default=[], metavar="PARAM=VALUE")
    ap.add_argument("--hbfsim", default="", choices=["", "1d0d196", "2f76b46-mod1", "1d0d196-mod1"], help="엔진: 비우면 이전 엔진, 1d0d196 = 새 엔진 (FlashLab 2026-12-22), -mod1 = 시간별 온도 기록 수정판")
    ap.add_argument("--early-stop", nargs="*", metavar="NAME=VALUE", help="수정판에서 온도와 속도가 일정해지면 나머지를 외삽. 값: window=20 temp_c=1 rate_pct=1 margin_c=2")
    ap.add_argument("--hbf-stack", default="1024", choices=["1024", "256"], help="새 엔진의 HBF 스택: 1024 = 새 기본 스택, 256 = 이전 스택")
    ap.add_argument("--serveloop", default="", choices=["", "7d5d7a4-mod1"], help="ServeLoop: 비우면 원본, 7d5d7a4-mod1 = 수정판 (원본 FlashLab 2026-10-31, 재계산 목표에 이미 만든 토큰 포함)")
    ap.add_argument("--requests", default="4,256,16", help="간단 요청일 때: 개수,입력토큰,출력토큰")
    ap.add_argument("--rate", type=float, default=2000)
    ap.add_argument("--peak-tflops", type=float, default=835)
    ap.add_argument("--efficiency", type=float, default=0.6)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--plot-only", metavar="SWEEP_ID", help="이미 끝난 스윕의 그래프만 다시 그림")
    ap.add_argument("--resume", metavar="SWEEP_ID", help="중단된 스윕을 이어서 돌림 (끝난 점은 그대로)")
    ap.add_argument("--resume-failed", action="store_true", help="--resume 때 실패한 점도 다시")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    meta = json.loads(call(a.server + "/api/meta"))
    if a.list:
        print("스윕 인자 (별칭 = 이름 [단위], 기본값)")
        inv = {v: k for k, v in PARAM_ALIAS.items()}
        for k, v in meta["params"].items():
            print(f"  {inv.get(k, k):8s} = {k} [{v['unit']}] {v['default']}  {v['label']}")
        print("결과값 (별칭 = 이름)")
        minv = {v: k for k, v in METRIC_ALIAS.items()}
        for k, l in meta["metrics"]:
            print(f"  {minv.get(k, '-'):10s} = {k}  {l.strip(' └')}")
        print("모델:", ", ".join(m.replace('.json', '') for m in meta["models"]))
        return
    metrics = [METRIC_ALIAS.get(m, m) for m in a.metric.split(",")]
    for m in metrics:
        if m not in dict(meta["metrics"]):
            sys.exit(f"모르는 결과값: {m}  (--list 참고)")
    if a.plot_only:
        sid = a.plot_only
    elif a.resume:
        sid = a.resume
        try:
            j = json.loads(call(a.server + "/api/resume", {"id": sid, "failed": a.resume_failed}))
        except urllib.error.HTTPError as e:
            sys.exit("이어서 하지 못함: " + e.read().decode())
        if "position" in j:
            print(f"대기열에 넣음 ({j['position']}번째). 진행과 결과는 화면에서 확인하세요"); return
        print("이어서 하기:", j["points"], "점", flush=True)
        wait(a.server, sid)
    else:
        model = next((m for m in meta["models"] if m.startswith(a.model)), None) or sys.exit(f"모델 없음: {a.model}")
        axes = []
        for ax in (a.x, a.y):
            if ax:
                p = PARAM_ALIAS.get(ax[0], ax[0])
                if p not in meta["params"]:
                    sys.exit(f"모르는 인자: {ax[0]}  (--list 참고)")
                axes.append({"param": p, "start": ax[1], "end": ax[2], "step": ax[3]})
        if not axes:
            sys.exit("--x 가 필요")
        fixed = {}
        for kv in a.fixed:
            k, v = kv.split("=", 1); fixed[PARAM_ALIAS.get(k, k)] = float(v)
        n, pr, out = a.requests.split(",")
        if a.basic:
            if a.y:
                sys.exit("기본 실행은 1차원 스윕만 됩니다")
            body = {"mode": "basic", "basic_mode": a.basic, "model": model, "workload": a.workload,
                    "request_mode": a.request_mode if a.request_mode in ("snapshot", "full") else "snapshot",
                    "sim_cost": a.sim_cost, "axes": axes, "workers": a.workers}
        else:
          body = {"model": model, "policy": a.policy, "sim_cost": a.sim_cost, "request_mode": a.request_mode, "workload": a.workload,
                "kv_cold": a.kv_cold, "full_requests": a.full_requests, "sample_rate": a.sample_rate, "peak_tflops": a.peak_tflops, "efficiency": a.efficiency, "workers": a.workers,
                "requests": {"count": n, "prompt": pr, "output": out, "rate": a.rate}, "axes": axes, "fixed": fixed}
        if a.hbfsim:
            body.update(hbfsim=a.hbfsim, hbf_stack="256" if a.hbfsim == "2f76b46-mod1" else a.hbf_stack)
        if a.early_stop is not None:
            body.update(early_stop=dict(x.split("=", 1) for x in a.early_stop) or True)
        if a.serveloop:
            body.update(serveloop=a.serveloop)
        try:
            j = json.loads(call(a.server + "/api/start", body))
        except urllib.error.HTTPError as e:
            sys.exit("시작 실패: " + e.read().decode())
        if j.get("queued"):                       # 0.8.13: 여럿이 쓰는 서버는 언제나 대기열로
            print(f"대기열에 넣음 ({j['position']}번째). 진행과 결과는 화면에서 확인하세요"); return
        sid = j["id"]
        print("스윕 시작:", sid, flush=True)
        wait(a.server, sid)
    s = json.loads(call(f"{a.server}/api/sweep?id={sid}"))
    d = Path(s["dir"])
    for m in metrics:
        svg = call(f"{a.server}/api/plot.svg?id={sid}&metric={m}")
        (d / f"plot_{m}.svg").write_bytes(svg)
        print("그래프:", d / f"plot_{m}.svg")
    (d / "results.csv").write_bytes(call(f"{a.server}/api/csv?id={sid}"))
    print("CSV:", d / "results.csv")
    print(f"기기 {meta.get('device')} · 총 {s['elapsed']} s · 저장소 기록 id {sid}")
    names = [ax["param"] for ax in s["axes"]]
    print("\t".join(names + ["상태"] + metrics))
    for p in s["points"]:
        mm = p.get("metrics") or {}
        print("\t".join([f"{v:g}" for v in p["coord"]] + [p["status"]] + [f"{mm.get(m):.6g}" if mm.get(m) is not None else "-" for m in metrics]))
        if p.get("error"):
            print("   오류:", p["error"][:300])


if __name__ == "__main__":
    main()
