"""공유 저장소에 저장 (0.8.12): 끝난 스윕의 설정·결과를 결과 전용 Git 저장소에 올린다. 기본 꺼짐.

- 방식(shared.json의 save 또는 환경변수 HBFSWEEP_SHARED_SAVE): off(기본) | manual(버튼으로만) | auto(끝나면 저장. 중단한 스윕은 버튼으로만).
- 자리: <폴더>/<스윕id>_<기기>_<이름>/ 에 record.json(앱이 여는 기록), <스윕id>.csv, <스윕id>_state.json(분석용 값 포함), README.md.
  RAW는 올리지 않고 어느 컴퓨터의 어디에 얼마나 있는지만 README.md에 적는다.
- 덮어쓰지 않음: 받은 최신 커밋 위에 새 폴더만 더한 커밋을 만들어 보통 push(강제 아님). 그사이 다른 곳에서 먼저 올렸으면 다시 받아 그 위에 만든다.
  같은 기록이 이미 있으면 넘어가고, 같은 이름인데 내용이 다르면(이어서 돌린 결과) _2, _3 … 을 붙인다.
- 올리지 못하면 .shared/saves.json 에 남겨 두고 간격을 늘려 가며 다시 시도한다. 여기서 무엇이 실패해도 스윕과 이 컴퓨터의 기록에는 영향이 없다.
"""
import json, os, random, threading, time

import shared
from export import safe_part
from engine_dates import dated
from export_fields import run_fields
from updater import UpdateError, run_git

STATE = shared.WORK / "saves.json"
MODES = ("off", "manual", "auto")
WAIT = (60, 300, 1800, 3600)            # 다시 시도하기까지 (초). 그 뒤로는 1시간마다
KEEP_DONE = 500
MAX_STATE = 20 << 20                    # 이보다 큰 분석용 JSON은 배치별 배열을 빼고 올림
NO_NAME = "이름없음"


def clean_share(v):
    """스윕 설정의 share → {"owner": 이름, "folder": 폴더(선택)}. 이름이 없으면 None."""
    if not isinstance(v, dict):
        return None
    out = {}
    for k in ("owner", "folder"):
        try:
            s = safe_part(str(v.get(k) or "")[:60], k)
        except ValueError:
            continue
        out[k] = s
    return out if out.get("owner") else None


