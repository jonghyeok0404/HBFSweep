"""0.6.3: 결과 내보내기 - 그래프·표를 고른 형식으로 앱이 도는 컴퓨터의 지정 폴더에 저장.

보안: 서버가 0.0.0.0으로 열려 있을 수 있어 쓰기 위치를 사용자 홈 폴더(또는 앱 폴더) 안, 숨김 폴더가 아닌 곳으로 제한하고
확장자는 svg/png/pdf/csv/json만 받는다. 같은 이름이 있으면 덮어쓰지 않고 _2, _3 … 을 붙인다.
PDF는 브라우저가 그린 JPEG 한 장을 감싼 래스터 PDF (표준 라이브러리만으로 벡터 PDF를 만들 수 없어서).
"""
import base64, io, json, os, re, shutil, struct, tempfile, time, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SETTINGS = HERE / "settings.json"
EXTS = {"svg", "png", "pdf", "csv", "json", "txt"}
MAX_FILE = 64 << 20
MAX_TOTAL = 256 << 20
MAX_ZIP = 2 << 30          # 브라우저로 한 번에 받는 묶음 상한 (원본 합계)


def default_dir():
    env = os.environ.get("HBFSWEEP_EXPORT_DIR")
    return Path(env).expanduser() if env else HERE / "exports"


def current_dir():
    try:
        d = json.loads(SETTINGS.read_text()).get("export_dir")
        if d:
            return Path(d)
    except (OSError, ValueError):
        pass
    return default_dir()


def _allowed_roots():
    return [Path.home().resolve(), HERE.resolve()]


def resolve_dir(raw):
    """사용자가 넣은 폴더 → 절대 경로 (없으면 만들지 않음). 허용 범위 밖이면 ValueError."""
    s = str(raw or "").strip()
    if not s:
        raise ValueError("저장 폴더를 넣으세요")
    p = Path(os.path.expanduser(s))
    if not p.is_absolute():
        raise ValueError("저장 폴더는 절대 경로나 ~/… 로 넣으세요 (예: ~/HBFSweep/exports)")
    p = Path(os.path.realpath(p))
    for root in _allowed_roots():
        try:
            rel = p.relative_to(root)
        except ValueError:
            continue
        if any(part.startswith(".") for part in rel.parts):
            raise ValueError("숨김 폴더(.으로 시작)에는 저장하지 않습니다")
        return p
    raise ValueError(f"저장 폴더는 홈 폴더({Path.home()}) 또는 앱 폴더 안이어야 합니다")


def save_settings(raw):
    p = resolve_dir(raw)
    SETTINGS.write_text(json.dumps({"export_dir": str(p)}, ensure_ascii=False, indent=1))
    return p


_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"{d}{i}" for d in ("COM", "LPT") for i in range(1, 10)}


def safe_part(s, what="이름"):
    s = re.sub(r"[^\w.()\- 가-힣]", "_", str(s or "")).strip(" .")
    if not s or s in (".", ".."):
        raise ValueError(f"{what}이 비었습니다")
    if os.name == "nt" and s.split(".")[0].upper() in _WIN_RESERVED:   # Windows 예약 이름 (CON, NUL, COM1 …)
        s = "_" + s
    return s[:150]


def jpeg_size(data):
    """JPEG 머리에서 (너비, 높이)."""
    i = 2
    while i < len(data) - 9:
        if data[i] != 0xFF:
            i += 1; continue
        m = data[i + 1]
        if m in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return w, h
        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    raise ValueError("JPEG 크기를 읽을 수 없음")


def jpeg_pdf(jpg, page_w_pt, page_h_pt):
    """JPEG 한 장 = 한 쪽 PDF (DCTDecode)."""
    iw, ih = jpeg_size(jpg)
    content = f"q {page_w_pt:.2f} 0 0 {page_h_pt:.2f} 0 0 cm /Im0 Do Q".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_w_pt:.2f} {page_h_pt:.2f}] "
            f"/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>".encode(),
            f"<< /Type /XObject /Subtype /Image /Width {iw} /Height {ih} /ColorSpace /DeviceRGB "
            f"/BitsPerComponent 8 /Filter /DCTDecode /Length {len(jpg)} >>\nstream\n".encode() + jpg + b"\nendstream",
            f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream"]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"); offs = []
    for n, o in enumerate(objs, 1):
        offs.append(len(out)); out += f"{n} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def decode(f):
    """{name, text} | {name, b64} | {name, jpeg_b64, page_w_pt, page_h_pt} (→ PDF) → bytes."""
    if "text" in f:
        return str(f["text"]).encode("utf-8")
    if "b64" in f:
        return base64.b64decode(f["b64"], validate=True)
    if "jpeg_b64" in f:
        return jpeg_pdf(base64.b64decode(f["jpeg_b64"], validate=True), float(f["page_w_pt"]), float(f["page_h_pt"]))
    raise ValueError("파일 내용 없음")


