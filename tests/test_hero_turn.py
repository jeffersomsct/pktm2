"""
Deteccao visual de "vez do heroi": pixels RGB(75,75,75) em (551,590), (412,590) ou (691,590).

Qualquer um dos 3 pixels indicando a cor calibrada = vez do heroi agir (action bar visivel).

Rodar da raiz do projeto:   python tests/test_hero_turn.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

import numpy as np  # noqa: E402

from core.hero_turn_detector import (  # noqa: E402
    is_hero_turn, detect_active_action_buttons, HERO_TURN_POINTS, HERO_TURN_RGB,
)
from config.room_config import get_swc_poker_config_v3  # noqa: E402


# ============================================================
# Helpers: gerar imagem sintetica com os 3 pixels de acao
# ============================================================

def _make_image_with_actions(active_points: list = None, bg=(30, 30, 30)) -> np.ndarray:
    """
    Cria uma imagem 827x601 com fundo bg e os pixels de acao setados para RGB(75,75,75).
    `active_points` e uma lista de indices (0=call, 1=fold, 2=raise).
    """
    img = np.full((601, 827, 3), bg[::-1], dtype=np.uint8)  # BGR
    if active_points:
        bgr_action = (75, 75, 75)  # BGR = RGB
        for idx in active_points:
            x, y = HERO_TURN_POINTS[idx]
            img[y, x] = bgr_action
    return img


# ============================================================
# 1. Nenhum pixel ativo: nao e a vez do hero
# ============================================================
img_none = _make_image_with_actions([])
assert is_hero_turn(img_none) is False
assert detect_active_action_buttons(img_none) == []


# ============================================================
# 2. Apenas call/allin ativo (pixel 0)
# ============================================================
img_call = _make_image_with_actions([0])
assert is_hero_turn(img_call) is True
assert detect_active_action_buttons(img_call) == [0]


# ============================================================
# 3. Apenas fold ativo (pixel 1)
# ============================================================
img_fold = _make_image_with_actions([1])
assert is_hero_turn(img_fold) is True
assert detect_active_action_buttons(img_fold) == [1]


# ============================================================
# 4. Apenas raise ativo (pixel 2)
# ============================================================
img_raise = _make_image_with_actions([2])
assert is_hero_turn(img_raise) is True
assert detect_active_action_buttons(img_raise) == [2]


# ============================================================
# 5. Todos os 3 ativos (call+fold+raise = hero facing bet)
# ============================================================
img_all = _make_image_with_actions([0, 1, 2])
assert is_hero_turn(img_all) is True
assert sorted(detect_active_action_buttons(img_all)) == [0, 1, 2]


# ============================================================
# 6. Tolerancia: pixel proximo de (75,75,75) tambem casa (cor errada por pouco)
# ============================================================
img_tol = _make_image_with_actions([])
img_tol[590, 551] = (80, 80, 80)  # RGB(80,80,80) — dentro da tolerancia 30
assert is_hero_turn(img_tol) is True

img_no_tol = _make_image_with_actions([])
img_no_tol[590, 551] = (200, 200, 200)  # fora da tolerancia
assert is_hero_turn(img_no_tol) is False


# ============================================================
# 7. Integracao com config.hero_turn da SwC v3
# ============================================================
config = get_swc_poker_config_v3()
assert config.hero_turn is not None, "SwC config deve ter hero_turn"
# Os pontos calibrados pelo usuario
assert config.hero_turn.points[0] == (551, 590)
assert config.hero_turn.points[1] == (412, 590)
assert config.hero_turn.points[2] == (691, 590)
assert config.hero_turn.color_rgb == (75, 75, 75)


# ============================================================
# 8. Usar a spec da config (nao os defaults)
# ============================================================
img_config = _make_image_with_actions([0])
assert is_hero_turn(img_config, config.hero_turn) is True
assert detect_active_action_buttons(img_config, config.hero_turn) == [0]


# ============================================================
# 9. Imagem None ou 2D: nunca e a vez do hero (sem crash)
# ============================================================
assert is_hero_turn(None) is False
assert is_hero_turn(np.zeros((100, 100), dtype=np.uint8)) is False
assert detect_active_action_buttons(None) == []


print("OK: deteccao de vez do hero por pixels (call/fold/raise = RGB 75,75,75 em 3 pontos).")
