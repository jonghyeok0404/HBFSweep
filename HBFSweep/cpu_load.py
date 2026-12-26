"""0.8.14 / 연구판 0.9.6: 앱이 도는 기기의 CPU 부하율 (화면 표시용). 스윕과 결과에는 쓰지 않는다.

Mac은 macmon이 있으면 macmon에서, 없거나 실패하면 운영체제의 누적 시간에서 구한다. Linux와 Windows는 운영체제 값.
화면이 물어볼 때만 재고, 어떤 방법도 안 되면 None을 돌려 화면에서 숨긴다.
"""
import ctypes, json, os, shutil, subprocess, sys, threading, time

SPAN_S = 0.5            # 한 번 잴 때 보는 구간
KEEP_S = 2.0            # 여러 화면이 함께 물어도 이 안에는 다시 재지 않음
MACMON_RETRY_S = 300    # macmon이 실패하면 이만큼은 운영체제 값을 씀

_LOCK = threading.Lock()
_last = (None, None)    # (잰 시각, 값)
_macmon_after = 0.0


def find_macmon():
    # 더블클릭으로 켠 앱은 PATH에 Homebrew 폴더가 없을 수 있음
    return shutil.which("macmon") or next((p for p in ("/opt/homebrew/bin/macmon", "/usr/local/bin/macmon") if os.access(p, os.X_OK)), None)


def parse_macmon(line):
    """macmon pipe 한 줄 → 0~100. cpu_active_ratio는 코어가 일한 시간의 비율(활성 상태 보기와 같은 뜻).
    cpu_usage_pct는 클럭까지 곱한 값이라 쓰지 않는다. 옛 macmon처럼 항목이 없으면 KeyError."""
    v = float(json.loads(line)["cpu_active_ratio"])
    if not 0 <= v <= 1.001:
        raise ValueError(v)
    return min(100.0, v * 100)


def macmon_pct():
    global _macmon_after
    exe = find_macmon()
    if not exe or time.monotonic() < _macmon_after:
        return None
    try:
        r = subprocess.run([exe, "pipe", "-s", "1", "-i", str(int(SPAN_S * 1000))], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
        return parse_macmon(r.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError):
        _macmon_after = time.monotonic() + MACMON_RETRY_S
        return None


def parse_proc_stat(line):
    """/proc/stat 첫 줄 → (일한 시간, 전체). iowait는 쉬는 시간. guest는 user에 이미 들어 있어 앞의 8칸만 더함."""
    v = [int(x) for x in line.split()[1:9]]
    return sum(v) - v[3] - (v[4] if len(v) > 4 else 0), sum(v)


def _ticks_linux():
    with open("/proc/stat") as f:
        return parse_proc_stat(f.readline())


def _ticks_mac():
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib"); lib.mach_host_self.restype = ctypes.c_uint
    v = (ctypes.c_uint * 4)(); n = ctypes.c_uint(4)                            # user, system, idle, nice
    if lib.host_statistics(ctypes.c_uint(lib.mach_host_self()), 3, v, ctypes.byref(n)):     # 3 = HOST_CPU_LOAD_INFO
        raise OSError("host_statistics")
    return sum(v) - v[2], sum(v)


def _ticks_win():
    t = [ctypes.c_ulonglong() for _ in range(3)]                               # idle, kernel(idle 포함), user
    if not ctypes.windll.kernel32.GetSystemTimes(*map(ctypes.byref, t)):
        raise OSError("GetSystemTimes")
    idle, kernel, user = (x.value for x in t)
    return kernel + user - idle, kernel + user


def os_pct():
    ticks = {"darwin": _ticks_mac, "win32": _ticks_win}.get(sys.platform, _ticks_linux)
    try:
        b0, t0 = ticks(); time.sleep(SPAN_S); b1, t1 = ticks()
    except (OSError, ValueError, IndexError, AttributeError):
        return None
    return min(100.0, max(0.0, 100 * (b1 - b0) / (t1 - t0))) if t1 > t0 else None


def view():
    global _last
    with _LOCK:
        if _last[0] is None or time.monotonic() - _last[0] > KEEP_S:
            pct, src = (macmon_pct() if sys.platform == "darwin" else None), "macmon"
            if pct is None:
                pct, src = os_pct(), "운영체제"
            _last = (time.monotonic(), {"pct": None if pct is None else round(pct, 1), "source": src if pct is not None else None})
        return _last[1]
