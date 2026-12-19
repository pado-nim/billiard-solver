"""2.6 리뷰에서 고친 것들의 회귀 테스트."""
import math
import os

import cv2

from billiard_solver import aimpreview, config, detector, render
from billiard_solver.physics import Params, trace_ball

HERE = os.path.join(os.path.dirname(__file__), "real")


def _load(name, mode="4ball"):
    img = cv2.imread(os.path.join(HERE, name + ".jpg"))
    det = detector.detect(img)
    detector.fix_counts(img, det, mode)
    return img, det


# ---------------------------------------------------------------- physics
def test_top_k_stays_follow_model():
    """top_k(위 당점)는 2.5처럼 맞는 순간 follow로 더해져야 한다 (미끄럼 모델로 바뀌면 방향이 달라짐)."""
    p = Params()
    p.top_k = 0.3
    balls = [(100.0, 250.0), (400.0, 262.0)]
    tr = trace_ball(balls[0], 0.0, 3.0, balls, {0}, (20, 20, 980, 480), 10, 1000, p, max_events=2,
                    follow_objects=False, english=(0.0, 0.5))
    e = tr.events[0]
    assert e.kind == "ball"
    # 맞은 뒤 첫 구간은 직선(미끄럼 곡선이면 짧은 점이 여러 개 생김)이어야 하고, 방향 = 접선 + follow
    bx, by = balls[1]
    R2 = 2 * 10
    nx, ny = (bx - e.x) / R2, (by - e.y) / R2
    vx, vy = 3.0, 0.0                              # 속도 크기는 방향에 상관없음
    vn = vx * nx + vy * ny
    fol = (p.follow + p.top_k * 0.5) * vn
    ex, ey = vx - vn * nx + fol * nx, vy - vn * ny + fol * ny
    (ax, ay), (cx, cy) = tr.points[e.idx], tr.points[e.idx + 1]
    got = math.atan2(cy - ay, cx - ax)
    want = math.atan2(ey, ex)
    assert abs((got - want + math.pi) % (2 * math.pi) - math.pi) < 1e-6


# ---------------------------------------------------------------- detector memory
def test_memory_not_used_when_balls_moved():
    """기억 속 공 배치가 지금과 다르면(샷을 쳐서 공이 움직임) 옛 자리 복원을 하면 안 된다."""
    img, det = _load("aimline_split")
    assert detector.complete(det, "4ball")
    import copy
    mem = copy.deepcopy(det)
    # 지금 화면: 빨간 공 하나가 가려졌다고 치고 빼기 + 노란 공이 다른 자리로 움직였다고 치기
    cur = copy.deepcopy(det)
    red = next(b for b in cur.balls if b["color"] == "red")
    cur.balls.remove(red)
    yel = next(b for b in mem.balls if b["color"] == "yellow")
    yel["x"] += 8 * det.radius
    assert not detector._same_scene(cur, mem, det.radius)
    # 그대로면 같은 장면
    cur2 = copy.deepcopy(det)
    cur2.balls.remove(next(b for b in cur2.balls if b["color"] == "red"))
    assert detector._same_scene(cur2, det, det.radius)


# ---------------------------------------------------------------- F5 글귀 일치
def test_cut_at_foul_and_sequence_match():
    img, det = _load("aimline_split")
    aim = aimpreview.read_aim(img, det, "white")
    cfg = dict(config.DEFAULT, mode="4ball_finish")
    for da in range(-40, 41, 4):
        a2 = dict(aim, angle=(aim["angle"] + da) % 360, guide=None)
        pv = aimpreview.analyze(det, a2, cfg)
        if pv.get("scored") or "error" in pv:
            continue
        names = aimpreview.ball_names(det)
        why, seq = pv["why"], pv["sequence"]
        if "파울" in why:
            bad = why.split("(")[0]
            assert seq.split(" → ")[-1] == bad, (why, seq)     # 파울 공이 순서 맨 끝에 있어야
        if "1적구 뒤 쿠션" in why:
            n = int(why.split("1적구 뒤 쿠션 ")[1].split("개")[0])
            parts = seq.split(" → ")
            first_t = next(i for i, p in enumerate(parts) if p in names.values())
            tot = sum(int(p[2:]) for p in parts[first_t:] if p.startswith("쿠션"))
            assert tot == n, (why, seq)


# ---------------------------------------------------------------- render 글자 위치
def test_text_never_above_screen():
    img, det = _load("aimline_split")
    cfg = dict(config.DEFAULT, mode="4ball")
    sv = config.make_solver(cfg)
    shots, setup = sv.solve(det, 3)
    x0, y0, x1, y1 = det.table.inner
    det.table.inner = (x0, 20, x1, y1 - y0 + 20)          # 테이블이 화면 맨 위에 붙어 있는 경우
    prims = render.build(det, shots * 3, setup, "4ball", "white", scale=1.5)
    ys = [p[1][1] for p in prims if p[0] == "text"]
    assert ys and min(ys) >= 0


def test_settings_bad_values_do_not_crash():
    cfg = dict(config.DEFAULT, travel_scale="abc", fixed_power="x")
    sv = config.make_solver(cfg)
    assert sv.fixed_power == 100
    assert config.make_solver(dict(config.DEFAULT, fixed_power=0)).fixed_power is None
