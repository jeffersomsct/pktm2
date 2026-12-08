"""
config/detectors.py
Os tres jeitos de ler a mesa, cada um como uma ESPECIFICACAO: onde olhar e como decidir. Qualquer
elemento da mesa pode usar qualquer um deles; nenhum e exclusivo de um elemento (o dealer usa Pixels,
mas Pixels serve para qualquer marca de cor fixa).

    Glyphs      texto por template matching: nomes, stacks, apostas, pot, numero da mao, cartas
    Pixels      uma cor em pontos fixos: o botao do dealer
    ColorShare  que fracao de um ROI tem uma cor: assento ocupado = ha amarelo no stack

Tudo o que a leitura precisa saber (ROIs, limiares, cores, pasta de templates) esta nestas
especificacoes, que ficam em RoomConfig. O reconhecedor nao tem numero nenhum escondido.
"""
from dataclasses import dataclass
from typing import Dict, Tuple

Roi = Tuple[int, int, int, int]          # x, y, largura, altura


@dataclass(frozen=True)
class Glyphs:
    """Le texto por template matching dentro de ROIs."""
    rois: Tuple[Roi, ...]                # um por assento (o indice e o numero do assento) ou um so
    templates: str                       # subpasta de template_path com os PNGs dos glifos
    numeric: bool = False                # True: devolve float (stack, aposta, pot); False: texto
    threshold: float = 0.8               # score minimo do matchTemplate (TM_CCOEFF_NORMED)
    max_overlap: float = 0.25            # dois glifos que se sobrepoem mais que isto (fracao da area do menor): fica o de maior score


@dataclass(frozen=True)
class Pixels:
    """Procura uma cor em pontos fixos; devolve o primeiro ponto (na ordem do dicionario) que casar."""
    points: Dict[int, Tuple[int, int]]   # indice -> (x, y) central
    color_rgb: Tuple[int, int, int]
    tolerance: int                       # casa se a diferenca de CADA canal for menor que isto
    window: int = 1                      # lado da janela em volta do ponto (1 = so o pixel)
    min_ratio: float = 1.0               # fracao minima dos pixels da janela que precisa casar


@dataclass(frozen=True)
class ColorShare:
    """Fracao de um ROI que tem uma cor (faixa de matiz, saturacao e brilho minimos no HSV do OpenCV)."""
    rois: Tuple[Roi, ...]
    hue: Tuple[int, int]                 # faixa de matiz, 0-180
    min_saturation: int
    min_value: int
    min_fraction: float                  # fracao minima do ROI com essa cor


@dataclass(frozen=True)
class Board:
    """As cartas do board ocupam fatias de `pitch` px a partir de `left`; rank e naipe sao pareados por fatia."""
    left: int                            # x da borda esquerda da 1a carta
    pitch: int                           # distancia entre as cartas
