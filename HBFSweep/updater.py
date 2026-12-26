"""앱 업데이트 (0.8.0): 배포용 Git 저장소에서 새 버전을 확인하고, 버튼을 눌렀을 때만 적용한다.

- 저장소 주소는 update_config.json. 비공개 저장소면 이 컴퓨터의 Git 로그인을 그대로 쓴다. 앱은 비밀번호·토큰을 읽거나 저장하지 않는다.
- 저장소 구조: releases.json (앱별 버전·바뀐 점) + <앱 이름>/ (앱 파일).
- 적용 순서: 받은 파일 검사 → 바뀌는 파일 백업 → 교체 → (엔진 조건이 바뀌었으면) install 다시 실행 → 앱 다시 시작. 실패하면 백업으로 되돌림.
- engines/ runs/ store/ exports/ runtimes/ .shared/ 와 기기 이름·설정·대기열은 건드리지 않는다.
"""
import hashlib, io, json, os, re, shutil, stat, subprocess, sys, tarfile, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONF, WORK = HERE / "update_config.json", HERE / ".update"
REPO, REF = WORK / "repo", "refs/hbfsweep/latest"
WINDOWS = os.name == "nt"
KEEP = {"engines", "runs", "store", "exports", "runtimes", ".update", ".shared", ".git", "device.txt", "settings.json", "shared.json", "queue.json"}   # 업데이트가 절대 쓰지 않는 이름
CHECK_EVERY_S = 6 * 3600


def vkey(v):
    m = re.match(r"\s*v?(\d+(?:\.\d+)*)", str(v))
    if not m:
        raise ValueError(f"버전 형식이 아님: {v!r}")
    return tuple(int(x) for x in m.group(1).split("."))


