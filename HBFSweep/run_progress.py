"""0.8.8: 전체 구동의 진행률 기록. ServeLoop을 그대로 실행하면서 반복이 끝날 때마다 센 값을 파일에 적는다 (엔진·ServeLoop 원본 무수정, 결과값 동일).

사용: python run_progress.py <점 폴더> -- <serveloop 인자 …>   (횟수 기록을 켠 실행은 plane_count.py가 install()을 부름)
<점 폴더>/progress.json: batches 끝난 반복 수, tokens 나온 출력 토큰 수, elapsed 첫 반복부터 지난 초. 2초에 한 번만 쓴다.
"""
import functools, json, os, runpy, sys, time
from pathlib import Path

NAME = "progress.json"


def install(d, every=2.0):
    import serveloop.hbfsim as sh                # PYTHONPATH = ServeLoop
    orig, f = sh.HbfSimExecutor.execute, Path(d) / NAME
    st = {"batches": 0, "tokens": 0, "t0": None, "last": 0.0}

    @functools.wraps(orig)
    def execute(self, batch):
        if st["t0"] is None:
            st["t0"] = time.time()
        out = orig(self, batch)
        st["batches"] += 1
        st["tokens"] += sum(1 for x in batch.schedule.slices if x.emits_output)
        now = time.time()
        if now - st["last"] >= every:
            st["last"] = now
            try:                                 # 기록이 실패해도 시뮬레이션은 계속
                tmp = f.with_suffix(".tmp")
                tmp.write_text(json.dumps({"batches": st["batches"], "tokens": st["tokens"], "elapsed": round(now - st["t0"], 1)}))
                os.replace(tmp, f)
            except OSError:
                pass
        return out

    sh.HbfSimExecutor.execute = execute
    fix_report()


def fix_report():
    """표본 집계 오류를 피함: 건너뛴 반복 바로 뒤의 반복은 재기만 하고 추정에서 빼는데(warm-up), 어떤 층의 반복이 모두 그런 것뿐이면
    ServeLoop의 report()가 다 돈 뒤에 "a stratum without a counted observation"으로 끝나 결과가 안 남음. 요청이 새로 들어올 때 흔함.
    그런 층은 건너뛴 반복이 없어 잰 값이 곧 정확한 값이므로, 보고할 때만 잰 값을 그대로 씀. 시뮬레이션과 다른 층의 추정은 바뀌지 않음."""
    from hbfsim_client.sampling import Sampler
    observe, report = Sampler.observe, Sampler.report

    @functools.wraps(observe)
    def observe2(self, decision, elapsed_ns):
        observe(self, decision, elapsed_ns)
        sq = self.__dict__.setdefault("_timed_squares", {})
        sq[decision.stratum] = sq.get(decision.stratum, 0.0) + elapsed_ns * elapsed_ns

    @functools.wraps(report)
    def report2(self):
        for k, s in self._strata.items():
            if s.counted == 0 and s.skipped == 0 and s.timed:
                s.counted, s.sum_ns, s.sum_squares = s.timed, s.timed_ns, self._timed_squares[k]
        return report(self)

    Sampler.observe, Sampler.report = observe2, report2


def read(d):
    """가장 최근 진행 기록. 연구판 열 루프는 반복 폴더(k0, k1 …) 안에 있음. 없으면 None."""
    fs = [f for f in (Path(d) / NAME, *Path(d).glob("k[0-9]*/" + NAME)) if f.is_file()]
    try:
        return json.loads(max(fs, key=lambda f: f.stat().st_mtime).read_text()) if fs else None
    except (OSError, ValueError):
        return None


def work(requests, prompt, output, batch=32, chunk=2048):
    """전체 구동 한 점의 일의 양. 반복 수는 동시에 도는 요청 수에 달려 있어 범위로만 앎 (최소 = 항상 batch개씩, 최대 = 하나씩)."""
    each = -(-prompt // chunk) + output - 1       # 마지막 prefill 반복이 첫 토큰을 냄
    return {"requests": requests, "tokens": requests * output, "batches_min": -(-requests // batch) * each, "batches_max": requests * each}


if __name__ == "__main__":
    install(sys.argv[1])
    sys.argv = ["serveloop"] + sys.argv[sys.argv.index("--") + 1:]
    runpy.run_module("serveloop", run_name="__main__", alter_sys=True)
