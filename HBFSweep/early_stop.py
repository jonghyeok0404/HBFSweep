"""0.8.21: 시간별 온도 기록과 일찍 멈춤·외삽. ServeLoop 원본은 고치지 않고 실행할 때만 끼워 넣는다.

온도 기록은 엔진 수정판(HBFSim <버전>-mod1, patches/hbfsim-<버전>-mod1.patch)이 HBFSIM_THERMAL_TRACE로 쓴다: <점 폴더>/thermal.hbf.csv, thermal.hbm.csv.
일찍 멈춤은 그 기록과 디코드 반복 시간을 보고, 아래를 모두 만족하면 정밀 계산을 멈추고 다음 반복부터 창의 평균 시간으로 채운다
(ServeLoop --sample-rate가 반복을 건너뛰는 방식과 같음: 쓰기만 실행하고 읽기는 뺌). 건너뛰는 동안 엔진은 온도와 제한 상태를 그대로 붙잡아 둔다.
처리 중인 요청이 끝나거나 새로 들어오면 그 반복부터 다시 정밀 계산하고, 조건을 다시 만족해야 또 멈춘다. 그래서 요청 구성이 바뀌는 구간은 외삽하지 않는다.

멈추는 조건 (창 = 바로 앞의 연속한 디코드 반복, window번 이상이면서 열 시정수 R×C 이상):
 1. 모든 HBF 스택의 온도 폭이 temp_c 이내
 2. 창 앞 절반과 뒤 절반의 평균 반복 시간 차이가 rate_pct 이내, 그리고 뚜렷한 추세가 있으면 구간 끝까지 이어도 평균이 rate_pct 넘게 달라지지 않음
 3. 창 안의 요청이 모두 같음
 4. 모든 스택이 창 내내 발열 제한 상태이거나, 모두 제한이 아니면서 지금 전력의 예상 정상 온도가 제한 온도보다 margin_c 이상 낮고 지금 온도와 temp_c 이내

<점 폴더>/early_stop.json: 멈췄는지, 못 멈춘 이유별 횟수, 잰 반복 수와 외삽한 반복 수, 구간마다 외삽에 쓴 값.
사용: python early_stop.py <점 폴더> [--set window=20 …] -- <serveloop 인자 …>
"""
import functools, json, math, os, re, runpy, sys
from collections import Counter
from pathlib import Path

NAME = "early_stop.json"
TRACE = "thermal"
DEFAULTS = {"window": 20, "temp_c": 1.0, "rate_pct": 1.0, "margin_c": 2.0}
LIMITS = {"window": (4, 1000), "temp_c": (0.01, 20), "rate_pct": (0.01, 20), "margin_c": (0, 40)}


def options(given=None):
    """기본값에 고친 값을 덮어쓴 설정. 모르는 이름이나 범위를 벗어난 값은 오류."""
    out = dict(DEFAULTS)
    for k, v in (given or {}).items():
        if k not in DEFAULTS:
            raise ValueError(f"일찍 멈춤 설정 이름이 잘못됨: {k}")
        v = float(v)
        if not LIMITS[k][0] <= v <= LIMITS[k][1]:
            raise ValueError(f"일찍 멈춤 {k}는 {LIMITS[k][0]}~{LIMITS[k][1]} 사이여야 함")
        out[k] = int(v) if k == "window" else v
    return out


def read_cfg(paths):
    kv = {}
    for p in paths:
        for line in Path(p).read_text().splitlines():
            line = line.split("#")[0].strip()
            if "=" in line:
                k, v = line.split("=", 1); kv[k.strip()] = v.strip()
    return kv


def slope_t(y):
    """(반복당 기울기, 기울기 ÷ 표준오차)."""
    n = len(y); mx, my = (n - 1) / 2, sum(y) / n
    sxx = sum((i - mx) ** 2 for i in range(n))
    b = sum((i - mx) * (v - my) for i, v in enumerate(y)) / sxx
    rss = sum((v - my - b * (i - mx)) ** 2 for i, v in enumerate(y))
    se = math.sqrt(rss / (n - 2) / sxx) if n > 2 else math.inf
    return b, (abs(b) / se if se else (math.inf if b else 0.0))


