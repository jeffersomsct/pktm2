"""
core/fold_detector.py
Deteccao visual de FOLD / SIT OUT na SwC v3.

Abordagem (conforme orientacao do usuario):
  1. Tem cartas (face-down verso acima do nome) -> ACTIVE
  2. Sem cartas + cor do texto "FAZENDO SIT OUT" na regiao de status -> AUSENTE (is_present=False)
  3. Sem cartas, sem texto de sit out -> FOLDED (is_active=False)

Deteccao de cartas: as cartas face-down do adversario ficam em posicoes exatas
relativas ao ROI do nome (conforme calibrado pelo usuario para SwC v3):
  - Carta 1: (name_x + 13, name_y - 60, 18, 24)
  - Carta 2: (name_x + 37, name_y - 60, 18, 24)

Quando as cartas estao presentes (face-up do heroi OU face-down dos adversarios),
a regiao tem pixels BRILHANTES (soma B+G+R > 500) — cartas face-up sao brancas,
cartas face-down tem bordas claras. Quando ausentes, a regiao e so fundo escuro
da mesa, sem pixels brilhantes.

Calibracao (fixture table_example.png + validacao do usuario):
  - Hero (seat 0, face-up QC 4C): 481 pixels brilhantes -> has_cards
  - ABL3 (seat 8, face-down): 132 pixels brilhantes -> has_cards
  - RiverRick (seat 5, sem cartas): 0 pixels brilhantes -> no_cards
  - Bijan (seat 2, sem cartas): 0 pixels brilhantes -> no_cards
  - Seats 3, 4 (sit out): 0 pixels brilhantes -> no_cards
  - Assentos vazios (1, 6, 7): 0 pixels brilhantes -> no_cards

IMPORTANTE (comentario do usuario): jogadores em SITTING OUT recebem cartas e
pagam blinds/ante (obrigatorio), mas dao FOLD em qualquer situacao. Devem ser
excluidos da contagem de oponentes ativos (is_active=False), mas suas fichas no
pot contam para a equidade (morto/dark money). O motor ja faz isso quando
is_active=False — o jogador nao conta como oponente mas suas apostas entram no pot.

Para o heroi (assento 0), a deteccao NAO e aplicada — o motor sabe o estado do
heroi pelas proprias acoes (street_actions detecta FOLD pela mudanca de is_active).
"""
from __future__ import annotations

from typing import Tuple

import cv2
import numpy as np


# Posicoes das cartas (calibradas pelo usuario para SwC v3).
CARD_OFFSET_X_1 = 13
CARD_OFFSET_X_2 = 37
CARD_OFFSET_Y = 60
CARD_WIDTH = 18
CARD_HEIGHT = 24

# Sinal de cartas: pixels com soma B+G+R > BRIGHT_THRESHOLD. Cartas face-up (brancas) e
# face-down (bordas claras) tem pixels brilhantes; fundo escuro da mesa nao tem.
BRIGHT_THRESHOLD = 500
HAS_CARDS_MIN_BRIGHT = 50   # pelo menos 50 pixels brilhantes = cartas presentes

# Limiar antigo mantido por compatibilidade com testes que o referenciam.
STD_HAS_CARDS_MIN = 61.0

# ============================================================
# Deteccao de SIT OUT (texto "FAZENDO SIT OUT" abaixo do nome)
# ============================================================
SIT_OUT_COLOR_LOW = np.array([95, 45, 15], dtype=np.uint8)
SIT_OUT_COLOR_HIGH = np.array([155, 105, 70], dtype=np.uint8)
SIT_OUT_MIN_ROWS = 3
SIT_OUT_MIN_PIXELS_PER_ROW = 8


