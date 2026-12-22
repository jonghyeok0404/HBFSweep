"""스윕 결과(state.json) -> SVG 그래프. 표준 라이브러리만 사용.
1차원: x = 스윕 인자, y = 선택 결과값 (꺾은선)
2차원: x/y = 두 스윕 인자, 색 = 선택 결과값 (히트맵 + 색 막대)
기본 실행 2차원(spec.chart == "lines"): x = 주 변수, 색별 선 = 부 변수 값 (이름표 포함)
"""
import math
from html import escape

FONT = "Pretendard, 'Apple SD Gothic Neo', 'Noto Sans KR', sans-serif"
LO, HI = (234, 241, 251), (22, 58, 128)


def fmt(v):
    if v is None:
        return "–"
    a = abs(v)
    if a == 0:
        return "0"
    if a >= 1e6 or a < 1e-3:
        m, e = f"{v:.3e}".split("e")
        return f"{m}e{int(e)}"
    if a >= 100:
        return f"{v:,.1f}".rstrip("0").rstrip(".")
    if a >= 1:
        return f"{v:.3f}".rstrip("0").rstrip(".")
    return f"{v:.4g}"


def nice_ticks(lo, hi, n=5):
    if hi == lo:
        hi = lo + (abs(lo) or 1)
    span = hi - lo
    step = 10 ** math.floor(math.log10(span / n))
    for m in (1, 2, 2.5, 5, 10):
        if span / (step * m) <= n:
            step *= m
            break
    t0 = math.floor(lo / step) * step
    ticks, t = [], t0
    while True:
        ticks.append(round(t, 12))
        if t >= hi - step * 1e-9:
            break
        t += step
    return ticks


def color(t):
    t = min(1, max(0, t))
    return "rgb(%d,%d,%d)" % tuple(round(a + (b - a) * t) for a, b in zip(LO, HI))


