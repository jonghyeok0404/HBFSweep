#!/usr/bin/env python3
"""구동 시간 모음: 실행 옵션, 병렬 수, 구동 시간만 runtimes.csv 한 파일에 모으고, 그 기록으로 예상 시간을 계산한다.
앱(app.py)이 스윕이 끝날 때와 앱을 켤 때 collect(), 실행 화면에서 estimate_rows()를 부른다. 결과를 지워도 이 기록은 남는다.
기록은 이 컴퓨터의 앱 폴더 안 runtimes/ 에만 있고 어디로도 보내지 않는다 (환경변수 HBFSWEEP_RUNTIMES로 다른 폴더를 고를 수 있음).
"""
import argparse, contextlib, csv, datetime as dt, heapq, json, os, statistics as st, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
COLS = ["key", "edition", "device", "cpu", "cpu_cores", "app", "hbfsim", "serveloop", "sweep_id", "point", "plan", "started", "status",
        "model", "mode", "cost", "policy", "workload", "kv_cold", "hbm_stacks", "hbf_stacks", "counts", "page_counts", "sample_rate", "work",
        "sweep_points", "workers", "parallel", "other_parallel_max", "run_s", "cpu_s", "sweep_wall_s", "hbf_page_reads",
        "multi_run", "params", "options", "source"]
WORK = ("requests", "stream_requests", "full_requests", "snap_output_tokens", "snap_suffix_tokens", "engine_steps", "engine_batch",
        "scenario")
SKIP = {"model", "request_mode", "sim_cost", "policy", "workload", "kv_cold", "counts", "page_counts", "sample_rate", "plan",
        "workers", "axes", "fixed", "chart", *WORK}
ORDER = {"running": 0, "queued": 0, "cancelled": 1, "invalid": 1, "failed": 1, "done": 2}


def folder():
    e = os.environ.get("HBFSWEEP_RUNTIMES")
    return Path(e) if e else HERE / "runtimes"


@contextlib.contextmanager
def locked(d, wait=40):
    """두 앱이나 앱과 명령이 동시에 고쳐 쓰지 않게. 30초 넘은 잠금은 꺼진 프로그램이 남긴 것으로 봄 (쓰는 데는 1초도 안 걸림)."""
    d.mkdir(parents=True, exist_ok=True); f, t0 = d / ".lock", time.time()
    while True:
        try:
            os.close(os.open(f, os.O_CREAT | os.O_EXCL | os.O_WRONLY)); break
        except (FileExistsError, PermissionError):      # Windows는 막 지워지는 파일이면 PermissionError
            with contextlib.suppress(OSError):
                if time.time() - f.stat().st_mtime > 30:
                    f.unlink(); continue
            if time.time() - t0 > wait:
                raise OSError("다른 프로그램이 구동 시간 기록을 쓰는 중")
            time.sleep(.1)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            f.unlink()


def js(o):
    return json.dumps(o, ensure_ascii=False, sort_keys=True) if o else ""


def iso(t):
    if isinstance(t, str):
        return t
    return dt.datetime.fromtimestamp(t).astimezone().isoformat(timespec="seconds") if t else ""


def b(v):
    return "" if v is None else str(bool(v)).lower()


def options(s):
    cost = s.get("sim_cost") if s.get("request_mode") != "simple" else ""    # simple은 정밀도 설정이 적용되지 않음
    return {"model": (s.get("model") or "").removesuffix(".json"), "mode": s.get("request_mode"), "cost": cost, "policy": s.get("policy"),
            "workload": s.get("workload"), "kv_cold": s.get("kv_cold"), "counts": b(s.get("counts")), "page_counts": b(s.get("page_counts")),
            "sample_rate": s.get("sample_rate"), "work": js({k: s[k] for k in WORK if s.get(k) not in (None, "", False)}),
            "options": js({k: v for k, v in s.items() if k not in SKIP and k != "params" and v not in (None, "")})}


def from_store(edition, f):
    with open(f, encoding="utf-8") as fp:
        return from_record(edition, json.load(fp), f)


def from_record(edition, d, f=""):
    """저장소 기록 하나 → 점마다 한 줄."""
    s, m, e = d["spec"], d.get("machine") or {}, d.get("engines") or {}
    n = len(d["points"])
    for p in d["points"]:
        u = p.get("usage") or {}
        stack = lambda k: (p.get("actual") or {}).get(k, (p.get("params") or {}).get(k))
        steps = sum(x.get("cpu_s") or 0 for x in (u.get("steps") or {}).values())
        yield {**options(s), "key": f"{d['device']}/{d['id']}/{p['i']}", "edition": edition, "device": d["device"], "cpu": m.get("cpu"),
               "cpu_cores": m.get("cpus"), "app": e.get("app"), "hbfsim": e.get("hbfsim"), "serveloop": e.get("serveloop"),
               "sweep_id": d["id"], "point": p["i"], "plan": s.get("plan"), "started": iso(d.get("started")), "status": p["status"],
               "sweep_points": n, "workers": d.get("workers"), "parallel": min(n, d["workers"]) if d.get("workers") else None,
               "run_s": p.get("sec"), "cpu_s": u.get("cpu_s"), "sweep_wall_s": d.get("wall_s"),
               "hbf_page_reads": (p.get("metrics") or {}).get("hbf_page_reads"),
               "multi_run": "true" if u.get("cpu_s") and u["cpu_s"] > steps * 1.2 + 2 else "",
               "hbm_stacks": stack("hbm_stacks"), "hbf_stacks": stack("hbf_stacks"), "params": js(p.get("params")), "source": Path(f).name,
               "_span": (d.get("started"), d.get("finished"), bool(d.get("resumed")))}


