"""
core/stats_reader.py
Le os stats do torneio que aparecem na propria tela da mesa (apos clicar em Stats):
  - Biggest stack: ROI (92, 511, 80, 14)
  - Players restantes: ROI (110, 527, 50, 14)

Os templates sao da pasta imgs/models/swc/v3/chat (numeros 0-9, virgula).

Calibrado na fixture table_example.png (com stats visivel): biggest_stack=5966, players=36.
"""
from __future__ import annotations

import re
from typing import Optional

import numpy as np

from config.detectors import Glyphs
from poker_table_recognizer import TableRecognizer


BIGGEST_STACK_ROI = ((92, 511, 80, 14),)
PLAYERS_REMAINING_ROI = ((110, 527, 50, 14),)

# Threshold calibrado: 0.65 separa os digitos reais (score 0.998) de falsos.
STATS_THRESHOLD = 0.65


def _extract_number(text: str) -> Optional[float]:
    """Extrai o primeiro numero valido de um texto reconhecido por template matching."""
    if not text:
        return None
    cleaned = text.lstrip(',.')
    while cleaned and cleaned[0] in ',.':
        cleaned = cleaned[1:]
    match = re.search(r'[\d,.]+', cleaned)
    if not match:
        return None
    num_str = match.group()
    num_str = num_str.replace(',', '')
    parts = num_str.split('.')
    if len(parts) > 1 and all(len(p) == 3 for p in parts[1:]):
        num_str = ''.join(parts)
    try:
        val = float(num_str)
        return val if val > 0 else None
    except ValueError:
        return None


def read_biggest_stack(recognizer: TableRecognizer, image: np.ndarray) -> Optional[float]:
    """Le o valor do "Biggest Stack" na barra de stats da mesa."""
    spec = Glyphs(BIGGEST_STACK_ROI, "chat", numeric=False, threshold=STATS_THRESHOLD)
    text = recognizer.read(image, spec, 0)
    return _extract_number(text)


def read_players_remaining(recognizer: TableRecognizer, image: np.ndarray) -> Optional[int]:
    """Le o numero de "Players restantes" na barra de stats da mesa."""
    spec = Glyphs(PLAYERS_REMAINING_ROI, "chat", numeric=False, threshold=STATS_THRESHOLD)
    text = recognizer.read(image, spec, 0)
    val = _extract_number(text)
    return int(val) if val is not None else None


def read_tournament_stats(recognizer: TableRecognizer, image: np.ndarray) -> dict:
    """Le ambos os stats da barra de stats da mesa."""
    return {
        'biggest_stack': read_biggest_stack(recognizer, image),
        'players_remaining': read_players_remaining(recognizer, image),
    }
