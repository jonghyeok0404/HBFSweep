"""일부 반복만 정밀 계산한 전체 구동의 읽기 수와 에너지 추정 (0.8.20).

ServeLoop --sample-rate는 건너뛴 반복에서 쓰기만 실행하고 읽기는 뺀다. 그래서 장치의 읽기 수와 읽기 에너지는 정밀 계산한 반복의 몫뿐인데 실행 시간은 전체다.
건너뛴 반복의 읽기 = 같은 층(sampling.stratum)의 정밀 계산한 반복에서 구한 (장치 읽기 ÷ 요청이 접근한 바이트) × 그 반복이 접근한 바이트.
요청이 접근한 바이트(logical_bytes)는 건너뛴 반복에도 기록된다. 건너뛴 반복이 실제로 한 읽기(쓰기에 딸린 GC·매핑 읽기)는 이미 장치 합계에 있으므로 뺀다.
에너지는 엔진과 같이 읽은 비트 × 비트당 에너지로 더한다. 쓰기와 지우기는 모든 반복에서 실행되므로 그대로 둔다.
공식판과 연구판이 같은 파일을 쓴다.
"""
READS = (("hbf", "page_reads"), ("hbm", "read_bytes"))


def missing_reads(result):
    """ServeLoop 결과(dict) → 장치 합계에 빠져 있는 {"hbf": 페이지 수, "hbm": 바이트}. 모든 반복을 계산했으면 None."""
    rows = []
    for b in (result.get("serveloop") or {}).get("batches") or []:
        c = b.get("physical_completion") or {}; s = c.get("sampling")
        if s:
            dd = c.get("device_delta") or {}
            rows.append((s["stratum"], s["timed"], b["logical_bytes"], [(dd.get(d) or {}).get(k) or 0 for d, k in READS]))
    if all(timed for _, timed, _, _ in rows):
        return None
    base = {}
    for stratum, timed, n, got in rows:
        if timed:
            t = base.setdefault(stratum, [0, 0, 0]); t[0] += n
            for i, x in enumerate(got):
                t[i + 1] += x
    add = [0.0, 0.0]
    for stratum, timed, n, got in rows:
        if not timed:
            t = base[stratum]                       # 층마다 정밀 계산한 반복이 반드시 있음 (없으면 ServeLoop이 결과를 내지 않음)
            for i, x in enumerate(got):
                add[i] += max(0.0, t[i + 1] / t[0] * n - x) if t[0] else 0.0
    return {"hbf": add[0], "hbm": add[1]}


def missing_energy(miss, kv):
    """빠져 있는 읽기 에너지 (HBF J, HBM J). kv = system.cfg 값. 온도 계산을 끄면 엔진이 에너지를 세지 않으므로 0."""
    g = lambda d, k: float(kv[f"{d}-thermal-read-energy-pj-per-bit"]) * 8e-12 * k if miss[d] and kv.get(f"{d}-thermal-enable") == "true" else 0.0
    return g("hbf", miss["hbf"] * float(kv["hbf-page-size"])), g("hbm", miss["hbm"])
