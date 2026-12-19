"""오버레이에 그릴 것 목록을 만든다.

primitive:
  ('line',   [(x,y),...], color, width, dashed)
  ('circle', (x,y), r, color, width)
  ('text',   (x,y), str, color, size)
  ('dot',    (x,y), r, color)                    채운 원
  ('box',    (x0,y0,x1,y1), color)               반투명 배경 상자 (글귀 블록 밑에 깔아 테이블이 비쳐 보이게)
"""
import math

COLORS = ["#39ff14", "#ffb000", "#00e5ff", "#ff6bd6", "#b388ff", "#fff35c", "#ff7a5c", "#7cffcb"]   # 1순위부터
KOR_MODE = {"4ball": "4구", "4ball_finish": "4구 마무리(3쿠션)", "3cushion": "3구(3쿠션)"}


def english_text(e):
    """당점을 사람 말로: '정중앙' / '12시 2팁 (밀어치기)' / '3시 1팁 (오른쪽)'"""
    tx, ty = e
    tips = int(round(math.hypot(tx, ty) * 3))
    if tips == 0:
        return "정중앙"
    deg = math.degrees(math.atan2(tx, ty)) % 360           # 12시에서 시계 방향
    clock = int(round(deg / 30)) % 12 or 12
    parts = []
    if ty > 0.15:
        parts.append("밀어치기")
    elif ty < -0.15:
        parts.append("끌어치기")
    if tx > 0.15:
        parts.append("오른쪽")
    elif tx < -0.15:
        parts.append("왼쪽")
    return f"{clock}시 {tips}팁 ({' '.join(parts)})"


def cue_diagram(cx, cy, R, e, col):
    """게임 당점 고르는 공처럼 생긴 작은 그림: 공 테두리, 1·2팁 원, 십자, 당점 점."""
    out = [("dot", (cx, cy), R, "#f2f2f2"),
           ("circle", (cx, cy), R, "#202020", 2),
           ("circle", (cx, cy), R * 2 / 3, "#b0b0b0", 1),
           ("circle", (cx, cy), R / 3, "#b0b0b0", 1),
           ("line", [(cx - R, cy), (cx + R, cy)], "#b0b0b0", 1, False),
           ("line", [(cx, cy - R), (cx, cy + R)], "#b0b0b0", 1, False)]
    tx, ty = e
    out.append(("dot", (cx + tx * R, cy - ty * R), max(3, R * 0.16), "#e00000"))
    out.append(("circle", (cx + tx * R, cy - ty * R), max(3, R * 0.16), col, 2))
    return out


LINE_H = 26        # 글귀 한 줄 높이 (배율 1 기준)
BOX = "#000000"    # 글귀 배경 상자 색 (반투명으로 그림)


def text_w(t, size):
    """글자 폭 대략 (app.py tk 글꼴 = size*1.3 픽셀). 한글·기호는 1칸, 영문·숫자는 0.6칸."""
    px = size * 1.3
    return sum(px * (1.0 if ord(ch) >= 0x2000 else 0.65) for ch in t)


def _rect_hit_circle(rect, c, rr):
    x0, y0, x1, y1 = rect
    nx, ny = min(max(c[0], x0), x1), min(max(c[1], y0), y1)
    return math.hypot(c[0] - nx, c[1] - ny) < rr


def _line_len_in(rect, pts):
    """경로가 상자 안을 지나는 길이 (구간을 잘게 나눠 셈)."""
    x0, y0, x1, y1 = rect
    tot = 0.0
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        d = math.hypot(bx - ax, by - ay)
        n = max(1, int(d / 10))
        for i in range(n):
            t = (i + 0.5) / n
            x, y = ax + (bx - ax) * t, ay + (by - ay) * t
            if x0 <= x <= x1 and y0 <= y <= y1:
                tot += d / n
    return tot


def _overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _obstacles(prims):
    """이미 그린 것 중 피해야 할 것: 공·고스트볼(원), 경로(선), 다른 글자(상자)."""
    circles, lines, rects = [], [], []
    for p in prims:
        if p[0] in ("circle", "dot"):
            circles.append((p[1], p[2]))
        elif p[0] == "line":
            lines.append(p[1])
        elif p[0] == "text":
            (x, y), t, size = p[1], p[2], p[4]
            rects.append((x, y, x + text_w(t, size), y + size * 1.5))
        elif p[0] == "box":
            rects.append(p[1])
    return circles, lines, rects


