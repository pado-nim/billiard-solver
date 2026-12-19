"""2.6 2차 리뷰(이가은 보고)에서 고친 것들의 회귀 테스트.

- 경계 판정: 공 0.15개 미만 차이면 "아슬아슬"로, 숫자는 소수 둘째 자리
- "방향은 득점" + "±3° 안엔 없음" 모순 글귀
- 글귀 블록이 공을 가리지 않게 (테이블 위 공간이 모자라면 테이블 안 빈 모서리에 반투명 상자)
- "멈춤(대략)" 라벨은 테이블 안쪽
- F2 후보 0개일 때 대안 한 줄
"""
import math
import os

import cv2

from billiard_solver import aimpreview, config, detector, render
from billiard_solver.physics import Event, Trace

HERE = os.path.join(os.path.dirname(__file__), "real")


def _load(name, mode="4ball"):
    img = cv2.imread(os.path.join(HERE, name + ".jpg"))
    det = detector.detect(img)
    detector.fix_counts(img, det, mode)
    return img, det


def _text_rects(prims):
    return [(p[1][0], p[1][1], p[1][0] + render.text_w(p[2], p[4]), p[1][1] + p[4] * 1.3)
            for p in prims if p[0] == "text"]


def _hits_ball(rect, det):
    return any(render._rect_hit_circle(rect, (b["x"], b["y"]), det.radius) for b in det.balls)


# ---------------------------------------------------------------- 1. 경계 판정
def test_fmt_balls():
    assert aimpreview.fmt_balls(0.004) == "0.01개 미만"
    assert aimpreview.fmt_balls(0.04) == "0.04개"
    assert aimpreview.fmt_balls(0.44) == "0.44개"
    assert aimpreview.fmt_balls(20.63) == "20.6개"


def test_hit_margin_thin_vs_full():
    r = 10.0
    s = {"r": r, "targets": [1, 2], "pos": [(0, 0), (100, 0), (200, 100)]}
    # 수구가 y=19로 오른쪽으로 가다 목적구(100,0)에 얇게 닿음: 진행선과 중심 거리 19 → 여유 (20-19)/20
    thin = Trace(points=[(0, 19), (100 - math.sqrt(400 - 361), 19)],
                 events=[Event("ball", 100 - math.sqrt(400 - 361), 19, target=1, idx=1)])
    assert abs(aimpreview.hit_margin(thin, s, 0) - 0.05) < 1e-6
    full = Trace(points=[(0, 0), (80, 0)], events=[Event("ball", 80, 0, target=1, idx=1)])
    assert abs(aimpreview.hit_margin(full, s, 0) - 1.0) < 1e-6
    assert aimpreview.hit_margin(thin, s, 0, skip_first=True) is None   # 첫 충돌은 게임 링이 보여 줌


def test_boundary_is_not_definite():
    """득점 각도 근처를 잘게 훑으면 맞음/놓침 경계에서 '아슬아슬'이 나오고, 어색한 '0.0개'는 안 나온다."""
    img, det = _load("aimline_split")
    aim = aimpreview.read_aim(img, det, "white")
    cfg = dict(config.DEFAULT, mode="4ball")
    sv = config.make_solver(cfg)
    shots, _ = sv.solve(det, 3)
    assert shots
    seen_close = False
    for sh in shots:
        for i in range(-60, 61):
            a = dict(aim, angle=(sh.angle + i * 0.05) % 360, guide=None, ring=None)
            pv = aimpreview.analyze(det, a, cfg)
            if "error" in pv:
                continue
            assert "0.0개" not in pv["why"] and "공 0개" not in pv["why"], pv["why"]
            if pv["close"] is not None:
                assert pv["close"] < aimpreview.CLOSE and "아슬아슬" in pv["why"]
                seen_close = True
            elif not pv.get("dir_ok"):
                assert "아슬아슬" not in pv["why"]
        if seen_close:
            break
    assert seen_close


