"""
Imagem de depuracao (core/debug_image.py). Antes, o bloco que desenhava as cartas do board usava
getattr() num DICIONARIO e nunca desenhava nada; e os marcadores usavam as posicoes do botao do dealer.

Rodar da raiz do projeto:   python tests/test_debug_image.py
"""
import tempfile
from pathlib import Path

import numpy as np

from _common import FLOP, TITLES, analyze, load_fixture
from config.room_config import get_swc_poker_config_v3
from core.debug_image import DEALER, GRAY, GREEN, MAGENTA, ORANGE, create_debug_image, draw_debug_image
from core.imageio import read_image

config = get_swc_poker_config_v3()
image = load_fixture(FLOP)
original = image.copy()
table = analyze(image, TITLES[FLOP])                          # flop 9s 7h Ac, botao no 3, assentos 1, 6 e 7 vazios
debug = draw_debug_image(image, config, table.dealer_position, table.players, table.community_cards)

assert debug.shape == image.shape and np.array_equal(image, original)        # desenha numa copia
pixel = lambda xy: tuple(int(v) for v in debug[xy[1], xy[0]])

# board: faixas de rank e naipe e a divisao em 5 cartas (o bloco antigo nunca desenhava isso)
rank_x, rank_y, _, _ = config.rank.rois[0]
suit_x, suit_y, _, _ = config.suit.rois[0]
assert pixel((rank_x, rank_y)) == ORANGE and pixel((suit_x, suit_y)) == MAGENTA
top = rank_y - 6
for k in range(6):
    assert pixel((config.board.left + config.board.pitch * k, top)) == GRAY, k

# assentos: ocupado em verde, vazio em cinza (presenca = cor do stack)
assert pixel(config.stack.rois[8][:2]) == GREEN
for empty in (1, 6, 7):
    assert pixel(config.stack.rois[empty][:2]) == GRAY, empty

# dealer: o ponto detectado em destaque (seat 3 nesta mesa)
assert table.dealer_position == 3 and pixel(config.dealer.points[3]) == DEALER

# o cabecalho mudou em relacao a imagem original (texto com o board e o dealer)
assert not np.array_equal(debug[5:28, 5:420], original[5:28, 5:420])

# sem cartas e sem dealer: desenha sem erro
empty_debug = draw_debug_image(image, config, -1, table.players, None)
assert empty_debug.shape == image.shape

# create_debug_image grava (aqui numa pasta com acento, nao em data/)
with tempfile.TemporaryDirectory(prefix="depuração_") as tmp:
    destination = Path(tmp) / "sub" / "debug.png"
    create_debug_image(image, config, table.dealer_position, table.players, table.community_cards, destination)
    assert np.array_equal(read_image(destination), debug)

print("OK: debug desenha o board, assentos vazios, dealer e cabecalho a partir da config.")