def _cost(rect, obs, balls):
    circles, lines, rects = obs
    c = 0.0
    for b in balls:                                   # 공을 가리는 게 가장 나쁨
        if _rect_hit_circle(rect, b[0], b[1]):
            c += 1e6
    for cc, rr in circles:
        if _rect_hit_circle(rect, cc, rr):
            c += 2e4
    for q in rects:
        if _overlap(rect, q):
            c += 5e4
    for pts in lines:
        c += _line_len_in(rect, pts) * 10
    return c


def _text_block(lines, x0, y0, k, size=15, table=None, avoid=(), balls=()):
    """줄글 블록. 2.6 2차(이가은): 테이블 위쪽 바깥에 다 들어가면 거기 둔다. 모자라면(줄이 많거나 테이블이
    화면 위에 붙어 있으면) 테이블 안 네 모서리 중 공·경로·글자가 가장 적은 쪽에 반투명 상자를 깔고 둔다
    (예전처럼 아래로 당기기만 하면 수구·경로를 덮었다).
    table: (x0,y0,x1,y1) 테이블 안쪽, avoid: 이미 그린 프리미티브, balls: [((x,y), 반지름), ...] 가리면 안 되는 공."""
    n = len(lines)
    if n == 0:
        return []
    lh = LINE_H * k
    tw = max(text_w(t, size * k) for t, _ in lines)
    th = lh * (n - 1) + size * k * 1.5
    pad = 6 * k
    top = y0 - (30 + LINE_H * (n - 1)) * k
    x = max(4.0, x0 + 10)

    def put(px, py):
        return [("text", (px, py + lh * i), t, c, size * k) for i, (t, c) in enumerate(lines)]

    if top >= 4.0 or table is None:
        return put(x, max(4.0, top))
    tx0, ty0, tx1, ty1 = table
    m = 8 * k
    w, h = tw + 2 * pad, th + 2 * pad
    xs = [tx0 + m, max(tx0 + m, tx1 - m - w)]
    ys = [ty0 + m, max(ty0 + m, ty1 - m - h)]
    obs = _obstacles(avoid)
    best = None
    for yy in ys:                                     # 위쪽 모서리를 먼저 (같은 점수면 위)
        for xx in xs:
            rect = (xx, yy, xx + w, yy + h)
            c = _cost(rect, obs, balls)
            if best is None or c < best[0] - 1e-6:
                best = (c, rect)
    rx0, ry0, rx1, ry1 = best[1]
    return [("box", (rx0, ry0, rx1, ry1), BOX)] + put(rx0 + pad, ry0 + pad)


def _free_label(anchor, text, size, r, k, table, avoid, balls, prefer_in=True):
    """공 옆 짧은 라벨 자리: 공의 오른쪽 위·왼쪽 위·오른쪽 아래·왼쪽 아래 중 테이블(화면) 안에 들어가고
    다른 공·글자에 안 겹치는 곳. 테이블 가운데 쪽을 먼저 본다."""
    ax, ay = anchor
    w, h = text_w(text, size), size * 1.5
    tx0, ty0, tx1, ty1 = table
    cxm, cym = (tx0 + tx1) / 2, (ty0 + ty1) / 2
    sx = 1 if ax < cxm else -1                        # 가운데 쪽 가로 방향
    sy = 1 if ay < cym else -1
    if not prefer_in:                                 # 오른쪽 위부터 (수구 라벨 예전 자리)
        sx, sy = 1, -1
    g = r * 1.1
    cands = []
    for dx in (sx, -sx):
        for dy in (-1, 1) if sy < 0 else (1, -1):
            px = ax + g if dx > 0 else ax - g - w
            py = ay - g - h * 0.6 if dy < 0 else ay + g - h * 0.4
            cands.append((px, py))
    obs = _obstacles(avoid)
    best = None
    for i, (px, py) in enumerate(cands):
        rect = (px, py, px + w, py + h)
        c = i * 1.0
        if px < tx0 or px + w > tx1 or py < ty0 or py + h > ty1:
            c += 1e7
        c += _cost(rect, obs, balls)
        if best is None or c < best[0]:
            best = (c, (px, py))
    return best[1]


def _balls(det, pad=4):
    return [((b["x"], b["y"]), det.radius + pad) for b in det.balls]


def no_shot_hint(cfg):
    """F2 후보가 0개일 때 해 볼 만한 것 한 줄 (2.6 2차)."""
    if cfg.get("draw_mode"):
        return "끌어치기 모드를 끄면(F9) 일반 샷도 찾아요"
    if not cfg.get("use_spin", True):
        return "스핀을 켜면(패널 '스핀') 당점 샷까지 더 찾아요 · F5로 직접 조준해 봐도 돼요"
    return "F5로 직접 조준해 보면 ±3° 안 가장 가까운 득점을 알려 줘요"