# ---------------------------------------------------------------- 2. 모순 글귀
def test_dir_ok_has_no_contradiction():
    img, det = _load("aimline_split")
    aim = aimpreview.read_aim(img, det, "white")
    cfg = dict(config.DEFAULT, mode="4ball")
    pv = aimpreview.analyze(det, dict(aim, guide=None), cfg)
    pv = dict(pv, scored=False, score_k=None, fix=None, dir_ok=True, close=None,
              why="방향은 득점인데 100%로도 거리가 모자랄 수 있어요 (예상)")
    texts = [p[2] for p in render.build_preview(det, pv, "white", scale=2.0) if p[0] == "text"]
    assert not any("±3°" in t for t in texts), texts
    assert any("세게(100%)" in t for t in texts), texts
    assert not any(t.startswith("✗") for t in texts)
    # 방향도 아닌 일반 실패는 예전 그대로 ±3° 안내
    pv2 = dict(pv, dir_ok=False, why="목적구를 하나도 못 맞힘")
    texts2 = [p[2] for p in render.build_preview(det, pv2, "white", scale=2.0) if p[0] == "text"]
    assert any("±3°" in t for t in texts2)


# ---------------------------------------------------------------- 3. 글자 배치
def test_long_text_block_does_not_cover_balls():
    """F2 9줄 (테이블 위 공간에 안 들어감) → 테이블 안 모서리에 반투명 상자, 공은 안 가림."""
    img, det = _load("aimline_split")
    cfg = dict(config.DEFAULT, mode="4ball")
    sv = config.make_solver(cfg)
    shots, setup = sv.solve(det, 3)
    prims = render.build(det, (shots * 3)[:8], setup, "4ball", "white", scale=1.67)
    boxes = [p for p in prims if p[0] == "box"]
    assert len(boxes) == 1
    x0, y0, x1, y1 = det.table.inner
    bx0, by0, bx1, by1 = boxes[0][1]
    assert x0 <= bx0 and bx1 <= x1 and y0 <= by0 and by1 <= y1
    assert not _hits_ball(boxes[0][1], det)
    assert prims[0][0] == "box"                     # 상자는 맨 밑 (경로가 위에 보이게)


def test_f5_block_and_stop_label_inside_and_clear():
    img, det = _load("aimline_split")
    aim = aimpreview.read_aim(img, det, "white")
    cfg = dict(config.DEFAULT, mode="4ball")
    pv = aimpreview.analyze(det, dict(aim, angle=(aim["angle"] + 7) % 360), cfg)
    prims = render.build_preview(det, pv, "white", scale=1.67)
    x0, y0, x1, y1 = det.table.inner
    stop = [p for p in prims if p[0] == "text" and p[2] == render.STOP_LABEL]
    assert len(stop) == 1
    rx0, ry0, rx1, ry1 = _text_rects(stop)[0]
    assert x0 <= rx0 and rx1 <= x1 and y0 <= ry0 and ry1 <= y1
    assert not _hits_ball((rx0, ry0, rx1, ry1), det)
    for rect in _text_rects([p for p in prims if p[0] == "text"]):
        assert rect[1] >= 0
        if rect[1] >= y0:                           # 테이블 안에 들어온 글귀는 공을 가리면 안 됨
            assert not _hits_ball(rect, det), rect


def test_cue_label_stays_in_table_and_off_balls():
    img, det = _load("ghost_ring")                  # 수구(노란공)가 테이블 위쪽 쿠션 근처
    cfg = dict(config.DEFAULT, mode="4ball", cue_color="yellow")
    sv = config.make_solver(cfg)
    shots, setup = sv.solve(det, 3)
    if not shots:
        return
    prims = render.build(det, shots, setup, "4ball", "yellow", scale=1.67)
    lab = [p for p in prims if p[0] == "text" and p[2].startswith("힘 ")]
    assert len(lab) == 1
    x0, y0, x1, y1 = det.table.inner
    rx0, ry0, rx1, ry1 = _text_rects(lab)[0]
    assert y0 <= ry0 and rx1 <= x1 + 1
    assert not _hits_ball((rx0, ry0, rx1, ry1), det)


# ---------------------------------------------------------------- 4. 후보 0개
def test_no_shot_hint():
    assert "F9" in render.no_shot_hint({"draw_mode": True, "use_spin": False})
    assert "스핀" in render.no_shot_hint({"draw_mode": False, "use_spin": False})
    assert "F5" in render.no_shot_hint({"draw_mode": False, "use_spin": True})
    img, det = _load("aimline_split")
    prims = render.build(det, [], None, "4ball", "white", scale=1.67, hint="스핀을 켜면")
    texts = [p[2] for p in prims if p[0] == "text"]
    assert any("못 찾았어요" in t for t in texts) and "스핀을 켜면" in texts
