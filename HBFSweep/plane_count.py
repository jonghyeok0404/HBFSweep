"""0.7.0: ServeLoop을 그대로 실행하면서 HBFSim 세션에 plane 단위 물리 heatmap과 마모 기록 위치를 켜 준다 (엔진·ServeLoop 원본 무수정).

사용: python plane_count.py <점 폴더> <plane 수> -- <serveloop 인자 …>
- heatmap 스트림(배치마다 bin별 read/write/erase 바이트 증분)은 macOS·Linux에서는 이름 있는 파이프로 받아 바로 더하므로 큰 파일이 남지 않음.
  Windows는 파일로 받은 뒤 더하고 파일은 그대로 둔다.
- 마모 기록(블록별 지우기 누적)은 <점 폴더>/wear/ 에 쓰게 함 (켜지 않으면 엔진이 ServeLoop/out/hbf-wear 에 씀).
- 끝나면 <점 폴더>/heat_sum.json (bin별 합계)을 남긴다. 파일 정리는 앱(counts.py)이 한다.
"""
import functools, json, os, runpy, sys, threading
from pathlib import Path

d, bins = Path(sys.argv[1]), int(sys.argv[2])
argv = sys.argv[sys.argv.index("--") + 1:]
acc = {k: [0] * bins for k in ("read", "write", "erase", "gc_write")}
acc["events"] = 0
acc["timeline"] = []          # 배치마다 (끝난 시각 ns, 읽기·쓰기·지우기 바이트 합)


def consume(fp):
    for line in fp:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("kind") == "header":
            continue
        for k in ("read", "write", "erase", "gc_write"):
            v = e.get(k)
            if v and len(v) == bins:
                a = acc[k]
                for i, x in enumerate(v):
                    if x:
                        a[i] += x
        acc["events"] += 1
        acc["timeline"].append([e.get("finish_ns"), sum(e.get("read") or []), sum(e.get("write") or []), sum(e.get("erase") or [])])


heat, reader = d / "heat.jsonl", None
if os.name != "nt":
    # 이름 있는 파이프는 macOS·Linux 자체 파일 시스템에서만 됨. WSL의 /mnt/c(Windows 드라이브)나
    # 네트워크 드라이브 등에서는 mkfifo가 실패하므로 그때는 Windows처럼 파일로 받는다.
    try:
        os.mkfifo(d / "heat.pipe")
        heat = d / "heat.pipe"
    except (OSError, AttributeError) as e:
        print(f"plane_count: 파이프를 만들 수 없어 파일로 받음 ({e})", file=sys.stderr)
    if heat.name == "heat.pipe":
        def run_reader():
            with open(heat, "r") as fp:     # 엔진이 쓰기로 열 때까지 기다림
                consume(fp)
        reader = threading.Thread(target=run_reader, daemon=True); reader.start()

import hbfsim_client.simulation_session as ss    # noqa: E402  (PYTHONPATH = ServeLoop)
orig = ss.SimulationSession.__init__


@functools.wraps(orig)
def patched(self, *a, **k):
    if k.get("enable_hbf", True):
        k.setdefault("hbf_physical_heatmap", heat)
        k.setdefault("hbf_physical_heatmap_bins", bins)
        k.setdefault("hbf_wear_output_prefix", d / "wear" / "wear")
    return orig(self, *a, **k)


ss.SimulationSession.__init__ = patched
if os.environ.get("HBFSWEEP_PROGRESS"):      # 전체 구동: 진행률도 기록
    import run_progress
    run_progress.install(d)
sys.argv = ["serveloop"] + argv
code = 0
try:
    runpy.run_module("serveloop", run_name="__main__", alter_sys=True)
except SystemExit as e:
    code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
finally:
    if reader is not None:
        if not reader.is_alive() or reader.ident is None:
            pass
        else:
            try:                         # 세션이 파이프를 열지 않았으면(HBF 없음) 열어서 풀어 줌
                fd = os.open(heat, os.O_WRONLY | os.O_NONBLOCK)
                os.close(fd)
            except OSError:
                pass
            reader.join(timeout=60)
    elif heat.exists():
        with open(heat) as fp:
            consume(fp)
    (d / "heat_sum.json").write_text(json.dumps(acc, separators=(",", ":")))
sys.exit(code)