class Detector:
    """반복 기록과 온도 기록 → 멈춰도 되는지. ServeLoop 없이도 시험할 수 있게 따로 둠."""

    def __init__(self, cfg, opt):
        if cfg.get("hbf-thermal-enable") != "true" or cfg.get("package-thermal-enable") == "true":
            raise SystemExit("일찍 멈춤은 HBF 온도 계산을 켜고 패키지 열 모델을 끈 설정에서만 됨")
        g = lambda k: float(cfg[k])
        self.o, self.cfg = opt, cfg
        self.tau_ns = g("hbf-thermal-resistance-c-per-w") * g("hbf-thermal-capacitance-j-per-c") * 1e9
        self.stacks = int(cfg["hbf-stacks"])
        self.rows = [[] for _ in range(self.stacks)]      # 스택마다 (시각 ns, 온도, 상태, 에너지)
        self.iters = []                                   # 이어진 디코드 반복 (시작 ns, 끝 ns, 요청 id들)
        self.why = "아직 확인한 반복 없음"

    def sample(self, t_ns, stack, temp, mode, energy):
        self.rows[stack].append((t_ns, temp, mode, energy))

    def iteration(self, start, finish, ids, decode):
        if not decode or (self.iters and self.iters[-1][2] != ids):
            self.iters.clear()
        if decode:
            self.iters.append((start, finish, ids))

    def window(self):
        n = self.o["window"]
        while n <= len(self.iters):
            w = self.iters[-n:]
            if w[-1][1] - w[0][0] >= self.tau_ns:
                return w
            n += 1
        return None

    def check(self, ids, horizon):
        """ids = 다음 반복의 요청들, horizon = 이 구성이 이어질 최대 반복 수. 멈춰도 되면 외삽에 쓸 값, 아니면 None (이유는 self.why)."""
        o, w = self.o, self.window()
        if not self.iters or self.iters[-1][2] != ids:
            self.why = "동시 처리 요청이 막 바뀜"; return None
        if w is None:
            self.why = "디코드 반복이 아직 적거나 열 시정수보다 짧음"; return None
        dt = [b - a for a, b, _ in w]; h = len(dt) // 2; mean = sum(dt) / len(dt)
        rate = abs(sum(dt[-h:]) - sum(dt[:h])) / h / mean * 100
        if rate > o["rate_pct"]:
            self.why = f"반복 시간이 아직 바뀌는 중 (앞뒤 차이 {rate:.2f} %)"; return None
        b, t = slope_t(dt)
        bias = abs(b) * (horizon + len(dt)) / 2 / mean * 100
        if t > 3 and bias > o["rate_pct"]:
            self.why = f"반복 시간에 추세가 있어 끝까지 이으면 평균이 {bias:.2f} % 달라짐"; return None
        t0, t1 = w[0][0], w[-1][1]
        temps, modes, power = [], set(), []
        for rows in self.rows:
            r = [x for x in rows if t0 <= x[0] <= t1]
            if len(r) < 2:
                self.why = "창 안의 온도 기록이 모자람"; return None
            temps.append((min(x[1] for x in r), max(x[1] for x in r), r[-1][1])); modes |= {x[2] for x in r}
            power.append(sum(x[3] for x in r[1:]) / ((r[-1][0] - r[0][0]) * 1e-9))
        spread = max(b - a for a, b, _ in temps)
        if spread > o["temp_c"]:
            self.why = f"온도가 아직 움직임 (창 안 폭 {spread:.2f} °C)"; return None
        if 2 in modes:
            self.why = "심한 발열 제한(CATTRIP)이 섞임"; return None
        if len(modes) != 1:
            self.why = "발열 제한이 걸렸다 풀렸다 함"; return None
        limited = modes == {1}
        if not limited:
            g = lambda k: float(self.cfg.get(k, 0))
            for p, (_, _, now) in zip(power, temps):
                inf = g("hbf-thermal-ambient-c") + g("hbf-thermal-neighbor-heat-c") + (p + g("hbf-thermal-static-power-w")) * g("hbf-thermal-resistance-c-per-w")
                if inf > g("hbf-thermal-throttle-c") - o["margin_c"]:
                    self.why = f"아직 제한 전이지만 이대로면 {inf:.1f} °C까지 올라 제한에 가까움"; return None
                if abs(inf - now) > o["temp_c"]:
                    self.why = f"온도가 정상 온도 {inf:.1f} °C에 아직 못 미침"; return None
        self.why = ""
        cv = math.sqrt(sum((x - mean) ** 2 for x in dt) / (len(dt) - 1)) / mean * 100
        return {"iteration_ms": mean / 1e6, "window_iterations": len(dt), "window_ms": (t1 - t0) / 1e6, "stop_ms": t1 / 1e6,
                "throttled": limited, "half_difference_pct": rate, "iteration_cv_pct": cv, "temperature_spread_c": spread,
                "hbf_temperature_c": [round(x[2], 4) for x in temps], "hbf_power_w": [round(x, 4) for x in power]}