def load(d=None):
    f = (d or folder()) / "runtimes.csv"
    if not f.exists():
        return {}
    with open(f, encoding="utf-8-sig", newline="") as fp:
        return {r["key"]: r for r in csv.DictReader(fp)}


def save(rows, d):
    f = d / "runtimes.csv"; tmp = d / f".runtimes.{os.getpid()}.tmp"
    with open(tmp, "w", newline="", encoding="utf-8-sig") as fp:
        w = csv.DictWriter(fp, COLS, extrasaction="ignore", restval=""); w.writeheader()
        w.writerows(sorted(rows.values(), key=lambda r: (r["started"] or "", r["sweep_id"] or "", int(r["point"] or 0))))
    for i in range(10):
        try:
            return tmp.replace(f)
        except OSError:                   # Windows: 예상 시간 계산이 막 읽는 중이면 곧 풀림. 엑셀로 열어 둔 동안은 못 바꾸니 다음 스윕이 끝날 때 다시 합침
            if i == 9:
                tmp.unlink(missing_ok=True); raise
            time.sleep(.2)


def merge(rows, new):
    """이미 있는 줄은 지우지 않음. 더 끝난 상태의 값이 이기고, 빈칸은 다른 쪽 값으로 채움."""
    new = {c: "" if new.get(c) is None else str(new[c]) for c in COLS}
    old = rows.get(new["key"])
    if old:
        hi, lo = (new, old) if ORDER.get(new["status"], 0) >= ORDER.get(old["status"], 0) else (old, new)
        new = {c: hi.get(c) or lo.get(c) or "" for c in COLS}
    rows[new["key"]] = new


def collect(store, d=None, log=lambda *a: None):
    """저장소 폴더의 기록을 읽어 합침 → (전체 줄 수, 새 줄 수). 원본 기록은 읽기만 함."""
    d, spans, got = d or folder(), {}, []
    for f in sorted(Path(store).glob("*/*.json")):
        try:
            got += list(from_store("official", f))
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as e:       # 깨진 기록 하나 때문에 나머지를 못 모으지 않게
            log("건너뜀:", f, e)
    for r in got:
        spans[r["sweep_id"]] = (*r["_span"], r["parallel"] or 0)
    for r in got:
        a, z, resumed = r.pop("_span")
        # 같은 때 돌던 다른 스윕의 병렬 수 합(최대로 잡은 값). 이어서 한 스윕은 중간에 쉰 때를 알 수 없어 빈칸
        if a and z and not resumed:
            r["other_parallel_max"] = sum(p for i, (x, y, rs, p) in spans.items() if i != r["sweep_id"] and x and y and not rs and x < z - 1 and y > a + 1)
    with locked(d):
        rows = load(d); before = len(rows)
        for r in got:
            merge(rows, r)
        save(rows, d)
    return len(rows), len(rows) - before


# ---- 예상 시간 ---------------------------------------------------------------------
def slow(p):
    """동시에 p점을 돌릴 때 점 하나가 느려지는 배수 (대략). 병렬 수가 다른 기록을 견줄 때만 씀."""
    return 1 + 0.069 * (max(1, p) - 1)


def features(r):
    """걸리는 시간을 정하는 조건. 앞 묶음이 다르면 비교하지 않고, 뒤 묶음(집계 로그, 엔진)만 다르면 근거 부족으로 씀."""
    w = json.loads(r.get("work") or "{}"); p = json.loads(r.get("params") or "{}"); mode = r.get("mode")
    use = {"simple": ("requests",), "snapshot": ("stream_requests", "snap_output_tokens", "snap_suffix_tokens"),
           "full": ("full_requests",), "engine": ("engine_steps", "engine_batch", "scenario")}.get(mode, WORK)
    w = {k: w.get(k) for k in use}
    if mode == "engine":
        w["engine_batch"] = w.get("engine_batch") or 32
    def flat(v):                                  # 개발자 모드는 글자("64"), 기본 실행은 숫자(64)로 남으므로 같은 꼴로 맞춤
        if isinstance(v, dict):
            return {k: flat(x) for k, x in v.items() if x not in (None, "")}
        try:
            return float(v)
        except (TypeError, ValueError):
            return v or None
    w = flat({k: v for k, v in w.items() if v not in (None, "")})
    num = lambda v: float(v) if v not in (None, "") else None
    main = (r.get("model"), mode, js(w), "" if mode == "engine" else r.get("policy"), "" if mode == "simple" else r.get("workload"),
            num(r.get("sample_rate")) if mode == "full" else None, num(r.get("hbm_stacks") or p.get("hbm_stacks")), num(r.get("hbf_stacks") or p.get("hbf_stacks")),
            num(p.get("batch")) or 32.0)
    return main, (r.get("counts") or "false", r.get("page_counts") or "false"), (r.get("hbfsim") or "", r.get("serveloop") or "", json.loads(r.get("options") or "{}").get("hbf_stack") or "256")


