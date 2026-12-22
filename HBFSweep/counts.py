"""0.7.0: plane·블록별 읽기 / 쓰기 / 지우기 횟수 (옵트인 '횟수 기록').

엔진 원본은 고치지 않고 이미 있는 관측 기능만 켠다.
- plane별: HBFSim 물리 주소 heatmap. bin 수 = plane 수로 주면 bin 1개 = plane 1개.
  (PPN = (plane 번호 × 블록/plane + 블록) × 페이지/블록 + 페이지, plane 번호 순서 = stack → channel → die → plane)
  ServeLoop 실행: hbfsim 세션 옵션 --hbf-physical-heatmap (plane_count.py가 켬, 배치마다 증분).
  엔진 단독: hbfsim-reference --address-heatmap-bins (끝난 뒤 합계).
- 블록별: 엔진이 매 실행 쓰는 마모 기록(block_erase_counts, 블록 지우기 누적 횟수).
  블록별 쓰기 횟수는 원본 엔진이 출력하지 않음 → plane별 쓰기만 정확.
- 페이지별 (0.7.11, 옵트인): 원본 엔진은 그대로 두고, 집계 패치를 넣은 사본(engines/HBFSim-pagecount)으로 그 실행만 돌림.
  접근된 블록의 페이지마다 매체 읽기·쓰기 횟수 → page_reads.csv, page_programs.csv (블록 1줄 × 페이지 열), block_counts.csv (블록별 R/P/E),
  page_read_hist.csv. 지우기는 블록 단위 동작이라 페이지별 값이 없음.
"""
import array, csv, json, os, shutil, subprocess
from pathlib import Path

import page_groups

PAGE_BIN = "page_counts.bin"
COUNT_FILES = ("plane_counts.csv", "block_counts.csv", "block_erase.csv", "page_reads.csv", "page_programs.csv", "page_read_hist.csv",
               *page_groups.FILES)
GEOM_KEYS = ("hbf-stacks", "hbf-channels", "hbf-dies-per-channel", "hbf-planes-per-die",
             "hbf-blocks-per-plane", "hbf-pages-per-block", "hbf-page-size")


