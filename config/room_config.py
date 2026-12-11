# config/room_config.py
"""
Configuracao de salas: UM lugar com tudo o que a leitura da mesa precisa saber.

    get_swc_poker_config_v3()     monta a config da SwC (layout v3: janela de 827x601 COM barra de titulo)
    load_room_config(nome)        devolve a config pelo nome da janela (SUPPORTED_ROOMS, no fim deste arquivo)

Cada campo de RoomConfig e uma especificacao de config/detectors.py e diz ONDE olhar (ROIs / pontos) e
COMO decidir (template matching, cor em pixels, fracao de cor, limiares). O reconhecedor nao tem
numero escondido: se quiser mudar um limiar, a cor do dealer ou a pasta de templates, e aqui.

Os ROIs sao pixel-exatos para essa geometria (o reconhecedor avisa se a captura tiver outro tamanho).
Proveniencia dos numeros que nao vieram da calibracao original:

  medido   = conferido em imagens reais da geometria v3 (as duas fixtures de tests/fixtures e quadros
             da gravacao de uma sessao de torneio);
  derivado = calculado a partir de ROIs vizinhos ou do espelhamento da mesa. NAO conferido com uma
             imagem real: ative debug_mode e olhe data/debug_table_recognition.png.
"""
from dataclasses import dataclass
from typing import ClassVar, Optional, Tuple

from config.detectors import Board, ColorShare, Glyphs, Pixels
from paths import ROOT


@dataclass
class RoomConfig:
    debug_mode: ClassVar[bool] = False
    room_id: str
    room_name: str

    # ---- O que ler: cada campo diz ONDE olhar e COMO decidir (ver config/detectors.py) ----
    stack: Glyphs
    bet: Glyphs
    name: Glyphs
    pot: Glyphs
    small_pot: Glyphs
    hand: Glyphs
    rank: Glyphs
    suit: Glyphs
    board: Board
    presence: ColorShare
    dealer: Pixels

    # ---- Geometria e arquivos ----
    template_path: str                                   # pasta com as subpastas de templates dos Glyphs
    # Sentido do jogo em indices de assento. Na SwC os assentos sao numerados no sentido
    # anti-horario da tela (0 = heroi, embaixo) e a acao anda no sentido horario: -1.
    seat_step: int = -1
    expected_size: Optional[Tuple[int, int]] = None      # (largura, altura) da captura para a qual os ROIs foram calibrados
    sample_image_path: Optional[str] = None
    # Titulo da janela da imagem de exemplo (de onde saem as blinds). Ao trocar a imagem, troque o titulo.
    sample_title: Optional[str] = None

    # ---- Deteccao visual de "vez do heroi": pixels na borda das barras de acao (call/fold/raise).
    # Quando QUALQUER um dos pontos casa com a cor calibrada, o hero tem acao disponivel.
    # Opcional: se None, o motor deriva is_turn da ordem de acao (heuristica menos confiavel).
    hero_turn: Optional[Pixels] = None

    # ---- Cartas do heroi (face-up no assento 0). 4 ROIs separados (rank e naipe de cada carta),
    # mesmos templates do board (ranks e suits). O recognizer popula Player.hole_cards do seat 0.
    hero_card1_rank: Optional[Glyphs] = None
    hero_card1_suit: Optional[Glyphs] = None
    hero_card2_rank: Optional[Glyphs] = None
    hero_card2_suit: Optional[Glyphs] = None


