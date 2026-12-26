"""공유 저장소 보기 (0.8.11): 결과 전용 Git 저장소의 폴더와 결과를 결과 저장소 화면에서 읽기만 한다.

- 주소: 환경변수 HBFSWEEP_SHARED_REPO > shared.json(화면에서 바꾼 값) > update_config.json의 results_repo(배포 기본값).
- 로그인: 이 컴퓨터의 git 로그인을 그대로 쓴다. 안 되면 GitHub CLI(gh)의 로그인을 쓴다. 앱은 토큰을 읽거나 저장하거나 기록하지 않는다.
- 저장소 구조: 최상위 폴더 하나 = 화면의 폴더 하나. 그 안(하위 폴더 포함)의 .json 가운데 앱의 결과 기록, "내보내기" 묶음, JSON 내보내기(_state.json)를 찾는다.
- 받은 것은 .shared/repo 에만 두고 store/ 에는 섞지 않는다. 올리기는 share_save.py (기본 꺼짐).
- 여럿이 쓰는 컴퓨터에는 개인 로그인 대신 배포 키(.shared/deploy_key, 이 저장소 하나만 열림)를 둘 수 있다. 있으면 먼저 쓴다.
- 남이 올린 내용이므로 형식이 맞지 않는 기록은 빼고 개수만 알린다.
"""
import copy, hashlib, json, math, os, re, shlex, shutil, subprocess, sys, threading, time, zipfile
from pathlib import Path

from updater import CONF, HERE, WINDOWS, UpdateError, run_git

WORK, SETTINGS = HERE / ".shared", HERE / "shared.json"
REPO, GH_DIR = WORK / "repo", WORK / "gh"
KEY = WORK / "deploy_key"
MAX_JSON = 32 << 20
STATUS = {"done", "failed", "invalid", "cancelled", "running", "queued"}
ID = re.compile(r"(?!\.)[A-Za-z0-9._-]{1,120}")
URL = re.compile(r"https://[A-Za-z0-9.-]+(:\d+)?/[\w./~-]+|ssh://([A-Za-z0-9_]\w*@)?[A-Za-z0-9][A-Za-z0-9.-]*(:\d+)?/[\w./~-]+|git@[A-Za-z0-9][A-Za-z0-9.-]*:[\w./~-]+", re.A)
# Mac에 gh가 없을 때 로그인 버튼을 누르면 받는 GitHub 공식 배포 파일 (버전과 해시 고정)
GH_VERSION = "2.108.0"
GH_SHA = {"arm64": "1d64e18a3b08c9c22109179b4c7e71efee59851afdcf36a67f0dbedbb77dc509",
          "amd64": "6cbee34b495083414c5d24539741b1cd0628ac96f8ee1007ca205f1a4a3f50c4"}
