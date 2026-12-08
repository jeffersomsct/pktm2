"""
Os tres jeitos de detectar (Glyphs, Pixels, ColorShare) sao especificacoes genericas guardadas na
config: nenhum e exclusivo de um elemento, e nenhum limiar fica escondido no reconhecedor.

Rodar da raiz do projeto:   python tests/test_detectors.py
"""
from dataclasses import replace

import cv2
import numpy as np

from _common import FLOP, ROOT, TITLES, TORNEIO, analyze, load_fixture  # noqa: F401
from config.detectors import ColorShare, Pixels
from config.room_config import get_swc_poker_config_v3, load_room_config
from poker_table_recognizer import TableAnalyzer, TableRecognizer

config = get_swc_poker_config_v3()
recognizer = TableRecognizer(config)
EVERYTHING = np.zeros((50, 50, 3), np.uint8)                  # imagem BGR


def blank():
    return EVERYTHING.copy()


# ---------- Pixels: serve para qualquer marca de cor fixa, nao so para o dealer ----------
image = blank()
image[10, 10] = (30, 20, 10)                                  # BGR; em RGB e (10, 20, 30)
assert recognizer.probe_pixels(image, Pixels({7: (10, 10)}, color_rgb=(10, 20, 30), tolerance=1)) == 7
assert recognizer.probe_pixels(image, Pixels({7: (10, 10)}, color_rgb=(30, 20, 10), tolerance=1)) == -1   # a ordem dos canais importa

# a diferenca e ESTRITA: com tolerancia 30, 29 casa e 30 nao (igual ao codigo antigo do dealer: "< 30")
for diff, expected in ((29, 0), (30, -1)):
    image = blank()
    image[5, 5] = (0, 0, diff)
    assert recognizer.probe_pixels(image, Pixels({0: (5, 5)}, color_rgb=(0, 0, 0), tolerance=30)) == expected, diff

# janela e fracao minima: 5 de 9 pixels casando
image = blank()
image[19:22, 19:22] = (255, 255, 255)
image[19:22, 19] = 0                                          # 3 pixels da janela deixam de casar...
image[19, 20] = 0                                             # ...e mais 1
spec = Pixels({3: (20, 20)}, color_rgb=(255, 255, 255), tolerance=10, window=3, min_ratio=0.5)
assert recognizer.probe_pixels(image, spec) == 3
assert recognizer.probe_pixels(image, replace(spec, min_ratio=0.6)) == -1

# varios pontos: vale o primeiro da ordem; ponto fora da imagem nao levanta excecao
image = blank()
image[5, 5] = image[8, 8] = (255, 255, 255)
assert recognizer.probe_pixels(image, Pixels({4: (8, 8), 9: (5, 5)}, (255, 255, 255), 10)) == 4
assert recognizer.probe_pixels(image, Pixels({1: (900, 900), 2: (8, 8)}, (255, 255, 255), 10)) == 2
assert recognizer.probe_pixels(None, Pixels({1: (1, 1)}, (0, 0, 0), 10)) == -1

# ---------- ColorShare: fracao de uma cor num ROI (aqui, amarelo na metade esquerda) ----------
image = blank()
image[:, :25] = (0, 255, 255)                                 # amarelo (matiz 30 no OpenCV)
image[:, 25:] = (0, 255, 0)                                   # verde (matiz 60)
yellow = ColorShare(rois=((0, 0, 50, 50), (25, 0, 25, 50)), hue=(12, 35), min_saturation=100, min_value=45, min_fraction=0.02)
assert recognizer.color_share(image, yellow) == [0.5, 0.0]
assert recognizer.color_share(image, replace(yellow, hue=(50, 70))) == [0.5, 1.0]     # a mesma funcao, outra cor
assert recognizer.color_share(image, replace(yellow, min_value=256)) == [0.0, 0.0]    # brilho minimo

# ---------- Glyphs: limiar e tipo vem da especificacao ----------
torneio = load_fixture(TORNEIO)
assert recognizer.read(torneio, config.stack, 4) == 1862.0                            # numeric=True -> float
# numeric=False devolve o texto BRUTO do OCR: a virgula de milhar de "1,862" chega como ponto.
# E convert_to_float (numeric=True) que a transforma em 1862.
assert recognizer.read(torneio, replace(config.stack, numeric=False), 4) == "1.862"
assert recognizer.read(torneio, replace(config.stack, threshold=1.01), 4) == 0.0     # nada passa de um limiar impossivel