def get_swc_poker_config_v3() -> RoomConfig:
    templates = ROOT / "imgs" / "models" / "swc" / "v3"

    # Os 9 assentos: o indice e o numero do assento (0 = heroi, embaixo; depois no sentido anti-horario).
    stack_rois = ((360, 520, 108, 15), (547, 459, 108, 15), (692, 379, 108, 15), (688, 230, 108, 15),
                  (547, 149, 108, 15), (182, 149, 108, 15), (39, 222, 108, 15), (15, 366, 108, 15),
                  (175, 459, 108, 15))

    # Apostas: ROIs de 80 px de largura centrados no texto da aposta (o texto e centrado sob as
    # fichas e cresce para os dois lados). Centro do texto em cada assento:
    #   0 (469,411)  2 (652,324)  3 (639,243)  4 (522,187)  5 (321,189)  6 (193,248)  8 (286,356)  -> MEDIDO
    #   1 e 7 -> DERIVADOS (nenhuma imagem tem aposta ali). A derivacao "v2 + deslocamento" errou 19 px
    #   no assento 8 (estimado em y=375, medido em 356), entao 1 e 7 tem ROI alto (40 px) para tolerar
    #   uma estimativa ruim. Centros estimados: 1 (548,366), 7 (186,324).
    # Medidos: 21 px de altura (o texto tem ~10); isso deixa de fora o icone de fichas, que fica logo acima.
    # bet_0 e mais estreito (64 px): o canto esquerdo do ROI largo pegava o topo do avatar do heroi.
    bet_rois = ((437, 401, 64, 21), (508, 346, 80, 40), (612, 314, 80, 21), (599, 233, 80, 21),
                (482, 177, 80, 21), (281, 179, 80, 21), (153, 238, 80, 21), (146, 304, 80, 40),
                (246, 346, 80, 21))

    # name = stack + (2, -23, -5, 0) em todos os assentos medidos; 1 e 7 seguem a mesma relacao.
    name_rois = ((362, 497, 103, 15), (549, 436, 103, 15), (694, 356, 103, 15), (690, 207, 103, 15),
                 (549, 126, 103, 15), (184, 126, 103, 15), (41, 199, 103, 15), (17, 343, 103, 15),
                 (176, 436, 103, 15))

    return RoomConfig(
        room_id="swc_poker",
        room_name="SwC Poker",
        template_path=str(templates),
        sample_image_path=str(templates / "table_example.png"),
        sample_title="Hourly Freeroll - NLH [10 Chips]  -  Level 30/60 ante 12;  Next Level 40/80 ante 16",
        expected_size=(827, 601),
        seat_step=-1,

        # ---- Texto por template matching (cada um com a sua pasta de templates em template_path) ----
        stack=Glyphs(stack_rois, "stack", numeric=True),
        bet=Glyphs(bet_rois, "bet", numeric=True),
        name=Glyphs(name_rois, "names"),
        pot=Glyphs(((362, 188, 102, 13),), "pot", numeric=True),
        # small pot: o texto desce conforme a pilha de fichas (topo em y=343 com "56", y=349 com "252",
        # fonte de 12 px de altura); o ROI cobre as linhas 340..363.
        small_pot=Glyphs(((362, 340, 102, 24),), "smallpot", numeric=True),
        hand=Glyphs(((733, 62, 91, 11),), "hand"),
        # Board (medido numa mao real): cartas 60x84 com o canto em (251+67k, 227); rank 11x23 em
        # (258+67k, 232); naipe 11x13 em (258+67k, 257). Os ROIs antigos eram os do v2 e terminavam
        # onde o glifo comeca, entao o board nunca era lido.
        rank=Glyphs(((254, 230, 287, 26),), "ranks"),
        suit=Glyphs(((254, 255, 287, 17),), "suits"),
        board=Board(left=251, pitch=67),

        # ---- Assento ocupado: todo jogador sentado mostra o stack (ou um rotulo: ALL IN, FAZENDO SIT OUT...)
        # em amarelo/dourado, e assento vazio nao tem amarelo. Medido em 3 imagens sem perda (27 assentos,
        # torneio e cash) e em 41 quadros reais de uma sessao (369 assentos, tema azul, alguns escurecidos):
        # vazios <= 0.005 e ocupados >= 0.048 da area do ROI do stack. O limiar fica no meio, com folga.
        # Brilho minimo 45 e nao 80: o texto dourado de quem esta em sit out e fosco e, com a mesa
        # escurecida, cai abaixo de 80. Com 80, 8% dos assentos ocupados eram dados como vazios.
        presence=ColorShare(stack_rois, hue=(12, 35), min_saturation=100, min_value=45, min_fraction=0.02),

        # ---- Botao do dealer: um pixel preto do contorno do botao, por assento. Compara a cor de cada
        # canal (tolerancia 30, estrito). Assento 1: derivado do v2 (517, 385) + o mesmo deslocamento
        # (+1, +31) dos assentos 2, 3, 6, 7, 8. ----
        dealer=Pixels(
            points={0: (380, 392), 1: (518, 416), 2: (672, 366), 3: (667, 221), 4: (615, 181),
                    5: (210, 181), 6: (156, 221), 7: (137, 367), 8: (307, 367)},
            color_rgb=(0, 0, 0),
            tolerance=30,
        ),

        # ---- Vez do heroi: 3 pixels na borda inferior (y=590) das barras de acao. Calibrado
        # pelo usuario: se QUALQUER dos 3 tiver RGB (75, 75, 75), e a vez do heroi agir.
        hero_turn=Pixels(
            points={0: (551, 590), 1: (412, 590), 2: (691, 590)},
            color_rgb=(75, 75, 75),
            tolerance=30,
        ),

        # ---- Cartas do heroi (face-up no assento 0). Coordenadas calibradas pelo usuario:
        #   card1 hero: 375,437,18,24 (rank); nipe1 hero: 375,463,18,22 (naipe)
        #   card2 hero: 399,435,18,24 (rank); nipe2 hero: 399,461,18,22 (naipe)
        # Os templates sao os mesmos do board (ranks e suits), em imgs/models/swc/v3/.
        hero_card1_rank=Glyphs(((375, 437, 18, 24),), "ranks"),
        hero_card1_suit=Glyphs(((375, 463, 18, 22),), "suits"),
        hero_card2_rank=Glyphs(((399, 435, 18, 24),), "ranks"),
        hero_card2_suit=Glyphs(((399, 461, 18, 22),), "suits"),
    )


# Salas suportadas: trecho do nome da janela -> funcao que monta a config.
SUPPORTED_ROOMS = {
    "SwC Poker": get_swc_poker_config_v3,
}


def load_room_config(room_name: str) -> RoomConfig:
    """Config da sala pelo nome da janela. Sala desconhecida levanta ValueError (antes caia em silencio na SwC)."""
    for key, make_config in SUPPORTED_ROOMS.items():
        if key in room_name:
            return make_config()
    raise ValueError(f"Sala nao suportada: {room_name!r}. Suportadas: {', '.join(SUPPORTED_ROOMS)}.")