class Saver:
    def __init__(self, sh, files):
        """files(기기, 스윕id) → {"files": {이름: bytes}} 또는 ValueError(저장할 수 없는 기록)."""
        self.sh, self.files = sh, files
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.items, self.thread = None, None        # "기기|id" → {state, ...}

    # ---- 설정 ----
    def mode(self):
        env = os.environ.get("HBFSWEEP_SHARED_SAVE", "").strip()
        if env in MODES:
            return env, "env"
        m = shared.settings().get("save")
        return (m if m in MODES else "off"), "user"

    def set_mode(self, m):
        if m not in MODES:
            raise ValueError("알 수 없는 저장 방식")
        if self.mode()[1] == "env":
            raise ValueError("이 설치본의 저장 방식은 관리자가 정해 두었습니다 (HBFSWEEP_SHARED_SAVE)")
        if m != "off" and not self.sh.conf()[0]:
            raise ValueError(shared.MSG["unset"])
        shared.settings(save=None if m == "off" else m)
        self.retry()

    # ---- 목록 ----
    def _load(self):
        if self.items is None:
            try:
                d = json.loads(STATE.read_text(encoding="utf-8"))["items"]
                self.items = {k: v for k, v in d.items() if isinstance(v, dict)}
            except (OSError, ValueError, KeyError, AttributeError):
                self.items = {}
        return self.items

    def _store(self):
        done = [k for k, v in self.items.items() if v.get("state") != "wait"]
        for k in sorted(done, key=lambda k: self.items[k].get("at") or 0)[:-KEEP_DONE]:
            del self.items[k]
        STATE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE.with_name("saves.json.tmp")
        tmp.write_text(json.dumps({"schema": "hbfsweep.saves/1", "items": self.items}, ensure_ascii=False), encoding="utf-8"); os.replace(tmp, STATE)

    def add(self, device, sid, share):
        """저장할 목록에 넣음. 올리는 일은 뒤에서 함."""
        s = clean_share(share) or {"owner": NO_NAME}
        with self.lock:
            self._load()[f"{device}|{sid}"] = {"state": "wait", "device": device, "id": sid, "owner": s["owner"], "folder": s.get("folder") or s["owner"], "at": time.time(), "tries": 0, "next": 0}
            self._store()
        self._start()

    def finished(self, device, st):
        """스윕이 끝날 때마다 불림. auto가 아니면 아무것도 하지 않음."""
        try:
            if self.mode()[0] == "auto" and self.sh.conf()[0] and not st.get("cancelled") and any(p["status"] == "done" for p in st["points"]):
                self.add(device, st["id"], st["spec"].get("share"))
        except Exception as e:  # noqa: BLE001
            print("공유 저장소 저장 예약 실패 (결과에는 영향 없음):", type(e).__name__, flush=True)

    def retry(self):
        with self.lock:
            for v in self._load().values():
                if v["state"] == "wait":
                    v["next"] = 0
        self._start()

    def view(self):
        m, src = self.mode(); url, _ = self.sh.conf()
        with self.lock:
            it = sorted((dict(v) for v in self._load().values()), key=lambda v: v.get("at") or 0, reverse=True)
        return {"mode": m if url else "off", "source": src, "repo": url, "items": it, "waiting": sum(v["state"] == "wait" for v in it), **self.sh.key_view()}

    # ---- 올리기 ----
    def _start(self):
        with self.lock:
            if self.mode()[0] == "off" or not any(v["state"] == "wait" for v in self._load().values()):
                return
            self.wake.set()
            if not (self.thread and self.thread.is_alive()):
                self.thread = threading.Thread(target=self._loop, daemon=True); self.thread.start()

    def _loop(self):
        while True:
            self.wake.clear()
            with self.lock:
                q = [(v.get("next") or 0, k) for k, v in self._load().items() if v["state"] == "wait"]
                if not q or self.mode()[0] == "off":
                    self.thread = None; return
                due, key = min(q); it = dict(self.items[key])
            if due > time.time():
                self.wake.wait(min(due - time.time(), 600)); continue
            try:
                new = {"state": "done", "path": self.push(it), "error": None}
            except ValueError as e:                 # 저장할 수 없는 기록: 다시 해도 같음
                new = {"state": "failed", "error": str(e)[:300]}
            except UpdateError as e:
                new = {"error": shared.classify(e)[1][:300]}
            except Exception as e:  # noqa: BLE001
                new = {"error": f"저장하지 못했습니다: {type(e).__name__}: {e}"[:300]}
            with self.lock:
                v = self.items.get(key)
                if v is None or v["at"] != it["at"]:       # 그사이 다시 넣음
                    continue
                n = v["tries"] + 1
                v.update(new, tries=n, **({"next": time.time() + WAIT[min(n, len(WAIT)) - 1]} if "state" not in new else {"saved": time.time()}))
                try:
                    self._store()
                except OSError as e:
                    print("공유 저장소 저장 목록을 쓰지 못함:", e, flush=True)

    def push(self, it):
        """기록 하나를 올리고 저장소 안의 폴더 이름을 돌려줌."""
        url, _ = self.sh.conf()
        if not url:
            raise UpdateError(shared.MSG["unset"], "git")
        fs = self.files(it["device"], it["id"], it)
        top, base = it["folder"], safe_part(f"{it['id']}_{it['device']}_{it['owner']}")
        for n in range(8):
            with self.sh.flock:
                try:
                    old = self.sh.fetch(url)
                except UpdateError as e:
                    if shared.classify(e)[0] != "empty":
                        raise
                    old = None
                blobs = {k: self._git("hash-object", "-w", "--stdin", data=b) for k, b in fs.items()}
                root = self._tree(old) if old else {}
                if top in root and root[top][1] != "tree":
                    raise ValueError(f"저장소에 폴더 이름과 같은 파일이 있음: {top}")
                folder = self._tree(f"{old}:{top}") if top in root else {}
                name, k = base, 2
                while name in folder:
                    if folder[name][1] == "tree" and self._tree(f"{old}:{top}/{name}").get("record.json", ("", "", ""))[2] == blobs["record.json"]:
                        return f"{top}/{name}"      # 이미 올라가 있음
                    name = f"{base}_{k}"; k += 1
                folder[name] = ("040000", "tree", self._mktree({f: ("100644", "blob", s) for f, s in blobs.items()}))
                root[top] = ("040000", "tree", self._mktree(folder))
                c = run_git(shared.REPO, "commit-tree", self._mktree(root), *(["-p", old] if old else []), "-m", f"{it['owner']}: {top}/{name}",
                            conf=(f"user.name={it['owner']}", "user.email=hbfsweep@localhost", "commit.gpgsign=false")).strip()
                try:
                    self.sh.push(url, c)
                    return f"{top}/{name}"
                except UpdateError as e:
                    s = (getattr(e, "raw", "") or "").lower()
                    if n == 7 or not any(x in s for x in ("fetch first", "non-fast-forward", "cannot lock ref", "failed to update ref", "stale info", "reference already exists")):
                        raise
            time.sleep(random.uniform(.2, 1.5) * (n + 1))      # 다른 곳에서 먼저 올림: 다시 받아 그 위에

    @staticmethod
    def _git(*a, data=None):
        return run_git(shared.REPO, *a, data=data).strip()

    @staticmethod
    def _tree(ref):
        out = {}
        for row in run_git(shared.REPO, "ls-tree", "-z", "--full-tree", ref).split("\0"):
            if row:
                meta, name = row.split("\t", 1); out[name] = tuple(meta.split())
        return out

    @staticmethod
    def _mktree(entries):
        return run_git(shared.REPO, "mktree", "-z", data=b"".join(f"{m} {t} {s}\t{n}".encode() + b"\0" for n, (m, t, s) in entries.items())).strip()


