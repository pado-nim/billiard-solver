"""내 조준 시뮬레이션 (F5).

게임이 그려 주는 조준선(수구에서 나가는 흰 선), 그 끝의 고스트볼 링, 링에서 나가는 안내선을 읽어서
지금 조준대로 치면 수구가 어디로 가는지 끝까지 그린다.

- 첫 충돌 뒤 방향은 게임 안내선을 그대로 따른다 (공에 맞은 뒤 수구가 꺾이는 방향, 쿠션 반사각)
- 경로는 거리 제한 없이 이벤트 8개(쿠션·공)까지 그린다. 직선 물리라 경로 모양은 힘과 상관없고,
  힘은 "어디서 멈추는지"만 바꾼다 → 경로 위에 40/60/80/100% 예상 정지 위치를 표시
- 득점 판정은 경로(방향) 기준. 필요한 힘은 예상치로 따로 알려 준다
- 득점 경로가 아니면 왜 아닌지와, 조준을 조금 돌리면 득점되는 가장 가까운 각도를 알려 준다
"""
import math

import cv2
import numpy as np

from . import config
from .physics import Event, Params, Trace, trace_ball
from .solver import _score_event_index, judge

POWERS = list(range(30, 101, 5))
MARK_POWERS = (40, 60, 80, 100)   # 경로 위에 예상 정지 위치를 찍을 힘
GEO_EVENTS = 8                    # 거리 제한 없이 그릴 이벤트(쿠션·공) 수
FIX_RANGE = 3.0      # 근처 득점 각도를 찾는 범위 (±도)
FIX_STEP = 0.05