def _count_bright_pixels(image: np.ndarray, name_roi: Tuple[int, int, int, int]) -> int:
    """Conta pixels brilhantes (B+G+R > BRIGHT_THRESHOLD) nas 2 regioes das cartas."""
    x, y, w, h = name_roi
    c1_x, c1_y = x + CARD_OFFSET_X_1, y - CARD_OFFSET_Y
    c2_x, c2_y = x + CARD_OFFSET_X_2, y - CARD_OFFSET_Y
    if c1_y < 0 or c2_y < 0:
        return -1  # fora da imagem

    card1 = image[c1_y:c1_y + CARD_HEIGHT, c1_x:c1_x + CARD_WIDTH]
    card2 = image[c2_y:c2_y + CARD_HEIGHT, c2_x:c2_x + CARD_WIDTH]
    if card1.size == 0 or card2.size == 0:
        return -1

    cards = np.concatenate([card1, card2], axis=1).astype(np.int32)
    sums = cards.sum(axis=2)
    return int((sums > BRIGHT_THRESHOLD).sum())


def _card_std(image: np.ndarray, name_roi: Tuple[int, int, int, int]) -> float:
    """
    Desvio padrao dos pixels nas 2 posicoes exatas das cartas face-down.
    Mantido por compatibilidade (alguns testes antigos usam); o detector principal
    agora e _count_bright_pixels.
    """
    x, y, w, h = name_roi
    c1_x, c1_y = x + CARD_OFFSET_X_1, y - CARD_OFFSET_Y
    c2_x, c2_y = x + CARD_OFFSET_X_2, y - CARD_OFFSET_Y
    if c1_y < 0 or c2_y < 0:
        return -1.0

    card1 = image[c1_y:c1_y + CARD_HEIGHT, c1_x:c1_x + CARD_WIDTH]
    card2 = image[c2_y:c2_y + CARD_HEIGHT, c2_x:c2_x + CARD_WIDTH]
    if card1.size == 0 or card2.size == 0:
        return -1.0

    cards = np.concatenate([card1, card2], axis=1)
    return float(cards.astype(np.float32).std())


def _has_sit_out_text(image: np.ndarray, name_roi: Tuple[int, int, int, int]) -> bool:
    """Verifica se ha texto 'FAZENDO SIT OUT' (pela cor) na regiao ABAIXO do nome."""
    x, y, w, h = name_roi
    y_status = y + h
    h_status = 50
    if y_status + h_status > image.shape[0]:
        h_status = image.shape[0] - y_status
    if h_status <= 0:
        return False

    status_crop = image[y_status:y_status + h_status, x:x + w]
    if status_crop.size == 0:
        return False

    mask = cv2.inRange(status_crop, SIT_OUT_COLOR_LOW, SIT_OUT_COLOR_HIGH)
    rows_with_text = 0
    for r in range(mask.shape[0]):
        if int(mask[r].sum() / 255) >= SIT_OUT_MIN_PIXELS_PER_ROW:
            rows_with_text += 1
            if rows_with_text >= SIT_OUT_MIN_ROWS:
                return True
    return False


def detect_player_state(image: np.ndarray, name_roi: Tuple[int, int, int, int],
                        is_present: bool) -> str:
    """
    Classifica o estado de um assento: 'active', 'folded', 'sit_out' ou 'unknown'.

    'active'  — tem cartas (pixels brilhantes na regiao das cartas)
    'folded'  — sem cartas, sem texto de sit out (foldou esta mao)
    'sit_out' — sem cartas + texto 'FAZENDO SIT OUT' (ausente da mesa)
    'unknown' — nao foi possivel determinar (card ROI fora da imagem)
    """
    if not is_present:
        return 'unknown'
    bright = _count_bright_pixels(image, name_roi)
    if bright < 0:
        return 'unknown'
    if bright >= HAS_CARDS_MIN_BRIGHT:
        return 'active'
    # Sem cartas: verificar se e SIT OUT (texto visivel) ou FOLDED (sem texto)
    if _has_sit_out_text(image, name_roi):
        return 'sit_out'
    return 'folded'


def is_folded(image: np.ndarray, name_roi: Tuple[int, int, int, int],
              is_present: bool) -> bool:
    """True se o jogador esta FOLDED (sem cartas, na mao anterior mas nao mais ativo)."""
    state = detect_player_state(image, name_roi, is_present)
    return state == 'folded'


def is_sitting_out(image: np.ndarray, name_roi: Tuple[int, int, int, int],
                   is_present: bool) -> bool:
    """True se o jogador esta SITTING OUT (ausente, com texto 'FAZENDO SIT OUT')."""
    state = detect_player_state(image, name_roi, is_present)
    return state == 'sit_out'