def geometry(simulator, cfgs):
    """hbfsim --describe-system 으로 실제 HBF 구조를 읽음. HBF가 없으면 None."""
    cmd = [str(simulator), "--describe-system", "--enable-hbf", "true"]
    for c in cfgs:
        cmd += ["--system-config", str(c)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if r.returncode:
        return None
    v = json.loads(r.stdout).get("values", {})
    try:
        g = {k.replace("hbf-", "").replace("-", "_"): int(v[k]) for k in GEOM_KEYS}
    except (KeyError, ValueError):
        return None
    if g["stacks"] <= 0:
        return None
    g["planes"] = g["stacks"] * g["channels"] * g["dies_per_channel"] * g["planes_per_die"]
    g["blocks"] = g["planes"] * g["blocks_per_plane"]
    return g


def plane_coord(i, g):
    pl = i % g["planes_per_die"]; i //= g["planes_per_die"]
    die = i % g["dies_per_channel"]; i //= g["dies_per_channel"]
    ch = i % g["channels"]; st = i // g["channels"]
    return st, ch, die, pl


def write_planes(d, g, reads, programs, erases, gc_programs=None, extra=None):
    """plane별 횟수 → plane_counts.csv + 요약(dict)."""
    with open(Path(d) / "plane_counts.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["plane", "stack", "channel", "die", "plane_in_die", "read_pages", "program_pages", "erase_blocks"]
                   + (["gc_program_pages"] if gc_programs is not None else []))
        for i in range(g["planes"]):
            w.writerow([i, *plane_coord(i, g), reads[i], programs[i], erases[i]]
                       + ([gc_programs[i]] if gc_programs is not None else []))
    n = g["planes"]
    s = {"plane_read_max": max(reads), "plane_read_mean": sum(reads) / n,
         "plane_prog_max": max(programs), "plane_prog_mean": sum(programs) / n,
         "plane_erase_max": max(erases), "plane_erase_mean": sum(erases) / n,
         "planes": n}
    if extra:
        s.update(extra)
    (Path(d) / "plane_counts.json").write_text(json.dumps({"geometry": g, "summary": s,
        "reads": reads, "programs": programs, "erases": erases}, separators=(",", ":")))
    return s


def write_blocks(d, g, counts, initial=None):
    """블록별 지우기 횟수 → block_erase.csv (이번 실행에서 지워진 블록만) + 요약."""
    run = [c - (initial[i] if initial else 0) for i, c in enumerate(counts)]
    bpp = g["blocks_per_plane"]; n_er = 0; mx = 0
    with open(Path(d) / "block_erase.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["block_index", "stack", "channel", "die", "plane_in_die", "block_in_plane", "erases_this_run", "erases_lifetime"])
        for i, e in enumerate(run):
            if e or counts[i]:
                st, ch, die, pl = plane_coord(i // bpp, g)
                w.writerow([i, st, ch, die, pl, i % bpp, e, counts[i]])
            if e:
                n_er += 1; mx = max(mx, e)
    return {"blocks_erased": n_er, "block_erase_max_run": mx}


def write_pages(d, g, w, group=False):
    """group: 페이지 값이 같은 블록을 묶어 씀(page_groups.py), 이때 page_reads.csv·page_programs.csv는 만들지 않음.
    HBFSIM_PAGE_COUNTS 이진 파일 + 마모 기록의 지우기 횟수 → 페이지별·블록별 CSV + 요약. 다 쓰면 이진 파일은 지움(CSV와 같은 내용)."""
    src = Path(d) / PAGE_BIN
    if not src.exists():
        return {}
    bpp, er = g["blocks_per_plane"], w.get("block_erase_counts") or []
    ini = w.get("initial_block_erase_counts") or [0] * len(er)
    if len(er) != g["blocks"]:
        raise ValueError("마모 기록의 블록 수가 다름")
    erased = {i for i, (a, b) in enumerate(zip(er, ini)) if a != b}
    head = ["block_index", "stack", "channel", "die", "plane_in_die", "block_in_plane"]
    hist, rp, pp = {}, 0, 0
    s = {"page_read_max": 0, "page_read_sum": 0, "page_prog_max": 0, "page_prog_sum": 0, "block_prog_max": 0}
    one = lambda k: open(os.devnull if group else Path(d) / k, "w", newline="")
    with open(src, "rb") as f, one("page_reads.csv") as fr, one("page_programs.csv") as fp, open(Path(d) / "block_counts.csv", "w", newline="") as fb:
        tag, n, blocks, recs = f.readline().split()
        n, recs = int(n), int(recs)
        if tag != b"hbfsim.page_counts.v1" or n != g["pages_per_block"] or int(blocks) != g["blocks"]:
            raise ValueError("페이지 횟수 파일의 구조가 다름")
        wr, wp, wb = csv.writer(fr), csv.writer(fp), csv.writer(fb)
        cols = [f"page_{i}" for i in range(n)]
        wr.writerow(head + cols); wp.writerow(head + cols)
        wb.writerow(head + ["read_pages", "program_pages", "erases_this_run", "erases_lifetime", "pages_read", "page_read_max"])

        gr, gp = (page_groups.Writer(d, k, bpp, g["planes"], n) for k in page_groups.KINDS) if group else (None, None)

        def put(wt, gw, b, c, v):
            if gw:
                gw.add(b, ",".join(map(str, v)), sum(v))
            else:
                wt.writerow(c + list(v))

        def block_row(b, r, p):
            st, ch, die, pl = plane_coord(b // bpp, g)
            c = [b, st, ch, die, pl, b % bpp]
            if r and any(r):
                put(wr, gr, b, c, r)
            if p and any(p):
                put(wp, gp, b, c, p)
            wb.writerow(c + [sum(r), sum(p), er[b] - ini[b], er[b], n - r.count(0) if r else 0, max(r) if r else 0])

        rest = iter(sorted(erased)); nxt = next(rest, None)
        for _ in range(recs):
            a = array.array("I"); a.fromfile(f, 1 + 2 * n)
            b, r, p = a[0], a[1:1 + n], a[1 + n:]
            while nxt is not None and nxt < b:        # 지워지기만 하고 읽기·쓰기가 없던 블록
                block_row(nxt, [], []); nxt = next(rest, None)
            if nxt == b:
                nxt = next(rest, None)
            block_row(b, r, p)
            for v in r:
                if v:
                    hist[v] = hist.get(v, 0) + 1
            rp += n - r.count(0); pp += n - p.count(0)
            s["page_read_max"] = max(s["page_read_max"], max(r)); s["page_read_sum"] += sum(r)
            s["page_prog_max"] = max(s["page_prog_max"], max(p)); s["page_prog_sum"] += sum(p)
            s["block_prog_max"] = max(s["block_prog_max"], sum(p))
        while nxt is not None:
            block_row(nxt, [], []); nxt = next(rest, None)
        if group:
            gr.close(); gp.close()
    with open(Path(d) / "page_read_hist.csv", "w", newline="") as f:
        h = csv.writer(f); h.writerow(["reads_per_page", "pages"]); h.writerows(sorted(hist.items()))
    s.update({"page_read_pages": rp, "page_read_mean": s["page_read_sum"] / rp if rp else 0, "page_prog_pages": pp})
    src.unlink()
    return s


LOGS = ("wear", "summary-hbf-wear", "heat_sum.json", "heat.jsonl", "heat.pipe", PAGE_BIN)


def trim_logs(d):
    """횟수 CSV를 만든 뒤 집계에만 쓴 중간 기록(배치 시각별 합계, 엔진 마모 기록)을 지움 → 지운 바이트 수.
    횟수 CSV, plane_counts.json, result.json, summary.json, 설정·명령 파일은 그대로."""
    n = 0
    for name in LOGS:
        p = Path(d) / name
        if p.is_symlink():
            continue
        try:
            if p.is_dir():
                n += sum(f.stat().st_size for f in p.rglob("*") if f.is_file()); shutil.rmtree(p)
            elif p.exists():
                n += p.stat().st_size; p.unlink()
        except OSError:      # 못 지워도(백신이 잡고 있는 등) 결과에는 영향 없음
            pass
    return n


def from_stream(d, g, heat_events):
    """plane_count.py가 모은 배치별 증분 합계(dict) → 파일."""
    ps = g["page_size"]; blk = g["pages_per_block"] * ps
    return write_planes(d, g, [b // ps for b in heat_events["read"]], [b // ps for b in heat_events["write"]],
                        [b // blk for b in heat_events["erase"]], [b // ps for b in heat_events["gc_write"]],
                        {"heat_batches": heat_events["events"]})


def from_wear(d, g, wear_json, group=False):
    w = json.loads(Path(wear_json).read_text())
    if len(w.get("block_erase_counts", [])) != g["blocks"]:
        return {}
    out = write_blocks(d, g, w["block_erase_counts"], w.get("initial_block_erase_counts") or None)
    out.update(write_pages(d, g, w, group))
    return out


def from_engine_summary(d, g, summary_json, group=False):
    """엔진 단독 summary.json (address_heatmap + hbf_wear) → 파일."""
    doc = json.loads(Path(summary_json).read_text())
    sc = doc["scenarios"][0]
    out = {}
    hm = sc.get("address_heatmap") or {}
    dom = next((x for x in hm.get("domains", []) if x.get("domain") == "hbf_physical"), None)
    if dom and len(dom.get("bins", [])) == g["planes"]:
        b = dom["bins"]
        out.update(write_planes(d, g, [x["read_accesses"] for x in b], [x["write_accesses"] for x in b],
                                [x["erase_accesses"] for x in b]))
    wear = sc.get("hbf_wear")
    if isinstance(wear, dict) and len(wear.get("block_erase_counts", [])) == g["blocks"]:
        out.update(write_blocks(d, g, wear["block_erase_counts"], wear.get("initial_block_erase_counts") or None))
        out.update(write_pages(d, g, wear, group))
    return out