def _label_pos(ghost, obj, r, k, placed):
    """후보 번호(#k) 자리: 고스트볼에서 목적구 반대쪽으로 밀어 공 위에 안 겹치게. 이미 놓은 번호와도 안 겹치게."""
    gx, gy = ghost
    ux, uy = gx - obj[0], gy - obj[1]
    d = math.hypot(ux, uy)
    ux, uy = (ux / d, uy / d) if d > 1e-6 else (0.7071, -0.7071)
    w, h = 26 * k, 18 * k                       # 글자 상자 대략 크기 (13pt "#8")
    for step in range(6):
        dist = r + 8 * k + (w * 0.6) + step * h
        cx, cy = gx + ux * dist, gy + uy * dist
        if all(math.hypot(cx - px, cy - py) > h * 1.1 for px, py in placed):
            break
    placed.append((cx, cy))
    return (cx - w / 2, cy - h / 2)


def build(det, shots, setup, mode, cue_color, show_all=True, selected=0, scale=1.0, hint=None):
    """hint: 후보가 0개일 때 덧붙일 한 줄 (no_shot_hint)."""
    k = scale
    prims = []
    if det is None:
        return prims
    x0, y0, x1, y1 = det.table.inner
    prims.append(("line", [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)],
                  "#ffffff", 1, True))
    r = det.radius
    for b in det.balls:
        prims.append(("circle", (b["x"], b["y"]), r + 4, "#ffffff", 1))

    if setup and setup.get("mode"):
        mode = setup["mode"]
    head = f"[{KOR_MODE.get(mode, mode)} / 수구:{'흰공' if cue_color == 'white' else '노란공'}]"
    if not shots:
        lines = [(head + "  득점 경로를 못 찾았어요", "#ff5050")]
        if hint:
            lines.append((hint, "#ffffff"))
        blk = _text_block(lines, x0, y0, k, table=det.table.inner, avoid=prims, balls=_balls(det))
        return [b for b in blk if b[0] == "box"] + prims + [b for b in blk if b[0] != "box"]

    placed = []
    order = list(range(len(shots)))
    if not show_all:
        order = [selected % len(shots)]
    for rank in reversed(order):           # 1순위가 맨 위에 그려지게
        sh = shots[rank]
        col = COLORS[rank % len(COLORS)]
        w = 4 if rank == selected % len(shots) else 2
        pts = sh.trace.points
        ev = sh.trace.events[sh.score_index] if 0 <= sh.score_index < len(sh.trace.events) else None
        cut = ev.idx + 1 if ev is not None and ev.idx >= 0 else len(pts)
        prims.append(("line", pts[:cut], col, w, False))      # 득점 순간까지
        if cut < len(pts):
            prims.append(("line", pts[cut - 1:], col, 1, True))  # 그 뒤는 점선
        # 첫 접촉 지점의 고스트볼
        first = next((e for e in sh.trace.events if e.kind == "ball"), None)
        if first is not None:
            prims.append(("circle", (first.x, first.y), r, col, 2))
            if len(shots) > 3:                     # 후보가 많으면 고스트볼 옆에 번호 (목적구 반대쪽)
                obj = setup["pos"][first.target] if setup and first.target is not None \
                    and 0 <= first.target < len(setup["pos"]) else (first.x - r, first.y + r)
                prims.append(("text", _label_pos((first.x, first.y), obj, r, k, placed), f"#{rank + 1}", col, 13 * k))
        for idx, opts in sh.trace.object_paths.items():
            prims.append(("line", opts, col, 1, True))

    draw_all = len(shots) > 3 and all(tuple(x.english) == tuple(shots[0].english) for x in shots) and shots[0].english[1] <= -0.6
    if draw_all:                                   # 끌어치기 커맨더 센터: 줄을 짧게
        lines = [head + "  유턴 끌어치기 · 6시 2팁 · 힘 100%"]
        for rank, sh in enumerate(shots):
            lines.append(f"#{rank + 1}  {sh.angle:6.2f}°  쿠션 {sh.cushions}  안정성 {sh.robust:.0%}")
    else:
        lines = [head]
    for rank, sh in (enumerate(shots) if not draw_all else []):
        first = "  (쿠션 먼저: 최후 수단)" if getattr(sh, "first_cushion", False) else ""
        if getattr(sh, "far", False):
            first += "  (거리 아슬아슬: 100%로도 모자랄 수 있음)"
        if tuple(sh.english) != (0.0, 0.0):
            first += "  (유턴 끌어치기 · 힘 100%)" if sh.english[0] == 0 and sh.english[1] <= -0.6 else "  (스핀 세기는 추정)"
        lines.append(f"#{rank + 1}  각도 {sh.angle:6.2f}°  힘 {sh.power:.0f}%  당점 {english_text(sh.english)}  "
                     f"쿠션 {sh.cushions}  안정성 {sh.robust:.0%}{first}")
    # 수구 옆에 선택한 후보의 힘·당점 (2.6 2차: 테이블 안쪽에 두어 위쪽 글귀와 안 겹치게)
    cue = setup["pos"][setup["cue"]]
    sel = shots[selected % len(shots)]
    scol = COLORS[selected % len(shots) % len(COLORS)]
    lab = f"힘 {sel.power:.0f}%  ·  {english_text(sel.english)}"
    lsz = 18 * k
    lx, ly = _free_label(cue, lab, lsz, r + 4 * k, k, det.table.inner, prims, _balls(det), prefer_in=False)
    # 수구 옆 당점 그림: 라벨 반대쪽
    R = 26 * k
    dx = cue[0] - r - 12 * k - R if lx > cue[0] else cue[0] + r + 12 * k + R
    side = cue_diagram(dx, cue[1], R, sel.english, scol)
    side.append(("text", (lx, ly), lab, scol, lsz))
    blk = _text_block([(t, "#ffffff" if i == 0 else COLORS[(i - 1) % len(COLORS)]) for i, t in enumerate(lines)],
                      x0, y0, k, table=det.table.inner, avoid=prims + side, balls=_balls(det))
    prims[:0] = [b for b in blk if b[0] == "box"]    # 반투명 상자는 맨 밑에 (경로가 상자 위로 보이게)
    prims += [b for b in blk if b[0] != "box"] + side
    return prims


