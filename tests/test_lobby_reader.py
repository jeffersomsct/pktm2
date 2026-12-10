"""
Lobby do torneio: extrai players_remaining e prize_payouts da janela do lobby.

Como o lobby e uma janela SEPARADA da mesa, estes testes usam imagens sinteticas
(com texto gerado) para validar o parser. Na pratica, o chamador passa a captura
do lobby real (detectada por core/window_handler:detect_windows).

Rodar da raiz do projeto:   python tests/test_lobby_reader.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

import numpy as np
import cv2

from core.lobby_reader import parse_lobby, find_lobby_window  # noqa: E402


# ============================================================
# Helper: gerar imagem de lobby sintetica para testar o parser
# ============================================================

def _make_lobby_image(text: str, size=(600, 400)) -> np.ndarray:
    """Cria uma imagem com texto para OCR (simula a janela do lobby)."""
    img = np.full((size[1], size[0], 3), 30, dtype=np.uint8)  # fundo escuro
    # Adicionar o texto em linhas
    y = 30
    for line in text.split("\n"):
        cv2.putText(img, line, (20, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
        y += 25
    return img


# ============================================================
# 1. Players remaining: "Players: 145"
# ============================================================
img1 = _make_lobby_image("SwC Poker\nHourly Freeroll\nPlayers: 145")
info1 = parse_lobby(img1, title="SwC Poker")
assert info1.players_remaining == 145, f"esperado 145, obtido {info1.players_remaining}"
assert info1.tournament_name == "SwC Poker"


# ============================================================
# 2. Players remaining: "145 players remaining"
# ============================================================
img2 = _make_lobby_image("Tournament\n145 players remaining")
info2 = parse_lobby(img2)
assert info2.players_remaining == 145, f"esperado 145, obtido {info2.players_remaining}"


# ============================================================
# 3. Players remaining: "145 / 200 players" (tambem extrai total)
# ============================================================
img3 = _make_lobby_image("NLH Tournament\n145 / 200 players")
info3 = parse_lobby(img3)
assert info3.players_remaining == 145, f"esperado 145, obtido {info3.players_remaining}"
assert info3.total_players == 200, f"esperado total 200, obtido {info3.total_players}"


# ============================================================
# 4. Players remaining: "Restantes: 32" (portugues)
# ============================================================
img4 = _make_lobby_image("Torneio\nRestantes: 32")
info4 = parse_lobby(img4)
assert info4.players_remaining == 32, f"esperado 32, obtido {info4.players_remaining}"


# ============================================================
# 5. Estrutura de premios: "1st: 5000 / 2nd: 3000 / 3rd: 1500"
# ============================================================
img5 = _make_lobby_image("Premios\n1st: 5000\n2nd: 3000\n3rd: 1500")
info5 = parse_lobby(img5)
assert info5.prize_payouts == [5000.0, 3000.0, 1500.0], \
    f"esperado [5000, 3000, 1500], obtido {info5.prize_payouts}"


# ============================================================
# 6. Estrutura de premios com virgula/ponto: "1st: 5,000"
# ============================================================
img6 = _make_lobby_image("Premios\n1st: 5,000\n2nd: 3,000\n3rd: 1,500")
info6 = parse_lobby(img6)
assert info6.prize_payouts == [5000.0, 3000.0, 1500.0], \
    f"esperado [5000, 3000, 1500], obtido {info6.prize_payouts}"


# ============================================================
# 7. Combinado: players + premios
# ============================================================
img7 = _make_lobby_image(
    "Hourly Freeroll\n"
    "Players: 32\n"
    "Prizes:\n"
    "1st: 5000\n"
    "2nd: 3000\n"
    "3rd: 1500"
)
info7 = parse_lobby(img7)
assert info7.players_remaining == 32
assert info7.prize_payouts == [5000.0, 3000.0, 1500.0]


# ============================================================
# 8. Sem informacao: retorna None/vazio (nao quebra)
# ============================================================
img8 = _make_lobby_image("SwC Poker\nBem-vindo")
info8 = parse_lobby(img8)
assert info8.players_remaining is None
assert info8.prize_payouts == []


# ============================================================
# 9. find_lobby_window: identifica o lobby entre varias janelas
# ============================================================
windows = [
    {"title": "Hourly Freeroll - NLH [10 Chips] - Level: 40/80 ante 16", "hwnd": 1},
    {"title": "SwC Poker - Logged in as jeffpk", "hwnd": 2},
    {"title": "Hourly Freeroll - NLH [10 Chips] - Level: 30/60 ante 12", "hwnd": 3},
]
lobby = find_lobby_window(windows, room_name="SwC Poker - Logged in")
assert lobby is not None, "lobby deveria ser encontrado"
assert lobby["hwnd"] == 2, f"esperado hwnd=2, obtido {lobby}"
assert lobby["title"] == "SwC Poker - Logged in as jeffpk"


# Lobby nao encontrado
lobby_missing = find_lobby_window(windows, room_name="PokerStars")
assert lobby_missing is None


# ============================================================
# 10. Lobby encontrado mesmo com nome parcial do room_name
# ============================================================
lobby_partial = find_lobby_window(windows, room_name="SwC Poker")
assert lobby_partial is not None
assert lobby_partial["hwnd"] == 2


print("OK: lobby reader extrai players_remaining e prize_payouts (textos em PT e EN).")
