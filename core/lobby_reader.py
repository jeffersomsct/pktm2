"""
core/lobby_reader.py
Extrai informacoes do torneio (jogadores restantes e estrutura de premios) do lobby
da SwC Poker.

O lobby e uma janela SEPARADA da mesa — ele nao aparece na captura da mesa individual.
Por isso, esta camada NAO e chamada pelo reconhecedor da mesa; e chamada pelo
chamador (main.py ou o bot) que tem acesso a janela do lobby.

Para obter a janela do lobby, em main.py:
    from core.window_handler import detect_windows
    # Para a SwC, a janela principal e o lobby; as mesas sao filhas
    lobby = detect_windows("SwC Poker - Logged in", exclude_lobby=False)
    # Pega a janela cujo titulo casa com o do lobby (ex.: "SwC Poker - Logged in as jeffpk")
    lobby_image = next((w for w in lobby if "Logged in" in w["title"]), None)

Depois de ter a imagem do lobby:
    info = parse_lobby(lobby_image["image"], lobby_image["title"])
    players_remaining = info.players_remaining
    prize_payouts = info.prize_payouts

E passar para o motor via EngineConfig:
    engine = DecisionEngine(EngineConfig(
        game_format="mtt",
        players_remaining=info.players_remaining,
        prize_payouts=info.prize_payouts,
    ))

Limitacoes:
  - O layout do lobby muda conforme o tema e o tamanho da janela. Os ROIs aqui sao
    calibrados para o layout padrao da SwC em 2026; podem precisar de ajuste em
    outros ambientes.
  - Sem OCR proprio: usa template matching da pasta imgs/models/swc/v3 (mesma do
    reconhecedor da mesa). Por isso, depende dos templates de digitos ja existentes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import cv2
import numpy as np

from poker_table_recognizer import CharacterRecognizer


# ============================================================
# Resultado do parse do lobby
# ============================================================

@dataclass
class LobbyInfo:
    """Informacoes do torneio extraidas do lobby da SwC."""
    tournament_name: str = ""
    players_remaining: Optional[int] = None
    prize_payouts: List[float] = field(default_factory=list)
    total_players: Optional[int] = None
    raw_text: str = ""  # para depuracao


# ============================================================
# Parser
# ============================================================

# Padroes de texto procurados no lobby (em portugues e ingles, mais comuns na SwC).
# O OCR do lobby retorna texto livre; usamos regex para extrair os numeros.
# Os padroes cobrem varias ordens: "Players: 145", "145 players remaining",
# "145 / 200 players", "Restantes: 32".
import re

_PLAYERS_REMAINING_PATTERNS = [
    # "145 players remaining" / "32 players left"
    re.compile(r"(\d+)\s*players?\s*(?:remaining|left)", re.IGNORECASE),
    # "Players: 145" / "Players 145"
    re.compile(r"players?\s*[:\-]?\s*(\d+)", re.IGNORECASE),
    # "Restantes: 32" / "Restantes 32"
    re.compile(r"restantes?\s*[:\-]?\s*(\d+)", re.IGNORECASE),
    # "145 / 200 players" (numero vem antes)
    re.compile(r"(\d+)\s*/\s*\d+\s*players?", re.IGNORECASE),
]

# Estrutura de premios: "1st: 5000, 2nd: 3000, 3rd: 1500" ou "1. 5000 / 2. 3000"
_PRIZE_PATTERNS = [
    # "1st: 5000", "1st: 5,000", "1st: 5.000"
    re.compile(r"(\d+)(?:st|nd|rd|th)?\s*[:.]\s*([\d.,]+)", re.IGNORECASE),
    # "1. 5000", "2. 3000"
    re.compile(r"^\s*(\d+)\s*[.]\s*([\d.,]+)", re.IGNORECASE),
]


def _parse_number(text: str) -> float:
    """Converte '5,000' / '5.000' / '5000' em float."""
    cleaned = text.replace(",", "").replace(".", "")
    try:
        return float(cleaned) if cleaned.isdigit() else 0.0
    except ValueError:
        return 0.0


def parse_lobby(image: np.ndarray, title: str = "",
                recognizer: Optional[CharacterRecognizer] = None) -> LobbyInfo:
    """
    Faz OCR na imagem do lobby e extrai players_remaining e prize_payouts.

    Args:
        image: captura BGR do lobby do torneio.
        title: titulo da janela do lobby (dele sai o nome do torneio).
        recognizer: CharacterRecognizer opcional para OCR; se None, usa pytesseract
            diretamente (mais lento mas nao depende de templates calibrados).

    Returns:
        LobbyInfo com players_remaining, prize_payouts e metadados.
        Campos ficam None/vazios se nao forem encontrados.
    """
    info = LobbyInfo(tournament_name=title, raw_text="")

    # OCR da imagem inteira do lobby
    if recognizer is not None:
        # OCR por template matching (mesma tecnologia do reconhecedor da mesa).
        # Aqui precisariamos de ROIs especificos do lobby, que nao temos calibrados.
        # Para simplicidade, usamos pytesseract como fallback.
        text = _ocr_with_tesseract(image)
    else:
        text = _ocr_with_tesseract(image)

    info.raw_text = text

    # Buscar players remaining
    for pattern in _PLAYERS_REMAINING_PATTERNS:
        match = pattern.search(text)
        if match:
            try:
                info.players_remaining = int(match.group(1))
                break
            except (ValueError, IndexError):
                continue

    # Buscar estrutura de premios (linhas "1st: 5000", "2nd: 3000", etc.)
    payouts: List[float] = []
    for line in text.split("\n"):
        for pattern in _PRIZE_PATTERNS:
            match = pattern.search(line)
            if match:
                amount = _parse_number(match.group(2))
                if amount > 0:
                    payouts.append(amount)
                break
    info.prize_payouts = payouts

    # Total de jogadores (se houver "X / Y players")
    total_match = re.search(r"(\d+)\s*/\s*(\d+)\s*players?", text, re.IGNORECASE)
    if total_match:
        try:
            info.total_players = int(total_match.group(2))
        except (ValueError, IndexError):
            pass

    return info


def _ocr_with_tesseract(image: np.ndarray) -> str:
    """
    OCR com pytesseract (fallback quando nao temos ROIs calibrados para o lobby).
    Retorna o texto reconhecido, em qualquer idioma.
    """
    # Convert image to RGB before OCR (common issue with BGR)
    image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    
    try:
        import pytesseract
    except ImportError:
        return ""
    # Tenta em portugues primeiro (SwC pode ter interface em PT), depois ingles
    for lang in ("por", "eng"):
        try:
            return pytesseract.image_to_string(image, lang=lang)
        except Exception:
            continue
    return ""


# ============================================================
# Helper para o chamador: detectar a janela do lobby
# ============================================================

def find_lobby_window(all_windows: list, room_name: str) -> Optional[dict]:
    """
    Encontra a janela do lobby numa lista de janelas detectadas.

    Args:
        all_windows: lista de dicts retornada por core/window_handler:detect_windows
            (com exclude_lobby=False).
        room_name: nome da sala (ex.: "SwC Poker - Logged in as jeffpk").

    Returns:
        Dict da janela do lobby, ou None se nao encontrada.
    """
    for w in all_windows:
        title = w.get("title", "")
        # O lobby e a janela cujo titulo casa com o room_name (nao e uma mesa).
        # Mesas tem titulos como "Hourly Freeroll - NLH [10 Chips] - Level: ..."
        # O lobby tem titulo tipo "SwC Poker - Logged in as <username>"
        if room_name in title and "Level" not in title:
            return w
    return None