def engine_key(files):
    """엔진을 다시 빌드해야 하는지 보는 값: 고정 커밋, 패치, 빌드 방식 번호. files = {상대 경로: bytes}."""
    h = hashlib.sha256()
    ins = files.get("install.sh", b"").replace(b"\r\n", b"\n").decode("utf-8", "replace")
    h.update("\n".join(sorted(re.findall(r'^[A-Z_]+_REF=.*?:-([0-9a-f]{40})', ins, re.M))).encode())
    h.update(b"|" + files.get("ENGINE_RECIPE", b"").strip())
    for k in sorted(files):
        if k.startswith("patches/"):
            h.update(k.encode() + b"\0" + files[k].replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


class Updater:
    def __init__(self, app, current, busy, before_restart, restart):
        """busy() → 도는 스윕이 있는지, before_restart() → 대기열 멈춤, restart() → 앱 다시 시작(할 수 없으면 False)."""
        self.app, self.current, self.busy = app, current, busy
        self.before_restart, self.restart = before_restart, restart
        self.lock = threading.Lock()        # 확인·적용은 한 번에 하나
        self.st = {"state": "idle", "checked": None, "latest": None, "notes": [], "engine": False, "error": None, "error_kind": None,
                   "applying": False, "step": None, "log": "", "apply_error": None, "backup": None, "restart_needed": False}

    # ---- 설정 · git ------------------------------------------------------------
    def conf(self):
        try:
            c = json.loads(CONF.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            c = {}
        if os.environ.get("HBFSWEEP_UPDATE_REPO"):      # 시험용·다른 저장소 (예: 연구실 Git 서버)
            c = {**c, "repo": os.environ["HBFSWEEP_UPDATE_REPO"]}
        url, branch = str(c.get("repo") or "").strip(), str(c.get("branch") or "main").strip()
        if url.startswith("-") or not re.fullmatch(r"[A-Za-z0-9._/-]+", branch) or branch.startswith("-"):
            return "", "main"
        self.private = c.get("private") is True
        return url, branch

    def git(self, *args, **k):
        return run_git(REPO, *args, **k)

    # ---- 확인 ------------------------------------------------------------------
    def check(self, interactive=False):
        if not self.lock.acquire(blocking=False):
            return
        try:
            if self.st["applying"] or self.st["restart_needed"]:
                return
            url, branch = self.conf()
            if not url:
                self.st.update(state="unset", error=None, error_kind=None); return
            self.st["state"] = "checking"
            REPO.mkdir(parents=True, exist_ok=True)
            if not (REPO / ".git").exists():
                self.git("init", "--quiet")
            self.git("fetch", "--quiet", "--depth", "1", "--no-tags", url, f"+refs/heads/{branch}:{REF}", timeout=300 if interactive else 60, interactive=interactive)
            rel = json.loads(self.git("show", f"{REF}:releases.json"))["apps"].get(self.app)
            if not rel:
                raise UpdateError(f"배포 저장소에 {self.app} 이(가) 없음", "repo")
            latest = self.git("show", f"{REF}:{self.app}/VERSION").strip()
            if latest != rel["version"]:
                raise UpdateError(f"배포 저장소의 버전 표시가 서로 다름 ({latest} / {rel['version']})", "repo")
            newer = vkey(latest) > vkey(self.current)
            notes = [{"version": str(n.get("version")), "date": str(n.get("date") or ""), "notes": [str(x) for x in n.get("notes", [])]}
                     for n in rel.get("history", []) if vkey(n.get("version")) > vkey(self.current)]
            eng = newer and engine_key(self._remote_files()) != engine_key(local_files())
            self.st.update(state="available" if newer else "latest", latest=latest, notes=notes, engine=bool(eng), checked=time.time(), error=None, error_kind=None)
        except UpdateError as e:
            self.st.update(state="error", error=str(e), error_kind=e.kind, checked=time.time())
        except (KeyError, ValueError, TypeError, AttributeError, OSError) as e:
            self.st.update(state="error", error=f"배포 저장소 내용을 읽지 못함: {e}"[:300], error_kind="repo", checked=time.time())
        finally:
            self.lock.release()

    def _remote_files(self):
        """받아 둔 새 버전의 파일 {상대 경로: bytes}. 앱 폴더 밖을 가리키거나 보호된 이름이면 거부."""
        out = {}; self.modes = {}
        with tarfile.open(fileobj=io.BytesIO(self.git("archive", "--format=tar", f"{REF}:{self.app}", text=False, timeout=120))) as t:
            for m in t:
                if m.isdir() or m.type in (tarfile.XGLTYPE, tarfile.XHDTYPE):
                    continue
                parts = m.name.split("/")
                if (not m.isfile() or m.name.startswith("/") or "\\" in m.name or ":" in m.name or any(p in ("", ".", "..") for p in parts)
                        or parts[0].lower() in KEEP or parts[0].lower().startswith("backup_")):
                    raise UpdateError(f"허용되지 않는 파일이 들어 있음: {m.name}", "repo")
                out[m.name] = t.extractfile(m).read(); self.modes[m.name] = bool(m.mode & 0o100)
        return out

    def loop(self):
        if os.environ.get("HBFSWEEP_NO_UPDATE_CHECK"):
            return
        time.sleep(3)
        while True:
            self.check(False)
            time.sleep(CHECK_EVERY_S)

    def start(self):
        threading.Thread(target=self.loop, daemon=True).start()

    def view(self):
        url, _ = self.conf()
        return {**self.st, "app": self.app, "current": self.current, "repo": re.sub(r"//[^/@]*@", "//", url), "windows": WINDOWS,
                "platform": sys.platform, "private": getattr(self, "private", False), "busy": self.busy()}

    # ---- 적용 ------------------------------------------------------------------
    def apply(self):
        """시작만 하고 바로 돌아옴. 진행 상황은 view()."""
        if self.st["restart_needed"]:
            raise ValueError("이미 적용됨: 앱 창을 닫고 다시 실행하세요")
        if self.busy():
            raise ValueError("도는 스윕이 있어 업데이트할 수 없음: 끝나거나 중단한 뒤 다시 누르세요")
        if self.st["state"] != "available":
            raise ValueError("적용할 새 버전이 없음")
        if not self.lock.acquire(blocking=False):
            raise ValueError("이미 확인 또는 적용 중")
        self.st.update(applying=True, step="받은 파일 검사", apply_error=None, log="", backup=None)
        threading.Thread(target=self._apply, daemon=True).start()

    def _apply(self):
        bk = None; restarted = False
        try:
            new = self._remote_files(); latest = self.st["latest"]
            self._verify(new, latest)
            old = local_files()
            changed = [f for f, b in new.items() if not (HERE / f).is_file() or (HERE / f).read_bytes() != b]
            need_engine = engine_key(new) != engine_key(old)
            self.before_restart()
            self.st["step"] = "바뀌는 파일 백업"
            bk = HERE / f"backup_before_{re.sub(r'[^0-9A-Za-z.]', '_', latest)}_{time.strftime('%Y%m%d%H%M%S')}"
            bk.mkdir()
            existed = [f for f in changed if (HERE / f).is_file()]
            for f in existed:
                (bk / f).parent.mkdir(parents=True, exist_ok=True); shutil.copy2(HERE / f, bk / f)
            (bk / "update_manifest.json").write_text(json.dumps({"from": self.current, "to": latest, "changed": existed,
                "added": [f for f in changed if f not in existed]}, ensure_ascii=False, indent=1), encoding="utf-8")
            self.st["backup"] = bk.name
            self.st["step"] = "파일 교체"
            for f in changed:
                write_file(HERE / f, new[f], self.modes.get(f, False))
            if need_engine:
                self.st["step"] = "엔진 빌드 (몇 분 걸림)"
                self._install()
            self.st["step"] = "다시 시작"
            shutil.rmtree(WORK / "stage", ignore_errors=True)
            if self.restart():
                restarted = True
            else:
                self.st.update(restart_needed=True, step="끝: 앱 창을 닫고 다시 실행하세요")
        except Exception as e:  # noqa: BLE001
            msg = str(e)[:600] or type(e).__name__
            if bk is not None and (bk / "update_manifest.json").exists():
                try:
                    restore(bk); msg += "\n이전 버전 파일로 되돌렸습니다."
                except Exception as e2:  # noqa: BLE001
                    msg += f"\n되돌리기도 실패: {e2}. 백업 폴더 {bk.name}의 파일을 앱 폴더에 직접 복사하세요."
            self.st.update(apply_error=msg, step=None)
        finally:
            if not restarted:
                self.st["applying"] = False
            self.lock.release()

    def _verify(self, new, latest):
        for f in ("app.py", "index.html", "VERSION", "install.sh", "updater.py"):
            if f not in new:
                raise UpdateError(f"받은 파일에 {f} 이(가) 없음", "repo")
        if new["VERSION"].decode().strip() != latest or vkey(latest) <= vkey(self.current):
            raise UpdateError("받은 파일의 버전이 확인한 버전과 다름", "repo")
        stage = WORK / "stage"
        shutil.rmtree(stage, ignore_errors=True)
        for f, b in new.items():
            write_file(stage / f, b, self.modes.get(f, False))
            if f.endswith(".py"):
                compile(b, f, "exec")
        # 새 버전이 이 컴퓨터의 Python에서 뜨는지 (서버를 띄우지 않고 불러오기만)
        r = subprocess.run([sys.executable, "app.py", "--help"], cwd=str(stage), capture_output=True, timeout=60,
                           env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"})
        if r.returncode:
            raise UpdateError("새 버전이 이 컴퓨터에서 실행되지 않음: " + r.stderr.decode("utf-8", "replace").strip()[-300:], "repo")

    def _install(self):
        log = WORK / "install.log"
        cmd = (["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(HERE / "install.ps1")] if WINDOWS
               else ["/bin/bash", str(HERE / "install.sh")])
        with open(log, "wb") as f:
            p = subprocess.Popen(cmd, cwd=str(HERE), stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
            t0 = time.time()
            while p.poll() is None:
                time.sleep(1); self.st["log"] = tail(log)
                if time.time() - t0 > 3600:
                    p.kill(); p.wait()
                    raise UpdateError("엔진 빌드가 1시간을 넘어 멈춤", "engine")
        self.st["log"] = tail(log)
        if p.returncode:
            raise UpdateError("엔진 빌드 실패 (.update/install.log):\n" + tail(log, 6), "engine")


class UpdateError(Exception):
    def __init__(self, msg, kind):
        super().__init__(msg); self.kind = kind


def run_git(repo, *args, timeout=60, interactive=False, text=True, conf=(), data=None, ssh=None):
    """conf: git -c 설정, data: 표준 입력으로 넣을 bytes, ssh: 이 명령에만 쓸 ssh 명령. 공유 저장소(shared.py)도 씀."""
    exe = shutil.which("git")
    if not exe and WINDOWS:
        p = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git/cmd/git.exe"
        exe = str(p) if p.exists() else None
    if not exe:
        raise UpdateError("git을 찾지 못함", "git")
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", "LANGUAGE": "C"}
    if not interactive:                 # 자동 확인 때는 로그인 창을 띄우지 않음
        env.update({"GCM_INTERACTIVE": "never", "GIT_ASKPASS": "", "SSH_ASKPASS": "", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes"})
    if ssh:
        env["GIT_SSH_COMMAND"] = ssh
    cs = [x for c in ("core.autocrlf=false", "core.askPass=", *conf) for x in ("-c", c)]
    try:
        r = subprocess.run([exe, *cs, "-C", str(repo), *args], capture_output=True, timeout=timeout, env=env,
                           **({"input": data} if data is not None else {"stdin": subprocess.DEVNULL}), **({"creationflags": 0x08000000} if WINDOWS else {}))
    except subprocess.TimeoutExpired:
        raise UpdateError("시간 안에 응답이 없음 (인터넷 연결 또는 로그인 창 확인)", "network") from None
    if r.returncode:
        err = r.stderr.decode("utf-8", "replace"); e = git_error(err); e.raw = err
        raise e
    return r.stdout.decode("utf-8", "replace") if text else r.stdout


def git_error(err):
    e = err.lower(); last = (err.strip().splitlines() or ["?"])[-1][:300]
    if any(x in e for x in ("could not read username", "could not read password", "authentication failed", "terminal prompts disabled", "repository not found",
                            "permission denied", "error: 403", "error: 401", "user interaction is not allowed", "interactivity has been disabled")):
        return UpdateError("배포 저장소에 접근할 수 없음: 주소가 바뀌었거나, 비공개라면 GitHub 로그인이 필요함", "login")
    if any(x in e for x in ("could not resolve", "unable to access", "timed out", "connection", "network")):
        return UpdateError("배포 저장소에 연결하지 못함 (인터넷 확인): " + last, "network")
    if "couldn't find remote ref" in e:
        return UpdateError("배포 저장소가 비어 있음 (아직 올린 버전이 없음)", "repo")
    return UpdateError("git 오류: " + last, "git")


def local_files():
    """엔진 조건을 비교할 때 쓰는 지금 설치된 파일."""
    out = {f: (HERE / f).read_bytes() for f in ("install.sh", "ENGINE_RECIPE") if (HERE / f).is_file()}
    out.update({f"patches/{p.name}": p.read_bytes() for p in (HERE / "patches").glob("*") if p.is_file()})
    return out


def write_file(path, data, executable):
    """옆에 쓰고 한 번에 바꿔치기. 읽기 전용이던 파일은 읽기 전용으로 되돌림."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ro = path.exists() and not os.access(path, os.W_OK)
    tmp = path.with_name(path.name + ".new")
    tmp.write_bytes(data)
    if not WINDOWS:
        os.chmod(tmp, 0o755 if executable else 0o644)
    if ro and WINDOWS:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    for k in range(10):                     # Windows: 백신 등이 잠깐 잡고 있으면 다시 시도
        try:
            os.replace(tmp, path); break
        except PermissionError:
            if k == 9:
                raise
            time.sleep(0.5)
    if ro:
        os.chmod(path, os.stat(path).st_mode & ~0o222)


def restore(bk):
    m = json.loads((bk / "update_manifest.json").read_text(encoding="utf-8"))
    for f in m["changed"]:
        write_file(HERE / f, (bk / f).read_bytes(), bool((bk / f).stat().st_mode & 0o100))
    for f in m["added"]:
        (HERE / f).unlink(missing_ok=True)


def tail(path, n=12):
    try:
        b = path.read_bytes()[-6000:]
    except OSError:
        return ""
    s = b.decode("utf-16-le", "replace") if b.count(0) > len(b) // 4 else b.decode("utf-8", "replace")
    return "\n".join(s.replace("\r", "\n").strip().splitlines()[-n:])
