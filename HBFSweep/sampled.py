"""일부 반복만 정밀 계산한 전체 구동의 읽기 수와 에너지 추정 (0.8.20, 식 바꿈 0.8.24).

ServeLoop --sample-rate와 일찍 멈춤은 건너뛴 반복에서 쓰기만 실행하고 읽기는 뺀다. 그래서 장치의 읽기 수와 읽기 에너지는 정밀 계산한 반복의 몫뿐인데 실행 시간은 전체다.
건너뛴 반복의 읽기 = a × KV가 아닌 읽기 바이트 + b × KV 읽기 바이트. 두 바이트는 건너뛴 반복에도 기록된다.
a, b는 같은 층(sampling.stratum)의 정밀 계산한 반복에 맞춘 값(0 이상, 최소제곱)이고 HBF와 HBM을 따로 맞춘다.
KV를 나누는 이유: KV는 출력이 길어질수록 늘지만 보통 HBM에만 있다. 합친 바이트에 비례시키면(0.8.23까지) HBF는 크게, HBM은 작게 나온다.
층 안에서 둘을 가를 수 없으면 모든 층에서 맞춘 a, b를 그 층의 합계에 맞춰 늘리거나 줄이고, 그것도 안 되면 합친 바이트에 비례시킨다.
건너뛴 반복이 실제로 한 읽기(쓰기에 딸린 GC·매핑 읽기)는 이미 장치 합계에 있으므로 뺀다.
에너지는 엔진과 같이 읽은 비트 × 비트당 에너지로 더한다. 쓰기와 지우기는 모든 반복에서 실행되므로 그대로 둔다.
공식판과 연구판이 같은 파일을 쓴다.

예전 결과의 에너지 다시 뽑기 (앱 폴더에서. 화면에만 적고 파일은 고치지 않음): python3 sampled.py runs/<스윕 id>/p000 [점 폴더 …]
"""
READS = (("hbf", "page_reads"), ("hbm", "read_bytes"))


def read_bytes(batch):
    """반복 하나가 읽은 바이트 (KV가 아닌 것, KV). 역할 기록이 없으면 (접근한 바이트 전부, 0)."""
    roles = (batch.get("canonical_workload") or {}).get("roles") or {}
    kv = sum(v.get("read_bytes") or 0 for k, v in roles.items() if "/kv_read" in k)
    total = sum(v.get("read_bytes") or 0 for v in roles.values())
    return (total - kv, kv) if total else (batch["logical_bytes"], 0)


def fit(rows):
    """[(w, k, x)] → x ≈ a·w + b·k인 (a, b), 둘 다 0 이상. w와 k의 비율이 늘 같아 가를 수 없으면 None."""
    ww = sum(w * w for w, _, _ in rows); kk = sum(k * k for _, k, _ in rows); wk = sum(w * k for w, k, _ in rows)
    wx = sum(w * x for w, _, x in rows); kx = sum(k * x for _, k, x in rows)
    if not kk or not ww:
        return (wx / ww, 0.0) if ww else None
    det = ww * kk - wk * wk
    if det <= 1e-9 * ww * kk:
        return None
    a, b = (wx * kk - kx * wk) / det, (kx * ww - wx * wk) / det
    return (0.0, kx / kk) if a < 0 else (wx / ww, 0.0) if b < 0 else (a, b)


def missing_reads(result):
    """ServeLoop 결과(dict) → 장치 합계에 빠져 있는 {"hbf": 페이지 수, "hbm": 바이트}. 모든 반복을 계산했으면 None."""
    rows = []
    for b in (result.get("serveloop") or {}).get("batches") or []:
        c = b.get("physical_completion") or {}; s = c.get("sampling")
        if s:
            dd = c.get("device_delta") or {}
            rows.append((s["stratum"], s["timed"], *read_bytes(b), [(dd.get(d) or {}).get(k) or 0 for d, k in READS]))
    if all(r[1] for r in rows):
        return None
    out = {}
    for i, (dev, _) in enumerate(READS):
        timed = {}
        for st, t, w, k, got in rows:
            if t:
                timed.setdefault(st, []).append((w, k, got[i]))
        whole = fit([r for v in timed.values() for r in v]) or (1.0, 1.0)
        coef = {}
        for st, v in timed.items():
            c = fit(v)
            if c is None:
                a, b = whole if any(whole[0] * w + whole[1] * k for w, k, _ in v) else (1.0, 1.0)
                n = sum(a * w + b * k for w, k, _ in v); z = sum(x for _, _, x in v) / n if n else 0.0
                c = (a * z, b * z)
            coef[st] = c
        # 층마다 정밀 계산한 반복이 반드시 있음 (없으면 ServeLoop이 결과를 내지 않음)
        out[dev] = sum(max(0.0, coef[st][0] * w + coef[st][1] * k - got[i]) for st, t, w, k, got in rows if not t)
    return out


def missing_energy(miss, kv):
    """빠져 있는 읽기 에너지 (HBF J, HBM J). kv = system.cfg 값. 온도 계산을 끄면 엔진이 에너지를 세지 않으므로 0."""
    g = lambda d, k: float(kv[f"{d}-thermal-read-energy-pj-per-bit"]) * 8e-12 * k if miss[d] and kv.get(f"{d}-thermal-enable") == "true" else 0.0
    return g("hbf", miss["hbf"] * float(kv["hbf-page-size"])), g("hbm", miss["hbm"])


def main(folders):
    import json, sys
    from pathlib import Path
    from app import actual_from_kv, cfg_kv, extract
    if not folders:
        sys.exit("사용: python3 sampled.py runs/<스윕 id>/p000 [점 폴더 …]")
    for d in map(Path, folders):
        res = sorted(d.glob("out/*/result.json"))
        if not res:
            print(f"{d}: 해당 없음 (ServeLoop 결과 파일이 없음)"); continue
        m = extract(res[-1], actual_from_kv(cfg_kv((d / "system.cfg").read_text())))
        if m.get("hbf_page_reads_est") is None:
            print(f"{d}: 해당 없음 (모든 반복을 계산함)"); continue
        old = json.loads((d / "metrics.json").read_text()) if (d / "metrics.json").is_file() else {}
        print(d)
        for k, name in (("hbf_energy_j", "HBF 에너지 (J)"), ("hbm_energy_j", "HBM 에너지 (J)"), ("total_power_w", "합계 전력 (W)"), ("energy_per_token_mj", "토큰당 에너지 (mJ)"), ("hbf_page_reads_est", "HBF 읽기 수 (추정 포함)")):
            f = lambda v: "없음" if v is None else f"{v:.10g}"
            print(f"  {name}: 저장된 값 {f(old.get(k))} → 새 식 {f(m.get(k))}")


if __name__ == "__main__":
    main(__import__("sys").argv[1:])