# ---------------------------------------------------------------- 조준선 읽기
def _thin_white_mask(img, det):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    white = cv2.inRange(hsv, (0, 0, 190), (179, 70, 255))
    x0, y0, x1, y1 = det.table.inner
    keep = np.zeros_like(white)
    keep[y0:y1, x0:x1] = 255
    white &= keep
    r = det.radius
    for b in det.balls:                       # 공은 지운다 (흰 공 안의 선도 같이)
        cv2.circle(white, (int(b["x"]), int(b["y"])), int(r * 1.12), 0, -1)
    k = max(3, int(r * 0.45)) | 1             # 굵은 것(큐대)은 빼고 얇은 선만
    thick = cv2.morphologyEx(white, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    thick = cv2.dilate(thick, np.ones((7, 7), np.uint8))
    return cv2.bitwise_and(white, cv2.bitwise_not(thick))


def _ring_score(mask, c, rr):
    h, w = mask.shape
    hit = n = 0
    for a in np.linspace(0, 2 * np.pi, 72, endpoint=False):
        x, y = int(round(c[0] + rr * math.cos(a))), int(round(c[1] + rr * math.sin(a)))
        if 0 <= x < w and 0 <= y < h:
            n += 1
            hit += mask[y, x] > 0
    return hit / max(n, 1)


def read_aim(img, det, cue_color):
    """수구에서 나가는 흰 선 후보(히스토그램 봉우리 상위 2개) 중 끝에 고스트볼 링이 있는 쪽을 조준선으로 고른다.
    (큐대·아바타가 선처럼 보이면 반대 방향을 조준으로 잘못 읽을 수 있어서. 실제 영상 13샷 중 2번 그랬음)

    2.6: 실전 영상 25샷 중 3번(큐대 불꽃 이펙트가 흰 선처럼 보임)을 거꾸로 읽었다.
    → 큐대 방향을 따로 찾아서, 큐대 쪽으로 뻗은 선은 조준선 후보에서 뺀다 (조준선은 항상 큐대 반대편)."""
    cue = next((b for b in det.balls if b["color"] == cue_color), None)
    if cue is None:
        return None
    peaks0 = _direction_peaks(img, det, cue)
    try:
        stick = _stick_dir(img, det, cue)
    except Exception:
        stick = None
    best = _pick_aim(img, det, cue_color, peaks0, stick)
    if best is None and stick is not None:
        # 2.6 리뷰: 큐대 방향을 잘못 읽으면(쿠션·검은 배경·조준선 테두리) 진짜 조준선이 후보에서 빠져
        # 조준선을 아예 못 읽게 된다 → 큐대 필터 없이 2.5 방식으로 한 번 더
        best = _pick_aim(img, det, cue_color, peaks0, None)
    if best is None:
        return None
    out = best[1]
    try:
        out["tip"] = read_tip(img, det)
    except Exception:
        out["tip"] = None
    return out


def _pick_aim(img, det, cue_color, peaks, stick):
    if stick is not None:
        front = (stick + math.pi) % (2 * math.pi)
        # 큐대 쪽(±25°) 후보는 빼고, 큐대 반대 방향을 후보에 넣는다
        peaks = [a for a in peaks if _adiff(a, stick) > math.radians(25)]
        if not any(_adiff(a, front) < math.radians(12) for a in peaks):
            peaks.append(front)
    best = None
    for a0 in peaks:
        got = _read_aim_one(img, det, cue_color, a0)
        if got is None:
            continue
        if stick is not None and _adiff(math.radians(got["angle"]), stick) < math.radians(25):
            continue
        key = (got["ring"] is not None, got.get("ring_score", 0.0))
        if best is None or key > best[0]:
            best = (key, got)
    return best


# 게임 당점 아이콘(화면 오른쪽 아래 큰 공 그림, 빨간 고리 = 당점)에서 읽은 비율 → 솔버 당점 단위.
# 아이콘에서 맨 아래 당점의 고리 위치가 공 반지름의 0.55배 = 솔버의 맨 아래(2팁, 2/3).
TIP_ICON_SCALE = (2 / 3) / 0.55
TIP_DEADZONE = 0.06


def read_tip(img, det=None):
    """게임 화면 오른쪽 아래 당점 아이콘을 읽어 (좌우, 상하) 당점을 돌려준다 (+오른쪽, +위, 1/3 = 1팁).
    아이콘이 안 보이면 None. 2026-12-19 실전 영상 25샷: 조준 중엔 항상 보이고, 치고 나면 사라진다.
    det가 있으면 테이블 오른쪽 아래 옆(아이콘 자리)만 본다 (게임 창이 화면 일부여도 되게)."""
    H, W = img.shape[:2]
    if det is not None:
        ox0, oy0, ox1, oy1 = det.table.outer
        tw, th = ox1 - ox0, oy1 - oy0
        xa, xb = int(ox1), int(min(W, ox1 + 0.2 * tw))
        ya, yb = int(oy0 + 0.45 * th), int(min(H, oy1 + 0.15 * th))
        if xb - xa < 40 or yb - ya < 40:
            return None
        roi = img[ya:yb, xa:xb]
        H = th / 0.79                                 # 아이콘 크기 기준 (영상: 테이블 바깥 높이 ≈ 화면 높이의 0.79)
    else:
        roi = img[int(H * 0.62):H, int(W * 0.84):W]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    h, sat, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    ball = ((sat < 60) & (v > 170)) | ((h >= 18) & (h <= 35) & (sat > 120) & (v > 150))
    red = ((h <= 8) | (h >= 170)) & (sat > 120) & (v > 100)
    full = cv2.morphologyEx((ball | red).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(full)
    if n < 2:
        return None
    i = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    area = st[i, cv2.CC_STAT_AREA]
    if area < (H * 0.04) ** 2:                      # 아이콘은 화면 높이의 약 16% 지름
        return None
    cs, _ = cv2.findContours((lab == i).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(cs, key=cv2.contourArea)
    (cx, cy), R = cv2.minEnclosingCircle(c)
    if cv2.contourArea(c) < 0.7 * math.pi * R * R:  # 동그라미가 아니면 아이콘이 아니다
        return None
    rm = (red & (lab == i)).astype(np.uint8)
    n2, _, s2, _ = cv2.connectedComponentsWithStats(rm)
    best = None
    for k in range(1, n2):
        x, y, w, hh, a = s2[k]
        if a < 40 or w < R * 0.15:
            continue
        if 0.6 < w / max(hh, 1) < 1.6 and a / (w * hh) < 0.6:    # 고리(속이 빈 원). 위쪽 삼각형 표시는 꽉 차 있다
            if best is None or a > best[0]:
                best = (a, x + w / 2, y + hh / 2)
    if best is None:
        return None
    tx = (best[1] - cx) / R * TIP_ICON_SCALE
    ty = -(best[2] - cy) / R * TIP_ICON_SCALE
    tx = 0.0 if abs(tx) < TIP_DEADZONE else tx
    ty = 0.0 if abs(ty) < TIP_DEADZONE else ty
    from .solver import clamp_tip
    return clamp_tip((tx, ty))


def _adiff(a, b):
    return abs((a - b + math.pi) % (2 * math.pi) - math.pi)


def _stick_dir(img, det, cue):
    """수구 뒤의 큐대 방향(라디안). 큐대는 검은 막대이고, 세게 당기면 주황 불꽃 이펙트가 붙는다.
    수구 둘레(1.3r~7r)의 검정·주황 픽셀 방향 히스토그램 봉우리. 뚜렷하지 않으면 None."""
    r = det.radius
    cx, cy = cue["x"], cue["y"]
    R = int(7 * r)
    H, W = img.shape[:2]
    x0, y0 = max(0, int(cx) - R), max(0, int(cy) - R)
    x1, y1 = min(W, int(cx) + R + 1), min(H, int(cy) + R + 1)
    sub = img[y0:y1, x0:x1]
    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    h, sat, v = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    m = (v < 50) | ((h >= 5) & (h <= 30) & (sat > 140) & (v > 150))
    # 테이블(바깥 쿠션 포함) 안만 본다 — 테이블 밖 배경은 원래 어둡다
    ox0, oy0, ox1, oy1 = det.table.outer
    yy, xx = np.mgrid[y0:y1, x0:x1]
    m &= (xx >= ox0) & (xx <= ox1) & (yy >= oy0) & (yy <= oy1)
    dx, dy = xx - cx, yy - cy
    dist = np.hypot(dx, dy)
    m &= (dist > 1.3 * r) & (dist < 7 * r)
    if m.sum() < 0.6 * r * r:
        return None
    ang = np.degrees(np.arctan2(dy[m], dx[m])) % 360
    hist, edges = np.histogram(ang, bins=120, range=(0, 360))
    sm = np.convolve(np.r_[hist[-1:], hist, hist[:1]], np.ones(3), "valid")
    i = int(np.argmax(sm))
    if sm[i] < 0.5 * r * r or sm[i] < 0.35 * m.sum():
        return None
    sel = np.abs((ang - (edges[i] + 1.5) + 180) % 360 - 180) < 6
    a = math.atan2(np.sin(np.radians(ang[sel])).mean(), np.cos(np.radians(ang[sel])).mean())
    return a % (2 * math.pi)


def _direction_peaks(img, det, cue):
    r = det.radius
    mask = _thin_white_mask(img, det)
    ys, xs = np.nonzero(mask)
    if len(xs) < 50:
        return []
    rel = np.stack([xs, ys], 1).astype(float) - np.array([cue["x"], cue["y"]])
    dist = np.hypot(rel[:, 0], rel[:, 1])
    near = (dist > r * 1.1) & (dist < r * 4.0)
    if near.sum() < 10:
        return []
    ang = np.degrees(np.arctan2(rel[near, 1], rel[near, 0])) % 360
    hist, edges = np.histogram(ang, bins=360, range=(0, 360))
    sm = np.convolve(np.r_[hist[-2:], hist, hist[:2]], np.ones(5), "valid")
    out = []
    for _ in range(2):
        i = int(np.argmax(sm))
        if sm[i] < 6:
            break
        out.append(math.radians(edges[i] + 0.5))
        for j in range(i - 20, i + 21):
            sm[j % 360] = 0
    return out


def _read_aim_one(img, det, cue_color, force_a0):
    """지금 게임 조준 방향. 반환: {"angle": 도, "ring": (x,y) 또는 None} / 못 읽으면 None.

    각도는 화면 좌표 기준 (0도=오른쪽, 90도=아래, 커지면 시계 방향).
    고스트볼 링이 보이면 수구 중심→링 중심 방향을 쓴다 (선 끝까지 길게 재서 더 정확).
    """
    cue = next((b for b in det.balls if b["color"] == cue_color), None)
    if cue is None:
        return None
    r = det.radius
    mask = _thin_white_mask(img, det)
    ys, xs = np.nonzero(mask)
    if len(xs) < 50:
        return None
    pts = np.stack([xs, ys], 1).astype(float)
    cpos = np.array([cue["x"], cue["y"]])

    # 1) 수구 둘레 근처 흰 픽셀들의 방향 히스토그램 → 선이 나가는 방향
    rel = pts - cpos
    dist = np.hypot(rel[:, 0], rel[:, 1])
    near = (dist > r * 1.1) & (dist < r * 4.0)
    if near.sum() < 10:
        return None
    ang = np.degrees(np.arctan2(rel[near, 1], rel[near, 0])) % 360
    hist, edges = np.histogram(ang, bins=360, range=(0, 360))
    hist = np.convolve(np.r_[hist[-2:], hist, hist[:2]], np.ones(5), "valid")
    a0 = force_a0
    d0 = np.array([math.cos(a0), math.sin(a0)])

    # 2) 그 방향 띠 안의 픽셀로 직선 맞춤 (수구 중심을 지나야 함), 선이 끊긴 곳까지만
    along = rel @ d0
    perp = np.abs(rel[:, 0] * d0[1] - rel[:, 1] * d0[0])
    sel = (along > 0) & (perp < r * 0.35)
    band, al = pts[sel], along[sel]
    if len(band) < 20:
        return None
    order = np.argsort(al)
    band, al = band[order], al[order]
    cut = np.where(np.diff(al) > r * 0.8)[0]
    if len(cut):
        band, al = band[:cut[0] + 1], al[:cut[0] + 1]
    fit = np.vstack([band, cpos[None, :]]).astype(np.float32)
    vx, vy, _, _ = cv2.fitLine(fit, cv2.DIST_HUBER, 0, 0.01, 0.01).flatten()
    d = np.array([vx, vy], float)
    if d @ d0 < 0:
        d = -d
    angle = math.degrees(math.atan2(d[1], d[0])) % 360
    L_end = float(al.max())

    # 3) 선 끝의 고스트볼 링: 선 위에서 대략 찾고, 링 픽셀에 원을 2차원으로 맞춰 정확한 중심을 구한다
    dil = cv2.dilate(mask, np.ones((3, 3), np.uint8))
    best = (0.0, None, None)
    for t in np.linspace(L_end - r * 1.2, L_end + r * 1.2, 49):
        c = cpos + d * t
        for rr in np.linspace(0.9 * r, 1.2 * r, 7):
            sc = _ring_score(dil, c, rr)
            if sc > best[0]:
                best = (sc, c, rr)
    ring = None
    ring_score = float(best[0])
    if best[0] >= 0.45:
        c0, rr0 = best[1], best[2]
        rel_r = pts - c0
        dd = np.hypot(rel_r[:, 0], rel_r[:, 1])
        ann = (dd > rr0 * 0.7) & (dd < rr0 * 1.35)
        # 링으로 들어오는 조준선 픽셀은 뺀다 (링 중심에서 수구 쪽 방향의 띠)
        to_cue = -d
        al2 = rel_r @ to_cue
        pp2 = np.abs(rel_r[:, 0] * to_cue[1] - rel_r[:, 1] * to_cue[0])
        ann &= ~((al2 > 0) & (pp2 < r * 0.3))
        rp = pts[ann]
        if len(rp) >= 30:
            c = c0.astype(float)
            R = rr0
            for _ in range(20):                       # 이상치를 빼 가며 원 맞춤 (중심·반지름)
                v = rp - c
                dist = np.hypot(v[:, 0], v[:, 1]) + 1e-9
                res = dist - R
                ok = np.abs(res) < max(1.5, 0.12 * R)
                if ok.sum() < 20:
                    break
                R = float(dist[ok].mean())
                step = (res[ok, None] * v[ok] / dist[ok, None]).mean(0)
                c = c + step
                if np.hypot(*step) < 0.01:
                    break
            if np.hypot(*(c - c0)) < 0.5 * r:
                c0 = c
        ring = (float(c0[0]), float(c0[1]))
        ra = math.degrees(math.atan2(ring[1] - cpos[1], ring[0] - cpos[0])) % 360
        # 링 근처 픽셀을 뺀 순수한 선으로 다시 맞춘 각도
        t_ring = float((c0 - cpos) @ d)
        line_only = band[((band - cpos) @ d) < t_ring - 1.15 * r]
        if len(line_only) >= 20:
            fit2 = np.vstack([line_only, cpos[None, :]]).astype(np.float32)
            vx2, vy2, _, _ = cv2.fitLine(fit2, cv2.DIST_HUBER, 0, 0.01, 0.01).flatten()
            d2 = np.array([vx2, vy2])
            if d2 @ d < 0:
                d2 = -d2
            angle = math.degrees(math.atan2(d2[1], d2[0])) % 360
        if abs((ra - angle + 180) % 360 - 180) < 2.0:
            # 수구 중심→링 중심은 기준선이 길어서 더 정확하다. 선 각도와 평균내되 링 쪽에 무게
            w = 0.7
            angle = math.degrees(math.atan2(w * math.sin(math.radians(ra)) + (1 - w) * math.sin(math.radians(angle)),
                                            w * math.cos(math.radians(ra)) + (1 - w) * math.cos(math.radians(angle)))) % 360
    guide = _read_guide(pts, ring, d, det, cue) if ring is not None else None
    return {"angle": angle, "ring": ring, "guide": guide, "ring_score": ring_score}


def _read_guide(pts, ring, d_in, det, cue):
    """링에서 나가는 게임 안내선. 공에 맞는 조준이면 맞은 뒤 수구가 가는 방향,
    쿠션에 맞는 조준이면 반사된 방향을 돌려준다."""
    r = det.radius
    ring = np.array(ring)
    rel = pts - ring
    dist = np.hypot(rel[:, 0], rel[:, 1])
    sel = (dist > r * 1.3) & (dist < r * 6)
    if sel.sum() < 10:
        return None
    ang = np.degrees(np.arctan2(rel[sel, 1], rel[sel, 0])) % 360
    back = math.degrees(math.atan2(-d_in[1], -d_in[0])) % 360
    hist, edges = np.histogram(ang, bins=360, range=(0, 360))
    sm = np.convolve(np.r_[hist[-2:], hist, hist[:2]], np.ones(5), "valid")
    rays = []
    for _ in range(4):
        i = int(np.argmax(sm))
        if sm[i] < 8:
            break
        a = edges[i] + 0.5
        sm[max(0, i - 8):i + 9] = 0
        if abs((a - back + 180) % 360 - 180) < 8:        # 들어온 조준선 자신
            continue
        dd = np.array([math.cos(math.radians(a)), math.sin(math.radians(a))])
        v = pts - ring
        al = v @ dd
        pp = np.abs(v[:, 0] * dd[1] - v[:, 1] * dd[0])
        bp = pts[(al > r * 1.25) & (al < r * 12) & (pp < r * 0.3)]
        if len(bp) < 15:
            continue
        vx, vy, _, _ = cv2.fitLine(bp.astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01).flatten()
        u = np.array([vx, vy])
        if u @ dd < 0:
            u = -u
        rays.append({"dir": u, "n": len(bp)})
    if not rays:
        return None

    # 링이 어떤 공에 닿아 있나 (공 중심 거리 ≈ 2r)
    target = None
    for i, b in enumerate(det.balls):
        if b is cue:
            continue
        if abs(math.hypot(b["x"] - ring[0], b["y"] - ring[1]) - 2 * r) < 0.35 * r:
            target = i
    if target is not None:
        b = det.balls[target]
        nrm = np.array([b["x"] - ring[0], b["y"] - ring[1]])
        nrm /= np.linalg.norm(nrm)
        tang = d_in - float(d_in @ nrm) * nrm
        if np.linalg.norm(tang) < 0.05:
            return {"kind": "ball", "target": target, "cue_dir": None}     # 정면 충돌: 수구는 거의 멈춤
        tang /= np.linalg.norm(tang)
        cue_ray = max(rays, key=lambda q: float(q["dir"] @ tang))
        if float(cue_ray["dir"] @ tang) < 0.5:
            return {"kind": "ball", "target": target, "cue_dir": None}
        u = cue_ray["dir"]
        cut = math.acos(min(1.0, abs(float(nrm @ d_in))))
        dev = math.atan2(float(u @ nrm), float(u @ tang))     # 접선에서 진행 방향(앞)으로 꺾인 각
        # 우리 물리: 맞은 뒤 수구 = 접선 성분 + follow × 법선 성분.  게임 안내선 각도로 follow를 거꾸로 구한다
        follow = math.tan(dev) * math.tan(cut) if 3 < math.degrees(cut) < 87 else None
        return {"kind": "ball", "target": target, "cue_dir": u, "normal": nrm,
                "cut": math.degrees(cut), "follow": follow}

    # 쿠션에 닿은 링
    x0, y0, x1, y1 = det.table.inner
    gaps = {"L": ring[0] - x0 - r, "R": x1 - ring[0] - r, "T": ring[1] - y0 - r, "B": y1 - ring[1] - r}
    side = min(gaps, key=lambda k: abs(gaps[k]))
    if abs(gaps[side]) > 0.6 * r:
        return None
    n = np.array([1.0, 0.0]) if side in ("L", "R") else np.array([0.0, 1.0])
    t = np.array([-n[1], n[0]])
    ray = max(rays, key=lambda q: q["n"])
    d_out = ray["dir"]
    vn_i, vt_i = float(d_in @ n), float(d_in @ t)
    vn_o, vt_o = float(d_out @ n), float(d_out @ t)
    if vn_i * vn_o >= 0 or abs(vn_i) < 1e-3 or abs(vn_o) < 1e-3:
        return None
    ratio = None
    if abs(vt_i) > 0.02 and vt_i * vt_o > 0:
        ratio = (abs(vt_o) / abs(vn_o)) / (abs(vt_i) / abs(vn_i))
    return {"kind": "cushion", "side": side, "out_dir": d_out, "ratio": ratio}


# ---------------------------------------------------------------- 결과 설명
def ball_names(det):
    names, n_red = {}, 0
    for i, b in enumerate(det.balls):
        if b["color"] == "red":
            n_red += 1
            names[i] = f"빨{n_red}"
        else:
            names[i] = "흰공" if b["color"] == "white" else "노란공"
    return names


def _eul(name):
    """목적격 조사: 빨1을 / 빨2를 / 흰공을"""
    last = name[-1]
    if last.isdigit():
        return name + ("을" if last in "136780" else "를")
    code = ord(last) - 0xAC00
    if 0 <= code < 11172:
        return name + ("을" if code % 28 else "를")
    return name + "을"


def _seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def _sequence(trace, names):
    out, cush = [], 0
    for e in trace.events:
        if e.kind == "cushion":
            cush += 1
        else:
            if cush:
                out.append(f"쿠션{cush}")
                cush = 0
            out.append(names.get(e.target, "?"))
    if cush:
        out.append(f"쿠션{cush}")
    return " → ".join(out) if out else "아무것도 안 맞음"


CLOSE = 0.15        # 공 0.15개(지름 기준) 미만 차이면 "아슬아슬" (위치 인식·물리 오차 안)


def fmt_balls(x):
    """공 개수 차이를 자연스럽게: 1개 미만은 소수 둘째 자리, 0.01 미만은 '0.01개 미만'."""
    if x < 0.01:
        return "0.01개 미만"
    if x < 1:
        return f"{x:.2f}개"
    return f"{x:.1f}개"


def hit_margin(trace, s, upto, skip_first=False):
    """득점 경로에서 목적구를 얼마나 여유 있게 맞혔나 (공 지름 단위, 작을수록 얇게 스침).
    맞기 직전 수구 진행선과 목적구 중심의 거리 d로 (2r - d) / 2r. 목적구별 첫 접촉 중 가장 작은 값.
    skip_first: 첫 충돌이 공이면 뺀다 (게임 링이 접촉 지점을 직접 보여 줘서 이미 정확함)."""
    r = s["r"]
    tset = set(s["targets"])
    seen, best = set(), None
    for j, e in enumerate(trace.events[:upto + 1]):
        if e.kind != "ball" or e.target not in tset or e.target in seen:
            continue
        seen.add(e.target)
        if skip_first and j == 0:
            continue
        if e.idx < 1 or e.idx >= len(trace.points):
            continue
        (ax, ay), (bx, by) = trace.points[e.idx - 1], trace.points[e.idx]
        L = math.hypot(bx - ax, by - ay)
        if L < 1e-6:
            continue
        cx, cy = s["pos"][e.target]
        d = abs((bx - ax) * (cy - ay) - (by - ay) * (cx - ax)) / L
        m = max(0.0, (2 * r - d) / (2 * r))
        if best is None or m < best:
            best = m
    return best


def describe(trace, s, mode, names, info=None):
    """(득점?, 한 줄 설명). info(dict)를 주면 놓친 거리(공 지름 단위)를 info["miss"]에 넣는다."""
    ok, cush = judge(trace, mode, s["targets"], s["forbidden"], s["need"])
    if ok:
        return True, "득점!"
    r = s["r"]
    hits = [e for e in trace.events if e.kind == "ball"]
    bad = next((e for e in hits if e.target in s["forbidden"]), None)
    tset = set(s["targets"])
    need = s["need"] or len(tset)
    got = []
    for e in hits:
        if e.target in tset and e.target not in got:
            got.append(e.target)
    if bad is not None:
        return False, f"{names[bad.target]}(상대 공)에 맞음 → 파울"
    if not got:
        return False, "목적구를 하나도 못 맞힘"
    if len(got) < need:
        first = next(e for e in hits if e.target == got[0])
        rest = [t for t in tset if t not in got]
        pts = trace.points[first.idx:] if first.idx >= 0 else trace.points
        best = None
        for t in rest:
            c = s["pos"][t]
            d = min((_seg_dist(c, pts[i], pts[i + 1]) for i in range(len(pts) - 1)), default=1e9)
            if best is None or d < best[1]:
                best = (t, d)
        miss = max(0.0, (best[1] - 2 * r) / (2 * r))
        extra = ""
        if mode in ("4ball_finish", "3cushion"):
            n_c = sum(1 for e in trace.events[trace.events.index(first):] if e.kind == "cushion")
            extra = f", 1적구 뒤 쿠션 {n_c}개"
        if info is not None:
            info["miss"] = miss
        if miss < CLOSE:          # 2.6 2차: 위치 인식 오차 안이라 단정하지 않는다
            return False, f"아슬아슬: {_eul(names[best[0]])} 공 {fmt_balls(miss)} 차이로 비껴감 (맞을 수도 있어요){extra}"
        return False, f"{_eul(names[best[0]])} 공 {fmt_balls(miss)} 차이로 놓침{extra}"
    # 목적구는 다 맞았는데 쿠션이 모자람
    c = 0
    seen = set()
    for e in trace.events:
        if e.kind == "cushion":
            c += 1
        elif e.target in tset:
            seen.add(e.target)
            if len(seen) >= need:
                break
    return False, f"두 번째 공 전에 쿠션 {c}개 (3개 필요, {3 - c}개 부족)"


def _runs(vals):
    runs, cur = [], []
    for p in POWERS:
        if p in vals:
            cur.append(p)
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    return runs


# ---------------------------------------------------------------- 계산
def _params_from_guide(guide, base=None):
    """게임 안내선에 맞춘 물리값. 맞은 뒤 수구 방향·쿠션 반사각을 게임이 보여 주는 대로 쓴다."""
    p = Params.from_dict(base.to_dict()) if base is not None else Params()
    if not guide:
        return p, None
    if guide["kind"] == "ball" and guide.get("follow") is not None:
        p.follow = float(np.clip(guide["follow"], -1.0, 1.5))
        return p, "ball"
    if guide["kind"] == "cushion":
        return p, "cushion"          # 쿠션 반사는 안내선 표(입사각별)로 이미 맞춰져 있다
    return p, None


def _geo(sv, s, angle):
    """거리 제한 없는 경로 (감속 0). 무스핀은 직선 물리라 모양이 힘과 상관없다.
    끌어치기는 힘에 따라 끌리는 정도가 달라서 sv.geo_power(끌어치기 모드는 100%)로 그린다."""
    q = Params.from_dict(sv.p.to_dict())
    q.decel = 1e-6
    pw = getattr(sv, "geo_power", 100) if sv.english[1] < 0 else 100
    return trace_ball(s["pos"][s["cue"]], angle, q.v0(pw), s["pos"], {s["cue"]}, s["box"], s["r"], s["L"], q,
                      max_events=GEO_EVENTS, english=sv.english)


def _geo_with_guide(sv, s, angle, guide):
    """첫 충돌이 공이고 게임 안내선(맞은 뒤 수구 방향)이 보이면, 그 뒤 첫 구간은 안내선 방향 그대로 잇는다.
    (얇게 맞는 샷은 공 위치가 0.5픽셀만 달라도 꺾이는 방향이 크게 바뀌어서, 게임이 그려 준 방향이 가장 정확하다)"""
    geo = _geo(sv, s, angle)
    if not guide or guide.get("kind") != "ball" or guide.get("cue_dir") is None or not geo.events:
        return geo
    e0 = geo.events[0]
    if e0.kind != "ball" or e0.target != guide.get("target"):
        return geo
    q = Params.from_dict(sv.p.to_dict())
    q.decel = 1e-6
    u = guide["cue_dir"]
    ang2 = math.degrees(math.atan2(float(u[1]), float(u[0])))
    rest = trace_ball((e0.x, e0.y), ang2, q.v0(100), s["pos"], {s["cue"], e0.target}, s["box"], s["r"], s["L"], q,
                      max_events=GEO_EVENTS - 1)
    base = e0.idx
    pts = geo.points[:base + 1] + rest.points[1:]
    evs = [e0] + [Event(e.kind, e.x, e.y, side=e.side, target=e.target, idx=e.idx + base) for e in rest.events]
    objs = {e0.target: geo.object_paths.get(e0.target, [])}
    objs.update(rest.object_paths)
    return Trace(points=pts, events=evs, object_paths=objs)


def _cut_at_score(tr, s):
    """득점 순간까지만 남긴 경로 (그 뒤에 다른 공을 맞는 건 판정에서 뺀다)."""
    k = _score_event_index(tr, s["targets"], s["need"])
    hit = {e.target for e in tr.events[:k + 1] if e.kind == "ball"} & set(s["targets"])
    if len(hit) < (s["need"] or len(set(s["targets"]))):
        return tr, None
    e = tr.events[k]
    return Trace(points=tr.points[:e.idx + 1], events=tr.events[:k + 1], object_paths=tr.object_paths), k


def _cut_at_foul(tr, s):
    """득점 못 하는 경로: 상대 공(파울)을 맞으면 거기서 끝 (그 뒤는 판정·순서에 안 넣는다)."""
    for j, e in enumerate(tr.events):
        if e.kind == "ball" and e.target in s["forbidden"]:
            return Trace(points=tr.points[:e.idx + 1], events=tr.events[:j + 1], object_paths=tr.object_paths)
    return tr


def _geo_ok(sv, s, angle, mode):
    tr = _geo(sv, s, angle)
    cut, k = _cut_at_score(tr, s)
    return k is not None and judge(cut, mode, s["targets"], s["forbidden"], s["need"])[0], tr


def _path100(sv, s, angle, guide):
    """힘 100% 실제 경로 (감속 포함, 멈출 때까지). 2.6: 사용자는 항상 100%로 친다.
    첫 충돌이 공이고 게임 안내선(맞은 뒤 수구 방향)이 보이면 그 방향을 그대로 잇는다 (끌어치기 당점이 아닐 때).
    얇게 맞는 샷은 공 위치가 0.5픽셀만 달라도 꺾이는 방향이 크게 바뀌어서, 게임이 그려 준 방향이 가장 정확하다."""
    tr = sv.simulate(s, angle, 100)
    if (not guide or guide.get("kind") != "ball" or guide.get("cue_dir") is None or not tr.events
            or sv.english[1] < -1e-6):
        return tr
    e0 = tr.events[0]
    if e0.kind != "ball" or e0.target != guide.get("target"):
        return tr
    p = sv.p
    c0 = s["pos"][s["cue"]]
    d1 = math.hypot(e0.x - c0[0], e0.y - c0[1]) / s["L"]
    v_hit = p.speed_from_budget(max(0.0, p.budget(p.v0(100)) - d1))
    a_in = math.radians(angle)
    u = guide["cue_dir"]
    # 맞은 뒤 속도 = 접선 성분 (안내선 방향과 들어온 방향 사이 각도로)
    sin_cut = abs(math.cos(a_in) * float(u[0]) + math.sin(a_in) * float(u[1]))
    v_after = v_hit * sin_cut * p.ball_loss
    ang2 = math.degrees(math.atan2(float(u[1]), float(u[0])))
    keep = sv.english
    rest = trace_ball((e0.x, e0.y), ang2, v_after, s["pos"], {s["cue"], e0.target}, s["box"], s["r"], s["L"], p,
                      max_events=20, english=(keep[0] * 0.8, 0.0))
    base = e0.idx
    pts = tr.points[:base + 1] + rest.points[1:]
    evs = [e0] + [Event(e.kind, e.x, e.y, side=e.side, target=e.target, idx=e.idx + base) for e in rest.events]
    objs = {e0.target: tr.object_paths.get(e0.target, [])}
    objs.update(rest.object_paths)
    return Trace(points=pts, events=evs, object_paths=objs)


def analyze(det, aim, cfg, target=None):
    """조준 각도로 친 결과. 반환 dict (오류면 {"error": 이유}).

    2.6 (실전 영상으로 다시 설계):
    - 힘은 항상 100%: 경로를 거리 무제한으로 그리지 않고 100%로 쳤을 때 실제로 멈추는 곳까지 그린다
      (예전엔 감속 없이 쿠션 8개까지 지그재그로 그려서 실제와 달라 보였다)
    - 당점: 게임 화면의 당점 아이콘을 읽어서 그대로 계산에 넣는다 (못 읽으면 F2 추천 당점, 없으면 정중앙)
    - 판정은 한 가지: 이대로 100%로 치면 득점인가
    target: F2 추천 샷(Shot). 있으면 지금 조준이 추천 각도에서 얼마나 벗어났는지도 알려 준다.
    """
    sv = config.make_solver(cfg)
    s = sv.setup(det)
    if s is None:
        return {"error": sv.fail_reason or "setup"}
    draw = bool(cfg.get("draw_mode"))
    tip = aim.get("tip")
    tip_src = "아이콘"
    if tip is None:
        if draw:
            from .solver import DRAW
            tip, tip_src = DRAW, "끌어치기 모드"
        elif target is not None:
            tip, tip_src = tuple(target.english), "추천 샷"
        else:
            tip, tip_src = (0.0, 0.0), "못 읽음(정중앙으로 계산)"
    sv.english = tuple(tip)
    matched = None
    if not draw and sv.english[1] >= 0:
        sv.p, matched = _params_from_guide(aim.get("guide"), sv.p)   # 이동거리 보정·실험값은 그대로
    mode = cfg["mode"]
    names = ball_names(det)
    angle = aim["angle"]

    # 1) 힘 100% 실제 경로
    # 2.6.1: 끌어치기(아래 당점)는 감속 없는 경로로 판정·그리기 (2.5와 같게).
    # 실전 끌어치기 7샷: 곡선은 실제와 겹치는데, 감속을 넣으면 유턴 뒤 이동거리를 크게 짧게 봐서
    # (예: 실제 1.2L인데 0.34L에서 멈춤) 2적구까지 못 간다고 잘못 판정했다.
    draw_like = draw or sv.english[1] <= -0.3
    real = _geo(sv, s, angle) if draw_like else _path100(sv, s, angle, aim.get("guide"))
    if draw_like:
        cut0, k0 = _cut_at_score(real, s)
        if k0 is not None:                            # 득점 뒤 쓸데없는 지그재그는 빼고 다음 한 구간까지만
            e = real.events[min(k0 + 1, len(real.events) - 1)]
            real = Trace(points=real.points[:e.idx + 1], events=real.events[:k0 + 2], object_paths=real.object_paths)
        else:
            real = Trace(points=real.points[:real.events[min(3, len(real.events) - 1)].idx + 1] if real.events else real.points,
                         events=real.events[:4], object_paths=real.object_paths)
    cut, k = _cut_at_score(real, s)
    scored = k is not None and judge(cut, mode, s["targets"], s["forbidden"], s["need"])[0]
    # 2.6 리뷰: 판정 글귀(describe)와 순서(_sequence)가 같은 경로·같은 구간을 보게 한다.
    # (예전엔 글귀는 경로 전체, 순서는 앞 6개 이벤트만 봐서 "쿠션 7개" vs "쿠션5", "흰공에 맞음 → 파울"인데 순서엔 흰공 없음)
    judged = cut if k is not None else _cut_at_foul(real, s)
    close = None                 # 2.6 2차: 공 0.15개 미만 차이 (맞았어도·놓쳤어도 단정하지 않음)
    dir_ok = False
    if scored:
        why = "득점 경로!"
        m = hit_margin(cut, s, k, skip_first=bool(aim.get("ring")))
        if m is not None and m < CLOSE:
            close = m
            why = f"아슬아슬 득점: 공 {fmt_balls(m)} 차이로 겨우 맞음 (조금만 어긋나도 빗나갈 수 있어요)"
    else:
        info = {}
        _, why = describe(judged, s, mode, names, info)
        if info.get("miss") is not None and info["miss"] < CLOSE:
            close = info["miss"]
        # 방향은 득점인데 거리만 모자라는 경우 (감속 없는 경로로 확인)
        geo = _geo(sv, s, angle)
        gc, gk = _cut_at_score(geo, s)
        if gk is not None and judge(gc, mode, s["targets"], s["forbidden"], s["need"])[0]:
            why = "방향은 득점인데 100%로도 거리가 모자랄 수 있어요 (예상)"
            dir_ok = True
            close = None
    stop = real.points[-1] if (real.points and not draw_like) else None   # 끌어치기는 멈춤 위치 표시 안 함

    # 2) 득점 경로가 아니면 조준을 조금 돌려서 되는 가장 가까운 각도 (100% 기준)
    fix = None
    if not scored:
        steps = int(FIX_RANGE / FIX_STEP)
        for kk in range(1, steps + 1):
            for sign in (1, -1):
                a = (angle + sign * kk * FIX_STEP) % 360
                tr = _geo(sv, s, a) if draw_like else sv.simulate(s, a, 100)
                c2, k2 = _cut_at_score(tr, s)
                if k2 is not None and judge(c2, mode, s["targets"], s["forbidden"], s["need"])[0]:
                    fix = {"delta": sign * kk * FIX_STEP, "angle": a, "trace": c2, "power": 100}
                    break
            if fix:
                break

    first = next((e for e in real.events), None)
    ring_gap = None
    if aim.get("ring") and first is not None:
        ring_gap = math.hypot(first.x - aim["ring"][0], first.y - aim["ring"][1]) / s["r"]

    seq_tr = judged
    tgt = None
    if target is not None:
        delta = (target.angle - angle + 180) % 360 - 180          # +면 시계 방향으로 더 돌려야 함
        e0 = next((e for e in target.trace.events), None)
        tgt = {"delta": delta, "angle": target.angle, "power": target.power, "english": tuple(target.english),
               "ghost": (e0.x, e0.y) if e0 is not None else None, "ok": abs(delta) <= 0.05}
    return {"angle": angle, "geo": real, "score_k": k, "scored": scored, "why": why, "target": tgt,
            "sequence": _sequence(seq_tr, names), "ok_powers": [100] if scored else [], "runs": [],
            "min_power": 100 if scored else None, "marks": [(100, stop)] if stop else [], "fix": fix, "setup": s,
            "mode": mode, "ring": aim.get("ring"), "ring_gap": ring_gap, "matched": matched,
            "follow": sv.p.follow, "tip": tuple(tip), "tip_src": tip_src, "close": close, "dir_ok": dir_ok}
