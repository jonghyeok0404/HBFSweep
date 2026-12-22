"""대기열 (0.8.0): 스윕 설정을 여러 개 넣어 두면 앞의 것이 끝날 때마다 다음 것을 하나씩 시작한다.

- 목록은 queue.json에 저장 → 앱을 껐다 켜도 남음. 다시 켰을 때 남은 작업이 있으면 '일시정지'로 시작(사용자가 '계속'을 눌러야 함).
- 넣을 때 설정을 미리 검사하고, 실행 폴더·기록은 차례가 와서 시작할 때 만든다.
- 도는 스윕이 하나라도 있으면(바로 시작한 것 포함) 기다린다. 실패해도 다음 작업으로 넘어간다.
"""
import json, os, threading, time, uuid
from pathlib import Path

MAX_ITEMS, MAX_HISTORY = 200, 30


class JobQueue:
    def __init__(self, path, check, launch, busy):
        """check(spec) → (label, 점 수, 병렬 수) 또는 ValueError, launch(spec) → 스윕 id, busy() → 지금 시작하면 안 되는지."""
        self.path, self.check, self.launch, self.busy = Path(path), check, launch, busy
        self.lock = threading.RLock()
        self.items, self.history, self.paused, self.reason, self.starting = [], [], False, "", None
        self._load()

    # ---- 저장 -----------------------------------------------------------------
    def _load(self):
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            self.items = [x for x in d.get("items", []) if isinstance(x, dict) and x.get("qid") and isinstance(x.get("spec"), dict)]
            self.history = d.get("history", [])[:MAX_HISTORY]
            self.paused, self.reason = bool(d.get("paused")), d.get("reason", "")
        except FileNotFoundError:
            return
        except (OSError, ValueError, AttributeError):
            try:                                    # 깨진 파일은 덮어쓰지 않고 옆에 남김
                os.replace(self.path, self.path.with_name(f"queue_broken_{time.strftime('%Y%m%d%H%M%S')}.json"))
            except OSError:
                pass
            return
        if self.items:
            self.paused, self.reason = True, "restart"

    def _save(self):
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps({"schema": "hbfsweep.queue/1", "paused": self.paused, "reason": self.reason,
                                   "items": self.items, "history": self.history}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    # ---- 화면에서 부르는 것 -------------------------------------------------------
    def add(self, spec):
        spec = json.loads(json.dumps(spec))
        label, points, workers = self.check(json.loads(json.dumps(spec)))
        with self.lock:
            if len(self.items) >= MAX_ITEMS:
                raise ValueError(f"대기열은 {MAX_ITEMS}개까지")
            it = {"qid": uuid.uuid4().hex[:8], "label": label, "points": points, "workers": workers, "added": time.time(), "spec": spec}
            self.items.append(it); self._save()
            return {"qid": it["qid"], "position": len(self.items)}

    def op(self, op, qid=None):
        with self.lock:
            i = next((k for k, x in enumerate(self.items) if x["qid"] == qid), None)
            if op == "pause":
                self.paused, self.reason = True, "user"
            elif op == "resume":
                self.paused, self.reason = False, ""
            elif op == "clear":
                self.items = []
            elif op == "clear_history":
                self.history = []
            elif op in ("remove", "up", "down", "top"):
                if i is None:
                    raise ValueError("대기열에 없는 작업 (이미 시작했거나 지워짐)")
                x = self.items.pop(i)
                if op != "remove":
                    self.items.insert({"up": max(0, i - 1), "down": i + 1, "top": 0}[op], x)
            else:
                raise ValueError("알 수 없는 동작")
            if not self.items and self.reason == "restart":
                self.paused, self.reason = False, ""
            self._save()

    def view(self):
        with self.lock:
            return {"paused": self.paused, "reason": self.reason, "starting": self.starting, "history": list(self.history),
                    "items": [{k: x.get(k) for k in ("qid", "label", "points", "workers", "added")} for x in self.items]}

    def hold(self, reason):
        """업데이트처럼 앱이 스스로 멈출 때. 남은 작업이 없으면 그대로 둠."""
        with self.lock:
            if self.items and not self.paused:
                self.paused, self.reason = True, reason; self._save()

    # ---- 차례대로 시작 -----------------------------------------------------------
    def step(self):
        """시작할 수 있으면 맨 앞 작업 하나를 시작. 시작했으면 True."""
        with self.lock:
            if self.paused or self.starting or not self.items or self.busy():
                return False
            it = self.items.pop(0); self.starting = it["label"]; self._save()
        rec = {"label": it["label"], "started": time.time(), "id": None, "error": None}
        try:
            rec["id"] = self.launch(json.loads(json.dumps(it["spec"])))
        except Exception as e:  # noqa: BLE001  시작하지 못한 작업은 이유를 남기고 다음으로
            rec["error"] = str(e)[:400] or type(e).__name__
        with self.lock:
            self.history = ([rec] + self.history)[:MAX_HISTORY]; self.starting = None; self._save()
        return True

    def run_forever(self, every=1.0):
        while True:
            try:
                self.step()
            except Exception as e:  # noqa: BLE001  (디스크 부족 등) 대기열이 죽지 않게
                print("대기열 오류:", e, flush=True)
                time.sleep(10)
            time.sleep(every)

    def start(self):
        threading.Thread(target=self.run_forever, daemon=True).start()