# GitHub이 공개한 서버 키 (https://api.github.com/meta, 2026-12-25). 처음 보는 서버를 그냥 믿지 않게 고정
GITHUB_HOST = """github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl
github.com ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTYAAABBBEmKSENjQEezOmxkZMy7opKgwFB9nkt5YRrYMjNuG5N87uRgg6CLrbo5wAdT/y6v0mKV0U2w0WZ2YB/++Tpockg=
github.com ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABgQCj7ndNxQowgcQnjshcLrqPEiiphnt+VTTvDP6mHBL9j1aNUkY4Ue1gvwnGLVlOhGeYrnZaMgRK6+PKCUXaDbC7qtbW8gIkhL7aGCsOr/C56SJMy/BCZfxd1nWzAOxSDPgVsmerOBYfNqltV9/hWCqBywINIR+5dIg6JTJ72pcEpEjcYgXkE2YEFXV1JHnsKgbLWNlhScqb2UmyRkQyytRLtL+38TGxkxCflmO+5Z8CSSNY7GidjMIZ7Q4zMjA2n1nGrlTDkzwDCsw+wqFPGQA179cnfGWOWRVruj16z6XyvxvjJwbz0wQZ75XK5tKSb7FNyeIEs4TT4jk+S4dhPeAUC5y+bDYirYgM4GC7uEnztnZyaVWQ7B381AK4Qdrwt51ZqExKbQpTUNn+EjqoTwvqNj4kqx5QUCI0ThS/YkOxJCXmPUWZbhjpCg56i+2aB6CmK2JGhn57K5mj0MNdBXA4/WnwH6XoPWJzK5Nyu2zB3nAZp+S5hpQs+p1vN1/wsjk=
"""
GH_URL = re.compile(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([\w.-]+/[\w.-]+?)(?:\.git)?/?", re.A)
MSG = {"unset": "공유 저장소 주소가 아직 정해지지 않았습니다.",
       "login": "GitHub 로그인이 필요합니다.",
       "access": "이 저장소를 볼 권한이 없습니다. 저장소 주인에게 초대를 요청하고, 초대 메일을 받았다면 수락했는지, 로그인한 계정이 초대받은 계정인지 확인하세요. 주소가 틀려도 이렇게 나옵니다.",
       "network": "공유 저장소에 연결하지 못했습니다. 인터넷 연결을 확인하세요.",
       "key": "배포 키가 이 저장소에 등록되지 않았습니다. 아래 공개 키를 저장소의 Deploy keys에 등록하세요.",
       "readonly": "쓰기 권한이 없습니다. 배포 키라면 등록할 때 'Allow write access'를 켜야 하고, 개인 계정이라면 쓰기 권한이 있는 초대가 필요합니다.",
       "empty": "공유 저장소가 비어 있습니다. 아직 올린 결과가 없습니다."}


def settings(**change):
    """shared.json 읽기. 넣은 항목만 바꾸고 None이면 지움. 남는 것이 없으면 파일도 지움."""
    try:
        d = json.loads(SETTINGS.read_text(encoding="utf-8"))
        d = d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        d = {}
    if change:
        d = {k: v for k, v in {**d, **change}.items() if v is not None}
        if d:
            tmp = SETTINGS.with_name("shared.json.tmp"); tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8"); os.replace(tmp, SETTINGS)
        else:
            SETTINGS.unlink(missing_ok=True)
    return d


def classify(e):
    """git 오류 → (종류, 화면 문구). 로그인이 없는 것과 초대받지 않은 것을 나눔."""
    s = (getattr(e, "raw", "") or "").lower()
    if "couldn't find remote ref" in s:
        k = "empty"
    elif "marked as read only" in s or getattr(e, "write", False) and any(x in s for x in ("write access to repository not granted", "permission to", "error: 403")):
        k = "readonly"
    elif getattr(e, "auth", "") == "key" and any(x in s for x in ("permission denied (publickey", "not found")):
        k = "key"
    elif any(x in s for x in ("could not read username", "could not read password", "terminal prompts disabled", "authentication failed", "invalid username or",
                              "permission denied (publickey", "error: 401", "user interaction is not allowed", "interactivity has been disabled")):
        k = "login"
    elif any(x in s for x in ("not found", "error: 403", "permission denied", "access denied")):
        k = "access"
    elif e.kind == "network":
        k = "network"
    else:
        return e.kind, str(e)
    return k, MSG[k]


# ---- 기록 읽기 ------------------------------------------------------------------
def _strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for k, v in o.items():
            yield k; yield from _strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from _strings(v)


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def normalize(r):
    """결과 기록 하나 → 화면이 읽을 수 있는 기록. 결과 기록이 아니면 None, 기록인데 형식이 틀리면 ValueError."""
    if not isinstance(r, dict) or not all(k in r for k in ("id", "spec", "axes", "points")):
        return None
    full = r.get("schema") == "hbfsweep.record/1"
    dev = r.get("device") or "unknown"
    pts, axes = r["points"], r["axes"]
    ok = (isinstance(r["id"], str) and ID.fullmatch(r["id"]) and isinstance(dev, str) and ID.fullmatch(dev) and isinstance(r["spec"], dict)
          and all(isinstance(r["spec"].get(k), (str, type(None))) for k in ("model", "mode", "basic_label", "policy", "workload", "request_mode", "scenario", "sim_cost", "hbfsim", "hbf_stack", "serveloop"))
          and (r["spec"].get("share") is None or isinstance(r["spec"]["share"], dict) and all(isinstance(x, str) for x in r["spec"]["share"].values()))
          and isinstance(axes, list) and len(axes) <= 2 and all(isinstance(a, dict) and isinstance(a.get("param"), str) and isinstance(a.get("values"), list)
                                                               and a["values"] and all(map(_num, a["values"])) for a in axes)
          and isinstance(pts, list) and pts and _num(r.get("started")) and all(r.get(k) is None or _num(r[k]) for k in ("finished", "wall_s")))
    if not ok:
        raise ValueError("형식")
    for i, p in enumerate(pts):
        if not (isinstance(p, dict) and p.get("i") == i and p.get("status") in STATUS and isinstance(p.get("params"), dict)
                and isinstance(p.get("coord"), list) and len(p["coord"]) == len(axes) and all(map(_num, p["coord"]))
                and isinstance(p.get("metrics"), (dict, type(None))) and isinstance(p.get("error"), (str, type(None)))):
            raise ValueError("점 형식")
    # 화면에 그대로 들어가는 글자에 태그를 넣지 못하게: 오류 문구(화면이 바꿔서 보여 줌) 말고는 '<'가 없어야 함
    if any("<" in s for s in _strings({**r, "points": [{k: v for k, v in p.items() if k != "error"} for p in pts]})):
        raise ValueError("글자")
    out = {k: v for k, v in r.items() if k not in ("resume", "resumed", "stopped", "dir")}
    d = lambda k: r[k] if isinstance(r.get(k), dict) else {}
    out.update(device=dev, machine=d("machine"), engines=d("engines"), final=bool(r.get("final", r.get("finished") is not None)),
               counts={k: sum(p["status"] == k for p in pts) for k in ("done", "failed", "invalid", "cancelled", "running", "queued")})
    if not full:                            # JSON 내보내기: 0.8.15까지는 기기·엔진·시간 정보가 없음
        secs = [p["sec"] for p in pts if _num(p.get("sec"))]
        out.update(workers=r.get("workers") or r["spec"].get("workers"), wall_s=r["wall_s"] if r.get("wall_s") is not None else r["finished"] - r["started"] if r.get("finished") else None,
                   point_sec_mean=round(sum(secs) / len(secs), 1) if secs else None, experiment_key="")
    out["stopped"] = not out["final"]       # 도는 중에 올린 기록: 더 바뀌지 않으므로 화면이 다시 묻지 않게
    return out


def parse(blob):
    """파일 하나 → (기록 목록, 읽지 못한 기록 수). 결과가 아닌 JSON(manifest 등)은 조용히 건너뜀."""
    try:
        doc = json.loads(blob.decode("utf-8-sig"), parse_constant=lambda _: None)
    except (ValueError, RecursionError):
        return [], 1
    recs = doc.get("records") if isinstance(doc, dict) and isinstance(doc.get("records"), list) else [doc]
    out, bad = [], 0
    for r in recs:
        try:
            r = normalize(r)
        except (ValueError, TypeError, KeyError, RecursionError):
            bad += 1; continue
        if r:
            out.append(r)
    return out, bad


# ---- gh ------------------------------------------------------------------------
def gh_path():
    own = GH_DIR / "gh"
    return shutil.which("gh") or next((str(p) for p in (Path("/opt/homebrew/bin/gh"), Path("/usr/local/bin/gh"), own) if p.is_file()), None)


def _quiet(**k):
    return {"stdin": subprocess.DEVNULL, **k, **({"creationflags": 0x08000000} if WINDOWS else {})}


def gh_conf(gh):
    """이 명령에만 gh 로그인을 쓰는 git 설정 (사용자의 git 설정은 바꾸지 않음)."""
    return ("credential.helper=", "credential.https://github.com.helper=", f'credential.https://github.com.helper=!"{Path(gh).as_posix()}" auth git-credential')


def install_gh():
    arch = "arm64" if os.uname().machine == "arm64" else "amd64"
    name = f"gh_{GH_VERSION}_macOS_{arch}"
    GH_DIR.mkdir(parents=True, exist_ok=True)
    z = GH_DIR / "gh.zip"
    try:
        url = f"https://github.com/cli/cli/releases/download/v{GH_VERSION}/{name}.zip"
        r = subprocess.run(["/usr/bin/curl", "-fsSL", "--proto", "=https", "--proto-redir", "=https", "--max-time", "300", "-o", str(z), url], capture_output=True, **_quiet())
        if r.returncode:
            raise UpdateError("로그인 도구를 받지 못했습니다. 인터넷 연결을 확인하세요.", "network")
        if hashlib.sha256(z.read_bytes()).hexdigest() != GH_SHA[arch]:
            raise UpdateError("받은 로그인 도구가 공식 파일과 달라 쓰지 않았습니다.", "git")
        tmp = GH_DIR / "gh.new"
        with zipfile.ZipFile(z) as f:
            tmp.write_bytes(f.read(f"{name}/bin/gh"))
        os.chmod(tmp, 0o755); os.replace(tmp, GH_DIR / "gh")
    finally:
        z.unlink(missing_ok=True)
    return str(GH_DIR / "gh")


class Shared:
    def __init__(self):
        self.lock, self.flock = threading.Lock(), threading.Lock()      # 읽기, 받기 (로그인 창을 기다리는 동안에도 화면은 읽을 수 있게 따로)
        self.llock = threading.Lock()
        self.st = {}                        # 주소 → {checked, error, kind, ok}
        self.blobs = {}                     # 파일 해시 → (기록, 못 읽은 수)
        self.cache = (None, {})
        self.login = {"step": None}         # None | tool | wait | code | window | error
        self.proc = None

    # ---- 주소 ----
    def conf(self):
        env = os.environ.get("HBFSWEEP_SHARED_REPO", "").strip()     # 시험용: 이 컴퓨터의 폴더도 됨
        if env and not env.startswith("-"):
            return env, "env"
        try:
            base = json.loads(CONF.read_text(encoding="utf-8")).get("results_repo")
        except (OSError, ValueError, AttributeError):
            base = ""
        for u, src in ((settings().get("repo"), "user"), (base, "default")):
            u = str(u or "").strip()
            if u and URL.fullmatch(u):
                return u, src
        return "", None

    def set_repo(self, url):
        """빈 값이면 배포 기본값으로 되돌림."""
        url = str(url or "").strip()
        if self.conf()[1] == "env":
            raise ValueError("이 설치본의 저장소 주소는 관리자가 정해 두었습니다 (HBFSWEEP_SHARED_REPO)")
        if url and "@" in url.split("//", 1)[-1].split("/")[0] and url.startswith("https:"):
            raise ValueError("주소에 아이디나 토큰을 넣지 마세요. 로그인은 공유 저장소를 열 때 따로 합니다")
        if url and not URL.fullmatch(url):
            raise ValueError("저장소 주소 형식이 아닙니다 (예: https://github.com/아이디/저장소)")
        settings(repo=url or None)

    # ---- 배포 키 ----
    def key_view(self):
        """화면용: 공개 키와 등록할 곳. 비밀 키는 어디에도 내보내지 않음."""
        url, _ = self.conf(); m = GH_URL.fullmatch(url)
        try:
            pub = KEY.with_name("deploy_key.pub").read_text(encoding="utf-8").strip() if KEY.is_file() else None
        except OSError:
            pub = None
        return {"key": pub, "key_url": f"https://github.com/{m.group(1)}/settings/keys/new" if m else None}

    def make_key(self):
        """이 설치본 전용 배포 키를 만듦. 이미 있으면 그대로 둠."""
        if not GH_URL.fullmatch(self.conf()[0]):
            raise ValueError("배포 키는 github.com 저장소에서만 쓸 수 있습니다")
        with self.flock:
            if KEY.is_file():
                return
            exe = shutil.which("ssh-keygen")
            if not exe:
                raise ValueError("ssh-keygen을 찾지 못했습니다 (OpenSSH 필요)")
            WORK.mkdir(parents=True, exist_ok=True); os.chmod(WORK, 0o700)
            r = subprocess.run([exe, "-q", "-t", "ed25519", "-N", "", "-C", "hbfsweep-deploy", "-f", str(KEY)], capture_output=True, timeout=30, **_quiet())
            if r.returncode:
                raise ValueError("배포 키를 만들지 못했습니다")

    # ---- 저장소에 접속 ----
    def _remote(self, url, run, interactive=False):
        """run(주소, **run_git 인자)을 배포 키 → git 로그인 → gh 로그인 순서로 시도. 모두 안 되면 가장 쓸모 있는 이유."""
        way = []; m = GH_URL.fullmatch(url)
        if KEY.is_file() and m:
            known = WORK / "known_hosts"; known.write_text(GITHUB_HOST, encoding="utf-8")
            q = lambda s: shlex.quote(str(s))
            ssh = f"ssh -F /dev/null -i {q(KEY.as_posix())} -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20 -o StrictHostKeyChecking=yes -o " + q(f'UserKnownHostsFile="{known.as_posix()}"')
            way.append(("key", f"ssh://git@github.com/{m.group(1)}.git", {"ssh": ssh}))
        way.append(("git", url, {"interactive": interactive}))
        gh = gh_path() if url.startswith("https://github.com/") else None
        if gh:
            way.append(("gh", url, {"conf": gh_conf(gh)}))
        first = None
        for name, u, k in way:
            try:
                return run(u, **k)
            except UpdateError as e:
                e.auth = name; c = classify(e)[0]
                if c not in ("login", "access", "readonly", "key"):
                    raise
                if first is None or (classify(first)[0] == "login" and c != "login"):
                    first = e
        raise first

    def fetch(self, url, interactive=False):
        """최신 커밋을 받아 그 해시를 돌려줌. flock을 잡고 부를 것."""
        if not (REPO / "HEAD").exists():
            REPO.mkdir(parents=True, exist_ok=True); run_git(REPO, "init", "--bare", "--quiet")
        self._remote(url, lambda u, **k: run_git(REPO, "fetch", "--quiet", "--depth", "1", "--no-tags", u, f"+HEAD:{self.ref(url)}", timeout=300, **k), interactive)
        return self.commit(url)

    def push(self, url, commit):
        """받은 최신 커밋 위의 새 커밋을 기본 브랜치에 올림 (강제 push 아님). flock을 잡고 부를 것."""
        def run(u, **k):
            head = re.search(r"ref: refs/heads/(\S+)\s+HEAD", run_git(REPO, "ls-remote", "--symref", u, "HEAD", timeout=60, **k))
            run_git(REPO, "push", "--quiet", u, f"{commit}:refs/heads/{head.group(1) if head else 'main'}", timeout=300, **k)
        try:
            self._remote(url, run)
        except UpdateError as e:
            e.write = True; raise
        run_git(REPO, "update-ref", self.ref(url), commit)

    # ---- 받기 ----
    @staticmethod
    def ref(url):
        return "refs/hbfsweep/shared-" + hashlib.sha256(url.encode()).hexdigest()[:16]

    def commit(self, url):
        if not url or not (REPO / "HEAD").exists():
            return None
        try:
            return run_git(REPO, "rev-parse", "-q", "--verify", self.ref(url)).strip()
        except UpdateError:
            return None

    def refresh(self, interactive=False):
        url, _ = self.conf()
        if not url:
            return
        with self.flock:
            s = self.st.setdefault(url, {})
            try:
                self.fetch(url, interactive)
                s.update(error=None, kind=None, ok=True)
            except UpdateError as e:
                k, m = classify(e); s.update(error=m, kind=k, ok=False)
                if k == "empty":
                    s["ok"] = True
            except OSError as e:
                s.update(error=f"받은 내용을 저장하지 못했습니다: {e}"[:300], kind="git", ok=False)
            s["checked"] = time.time()

    # ---- 읽기 ----
    def folders(self):
        """{폴더: {"note": 설명, "records": {(기기, id): 기록}, "bad": 못 읽은 수}}"""
        url, _ = self.conf()
        with self.lock:
            c = self.commit(url)
            if not c:
                return {}
            if self.cache[0] == c:
                return self.cache[1]
            out, want, notes = {}, [], {}
            for row in run_git(REPO, "ls-tree", "-r", "-z", "-l", "--full-tree", c).split("\0"):
                if not row:
                    continue
                meta, path = row.split("\t", 1); mode, typ, sha, size = meta.split()
                top, _, rest = path.partition("/")
                if not rest or top.startswith(".") or re.search(r'[<>"\x00-\x1f]', top):
                    continue
                d = out.setdefault(top, {"note": "", "records": {}, "bad": 0})
                if typ != "blob" or mode == "120000":
                    continue
                if rest.lower() == "readme.md" and int(size) < 1 << 20:
                    notes[top] = sha
                elif rest.lower().endswith(".json"):
                    if int(size) > MAX_JSON:
                        d["bad"] += 1
                    else:
                        want.append((top, sha))
            need = {s for _, s in want if s not in self.blobs}
            blobs = self._cat(need | set(notes.values()))
            self.blobs = {s: self.blobs[s] if s in self.blobs else parse(blobs[s]) for _, s in want}
            for top, sha in want:
                recs, bad = self.blobs[sha]; d = out[top]; d["bad"] += bad
                for r in recs:                      # 같은 결과가 두 형식으로 있으면 정보가 많은 쪽
                    k = (r["device"], r["id"]); o = d["records"].get(k)
                    rank = lambda x: ("schema" in x, x.get("finished") or 0)      # 이어서 돌려 다시 올린 결과는 나중 것
                    if o is None or rank(r) > rank(o):
                        d["records"][k] = r
            for top, sha in notes.items():
                ln = [x.strip() for x in blobs[sha].decode("utf-8", "replace").splitlines()]
                out[top]["note"] = next((x for x in ln if x and not x.startswith(("#", "|", "```", "---"))), "")[:120]
            self.cache = (c, out)
            return out

    @staticmethod
    def _cat(shas):
        out = {}
        if not shas:
            return out
        b = run_git(REPO, "cat-file", "--batch", text=False, timeout=120, data="".join(s + "\n" for s in sorted(shas)).encode()); i = 0
        while i < len(b):
            j = b.index(b"\n", i); sha, _, n = b[i:j].decode().split(); n = int(n)
            out[sha] = b[j + 1:j + 1 + n]; i = j + 2 + n
        return out

    def view(self):
        url, src = self.conf(); s = self.st.get(url, {}); err, kind = s.get("error"), s.get("kind")
        fs = []
        try:
            fs = [{"name": n, "note": d["note"], "count": len(d["records"]), "bad": d["bad"]} for n, d in sorted(self.folders().items())]
        except (UpdateError, ValueError, KeyError) as e:
            err, kind = f"받아 둔 내용을 읽지 못했습니다: {e}"[:300], "git"
        if not url:
            err, kind = MSG["unset"], "unset"
        return {"repo": url, "source": src, "checked": s.get("checked"), "ok": s.get("ok"), "error": err, "kind": kind, "folders": fs,
                "login": dict(self.login), "tool": bool(WINDOWS or gh_path()), "platform": sys.platform}

    def rows(self, name):
        """폴더의 기록들 [(화면용 기기 이름 "@폴더/기기", 기록)]"""
        d = self.folders().get(name)
        return None if d is None else [(f"@{name}/{r['device']}", r) for r in d["records"].values()]

    def read(self, device, sid):
        """store_read와 같은 모양. device = "@폴더/기기"."""
        top, _, dev = device[1:].partition("/")
        r = (self.folders().get(top) or {"records": {}})["records"].get((dev, sid))
        return copy.deepcopy(r) if r else None

    # ---- 로그인 ----
    def start_login(self):
        """시작만 하고 바로 돌아옴. 진행은 view()의 login."""
        url, _ = self.conf()
        if not url:
            raise ValueError(MSG["unset"])
        with self.llock:
            if self.login["step"] in ("tool", "wait", "code", "window"):
                return
            if not WINDOWS and not url.startswith("https://github.com/"):
                raise ValueError("앱 안 로그인은 https://github.com/ 주소에서만 됩니다")
            self.login = {"step": "window" if WINDOWS else "wait" if gh_path() else "tool"}
        threading.Thread(target=self._login, daemon=True).start()

    def cancel_login(self):
        p = self.proc
        if p and p.poll() is None:
            p.kill()

    def _login(self):
        try:
            if WINDOWS:                             # Git for Windows의 로그인 창
                self.refresh(True)
            else:
                self._gh_login(); self.refresh()
            self.login = {"step": None}
        except UpdateError as e:
            self.login = {"step": "error", "msg": str(e)}
        except Exception as e:  # noqa: BLE001
            self.login = {"step": "error", "msg": f"로그인을 시작하지 못했습니다: {type(e).__name__}"}

    def _gh_login(self):
        gh = gh_path()
        if not gh:
            if sys.platform != "darwin":
                raise UpdateError("GitHub CLI(gh)를 설치한 뒤 다시 누르세요: https://cli.github.com", "git")
            gh = install_gh()
        self.login = {"step": "wait"}
        env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
        p = self.proc = subprocess.Popen([gh, "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--skip-ssh-key", "--web"], text=True, encoding="utf-8", errors="replace",
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env={**env, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1", "GH_NO_UPDATE_NOTIFIER": "1"}, **_quiet())
        t = threading.Timer(16 * 60, p.kill); t.daemon = True; t.start()      # 코드는 15분 동안만 유효
        try:
            for ln in p.stdout:                     # 출력은 코드만 찾고 남기지 않음
                m = re.search(r"code\b.*?\b([A-Z0-9]{4}-[A-Z0-9]{4})\b", ln)
                if m:
                    self.login = {"step": "code", "code": m.group(1), "url": "https://github.com/login/device"}
            if p.wait():
                raise UpdateError("로그인을 마치지 못했습니다. 취소했거나 코드의 시간이 지났습니다. 다시 누르세요.", "login")
        finally:
            t.cancel(); p.stdout.close()
