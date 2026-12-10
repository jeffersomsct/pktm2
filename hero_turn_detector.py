"""
core/hero_turn_detector.py
Deteccao visual de "vez do heroi" (action bar apareceu no assento do heroi).

Calibracao do usuario para SwC v3: tres pontos na borda inferior da mesa, um para cada
barra de acao possivel (call/allin, fold, raise). Se QUALQUER um dos tres tiver a cor
RGB (75, 75, 75), o hero tem acao disponivel — e a vez dele.

Coordenadas (calibradas pelo usuario):
  - 551, 590: borda do botao call/allin
  - 412, 590: borda do botao fold
  - 691, 590: borda do botao raise

A deteccao e por pixels exatos (com tolerancia pequena) usando a especificacao Pixels
de config/detectors.py — mesma arquitetura do detector do botao do dealer.

Quando o hero NAO esta para agir: nenhum dos tres pontos tem RGB ~(75,75,75) e o
HeroInfo.is_turn ficara False (mantendo o motor em modo "espera").
"""
from __future__ import annotations

from typing import List

import numpy as np

from config.detectors import Pixels
from config.pixel_detector import detect_pixels_in_window


# Pontos calibrados pelo usuario (RGB 75,75,75 = borda das barras de acao do hero).
# Em config/room_config.py, esses pontos vao virar `config.hero_turn = Pixels(...)`.
HERO_TURN_POINTS = {
    0: (551, 590),    # borda do botao call/allin
    1: (412, 590),    # borda do botao fold
    2: (691, 590),    # borda do botao raise
}
HERO_TURN_RGB = (75, 75, 75)
HERO_TURN_TOLERANCE = 30   # tolerancia de cada canal (igual ao dealer)


def is_hero_turn(image: np.ndarray,
                  spec: Pixels = None) -> bool:
    """
    True se QUALQUER um dos pontos de acao do hero tem a cor calibrada (RGB 75,75,75).

    Args:
        image: captura BGR da mesa (mesmo tamanho esperado pela config).
        spec: especificacao Pixels com os pontos e cor. Se None, usa os defaults
            calibrados pelo usuario (HERO_TURN_POINTS + HERO_TURN_RGB).

    Returns:
        True se e a vez do heroi agir, False caso contrario.
    """
    if image is None or image.ndim < 3:
        return False
    if spec is None:
        # Constroi a spec padrao
        spec = Pixels(
            points=HERO_TURN_POINTS,
            color_rgb=HERO_TURN_RGB,
            tolerance=HERO_TURN_TOLERANCE,
        )

    # detect_pixels_in_window devolve {index: True/False} para cada ponto
    detections = detect_pixels_in_window(
        image,
        spec.points,
        tuple(reversed(spec.color_rgb)),         # BGR (a imagem e BGR, a spec e RGB)
        threshold=spec.tolerance - 1,            # detect_pixels usa <=, entao tiramos 1
        window_size=(spec.window, spec.window),
        min_matching_ratio=spec.min_ratio,
    )
    # Basta UM dos pontos casar (qualquer barra de acao visivel = vez do hero)
    return any(detections.values())


def detect_active_action_buttons(image: np.ndarray,
                                   spec: Pixels = None) -> List[int]:
    """
    Retorna a lista de indices dos pontos que estao ativos (cor calibrada visivel).
    Util para saber quais barras de acao estao presentes (ex.: so fold, ou fold+call+raise).

    Indices (calibracao do usuario):
      0 = call/allin
      1 = fold
      2 = raise
    """
    if image is None or image.ndim < 3:
        return []
    if spec is None:
        spec = Pixels(
            points=HERO_TURN_POINTS,
            color_rgb=HERO_TURN_RGB,
            tolerance=HERO_TURN_TOLERANCE,
        )
    detections = detect_pixels_in_window(
        image,
        spec.points,
        tuple(reversed(spec.color_rgb)),
        threshold=spec.tolerance - 1,
        window_size=(spec.window, spec.window),
        min_matching_ratio=spec.min_ratio,
    )
    return [idx for idx, found in detections.items() if found]
