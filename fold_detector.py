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
Quando as cartas estao presentes, a regiao tem PADRAO (mistura de cores do verso
com a borda da carta), resultando em DESVIO PADRAO alto. Quando ausentes, a regiao
e homogenea (so fundo da mesa), com std baixo.

Calibracao (2 fixtures reais + 24 frames de video, validados por VLM):
  ACTIVE  : std > 61
  FOLDED  : std <= 61 e is_present=True
  VAZIO   : std < 10 e is_present=False (ja detectado pelo ColorShare do stack)

Para o heroi (assento 0), a deteccao NAO e aplicada — o motor sabe o estado do
heroi pelas proprias acoes (street_actions detecta FOLD pela mudanca de is_active).

SITTING OUT: quando o jogador nao tem cartas E tem a coloracao do texto
"FAZENDO SIT OUT" na regiao de status (abaixo do nome). A cor do texto na SwC v3
e azul-esverdeado escura (BGR ~ (122, 70, 40)). O texto e fino (multiplas linhas
horizontais com essa cor), entao contamos quantas linhas tem 8+ pixels da cor alvo.
"""
from __future__ import annotations

from typing import Tuple

import cv2
import numpy as np


# ============================================================
# Posicoes das cartas (calibradas pelo usuario para SwC v3)
# ============================================================
# Offset das cartas face-down em relacao ao ROI do nome de cada assento.
# Hero: card1 em (name_x + 13, name_y - 60), card2 em (name_x + 37, name_y - 60).
# Cada carta tem 18x24 pixels.
CARD_OFFSET_X_1 = 13
CARD_OFFSET_X_2 = 37
CARD_OFFSET_Y = 60
CARD_WIDTH = 18
CARD_HEIGHT = 24

# Limiar do desvio padrao para distinguir "tem cartas" (std alto) de "sem cartas" (std baixo).
# Calibrado em: fixtures reais (torneio: 7 ativos, std 62-78; flop: 6 presentes, std 47-105)
# e 24 frames de video (4 folded std 57-60, 20 active std 61-98).
# O limiar 61 separa: video FOLDED (max 60.2) de video ACTIVE (min 61.2).
# Nas fixtures, todos os ativos tem std > 61 (exceto os que efetivamente foldaram no flop).
STD_HAS_CARDS_MIN = 61.0

# ============================================================
# Deteccao de SIT OUT (texto "FAZENDO SIT OUT" abaixo do nome)
# ============================================================
# A cor do texto "FAZENDO SIT OUT" na SwC v3 (tema azul): BGR ~ (122, 70, 40).
# Olhamos a regiao ABAIXO do nome (ate o stack) procurando essa cor em multiplas
# linhas horizontais — o padrao de texto.
SIT_OUT_COLOR_LOW = np.array([95, 45, 15], dtype=np.uint8)     # BGR min
SIT_OUT_COLOR_HIGH = np.array([155, 105, 70], dtype=np.uint8)  # BGR max
SIT_OUT_MIN_ROWS = 3     # pelo menos 3 linhas com 8+ pixels da cor = texto presente
SIT_OUT_MIN_PIXELS_PER_ROW = 8


def _card_std(image: np.ndarray, name_roi: Tuple[int, int, int, int]) -> float:
    """
    Desvio padrao dos pixels nas 2 posicoes exatas das cartas face-down.
    std alto = cartas presentes (padrao do verso); std baixo = sem cartas (so fundo).
    """
    x, y, w, h = name_roi
    c1_x, c1_y = x + CARD_OFFSET_X_1, y - CARD_OFFSET_Y
    c2_x, c2_y = x + CARD_OFFSET_X_2, y - CARD_OFFSET_Y
    if c1_y < 0 or c2_y < 0:
        return -1.0  # fora da imagem

    card1 = image[c1_y:c1_y + CARD_HEIGHT, c1_x:c1_x + CARD_WIDTH]
    card2 = image[c2_y:c2_y + CARD_HEIGHT, c2_x:c2_x + CARD_WIDTH]
    if card1.size == 0 or card2.size == 0:
        return -1.0

    cards = np.concatenate([card1, card2], axis=1)
    return float(cards.astype(np.float32).std())


def _has_sit_out_text(image: np.ndarray, name_roi: Tuple[int, int, int, int]) -> bool:
    """
    Verifica se ha texto "FAZENDO SIT OUT" (pela cor) na regiao ABAIXO do nome.
    """
    x, y, w, h = name_roi
    # Regiao de status: do final do nome ate 50px abaixo (area onde fica o texto de sit out)
    y_status = y + h
    h_status = 50
    if y_status + h_status > image.shape[0]:
        h_status = image.shape[0] - y_status
    if h_status <= 0:
        return False

    status_crop = image[y_status:y_status + h_status, x:x + w]
    if status_crop.size == 0:
        return False

    # Mascara da cor do texto de sit out
    mask = cv2.inRange(status_crop, SIT_OUT_COLOR_LOW, SIT_OUT_COLOR_HIGH)
    # Contar linhas com pixels suficientes da cor alvo (indica texto, nao ruido)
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

    Args:
        image: captura BGR da mesa.
        name_roi: ROI (x, y, w, h) do nome do assento.
        is_present: presenca do assento (ja lida pelo recognizer principal).

    Returns:
        'active' — jogador tem cartas, esta na mao
        'folded' — sem cartas, nao tem texto de sit out (foldou esta mao)
        'sit_out' — sem cartas + texto "FAZENDO SIT OUT" (ausente da mesa)
        'unknown' — nao foi possivel determinar (card ROI fora da imagem)
    """
    if not is_present:
        return 'unknown'
    std = _card_std(image, name_roi)
    if std < 0:
        return 'unknown'
    if std >= STD_HAS_CARDS_MIN:
        return 'active'
    # Sem cartas: verificar se e SIT OUT (texto visivel) ou FOLDED (sem texto)
    if _has_sit_out_text(image, name_roi):
        return 'sit_out'
    return 'folded'


def is_folded(image: np.ndarray, name_roi: Tuple[int, int, int, int],
              is_present: bool) -> bool:
    """
    True se o jogador esta FOLDED (sem cartas, na mao anterior mas nao mais ativo).
    SIT OUT nao conta como folded — conta como ausente (is_present=False).

    Para o heroi (assento 0), o chamador NAO deve chamar esta funcao.
    """
    state = detect_player_state(image, name_roi, is_present)
    return state == 'folded'


def is_sitting_out(image: np.ndarray, name_roi: Tuple[int, int, int, int],
                   is_present: bool) -> bool:
    """
    True se o jogador esta SITTING OUT (ausente, com texto "FAZENDO SIT OUT" visivel).
    """
    state = detect_player_state(image, name_roi, is_present)
    return state == 'sit_out'