# 범위 = 맞는 스윕들의 점당 시간 최소~최대를 넓힌 것 (one: 맞는 스윕이 하나뿐일 때). 배수는 지난 스윕의 시간을 맞혀 보며 정함
SPREAD = {"same": (0.75, 1.35), "one": (0.65, 1.75), "weak": (0.55, 1.8)}


def estimate_rows(want, records, workers, cpu=None, device=None):
    """want: 돌릴 점들(from_record 모양). 돌려주는 값: {"level": "same"|"weak"|"none", "lo","mid","hi"(초), "records","sweeps","why":[…]}"""
    par, why, spans = max(1, min(workers, len(want))), set(), []
    pool = {}
    for r in records:
        if r.get("status") != "done" or not r.get("run_s") or not r.get("parallel"):
            continue
        if r.get("device") != device or (r.get("cpu") and cpu and r["cpu"] != cpu):
            continue                                   # 다른 컴퓨터의 시간(가져온 기록)은 쓰지 않음
        try:
            m, *soft = features(r)
        except (ValueError, TypeError, AttributeError):
            continue
        pool.setdefault(m, []).append((soft, r))
    cache = {}
    for x in want:
        m, *soft = features(x); k = (m, *map(str, soft))
        if k not in cache:
            c = pool.get(m, [])
            tests = [(0, "횟수 집계 설정이 다른 기록"), (1, "다른 엔진 버전의 기록")]
            near = lambda r: 1 / 1.3 <= slow(par) / slow(int(r["parallel"])) <= 1.3        # 1점과 4점, 11점과 17점은 비슷한 것으로 봄
            best, notes = None, []
            for drop in ((), (1,), (0,), (0, 1)):      # 조건을 하나씩 풀어 가며 가장 비슷한 묶음을 찾음
                g = [r for s, r in c if all(s[i] == soft[i] for i, _ in tests if i not in drop)]
                if g:
                    close = [r for r in g if near(r)]
                    best = close or g
                    notes = [t for i, t in tests if i in drop] + ([] if close else ["병렬 수가 다른 기록"])
                    break
            if best:
                by = {}
                for r in best:
                    by.setdefault(r["sweep_id"], []).append(float(r["run_s"]) * slow(par) / slow(int(r["parallel"])))
                cache[k] = (sorted(st.median(v) for v in by.values()), {r["key"] for r in best}, set(by), notes)
            else:
                cache[k] = None
        spans.append(cache[k])
    if not want or any(s is None for s in spans):
        return {"level": "none", "why": ["비슷한 기록이 없음"]}
    recs, sweeps = set(), set()
    for _, rr, ss, notes in spans:
        recs |= rr; sweeps |= ss; why |= set(notes)
    level = "weak" if why else "same"
    a, z = SPREAD["one" if level == "same" and len(sweeps) == 1 else level]
    cut = lambda v: len(v) // 4                         # 스윕이 넷 이상이면 양 끝 1/4은 빼고 봄 (겹쳐 돌아 부푼 기록 하나가 범위를 늘리지 않게)
    lo, mid, hi = (_makespan([f(s[0]) for s in spans], par) for f in (lambda v: v[cut(v)] * a, st.median, lambda v: v[-1 - cut(v)] * z))
    return {"level": level, "lo": round(lo, 1), "mid": round(mid, 1), "hi": round(hi, 1), "records": len(recs), "sweeps": len(sweeps), "why": sorted(why)}


def _makespan(secs, par):
    """점을 차례로 par개씩 동시에 돌릴 때 전체 시간."""
    h = [0.0] * par
    for s in secs:
        heapq.heappush(h, heapq.heappop(h) + s)
    return max(h)


# ---- 명령줄 -----------------------------------------------------------------------
def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); s = p.add_subparsers(dest="c", required=True)
    s.add_parser("collect", help="저장된 결과에서 구동 시간만 모음 (앱이 스윕 끝과 켤 때 자동으로 함)")
    p.parse_args()
    n, new = collect(HERE / "store", log=print); print(f"{folder() / 'runtimes.csv'}: {n}줄 (새로 {new}줄)")


if __name__ == "__main__":
    main()