def _entry(meta, info_of):
    """manifest.json 한 줄에 적을 것: 어느 스윕인지와 돌린 기기·걸린 시간·버전. 합친 그래프(recs)는 runs에 스윕마다."""
    out = {k: v for k, v in meta.items() if k in ("sweep", "device", "metric", "kind")}
    if info_of and meta.get("sweep"):
        out["run"] = info_of(meta.get("device"), meta["sweep"])
    if info_of and isinstance(meta.get("recs"), list):
        out["runs"] = [{"sweep": r.get("id"), **(info_of(r.get("device"), r.get("id")) or {})} for r in meta["recs"] if isinstance(r, dict)]
    return out


def write(body, info_of=None):
    """POST /api/export 본문 → 쓴 파일 목록. 하위 폴더(sub)는 저장 폴더 안에 만든다. info_of(기기, 스윕id) → 돌린 기기·걸린 시간·버전."""
    base = resolve_dir(body.get("dir") or current_dir())
    sub = body.get("sub")
    target = base / safe_part(sub, "하위 폴더 이름") if sub else base
    if body.get("item"):                      # 여러 결과를 한 번에 낼 때: 결과마다 폴더 하나
        target = target / safe_part(body["item"], "결과 폴더 이름")
    files = body.get("files") or []
    if not files:
        raise ValueError("저장할 파일이 없습니다")
    blobs, total = [], 0
    for f in files:
        name = safe_part(f.get("name"), "파일 이름")
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in EXTS:
            raise ValueError(f"허용하지 않는 형식: {name} (svg, png, pdf, csv, json, txt)")
        data = decode(f)
        if len(data) > MAX_FILE:
            raise ValueError(f"파일이 너무 큼: {name}")
        total += len(data)
        blobs.append((name, data, f.get("meta") or {}))
    if total > MAX_TOTAL:
        raise ValueError("한 번에 저장할 크기가 너무 큼 (256 MB)")
    target.mkdir(parents=True, exist_ok=True)
    written = []
    for name, data, meta in blobs:
        p = target / name; stem, dot, ext = name.rpartition(".")
        k = 2
        while p.exists():                     # 덮어쓰지 않음
            p = target / f"{stem}_{k}.{ext}"; k += 1
        p.write_bytes(data)
        written.append({"path": str(p), "bytes": len(data), **_entry(meta, info_of)})
    man = target / "manifest.json"
    try:
        doc = json.loads(man.read_text()) if man.exists() else {"schema": "hbfsweep.export/1", "files": []}
    except ValueError:
        doc = {"schema": "hbfsweep.export/1", "files": []}
    stamp = time.strftime("%Y-%m-%d %H:%M:%S %z")
    doc["files"] += [{**w, "path": Path(w["path"]).name, "saved": stamp, **({"note": body["note"]} if body.get("note") else {})} for w in written]
    man.write_text(json.dumps(doc, ensure_ascii=False, indent=1))
    return {"dir": str(target), "written": written}