def render(state, metric, metric_label, params_meta, title=None):
    axes, pts = state["axes"], state["points"]
    if len(axes) == 2 and state["spec"].get("chart") == "lines":
        return render_lines(state, metric, metric_label, params_meta, title)
    val = lambda p: (p.get("metrics") or {}).get(metric)
    lab = lambda k: f'{params_meta[k]["label"]} [{params_meta[k]["unit"]}]'
    spec = state["spec"]
    title = title or f'{metric_label} · {spec["model"].replace(".json", "")} · {spec.get("basic_label") or spec.get("policy") or spec.get("placement", "")}'
    W, H = 860, 540
    L, R, T, B = 86, 150 if len(axes) == 2 else 40, 76, 64
    pw, ph = W - L - R, H - T - B
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="{FONT}">',
         f'<rect width="{W}" height="{H}" fill="#fff"/>',
         f'<text x="{L}" y="28" font-size="16" font-weight="600" fill="#1d2330">{escape(title)}</text>',
         f'<text x="{L}" y="46" font-size="12" fill="#5d6677">스윕 {escape(state["id"])} · 점 {len(pts)}개 · 실패 {sum(p["status"] in ("failed", "invalid") for p in pts)}개</text>']
    txt = lambda x, y, s, size=12, anchor="middle", fill="#1d2330", extra="": o.append(
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" fill="{fill}" {extra}>{escape(s)}</text>')
    if len(axes) == 1:
        xs = axes[0]["values"]
        d = sorted([(p["coord"][0], val(p)) for p in pts if val(p) is not None])
        x0, x1 = min(xs), max(xs)
        if x0 == x1:
            x0, x1 = x0 - 1, x1 + 1
        pad = (x1 - x0) * 0.04
        x0, x1 = x0 - pad, x1 + pad
        ys = [v for _, v in d] or [0, 1]
        ylo, yhi = min(0, min(ys)), max(ys)
        yt = nice_ticks(ylo, yhi)
        ylo, yhi = min(yt[0], ylo), max(yt[-1], yhi)
        sx = lambda v: L + (v - x0) / (x1 - x0) * pw
        sy = lambda v: T + ph - (v - ylo) / ((yhi - ylo) or 1) * ph
        for t in yt:
            o.append(f'<line x1="{L}" x2="{L + pw}" y1="{sy(t):.1f}" y2="{sy(t):.1f}" stroke="#e6e9ef"/>')
            txt(L - 8, sy(t) + 4, fmt(t), 11, "end", "#5d6677")
        xt = xs if len(xs) <= 12 else nice_ticks(min(xs), max(xs), 8)
        for t in xt:
            txt(sx(t), T + ph + 18, fmt(t), 11, "middle", "#5d6677")
        o.append(f'<line x1="{L}" x2="{L + pw}" y1="{T + ph}" y2="{T + ph}" stroke="#9aa3b2"/>')
        o.append(f'<line x1="{L}" x2="{L}" y1="{T}" y2="{T + ph}" stroke="#9aa3b2"/>')
        if d:
            o.append('<polyline fill="none" stroke="#2f5fb3" stroke-width="2" points="' + " ".join(f"{sx(x):.1f},{sy(y):.1f}" for x, y in d) + '"/>')
            for x, y in d:
                o.append(f'<circle cx="{sx(x):.1f}" cy="{sy(y):.1f}" r="4.5" fill="#2f5fb3" stroke="#fff" stroke-width="2"/>')
            if len(d) <= 12:
                for x, y in d:
                    txt(sx(x), sy(y) - 10, fmt(y), 10, "middle", "#1d2330")
        txt(L + pw / 2, H - 16, lab(axes[0]["param"]), 13)
        txt(22, T + ph / 2, metric_label, 13, "middle", "#1d2330", f'transform="rotate(-90 22 {T + ph / 2:.1f})"')
    else:
        xs, ys = axes[0]["values"], axes[1]["values"]
        cw, ch = pw / len(xs), ph / len(ys)
        vs = [val(p) for p in pts if val(p) is not None]
        lo, hi = (min(vs), max(vs)) if vs else (0, 1)
        for p in pts:
            i, j, v = xs.index(p["coord"][0]), ys.index(p["coord"][1]), val(p)
            x, y = L + i * cw, T + (len(ys) - 1 - j) * ch
            fill = color((v - lo) / (hi - lo) if hi > lo else 0.5) if v is not None else ("#f3d6d6" if p["status"] in ("failed", "invalid") else "#eef0f3")
            o.append(f'<rect x="{x + 1:.1f}" y="{y + 1:.1f}" width="{cw - 2:.1f}" height="{ch - 2:.1f}" rx="2" fill="{fill}"/>')
            if cw > 44 and ch > 18:
                dark = v is not None and hi > lo and (v - lo) / (hi - lo) > 0.55
                txt(x + cw / 2, y + ch / 2 + 4, fmt(v) if v is not None else p["status"], 11, "middle", "#fff" if dark else "#1d2330")
        step_x = max(1, len(xs) // 12); step_y = max(1, len(ys) // 12)
        for i, v in enumerate(xs):
            if i % step_x == 0:
                txt(L + i * cw + cw / 2, T + ph + 18, fmt(v), 11, "middle", "#5d6677")
        for j, v in enumerate(ys):
            if j % step_y == 0:
                txt(L - 8, T + (len(ys) - 1 - j) * ch + ch / 2 + 4, fmt(v), 11, "end", "#5d6677")
        txt(L + pw / 2, H - 16, lab(axes[0]["param"]), 13)
        txt(22, T + ph / 2, lab(axes[1]["param"]), 13, "middle", "#1d2330", f'transform="rotate(-90 22 {T + ph / 2:.1f})"')
        bx = L + pw + 28
        for k in range(40):
            o.append(f'<rect x="{bx}" y="{T + ph - (k + 1) * ph / 40:.1f}" width="16" height="{ph / 40 + 0.6:.1f}" fill="{color(k / 39)}"/>')
        txt(bx + 22, T + 10, fmt(hi), 11, "start", "#5d6677")
        txt(bx + 22, T + ph, fmt(lo), 11, "start", "#5d6677")
        words, line, lines = metric_label.split(), "", []
        for w in words:
            if len(line + w) > 10 and line:
                lines.append(line); line = ""
            line += w + " "
        lines.append(line)
        for n, ln in enumerate(lines[:3]):
            txt(bx, T + ph + 20 + n * 14, ln.strip(), 11, "start", "#1d2330")
    o.append("</svg>")
    return "\n".join(o)


# ---- 여러 1차원 스윕을 한 그래프에 (색 + 점 모양으로 구분) -------------------------------
# dataviz 참조 팔레트(밝은 배경) 1~7번: 인접 색약 대비 통과. 흰 배경 대비가 낮은 색이 있어
# 범례 + 선 끝 이름표(글자색은 본문색) + 점 모양으로 함께 구분한다.
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]
SHAPES = ["circle", "square", "triangle", "diamond", "circle-open", "square-open", "triangle-open"]


def _marker(shape, x, y, c):
    r = 4.5
    fill, stroke = (c, "#fff") if not shape.endswith("open") else ("#fff", c)
    base = shape.replace("-open", "")
    if base == "circle":
        return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{fill}" stroke="{stroke}" stroke-width="1.8"/>'
    if base == "square":
        return f'<rect x="{x - r:.1f}" y="{y - r:.1f}" width="{2 * r}" height="{2 * r}" rx="1" fill="{fill}" stroke="{stroke}" stroke-width="1.8"/>'
    if base == "triangle":
        return f'<polygon points="{x:.1f},{y - r - 1:.1f} {x - r - 1:.1f},{y + r:.1f} {x + r + 1:.1f},{y + r:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="1.8"/>'
    return f'<polygon points="{x:.1f},{y - r - 1:.1f} {x + r + 1:.1f},{y:.1f} {x:.1f},{y + r + 1:.1f} {x - r - 1:.1f},{y:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="1.8"/>'


def _lines_svg(data, xlab, metric_label, title, subtitle, legend_title=None, value_labels=False):
    """data: [(이름, [(x, y), ...])] — 색 + 점 모양 + 선 끝 이름표로 구분한 꺾은선 여러 개."""
    xs = [x for _, d in data for x, _ in d] or [0, 1]
    ys = [y for _, d in data for _, y in d] or [0, 1]
    x0, x1 = min(xs), max(xs)
    if x0 == x1:
        x0, x1 = x0 - 1, x1 + 1
    pad = (x1 - x0) * 0.04; x0, x1 = x0 - pad, x1 + pad
    yt = nice_ticks(min(0, min(ys)), max(ys))
    ylo, yhi = yt[0], yt[-1]
    W, H = 960, 560
    L, R, T = 86, 290, 76
    leg_rows = len(data)
    B = 64
    pw, ph = W - L - R, H - T - B
    sx = lambda v: L + (v - x0) / (x1 - x0) * pw
    sy = lambda v: T + ph - (v - ylo) / ((yhi - ylo) or 1) * ph
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="{FONT}">',
         f'<rect width="{W}" height="{H}" fill="#fff"/>',
         f'<text x="{L}" y="28" font-size="16" font-weight="600" fill="#1d2330">{escape(title)}</text>',
         f'<text x="{L}" y="48" font-size="12" fill="#5d6677">{escape(subtitle)}</text>']
    t = lambda x, y, s, size=12, anchor="middle", fill="#1d2330", extra="": o.append(
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" fill="{fill}" {extra}>{escape(s)}</text>')
    for v in yt:
        o.append(f'<line x1="{L}" x2="{L + pw}" y1="{sy(v):.1f}" y2="{sy(v):.1f}" stroke="#e6e9ef"/>')
        t(L - 8, sy(v) + 4, fmt(v), 11, "end", "#5d6677")
    allx = sorted(set(xs))
    for v in (allx if len(allx) <= 12 else nice_ticks(min(allx), max(allx), 8)):
        t(sx(v), T + ph + 18, fmt(v), 11, "middle", "#5d6677")
    o.append(f'<line x1="{L}" x2="{L + pw}" y1="{T + ph}" y2="{T + ph}" stroke="#9aa3b2"/>')
    o.append(f'<line x1="{L}" x2="{L}" y1="{T}" y2="{T + ph}" stroke="#9aa3b2"/>')
    t(L + pw / 2, H - 16, xlab, 13)
    t(22, T + ph / 2, metric_label, 13, "middle", "#1d2330", f'transform="rotate(-90 22 {T + ph / 2:.1f})"')
    ends = []
    for k, (name, d) in enumerate(data):
        c, shp = SERIES[k], SHAPES[k]
        if len(d) > 1:
            o.append(f'<polyline fill="none" stroke="{c}" stroke-width="2" points="' + " ".join(f"{sx(x):.1f},{sy(y):.1f}" for x, y in d) + '"/>')
        for x, y in d:
            o.append(_marker(shp, sx(x), sy(y), c))
        if d:
            ends.append([sy(d[-1][1]), k])
    # 선 끝 이름표: 겹치지 않게 위아래로 밀어 정렬, 지시선으로 연결
    ends.sort()
    for i in range(1, len(ends)):
        ends[i].append(max(ends[i][0], (ends[i - 1][2] if len(ends[i - 1]) > 2 else ends[i - 1][0]) + 15))
    if ends:
        ends[0].append(ends[0][0])
    for e in ends:
        y0, k, y1 = e[0], e[1], e[2]
        name, d = data[k]
        xe = sx(d[-1][0])
        o.append(f'<line x1="{xe + 7:.1f}" y1="{y0:.1f}" x2="{L + pw + 14:.1f}" y2="{y1:.1f}" stroke="{SERIES[k]}" stroke-width="1"/>')
        o.append(_marker(SHAPES[k], L + pw + 22, y1, SERIES[k]))
        t(L + pw + 32, y1 + 4, (name[:36] + "…") if len(name) > 37 else name, 11, "start", "#1d2330")
    if legend_title:   # 이름표 열 위에 부 변수 이름
        t(L + pw + 14, T - 10, legend_title, 12, "start", "#1d2330", 'font-weight="600"')
    if value_labels:   # 점이 적으면 값 표시 (선마다 색 대신 본문색)
        for k, (name, d) in enumerate(data):
            if len(d) <= 8:
                for x, y in d:
                    t(sx(x), sy(y) - 9, fmt(y), 9, "middle", "#5d6677")
    o.append("</svg>")
    return "\n".join(o)


def render_overlay(series, metric, metric_label, params_meta, title=None):
    """series: [(이름, state)] — 모두 1차원이고 x 인자가 같아야 한다."""
    if not series:
        raise ValueError("합칠 스윕이 없음")
    if len(series) > len(SERIES):
        raise ValueError(f"한 그래프에 최대 {len(SERIES)}개까지")
    params = {st["axes"][0]["param"] for _, st in series if len(st["axes"]) == 1}
    if any(len(st["axes"]) != 1 for _, st in series) or len(params) != 1:
        raise ValueError("같은 인자로 스윕한 1차원 결과끼리만 합칠 수 있음")
    xp = params.pop()
    lab = f'{params_meta[xp]["label"]} [{params_meta[xp]["unit"]}]' if xp in params_meta else xp
    # 모든 스윕에 공통인 이름 조각은 부제목으로 올리고, 이름표에는 다른 부분만 남긴다
    toks = [[t.strip() for t in name.split("·") if t.strip()] for name, _ in series]
    common = [t for t in toks[0] if all(t in tk for tk in toks[1:])] if len(toks) > 1 else []
    short = [" · ".join(t for t in tk if t not in common) or " · ".join(tk) for tk in toks]
    series = [(short[i], st) for i, (_, st) in enumerate(series)]
    data = []
    for name, st in series:
        d = sorted((p["coord"][0], (p.get("metrics") or {}).get(metric)) for p in st["points"] if p.get("coord"))
        data.append((name, [(x, y) for x, y in d if y is not None]))
    return _lines_svg(data, lab, metric_label, title or metric_label + " — 스윕 비교",
                      f'{len(data)}개 스윕' + ((" · 공통: " + " · ".join(common)) if common else ""))



def render_lines(state, metric, metric_label, params_meta, title=None):
    """기본 실행 2차원 스윕: 가로축 = 주 변수(축 0), 색별 선 = 부 변수(축 1) 값."""
    ax0, ax1 = state["axes"][0], state["axes"][1]
    lab = lambda k: f'{params_meta[k]["label"]} [{params_meta[k]["unit"]}]'
    u1 = params_meta[ax1["param"]]["unit"]
    data = []
    for v in ax1["values"]:
        d = sorted((p["coord"][0], (p.get("metrics") or {}).get(metric)) for p in state["points"]
                   if len(p.get("coord") or []) == 2 and p["coord"][1] == v)
        data.append((f"{fmt(v)} {u1}", [(x, y) for x, y in d if y is not None]))
    spec = state["spec"]
    pts = state["points"]
    title = title or f'{metric_label} · {spec["model"].replace(".json", "")} · {spec.get("basic_label") or spec.get("policy", "")}'
    sub = (f'스윕 {state["id"]} · 가로축 {params_meta[ax0["param"]]["label"]}, 색 {params_meta[ax1["param"]]["label"]} · '
           f'점 {len(pts)}개 · 실패 {sum(p["status"] in ("failed", "invalid") for p in pts)}개')
    return _lines_svg(data, lab(ax0["param"]), metric_label, title, sub, legend_title=lab(ax1["param"]),
                      value_labels=len(ax0["values"]) <= 6 and len(data) <= 3)


def render_grid(svgs, cols=2, title=None, gap=12):
    """0.6.3 내보내기: 그래프 여러 장을 화면 배치(열 수)대로 한 장에 붙임. 각 SVG는 width/height 속성이 있어야 함."""
    import re as _re
    cols = max(1, min(int(cols), 4))
    sizes = []
    for s in svgs:
        m = _re.search(r'<svg[^>]*\bwidth="([\d.]+)"[^>]*\bheight="([\d.]+)"', s)
        sizes.append((float(m.group(1)), float(m.group(2))) if m else (900.0, 420.0))
    cw = max(w for w, _ in sizes)
    rows = [list(range(i, min(i + cols, len(svgs)))) for i in range(0, len(svgs), cols)]
    top = 34 if title else 0
    rh = [max(sizes[i][1] for i in r) for r in rows]
    W = cols * cw + (cols + 1) * gap if len(svgs) >= cols else len(svgs) * cw + (len(svgs) + 1) * gap
    H = top + sum(rh) + (len(rows) + 1) * gap
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.0f} {H:.0f}" width="{W:.0f}" height="{H:.0f}" font-family="{FONT}">',
         f'<rect width="{W:.0f}" height="{H:.0f}" fill="#fff"/>']
    if title:
        o.append(f'<text x="{gap}" y="24" font-size="16" font-weight="600" fill="#1d2330">{escape(title)}</text>')
    y = top + gap
    for r, h in zip(rows, rh):
        for j, i in enumerate(r):
            x = gap + j * (cw + gap)
            inner = _re.sub(r'^\s*<\?xml[^>]*>\s*', '', svgs[i])
            inner = _re.sub(r'^<svg\b', f'<svg x="{x:.0f}" y="{y:.0f}"', inner, count=1)
            o.append(inner)
        y += h + gap
    o.append("</svg>")
    return "\n".join(o)