def thin(prims, r):
    """가는 선 모드 (끌어치기처럼 미세 조준용): 경로·링을 settings의 thin_px 굵기로, 고스트볼 링엔 중심점을 찍는다."""
    out = []
    for p in prims:
        if p[0] == "line":
            _, pts, col, w, dashed = p
            out.append(("line", pts, col, 0, dashed))     # 0 = 가는 선 (화면 배율과 상관없이 thin_px, 검은 테두리 없음)
        elif p[0] == "circle":
            _, c, rr, col, w = p[:5]
            out.append(("circle", c, rr, col, 0))
            if abs(rr - r) < 1.5:                    # 고스트볼(공 크기 원) → 중심점
                out.append(("dot", c, 3.0, col))
        else:
            out.append(p)
    return out


PREVIEW = "#ff4fd8"      # 내 조준 경로
GOLD = "#ffd166"         # 추천 샷 목표 링
FIX = "#39ff14"          # 조금 돌리면 득점되는 경로
STOP_LABEL = "멈춤(대략)"


def build_preview(det, pv, cue_color, scale=1.0):
    """내 조준 시뮬레이션(F5) 결과 그리기. 경로는 거리 제한 없이, 힘은 예상 정지 위치로 표시."""
    k = scale
    prims = []
    if det is None or pv is None:
        return prims
    x0, y0, x1, y1 = det.table.inner
    r = det.radius
    s = pv["setup"]
    for b in det.balls:
        prims.append(("circle", (b["x"], b["y"]), r + 4, "#ffffff", 1))

    fx = pv.get("fix")
    if fx:                                           # 조금 돌리면 득점되는 경로 (초록 점선)
        prims.append(("line", fx["trace"].points, FIX, 3, True))

    geo = pv["geo"]
    col = FIX if pv["scored"] else PREVIEW
    pts = geo.points
    kk = pv.get("score_k")
    if kk is not None:                               # 득점 순간까지 굵게, 그 뒤는 가늘게
        cut = geo.events[kk].idx + 1
        prims.append(("line", pts[:cut], col, 5, False))
        if cut < len(pts):                          # 득점 뒤는 다음 한 구간만 짧게
            (ax, ay), (bx, by) = pts[cut - 1], pts[cut]
            d = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
            if d > 1e-6:
                L = min(d, 6 * r)
                prims.append(("line", [(ax, ay), (ax + (bx - ax) / d * L, ay + (by - ay) / d * L)], col, 2, True))
    else:
        prims.append(("line", pts, col, 4, False))
    first = next((e for e in geo.events if e.kind == "ball"), None)
    if first is not None:
        prims.append(("circle", (first.x, first.y), r, col, 2))
    for _, opts in geo.object_paths.items():         # 맞은 공은 나가는 방향만 짧게 (게임 안내선처럼)
        if len(opts) >= 2:
            (ax, ay), (bx, by) = opts[0], opts[1]
            d = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
            if d > 1e-6:
                L = min(d, 8 * r)
                prims.append(("line", [(ax, ay), (ax + (bx - ax) / d * L, ay + (by - ay) / d * L)], col, 2, True))

    # 힘 100% 멈출 자리 (2.6: 항상 100%로 치니까 하나만). 2.6 2차: 실전 비교에서 공 몇 개~수십 개까지
    # 틀릴 수 있어서 "대략"으로, 라벨은 화면(테이블) 안쪽·공 없는 쪽에.
    for p, (mx, my) in pv["marks"]:
        prims.append(("circle", (mx, my), r, "#ffffff", 2))
        prims.append(("text", _free_label((mx, my), STOP_LABEL, 12 * k, r, k, det.table.inner, prims,
                                          _balls(det)), STOP_LABEL, "#ffffff", 12 * k))

    kor = KOR_MODE.get(pv["mode"], pv["mode"])
    tg = pv.get("target")
    if tg and tg.get("ghost"):                       # 추천 샷의 목표 링: 게임 링을 여기에 겹치면 된다
        gx, gy = tg["ghost"]
        gcol = FIX if tg["ok"] else GOLD
        prims.append(("circle", (gx, gy), r, gcol, 4))
        prims.append(("circle", (gx, gy), r * 0.15, gcol, 3))
        prims.append(("text", (gx + r * 1.2, gy - r * 1.4), "목표" if not tg["ok"] else "✓ 일치", gcol, 14 * k))
    lines = [(f"[내 조준 · {kor}]  각도 {pv['angle']:.2f}°", "#ffffff")]
    if tg:
        if tg["ok"]:
            lines.append((f"✓ 추천 각도와 일치 (±0.05°) → 힘 {tg['power']:.0f}% · 당점 {english_text(tg['english'])}", FIX))
        else:
            way = "시계 방향" if tg["delta"] > 0 else "반시계 방향"
            lines.append((f"추천 샷까지: {way}으로 {abs(tg['delta']):.2f}° 더 (게임 링을 금색 목표 원에 겹치기) · "
                          f"힘 {tg['power']:.0f}% · 당점 {english_text(tg['english'])}", GOLD))
    verdict_col = FIX if pv["scored"] else "#ffb000"
    tip = pv.get("tip")
    if tip is not None:
        lines.append((f"당점 {english_text(tip)} ({pv.get('tip_src', '')}) · 힘 100%", "#ffffff"))
    close = pv.get("close")                          # 2.6 2차: 공 0.15개 미만 차이면 단정하지 않는다
    dir_ok = pv.get("dir_ok", False)                 # 방향은 득점인데 거리만 모자랄 수 있음
    if close is not None or dir_ok:
        verdict_col = GOLD
        mark = "△ "
    else:
        mark = "✓ " if pv["scored"] else "✗ "
    lines.append((mark + f"{pv['why']}   [{pv['sequence']}]", verdict_col))
    if not pv["scored"]:
        if fx:
            way = "시계 방향" if fx["delta"] > 0 else "반시계 방향"
            near = " (미세 조정 몇 번)" if abs(fx["delta"]) < 0.5 else ""
            lines.append((f"가장 가까운 득점: {way}으로 {abs(fx['delta']):.2f}° 돌리기{near} (초록 점선)", FIX))
        elif dir_ok:                                 # "방향은 득점"과 "±3° 안엔 없음"이 같이 나오지 않게
            lines.append(("그대로 세게(100%) 치면 들어갈 수도 있어요 (멈출 자리 예측은 대략)", "#ffffff"))
        else:
            lines.append(("±3° 안에는 득점 방향이 없어요. F2로 전체 탐색", "#ffffff"))
    blk = _text_block(lines, x0, y0, k, table=det.table.inner, avoid=prims, balls=_balls(det))
    prims[:0] = [b for b in blk if b[0] == "box"]    # 상자는 맨 밑에 (경로가 상자 위로 보이게)
    prims += [b for b in blk if b[0] != "box"]
    return prims