def build(rec, raw_bytes, csv, fields, it, raw):
    """올릴 파일들. rec = 저장소 기록, raw_bytes = 그 파일 그대로, raw = (폴더, 파일 수, 바이트) 또는 None."""
    sid, sp, e, m = rec["id"], rec.get("spec") or {}, rec.get("engines") or {}, rec.get("machine") or {}
    st = {k: rec.get(k) for k in ("id", "axes", "spec", "started", "finished")}; st.update(run_fields(rec))
    body = lambda drop: json.dumps({**st, "points": [{**p, **{k: v for k, v in fields.get(p["i"], {}).items() if k not in drop}} for p in rec["points"]]}, ensure_ascii=False, indent=1).encode()
    state = body(()); cut = len(state) > MAX_STATE
    if cut:
        state = body(("batch_stats",))
    if max(len(state), len(raw_bytes)) > shared.MAX_JSON:
        raise ValueError("결과 기록이 너무 커서 공유 저장소에 올릴 수 없습니다 (32 MB 넘음)")
    c = rec.get("counts") or {}; ax = " × ".join(f"{a['param']} {a['values'][0]:g}~{a['values'][-1]:g} ({len(a['values'])}점)" for a in rec.get("axes") or []) or "단일 실행"
    t = lambda s: time.strftime("%Y-%m-%d %H:%M %z", time.localtime(s)) if s else "-"
    lines = [f"# {sid}", "", f"- 돌린 사람: {it['owner']}", f"- 기기: {rec.get('device')} ({m.get('cpu') or 'CPU 정보 없음'}, 병렬 {rec.get('workers')})",
             f"- 버전: 앱 {e.get('app')}, HBFSim {dated(e.get('hbfsim'))}, ServeLoop {dated(e.get('serveloop'))}",
             f"- 모델·구성: {sp.get('model')} · {sp.get('basic_label') or sp.get('policy')} · {sp.get('request_mode')}", f"- 스윕: {ax}",
             f"- 점: 완료 {c.get('done', 0)}, 실패 {c.get('failed', 0) + c.get('invalid', 0)}, 중단 {c.get('cancelled', 0)}", f"- 시작 {t(rec.get('started'))}, 끝 {t(rec.get('finished'))}, 걸린 시간 {rec['wall_s']:g} s" if rec.get("wall_s") is not None else f"- 시작 {t(rec.get('started'))}, 끝 {t(rec.get('finished'))}",
             f"- RAW: {rec.get('device')}의 {raw[0]} (파일 {raw[1]}개, {raw[2] / 1e6:.1f} MB). 이 저장소에는 올리지 않음" if raw else "- RAW: 저장한 컴퓨터에 없음",
             "", "record.json은 앱의 결과 저장소에서 여는 기록, CSV와 _state.json은 앱의 내보내기와 같은 내용입니다."]
    if sp.get("hbfsim"):
        lines.insert(5, f"- 고른 엔진·스택: HBFSim {sp['hbfsim']}, HBF 스택당 {sp.get('hbf_stack')} 뱅크")
    if sp.get("serveloop"):
        lines.insert(5, f"- 고른 ServeLoop: 수정판 {sp['serveloop']}")
    if cut:
        lines.append("_state.json이 커서 배치별 배열(batch_stats)은 뺐습니다. 돌린 컴퓨터의 앱에서 JSON으로 내보내면 들어 있습니다.")
    return {"record.json": raw_bytes, f"{sid}.csv": csv.encode("utf-8"), f"{sid}_state.json": state, "README.md": ("\n".join(lines) + "\n").encode()}