def write_raw(body, pts, sid, info=None):
    """0.7.0: 점별 원본 파일(설정·명령·엔진 결과·횟수 CSV)을 <저장 폴더>/<하위 폴더>/raw_<스윕id>/ 에 복사 (덮어쓰지 않음)."""
    base = resolve_dir(body.get("dir") or current_dir())
    sub = body.get("sub")
    target = (base / safe_part(sub, "하위 폴더 이름") if sub else base)
    if body.get("item"):
        target = target / safe_part(body["item"], "결과 폴더 이름")
    root = target / f"raw_{safe_part(sid)}"
    k = 2
    while root.exists():
        root = target / f"raw_{safe_part(sid)}_{k}"; k += 1
    total = sum(f.stat().st_size for _, fs in pts for f in fs)
    if total > (4 << 30):
        raise ValueError(f"원본이 너무 큼 ({total / 2**30:.1f} GB)")
    n = 0
    for name, fs in pts:
        (root / name).mkdir(parents=True, exist_ok=True)
        for f in fs:
            dst = root / name / f.name
            if dst.exists():
                dst = root / name / f"{f.parent.name}_{f.name}"
            shutil.copy2(f, dst); n += 1
    if info:
        (root / "run_info.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    man = target / "manifest.json"
    try:
        doc = json.loads(man.read_text()) if man.exists() else {"schema": "hbfsweep.export/1", "files": []}
    except ValueError:
        doc = {"schema": "hbfsweep.export/1", "files": []}
    doc["files"].append({"path": root.name + "/", "kind": "raw", "sweep": sid, "files": n, "bytes": total, **({"run": info} if info else {}),
                         "saved": time.strftime("%Y-%m-%d %H:%M:%S %z")})
    man.write_text(json.dumps(doc, ensure_ascii=False, indent=1))
    return {"dir": str(root), "written": [{"path": str(root), "bytes": total, "kind": "raw"}], "files": n}


def bundle(items, raw_of, info_of=None):
    """여러 결과를 zip 하나로 → (임시 파일, 크기, 빠진 것 수). items: [{item, files, raw, id, device}], raw_of(id, device) → 원본 목록."""
    if not items:
        raise ValueError("내보낼 결과가 없습니다")
    tmp = tempfile.TemporaryFile(); notes, seen, total = [], set(), 0
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
            def arc(folder, name):
                stem, dot, ext = name.rpartition("."); k, a = 2, f"{folder}/{name}"
                while a in seen:
                    a = f"{folder}/{stem}_{k}.{ext}"; k += 1
                seen.add(a); return a
            for it in items:
                folder = safe_part(it.get("item") or it.get("id"), "결과 폴더 이름"); lines = []
                for f in it.get("files") or []:
                    name = safe_part(f.get("name"), "파일 이름"); data = decode(f); total += len(data)
                    if name.rsplit(".", 1)[-1].lower() not in EXTS:
                        raise ValueError(f"허용하지 않는 형식: {name}")
                    a = arc(folder, name); z.writestr(a, data)
                    lines.append({"path": a.split("/", 1)[1], "bytes": len(data), **_entry(f.get("meta") or {}, info_of)})
                if it.get("raw"):
                    pts = raw_of(str(it.get("id") or ""), str(it.get("device") or ""))
                    if not pts:
                        notes.append(f"{folder}: 원본 파일 없음 (스윕을 돌린 기기에만 있음)")
                    total += sum(f.stat().st_size for _, fs in pts for f in fs)
                    if total > MAX_ZIP:
                        raise ValueError("브라우저로 한 번에 받기에는 너무 큼 (2 GB 넘음): 결과를 나누거나 '폴더에 저장'을 쓰세요")
                    for name, fs in pts:
                        for f in fs:
                            z.write(f, arc(f"{folder}/raw/{name}", f.name if f.name != "result.json" else f"{f.parent.name}_result.json"))
                    if pts:
                        lines.append({"path": "raw/", "kind": "raw", "sweep": it.get("id"), "files": sum(len(fs) for _, fs in pts),
                                      **({"run": info_of(it.get("device"), it.get("id"))} if info_of else {})})
                elif not it.get("files"):
                    notes.append(f"{folder}: 고른 형식으로 낼 것이 없음")
                if lines:
                    z.writestr(arc(folder, "manifest.json"), json.dumps({"schema": "hbfsweep.export/1", "files": lines}, ensure_ascii=False, indent=1))
            if notes:
                z.writestr("빠진_것.txt", "\n".join(notes) + "\n")
        size = tmp.tell(); tmp.seek(0, 2); size = tmp.tell(); tmp.seek(0)
        return tmp, size, len(notes)
    except BaseException:
        tmp.close(); raise


def raw_zip(pts, sid, info=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, fs in pts:
            for f in fs:
                arc = f"raw_{sid}/{name}/" + (f.name if f.name != "result.json" else f"{f.parent.name}_result.json")
                z.write(f, arc)
        if info:
            z.writestr(f"raw_{sid}/run_info.json", json.dumps(info, ensure_ascii=False, indent=1))
    return buf.getvalue()