def install(d, cfg_paths, given=None):
    """ServeLoop의 실행기를 감싼다. PYTHONPATH = ServeLoop, 엔진은 온도 기록 수정판이어야 함."""
    import serveloop.engine as se
    import serveloop.hbfsim as sh
    import serveloop.run as sr
    from hbfsim_client.sampling import Decision, Sampler
    d = Path(d); opt = options(given)
    trace = Path(os.environ["HBFSIM_THERMAL_TRACE"] + ".hbf.csv")
    det = Detector(read_cfg(cfg_paths), opt)
    st = {"engine": None, "seg": None, "segs": [], "timed": 0, "skipped": 0, "pos": 0, "tail": "", "stratum": None, "why": Counter()}

    def follow():
        if not trace.exists():
            return
        with open(trace) as f:
            f.seek(st["pos"]); text = st["tail"] + f.read(); st["pos"] = f.tell()
        lines = text.split("\n"); st["tail"] = lines.pop()
        for x in lines:
            v = x.split(",")
            if v[0] != "time_ms":
                det.sample(float(v[0]) * 1e6, int(v[1]), float(v[2]), int(v[3]), float(v[-1]))

    class EarlyStop(Sampler):
        """멈춘 구간의 반복은 창 평균, 나머지는 모두 정밀 계산."""

        def decide(self, stratum):
            if not st["seg"]:
                st["stratum"] = stratum
                return super().decide(stratum)
            s = self._strata[st["stratum"]]; est = st["seg"]["iteration_ms"] * 1e6
            s.batches += 1; s.skipped += 1; s.assigned_ns += est
            x = Decision(len(self._decisions), st["stratum"], False, False, est)
            self._decisions.append(x)
            return x

        def report(self):
            r = super().report()
            # 층 평균에는 발열 제한 전 반복도 섞여 있어 원래 추정·신뢰구간은 맞지 않음
            r.update(estimate_ns=r["clock_ns"], standard_error_ns=None, confidence_interval_95_ns=[None, None], variance_known=False,
                     estimator="early_stop_window_mean_v1", early_stop=summary())
            return r

    def summary():
        return {"stopped": bool(st["segs"]), "options": opt, "iterations": st["timed"] + st["skipped"], "timed_iterations": st["timed"],
                "extrapolated_iterations": st["skipped"], "extrapolated_ms": sum(x["iterations"] * x["iteration_ms"] for x in st["segs"]),
                "not_stopped_reasons": dict(st["why"].most_common()), "segments": st["segs"]}

    run = se.ServeLoopEngine.run

    @functools.wraps(run)
    def run2(self):
        st["engine"] = self
        return run(self)

    orig = sh.HbfSimExecutor.execute

    @functools.wraps(orig)
    def execute(self, batch):
        e, sl = st["engine"], batch.schedule.slices
        ids = tuple(x.request_id for x in sl); decode = all(x.phase == "decode" for x in sl)
        if st["seg"] and not (decode and ids == st["ids"]):
            st["seg"] = None
        if not st["seg"] and decode:
            follow()
            left = min(e._by_id[i].request.output_tokens - e._by_id[i].emitted for i in ids)
            st["seg"] = det.check(ids, left)
            if st["seg"]:
                st["ids"] = ids; st["seg"].update(first_batch=batch.schedule.batch_id, iterations=0); st["segs"].append(st["seg"])
                print(f"early_stop: 반복 {batch.schedule.batch_id}부터 최대 {left}번을 {st['seg']['iteration_ms']:.3f} ms로 외삽", file=sys.stderr, flush=True)
            else:
                st["why"][re.sub(r"\s*\(.*\)", "", re.sub(r"[\d.]+ (°C|%)", r"… \1", det.why))] += 1
        out = orig(self, batch)
        if st["seg"]:
            st["skipped"] += 1; st["seg"]["iterations"] += 1
        else:
            st["timed"] += 1; det.iteration(out.batch_origin_ns, out.finish_ns, ids, decode)
        return out

    only_state = sh.state_only

    @functools.wraps(only_state)
    def state_only(batch, *, estimate_ns, frontier_id):      # "hold/": 이 반복 동안 온도를 붙잡아 두라는 표시 (엔진 수정판만 앎)
        return only_state(batch, estimate_ns=estimate_ns, frontier_id="hold/" + frontier_id)

    def finish():
        (d / NAME).write_text(json.dumps(summary(), ensure_ascii=False, indent=1))

    fmt = sr._format_ns
    sr._format_ns = lambda v: "unknown" if v is None else fmt(v)      # 외삽에는 신뢰구간이 없음
    sh.state_only = state_only
    se.ServeLoopEngine.run, sh.HbfSimExecutor.execute, sr.Sampler = run2, execute, EarlyStop
    return finish


if __name__ == "__main__":
    d, sep = Path(sys.argv[1]), sys.argv.index("--")
    given = dict(x.split("=", 1) for x in sys.argv[2:sep] if x != "--set")
    argv = sys.argv[sep + 1:]
    if "--sample-rate" in argv:
        sys.exit("일찍 멈춤과 --sample-rate는 함께 쓸 수 없음")
    os.environ.setdefault("HBFSIM_THERMAL_TRACE", str(d.resolve() / TRACE))
    if os.environ.get("HBFSWEEP_PROGRESS"):          # 앱의 전체 구동 진행률
        import run_progress
        run_progress.install(d)
    finish = install(d, [argv[i + 1] for i, x in enumerate(argv) if x == "--system"], given)
    sys.argv = ["serveloop"] + argv + ["--sample-rate", "1.0"]
    try:
        runpy.run_module("serveloop", run_name="__main__", alter_sys=True)
    finally:
        finish()
