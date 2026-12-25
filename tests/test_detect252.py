"""2.5.2: 공 인식률 개선 회귀 테스트 (실전 영상 2026-12-19에서 자른 실제 화면).
물리·계산 값은 2.5.1 그대로이고, 공 인식만 고쳤다.
- aimline_split : 조준선 검은 테두리가 흰 공을 두 조각으로 갈라 흰 공을 못 찾던 장면
- avatar_stick  : 캐릭터·큐대 이펙트
- ghost_ring    : 고스트볼 링을 흰 공으로 하나 더 잡던 장면
- pig_ring      : 테이블 위로 올라온 캐릭터의 흰 장식을 흰 공으로 잡던 장면
"""
import os

import cv2
import pytest

from billiard_solver import detector

HERE = os.path.join(os.path.dirname(__file__), "real")


def _load(name):
    img = cv2.imread(os.path.join(HERE, name + ".jpg"))
    assert img is not None
    return img, detector.detect(img)


@pytest.mark.parametrize("name,white", [
    ("aimline_split", (687, 1263)),
    ("avatar_stick", (1911, 1105)),
    ("ghost_ring", (2825, 283)),
    ("pig_ring", (1250, 1244)),
])
def test_four_balls_found(name, white):
    img, det = _load(name)
    detector.fix_counts(img, det, "4ball")
    assert detector.complete(det, "4ball"), det.balls
    assert any(b["color"] == "white" and abs(b["x"] - white[0]) < 6 and abs(b["y"] - white[1]) < 6 for b in det.balls)


@pytest.mark.parametrize("name", ["aimline_split", "avatar_stick", "ghost_ring", "pig_ring"])
def test_existing_balls_not_moved(name):
    """원래 잡히던 공의 위치는 1픽셀도 안 바뀐다 (계산 결과가 2.5.1과 같게)."""
    img, det = _load(name)
    before = [(b["color"], b["x"], b["y"]) for b in det.balls]
    detector.fix_counts(img, det, "4ball")
    for b in det.balls:
        same = [p for p in before if p[0] == b["color"] and abs(p[1] - b["x"]) < 5 and abs(p[2] - b["y"]) < 5]
        if same:
            assert (same[0][1], same[0][2]) == (b["x"], b["y"])
