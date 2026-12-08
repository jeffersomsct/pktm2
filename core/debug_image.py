"""
core/debug_image.py
Imagem de depuracao: desenha sobre a captura os ROIs, o que foi lido em cada um e as marcas da mesa.
Tudo sai das especificacoes da config (config/detectors.py), entao acompanha qualquer ajuste de ROI.

    draw_debug_image()     devolve a imagem desenhada;
    create_debug_image()   desenha e grava em data/debug_table_recognition.png.
"""
from pathlib import Path
from typing import List, Optional

import cv2
import numpy as np

from core.imageio import write_image
from core.models import Card, Player
from paths import DATA_DIR

FONT = cv2.FONT_HERSHEY_SIMPLEX

# cores em BGR
GREEN, BLUE, RED, YELLOW, CYAN = (0, 255, 0), (255, 0, 0), (0, 0, 255), (255, 255, 0), (0, 255, 255)
ORANGE, MAGENTA, GRAY, DEALER = (0, 165, 255), (255, 0, 255), (130, 130, 130), (0, 100, 255)


def _fmt(value) -> str:
    """Valor sem zeros a direita: 1262.0 -> '1262', 0.04 -> '0.04'."""
    return f"{value:.3f}".rstrip("0").rstrip(".") if isinstance(value, (int, float)) else str(value)


def _box(img, roi, color, label: Optional[str] = None, thickness: int = 1) -> None:
    x, y, w, h = roi
    cv2.rectangle(img, (x, y), (x + w, y + h), color, thickness)
    if label:
        cv2.putText(img, label, (x, y - 5), FONT, 0.5, color, 1)


def _tag(img, text: str, origin, fg, bg=(40, 40, 40)) -> None:
    """Texto sobre um fundo escuro, para ler em cima de qualquer cor."""
    (w, h), base = cv2.getTextSize(text, FONT, 0.5, 1)
    x, y = origin
    cv2.rectangle(img, (x - 2, y - h - 2), (x + w + 2, y + base), bg, -1)
    cv2.putText(img, text, (x, y), FONT, 0.5, fg, 1)


def draw_debug_image(
    image: np.ndarray,
    config,
    dealer_position: int,
    players: List[Player],
    community_cards: Optional[List[Card]] = None,
) -> np.ndarray:
    """Copia de `image` com os ROIs e as leituras desenhados."""
    debug = image.copy()
    by_seat = {p.seat: p for p in players}

    # ---- cabecalho: o que foi lido na mesa ----
    board = " ".join(str(card) for card in community_cards or []) or "-"
    cv2.putText(debug, f"Board: {board}   Dealer: {dealer_position}", (10, 20), FONT, 0.6, CYAN, 2)

    # ---- assentos ----
    for seat, stack_roi in enumerate(config.stack.rois):
        player = by_seat.get(seat)
        if player is None:
            continue
        if not player.is_present:
            _box(debug, stack_roi, GRAY, f"{seat}: vazio")           # presenca = cor do stack (config.presence)
            continue
        _box(debug, stack_roi, GREEN, f"Stack: {_fmt(player.stack)}")
        _box(debug, config.bet.rois[seat], BLUE, f"Bet: {_fmt(player.current_bet)}")
        name_roi = config.name.rois[seat]
        _box(debug, name_roi, RED)
        x, y, w, h = name_roi
        # Etiquetas ACIMA do ROI do nome: abaixo dele fica o ROI do stack e elas o cobririam.
        _tag(debug, f"{seat}: {player.name}", (x, y - 4), (200, 255, 200))
        if player.pos_preflop:
            _tag(debug, player.pos_preflop.value, (x, y - 20), (255, 200, 100), (60, 40, 20))
        if player.is_hero:
            _tag(debug, "HERO", (x + w - 40, y - 20), CYAN)

    # ---- mesa ----
    _box(debug, config.pot.rois[0], YELLOW, "Pot")
    _box(debug, config.small_pot.rois[0], CYAN, "Small Pot")
    _box(debug, config.hand.rois[0], (255, 255, 150), "Hand")

    # ---- dealer: todos os pontos que a especificacao verifica; o detectado em destaque ----
    for index, (x, y) in config.dealer.points.items():
        cv2.circle(debug, (x, y), 2, GRAY, -1)
    if dealer_position in config.dealer.points:
        x, y = config.dealer.points[dealer_position]
        cv2.circle(debug, (x, y), 5, DEALER, -1)
        cv2.putText(debug, f"Dealer {dealer_position}", (x + 8, y - 8), FONT, 0.5, RED, 2)

    # ---- board: as faixas de rank e naipe e a divisao em cartas. Sem rotulo por carta: a lista de
    # cartas nao diz em que fatia cada uma caiu (um glifo nao lido pula a fatia), e rotular errado
    # seria pior do que nao rotular. As cartas lidas estao no cabecalho. ----
    rank_roi, suit_roi = config.rank.rois[0], config.suit.rois[0]
    _box(debug, rank_roi, ORANGE, "rank")
    _box(debug, suit_roi, MAGENTA, "suit")
    top, bottom = rank_roi[1] - 6, suit_roi[1] + suit_roi[3] + 6
    for k in range(6):
        x = config.board.left + config.board.pitch * k
        cv2.line(debug, (x, top), (x, bottom), GRAY, 1)

    return debug


def create_debug_image(
    image: np.ndarray,
    config,
    dealer_position: int,
    players: List[Player],
    community_cards: Optional[List[Card]] = None,
    destination: Optional[Path] = None,
) -> None:
    """Desenha e grava (por padrao em data/debug_table_recognition.png, que o git ignora)."""
    destination = Path(destination) if destination else DATA_DIR / "debug_table_recognition.png"
    destination.parent.mkdir(parents=True, exist_ok=True)
    write_image(destination, draw_debug_image(image, config, dealer_position, players, community_cards))
    print(f"Debug Mode ON: imagem salva em {destination}")
