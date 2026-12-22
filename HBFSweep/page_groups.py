"""페이지별 횟수 묶기 (0.8.5, 선택): 256페이지 값이 모두 같은 블록들을 한 묶음으로 적어 파일을 작게 함. 잃는 값은 없음.

  page_reads_groups.csv   묶음마다 1줄: group, blocks(블록 수), block_total(블록 하나의 합), page_0 … page_255
  page_reads_blocks.csv   어느 블록이 어느 묶음인지: block_in_plane, plane_first, plane_last, group
                          = plane_first~plane_last의 모든 plane에서 block_in_plane번 블록은 그 묶음의 값
  (page_programs_* 도 같은 형식. 여기 없는 블록은 모든 페이지가 0)
plane 번호 → stack/channel/die는 plane_counts.csv. block_index = plane × 블록/plane + block_in_plane.

명령 (점 폴더 = plane_counts.json이 있는 폴더, 여러 개 가능):
  python3 page_groups.py expand <점 폴더>…            묶은 파일 → 원래 page_reads.csv, page_programs.csv
  python3 page_groups.py pack [--delete] <점 폴더>…   원래 파일 → 묶은 파일. 되돌려서 똑같은지 확인하고, --delete면 그 뒤 원래 파일을 지움
"""
import array, csv, hashlib, json, os, sys
from pathlib import Path

HEAD = ["block_index", "stack", "channel", "die", "plane_in_die", "block_in_plane"]
KINDS = ("page_reads", "page_programs")
FILES = tuple(f"{k}_{x}.csv" for k in KINDS for x in ("groups", "blocks"))


class Writer:
    """add(블록 번호, "페이지 값,…") 을 블록마다 부르고 close(). 메모리에는 묶음의 해시와 블록당 12바이트만 둠."""
    def __init__(self, d, kind, bpp, planes, pages):
        self.d, self.kind, self.bpp, self.planes, self.pages = Path(d), kind, bpp, planes, pages
        self.ids, self.n, self.sums, self.where = {}, array.array("Q"), [], []
        self.tmp = self.d / f"{kind}_groups.tmp"; self.f = open(self.tmp, "w", newline="")

    def add(self, block, line, total):
        h = hashlib.blake2b(line.encode(), digest_size=16).digest(); q = self.ids.get(h)
        if q is None:
            q = self.ids[h] = len(self.sums); self.sums.append(total); self.n.append(0); self.f.write(line + "\n")
        self.n[q] += 1; pl, bip = divmod(block, self.bpp)
        self.where.append((bip * self.planes + pl) << 32 | q)

    def close(self):
        self.f.close(); a, b = (self.d / f"{self.kind}_{x}.csv" for x in ("groups", "blocks"))
        with open(self.tmp) as s, open(a, "w", newline="") as o:
            o.write(",".join(["group", "blocks", "block_total", *(f"page_{i}" for i in range(self.pages))]) + "\r\n")
            for q, line in enumerate(s):
                o.write(f"{q},{self.n[q]},{self.sums[q]},{line.rstrip()}\r\n")
        self.tmp.unlink(); self.where.sort()
        with open(b, "w", newline="") as o:
            w = csv.writer(o); w.writerow(["block_in_plane", "plane_first", "plane_last", "group"]); cur = None
            for x in self.where:
                bip, pl = divmod(x >> 32, self.planes); q = x & 0xffffffff
                if cur and cur[0] == bip and cur[2] == pl - 1 and cur[3] == q:
                    cur[2] = pl
                else:
                    if cur:
                        w.writerow(cur)
                    cur = [bip, pl, pl, q]
            if cur:
                w.writerow(cur)


def _geometry(d):
    return json.loads((Path(d) / "plane_counts.json").read_text())["geometry"]


def lines(d, kind):
    """묶은 파일 → 원래 CSV의 줄(제목 줄부터)."""
    d = Path(d); g = _geometry(d); bpp, val = g["blocks_per_plane"], []
    with open(d / f"{kind}_groups.csv", newline="") as f:
        cols = f.readline().rstrip("\r\n").split(",")[3:]
        for line in f:
            val.append(line.rstrip("\r\n").split(",", 3)[3])
    yield ",".join(HEAD + cols) + "\r\n"
    at = []
    with open(d / f"{kind}_blocks.csv", newline="") as f:
        r = csv.reader(f); next(r)
        for bip, p0, p1, q in r:
            at += [(p * bpp + int(bip)) << 32 | int(q) for p in range(int(p0), int(p1) + 1)]
    at.sort(); ppd, dpc, nch = g["planes_per_die"], g["dies_per_channel"], g["channels"]
    for x in at:
        b = x >> 32; pl, bip = divmod(b, bpp); i, pd = divmod(pl, ppd); i, die = divmod(i, dpc); st, ch = divmod(i, nch)
        yield f"{b},{st},{ch},{die},{pd},{bip},{val[x & 0xffffffff]}\r\n"


def expand(d, kind):
    out = Path(d) / f"{kind}.csv"; tmp = out.with_suffix(".tmp")
    try:
        with open(tmp, "w", newline="") as f:
            f.writelines(lines(d, kind))
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    return out


def pack(d, kind, delete=False):
    src = Path(d) / f"{kind}.csv"; g = _geometry(d)
    with open(src, newline="") as f:
        w = Writer(d, kind, g["blocks_per_plane"], g["planes"], len(f.readline().split(",")) - 6)
        for line in f:
            b = line.rstrip("\r\n").split(",", 6); w.add(int(b[0]), b[6], sum(map(int, b[6].split(","))))
    w.close(); out = [Path(d) / f"{kind}_{x}.csv" for x in ("groups", "blocks")]
    with open(src, newline="") as f:
        same = all(a == b for a, b in zip(f, lines(d, kind))) and src.stat().st_size == sum(map(len, lines(d, kind)))
    if not same:
        for p in out:
            p.unlink()
        raise ValueError(f"{src}: 되돌린 내용이 원본과 달라 묶은 파일을 지움 (원본은 그대로)")
    n = src.stat().st_size
    if delete:
        src.unlink()
    return n, sum(p.stat().st_size for p in out)


def main(a):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(errors="replace")
    if len(a) < 2 or a[0] not in ("expand", "pack"):
        sys.exit(__doc__)
    dele = "--delete" in a; dirs = [x for x in a[1:] if x != "--delete"]; n = 0
    for d in dirs:
        for k in KINDS:
            if a[0] == "expand" and (Path(d) / f"{k}_groups.csv").is_file():
                p = expand(d, k); n += 1; print(f"{p}  {p.stat().st_size / 1e6:.1f} MB", flush=True)
            elif a[0] == "pack" and (Path(d) / f"{k}.csv").is_file():
                x, y = pack(d, k, dele); n += 1; print(f"{d}/{k}: {x / 1e6:.2f} → {y / 1e6:.2f} MB, 원본과 같음 확인" + (", 원본 지움" if dele else ""), flush=True)
    if not n:
        sys.exit("바꿀 파일이 없음 (점 폴더를 적었는지 확인)")


if __name__ == "__main__":
    main(sys.argv[1:])
