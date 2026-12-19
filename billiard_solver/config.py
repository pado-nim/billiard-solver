"""설정 (모드·내 공 색 등). 프로그램 폴더의 settings.json 하나에만 저장한다."""
import json
import os

from .physics import Params

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "settings.json")

DEFAULT = {
    "mode": "4ball",          # 4ball | 4ball_finish(4구 마무리 3쿠션) | 3cushion(3구)
    "cue_color": "white",     # white | yellow  (내 공 색)
    "angle_step": 0.25,       # 각도 탐색 간격 (도)
    "powers": [30, 40, 50, 60, 70, 80, 90, 100],
    "fixed_power": 100,       # 2.6: 항상 힘 100%로 친다 (0이면 예전처럼 힘도 찾음)
    "cushion_spin_exp": False, # 2.6 실험: 쿠션 회전 보정 (side_k 1.1 · run_k 0.15). 실제 게임 확인 전이라 기본 끔
    "travel_scale": 1.0,      # 힘 100% 이동거리 보정 (감속 ÷ 이 값). 실전 영상으론 결론이 안 나서 2.5와 같은 1.0
    "power_pick": 0.65,       # 득점되는 힘 범위 중 추천할 위치 (0.5=가운데, 높을수록 세게)
    "finish_targets": "reds", # 4구 마무리: reds=빨간 공 2개 / any2=상대 공 포함 아무 공 2개
    "top_n": 3,               # 보여줄 후보 수
    "monitor": 1,             # 모니터 번호 (1 = 주 모니터)
    "use_spin": False,        # 스핀 샷도 찾기 (실측상 효과가 거의 없어 기본 끔)
    "thin_lines": False,      # 가는 선. 끌어치기 모드에선 항상 가는 선
    "thin_px": 2,             # 가는 선 굵기 (픽셀). 1 = 아주 가늘게, 3 = 조금 굵게
    "draw_mode": False,
    "draw_top_n": 8,          # 끌어치기 모드에서 한 번에 보여 줄 유턴 경로 수
}


def load():
    cfg = dict(DEFAULT)
    try:
        with open(PATH, encoding="utf-8") as f:
            user = json.load(f)
        cfg.update({k: v for k, v in user.items() if k in DEFAULT})
    except (OSError, ValueError):
        pass
    return cfg


def save(cfg):
    try:
        with open(PATH, "w", encoding="utf-8") as f:
            json.dump({k: cfg[k] for k in DEFAULT}, f, ensure_ascii=False, indent=2)
    except OSError:
        pass                  # 저장 못 해도 이번 실행엔 지장 없음


def make_solver(cfg):
    from .solver import Solver
    p = Params()
    try:                      # settings.json을 손으로 고치다 잘못 넣어도 안 죽게
        ts = float(cfg.get("travel_scale", 1.0) or 1.0)
    except (TypeError, ValueError):
        ts = 1.0
    p.decel = p.decel / max(0.5, ts)
    if cfg.get("cushion_spin_exp"):
        p.side_k, p.run_k = 1.1, 0.15
    return Solver(p, cfg["mode"], cfg["cue_color"], cfg["angle_step"], cfg["powers"],
                  finish_targets=cfg.get("finish_targets", "reds"), power_pick=cfg.get("power_pick", 0.65),
                  use_spin=cfg.get("use_spin", True), draw_mode=cfg.get("draw_mode", False),
                  fixed_power=_fixed_power(cfg))


def _fixed_power(cfg):
    try:
        v = float(cfg.get("fixed_power", 100) or 0)
    except (TypeError, ValueError):
        v = 100.0
    return int(round(min(100.0, v))) if v > 0 else None
