"""끝난 점의 블록별 읽기 횟수로 HBF의 Refresh 간격과 수명을 추정 (0.8.23). 엔진과 저장된 결과는 건드리지 않는다.

  r     = 가장 많이 읽힌 블록의 읽기 횟수 ÷ 스텝 수 ÷ 디코드 한 번의 시간      (블록당 초당 읽기 횟수)
  간격  = min(읽기 한계 ÷ r, Retention)                                       (이 시간마다 블록을 지우고 다시 써야 함)
  수명  = 간격 × P/E 한계                                                      (Refresh 한 번 = P/E 한 번)
  토큰당 마모 = 스텝 수 × 디코드 한 번의 시간 ÷ 간격 ÷ 출력 토큰 수              (느린 설정일수록 수명이 길게 나오는 것을 가려 봄)

"최다 블록"은 마모를 전혀 나누지 않을 때, "전체 평균"은 모든 블록이 똑같이 나눌 때의 값이라 실제는 그 사이로 본다.
소자 값은 측정값이 아니라 가정값이다. 읽기 한계 100만 회는 FLINT(arXiv 2608.25062)가 쓴 값과 같다.
넣지 않은 것: HBF에 쓰는 KV의 마모, 온도, Read Retry, Refresh로 느려지는 시간, P/E가 쌓이며 읽기 한계가 낮아지는 효과.
스텝 수 = 한 페이지의 최다 읽기 횟수(prefill 포함). 가중치 페이지는 반복마다 한 번 읽히기 때문이다.
"""
import csv, json, math
from pathlib import Path

DAY, YEAR = 86400, 365 * 86400
DEFAULTS = {"read_limit": 1e6, "pe_limit": 1e5, "retention_h": 24.0, "target_years": 5.0}
LABELS = {"read_limit": "읽기 한계", "pe_limit": "P/E 한계", "retention_h": "Retention", "target_years": "목표 수명"}
COLUMNS = ("read_limit", "pe_limit", "retention_h", "target_years", "steps", "step_ms", "block_reads_max", "block_reads_mean",
           "refresh_h", "refresh_limited_by", "life_days_max_block", "life_days_mean", "pe_per_mtoken_max_block", "pe_per_mtoken_mean",
           "read_limit_needed", "pe_limit_needed", "note")


def options(given):
    """화면이나 주소에서 온 값 → 소자 값. 빈칸은 기본값, 0 이하나 숫자가 아닌 값은 오류."""
    out = {}
    for k, d in DEFAULTS.items():
        v = given.get(k)
        try:
            x = d if v in (None, "") else float(v)
        except (TypeError, ValueError):
            x = math.nan
        if not (math.isfinite(x) and x > 0):
            raise ValueError(f"{LABELS[k]}는 0보다 큰 숫자여야 합니다")
        out[k] = x
    return out


def block_reads(path):
    """block_counts.csv → (가장 많이 읽힌 블록의 횟수, 합계)."""
    top = total = 0
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            n = int(row["read_pages"]); total += n; top = max(top, n)
    return top, total


def estimate(reads_per_s, o):
    """블록당 초당 읽기 횟수 → 간격(s), 정하는 쪽, 수명(s)."""
    reach, keep = o["read_limit"] / reads_per_s, o["retention_h"] * 3600
    gap = min(reach, keep)
    return gap, "읽기" if reach <= keep else "Retention", gap * o["pe_limit"]


def point(folder, metrics, total_blocks, o):
    """점 하나 → COLUMNS의 값. 계산할 수 없으면 ValueError."""
    f = Path(folder) / "block_counts.csv"
    if not f.is_file():
        raise ValueError("블록별 읽기 횟수가 없습니다. \"페이지별 횟수까지\"를 켜고 이 기기에서 돌린 점만 계산할 수 있습니다")
    m = metrics or {}
    steps, decode, ms = m.get("page_read_max"), m.get("decode_steps"), m.get("tpot_decode_ms")
    if not (steps and decode and ms):
        raise ValueError("디코드가 없거나 HBF를 읽지 않은 점입니다")
    top, total = block_reads(f)
    if total != m.get("hbf_page_reads"):
        raise ValueError(f"block_counts.csv의 합({total:,})이 HBF 읽기 수({m.get('hbf_page_reads') or 0:,})와 다릅니다")
    s = ms / 1e3; mean = total / total_blocks
    gap, by, life = estimate(top / steps / s, o); gap2, _, life2 = estimate(mean / steps / s, o)
    tokens = (m.get("throughput_tok_s") or 0) * (m.get("duration_s") or 0)
    wear = lambda g: steps * s / g / tokens * 1e6 if tokens else None
    need = o["target_years"] * YEAR / o["pe_limit"]            # 목표 수명에 필요한 간격 (s)
    notes = []
    if steps < decode or steps > 1.5 * decode + 2:
        notes.append(f"디코드 {decode}회인데 한 페이지의 최다 읽기가 {steps}회라 스텝 수가 맞지 않을 수 있음")
    if m.get("hbf_page_programs"):
        notes.append("HBF 쓰기가 있지만 그 마모는 넣지 않아 실제 수명은 더 짧음")
    return {**o, "steps": steps, "step_ms": ms, "block_reads_max": top, "block_reads_mean": mean, "refresh_h": gap / 3600, "refresh_limited_by": by,
            "life_days_max_block": life / DAY, "life_days_mean": life2 / DAY, "pe_per_mtoken_max_block": wear(gap), "pe_per_mtoken_mean": wear(gap2),
            "read_limit_needed": need * top / steps / s if need <= o["retention_h"] * 3600 else None, "pe_limit_needed": o["target_years"] * YEAR / gap, "note": "; ".join(notes)}


def sweep(run, st, o):
    """스윕의 끝난 점마다 {i, params, 값 또는 error}. run = 이 기기의 원본 폴더 (없으면 None)."""
    if run is None:
        raise ValueError("원본 폴더가 이 기기에 없습니다. 돌린 기기에서 계산하세요")
    if not st.get("finished"):                                  # 점이 끝난 직후에는 횟수 파일을 아직 쓰는 중일 수 있음
        raise ValueError("도는 중인 스윕입니다. 끝난 뒤에 계산하세요")
    out = []
    for p in st["points"]:
        if p.get("status") != "done":
            continue
        r = {"i": p["i"], "params": p.get("params") or {}}
        try:
            r.update(point(Path(run) / f"p{p['i']:03d}", p.get("metrics"), p["actual"]["hbf_total_blocks"], o))
        except (ValueError, KeyError, OSError) as e:
            r["error"] = str(e)
        out.append(r)
    return out


def to_csv(rows, axes, ran, sid):
    """결과 표 → CSV 글자. ran = 돌린 기기·걸린 시간·버전 (export_fields.run_csv)."""
    import io
    f = io.StringIO(); w = csv.writer(f)
    w.writerow(["sweep_id", "point", *axes, *COLUMNS, "error", *ran])
    for r in rows:
        w.writerow([sid, r["i"], *(r["params"].get(a) for a in axes), *(r.get(c) for c in COLUMNS), r.get("error", ""), *ran.values()])
    return f.getvalue()