# O cache por ROI identifica a especificacao pelo VALOR, nao por id(): o Python reaproveita o id de objetos
# descartados, e uma especificacao temporaria herdaria o resultado em cache de outra (leitura errada, em silencio).
for _ in range(30):
    assert recognizer.read(torneio, replace(config.stack, numeric=False), 4) == "1.862"
    assert recognizer.read(torneio, replace(config.stack, threshold=1.01), 4) == 0.0
    assert recognizer.read(torneio, config.stack, 4) == 1862.0
    assert recognizer.read(torneio, replace(config.stack, threshold=1.02), 4) == 0.0

# Determinístico: duas especificacoes IGUAIS no valor, mas objetos distintos, ocupam UMA entrada do cache
# (a chave e o valor). Com a chave por id() seriam duas.
cache = recognizer.char_recognizer._roi_cache
first, second = replace(config.stack, threshold=0.77), replace(config.stack, threshold=0.77)
assert first is not second and first == second
entries = len(cache)
recognizer.read(torneio, first, 2)
recognizer.read(torneio, second, 2)
assert len(cache) == entries + 1, "o cache esta chaveando por identidade do objeto"

# max_overlap: glifos candidatos que se sobrepoem. Com limiar baixo, a supressao decide quantos sobram.
# Cola o mesmo glifo duas vezes, quase no mesmo lugar: com a supressao padrao fica um; sem ela, varios.
template = recognizer.char_recognizer.templates_for("stack")["4"][0]
glyph_h, glyph_w = template.shape
overlapped = np.full((glyph_h + 4, 60, 3), 20, np.uint8)
for x in (10, 12):
    overlapped[2:2 + glyph_h, x:x + glyph_w] = cv2.cvtColor(template, cv2.COLOR_GRAY2BGR)
loose = replace(config.stack, threshold=0.5)
assert recognizer.char_recognizer.text(overlapped, loose) == "4"
assert len(recognizer.char_recognizer.text(overlapped, replace(loose, max_overlap=1.0))) > 1

# ---------- a config e a UNICA fonte: mudar a especificacao muda o resultado ----------
def read_with(**changes):
    changed = replace(config, **changes)
    with __import__("contextlib").redirect_stdout(__import__("io").StringIO()):
        return TableAnalyzer(changed).analyze_table(torneio, title=TITLES[TORNEIO])

base = read_with()
assert [p.seat for p in base.players if p.is_present] == [0, 2, 3, 4, 5, 6, 8] and base.dealer_position == 7
assert not any(p.is_present for p in read_with(presence=replace(config.presence, min_fraction=1.1)).players)
assert read_with(dealer=replace(config.dealer, color_rgb=(255, 255, 255))).dealer_position == -1
assert read_with(seat_step=1).bb_positions != base.bb_positions                       # o sentido do jogo
assert read_with(stack=replace(config.stack, threshold=1.01)).players[4].stack == 0.0 != base.players[4].stack   # limiar impossivel

# ---------- sanidade da config ----------
width, height = config.expected_size
per_seat = {"stack": config.stack, "bet": config.bet, "name": config.name, "presence": config.presence}
for field, spec in per_seat.items():
    assert len(spec.rois) == 9, field                                                  # um ROI por assento
assert config.presence.rois is config.stack.rois                                      # presenca olha o stack: uma fonte so
for field in ("stack", "bet", "name", "pot", "small_pot", "hand", "rank", "suit"):
    for x, y, w, h in getattr(config, field).rois:
        assert 0 <= x and 0 <= y and x + w <= width and y + h <= height, (field, (x, y, w, h))
assert all(0 <= x < width and 0 <= y < height for x, y in config.dealer.points.values())
assert config.board.left + config.board.pitch * 5 <= width

# ---------- carregamento: um lugar so ----------
assert load_room_config("SwC Poker - Logged in as x").room_id == "swc_poker"
try:
    load_room_config("Outra Sala")
except ValueError as error:
    assert "Outra Sala" in str(error) and "SwC Poker" in str(error)
else:
    raise AssertionError("sala desconhecida deveria levantar ValueError")

print("OK: Glyphs, Pixels e ColorShare genericos; a config e a unica fonte dos limiares; carregamento unico.")
