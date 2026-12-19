"""2.6: 실전 영상(2026-12-19, AI 대전 2판)에서 잘라 낸 실제 화면으로 하는 회귀 테스트.

예전 버전이 틀렸던 장면들이다.
- aimline_split : 수구 중심에서 나가는 조준선의 검은 테두리가 흰 공을 두 조각으로 갈라서 흰 공을 못 찾음
- avatar_stick  : 큐대 불꽃 이펙트를 조준선으로 읽어서 F5 각도가 180° 거꾸로 나옴 (168.7° → 실제 348.7°)
- ghost_ring    : 고스트볼 링을 흰 공으로 하나 더 잡음
- pig_ring      : 테이블 위로 올라온 캐릭터의 흰 장식을 흰 공으로 잡음
"""
import os

import cv2
import pytest

from billiard_solver import aimpreview, config, detector

HERE = os.path.join(os.path.dirname(__file__), "real")


def _load(name):
    img = cv2.imread(os.path.join(HERE, name + ".jpg"))
    assert img is not None
    det = detector.detect(img)
    detector.fix_counts(img, det, "4ball")
    return img, det


def _near(det, color, x, y, tol=6):
    return any(b["color"] == color and abs(b["x"] - x) < tol and abs(b["y"] - y) < tol for b in det.balls)


@pytest.mark.parametrize("name,white", [
    ("aimline_split", (687, 1263)),
    ("avatar_stick", (1911, 1105)),
    ("ghost_ring", (2825, 283)),
    ("pig_ring", (1250, 1244)),
])
def test_four_balls_found(name, white):
    _, det = _load(name)
    assert detector.complete(det, "4ball"), det.balls
    assert _near(det, "white", *white)


@pytest.mark.parametrize("name,cue,angle", [
    ("aimline_split", "white", 338.3),
    ("avatar_stick", "white", 348.7),
    ("ghost_ring", "yellow", 231.8),
])
def test_aim_reading(name, cue, angle):
    img, det = _load(name)
    a = aimpreview.read_aim(img, det, cue)
    assert a is not None
    assert abs((a["angle"] - angle + 180) % 360 - 180) < 0.5


def test_stick_is_behind_cue():
    img, det = _load("avatar_stick")
    cue = next(b for b in det.balls if b["color"] == "white")
    st = aimpreview._stick_dir(img, det, cue)
    assert st is not None
    a = aimpreview.read_aim(img, det, "white")["angle"]
    import math
    assert aimpreview._adiff(math.radians(a), st) > math.radians(150)


def test_power_fixed_100():
    _, det = _load("aimline_split")
    cfg = dict(config.DEFAULT)
    sv = config.make_solver(cfg)
    shots, _ = sv.solve(det, 3)
    assert shots
    assert all(sh.power == 100 for sh in shots)


def test_finish_search_is_fine():
    cfg = dict(config.DEFAULT, mode="4ball_finish")
    sv = config.make_solver(cfg)
    assert sv.angle_step <= 0.1
