"""
poker_table_recognizer.py
Reconhecimento visual da mesa (CV).

Nao ha numero escondido aqui: ROIs, limiares, cores e pastas de templates vem das especificacoes de
config/detectors.py (guardadas em RoomConfig). Tres jeitos de ler, qualquer um serve a qualquer elemento:

    TableRecognizer.read / read_glyphs   Glyphs      texto por template matching
    TableRecognizer.probe_pixels         Pixels      uma cor em pontos fixos
    TableRecognizer.color_share          ColorShare  fracao de um ROI com uma cor

process_table(): presenca por assento -> stack / aposta / nome so dos assentos ocupados -> pot,
small pot, numero da mao -> dealer -> board -> posicoes (BTN / SB / BB).
"""
import numpy as np
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple, Union
import cv2

from config.detectors import ColorShare, Glyphs, Pixels
from config.pixel_detector import detect_pixels_in_window
from config.room_config import RoomConfig
from config.templates import discover_templates

from core.blinds import assign_blinds, parse_blinds
from core.allin_detector import is_all_in
from core.debug_image import create_debug_image
from core.fold_detector import detect_player_state
from core.imageio import read_image
from core.models import Card, Player, TableInfo


VALID_RANKS = set("23456789TJQKA")
VALID_SUITS = set("SHDC")


def _drop_thousands_dots(text: str) -> str:
    """
    O OCR le a virgula de milhar como '.': '6.153' deve virar '6153'. Um '.' so e decimal quando
    vem no fim com 1 ou 2 digitos ('1.60', '12.92') ou quando a parte inteira e 0 ('0.125').
    Assume no maximo 2 casas decimais fora desse caso (a SwC mostra centavos, nunca 3 casas).
    """
    parts = text.split(".")
    if len(parts) < 2 or parts[0].strip("0") == "":
        return text
    groups = parts[1:]
    if all(len(g) == 3 for g in groups):                                   # 6.153 | 1.234.567
        return "".join(parts)
    if len(groups) >= 2 and all(len(g) == 3 for g in groups[:-1]) and len(groups[-1]) in (1, 2):
        return "".join(parts[:-1]) + "." + parts[-1]                       # 1.234.56 -> 1234.56
    return text


class CharacterRecognizer:
    def __init__(self, template_path):
        self.base_path = Path(template_path)
        # Caches: os templates vivem no disco, mas so precisam ser lidos uma vez.
        self._templates: Dict[str, Dict[str, List[np.ndarray]]] = {}
        self._roi_cache: Dict[tuple, tuple] = {}

    # ---- Templates ----

    def templates_for(self, folder: str) -> Dict[str, List[np.ndarray]]:
        """{caractere: [imagens em cinza]} da subpasta. Le do disco so na primeira vez."""
        if folder not in self._templates:
            self._templates[folder] = self._read_templates(folder)
        return self._templates[folder]

    def _read_templates(self, folder: str) -> Dict[str, List[np.ndarray]]:
        """Le a pasta; o caractere de cada template vem do nome do arquivo (ver config/templates.py)."""
        print(f"Carregando templates: {folder}\n")
        template_dir = self.base_path / folder
        if not template_dir.exists():
            raise ValueError(f"Diretório de templates não encontrado: {template_dir}")

        templates: Dict[str, List[np.ndarray]] = {}
        for char, paths in discover_templates(template_dir).items():
            loaded = [t for t in map(self._load_template, paths) if t is not None]
            if loaded:
                templates[char] = loaded
        return templates

    def _load_template(self, template_path: Path) -> Optional[np.ndarray]:
        template = read_image(template_path, cv2.IMREAD_GRAYSCALE)
        if template is None:
            print(f"Erro ao carregar template: {template_path}")
            return None
        return template

    # ---- Cache por ROI ----

    def recognize_cached(self, key, roi: np.ndarray, produce: Callable[[np.ndarray], object]):
        """
        produce(roi), reaproveitando o resultado quando os pixels do ROI sao identicos aos do frame
        anterior. O OCR por template e deterministico: mesmos pixels => mesmo resultado. Numa mesa
        parada (a maioria dos frames), quase nenhum ROI muda.

        A chave deve identificar a ESPECIFICACAO pelo valor (os specs sao dataclasses imutaveis), nunca
        por id(): o Python reaproveita o id de objetos descartados, e uma especificacao temporaria
        (replace(config.stack, threshold=...)) herdaria o resultado em cache de outra.
        """
        signature = (roi.shape, roi.tobytes())
        hit = self._roi_cache.get(key)
        if hit is not None and hit[0] == signature:
            return hit[1]
        result = produce(roi)
        self._roi_cache[key] = (signature, result)
        return result

    # ---- Leitura ----

    def glyphs(self, roi: np.ndarray, spec: Glyphs) -> List[Tuple[int, str]]:
        """Template matching no ROI: [(x, caractere)] ordenado por x, sem sobreposicao."""
        img_gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        all_matches = []

        for char, template_list in self.templates_for(spec.templates).items():
            for template in template_list:
                w, h = template.shape[::-1]

                res = cv2.matchTemplate(img_gray, template, cv2.TM_CCOEFF_NORMED)

                locations = np.where(res >= spec.threshold)

                for pt in zip(*locations[::-1]):
                    score = res[pt[1], pt[0]]
                    match_info = {
                        'char': char,
                        'point': pt,
                        'score': score,
                        'width': w,
                        'height': h
                    }

                    all_matches.append(match_info)

        all_matches.sort(key=lambda x: x['score'], reverse=True)
        final_characters = []

        for match in all_matches:
            if not self._is_overlapping_with_matches(match, final_characters, spec.max_overlap):
                final_characters.append(match)

        # Ordem de leitura: os ROIs da mesa sao de UMA linha, entao so o x importa. (Um ROI de duas
        # linhas precisaria agrupar por y antes; nenhum dos atuais tem.)
        final_characters.sort(key=lambda x: x['point'][0])
        return [(int(c['point'][0]), c['char']) for c in final_characters]

    def text(self, roi: np.ndarray, spec: Glyphs) -> str:
        return "".join(char for _, char in self.glyphs(roi, spec))

    def number(self, roi: np.ndarray, spec: Glyphs) -> float:
        return self.convert_to_float(self.text(roi, spec))

    def convert_to_float(self, text: str) -> float:
        """Converte um texto reconhecido em float, tolerando "", lixo de OCR, virgula decimal
        e separador de milhar lido como '.'. Nunca levanta excecao."""
        num_str = (text or "").strip().replace(',', '.')
        num_str = num_str.replace('..', '.').rstrip('.')
        num_str = _drop_thousands_dots(num_str)
        try:
            return float(num_str) if num_str.replace('.', '', 1).isdigit() else 0.0
        except ValueError:
            return 0.0

    def _is_overlapping_with_matches(self, new_match: dict, existing_matches: list, max_overlap: float) -> bool:
        new_x, new_y = new_match['point']
        new_w, new_h = new_match['width'], new_match['height']

        new_rect = {
            'left': new_x,
            'right': new_x + new_w,
            'top': new_y,
            'bottom': new_y + new_h
        }

        for existing in existing_matches:
            ex_x, ex_y = existing['point']
            ex_w, ex_h = existing['width'], existing['height']

            exist_rect = {
                'left': ex_x,
                'right': ex_x + ex_w,
                'top': ex_y,
                'bottom': ex_y + ex_h
            }

            if not (new_rect['right'] < exist_rect['left'] or
                    new_rect['left'] > exist_rect['right'] or
                    new_rect['bottom'] < exist_rect['top'] or
                    new_rect['top'] > exist_rect['bottom']):

                overlap_width = min(new_rect['right'], exist_rect['right']) - max(new_rect['left'], exist_rect['left'])
                overlap_height = min(new_rect['bottom'], exist_rect['bottom']) - max(new_rect['top'], exist_rect['top'])
                overlap_area = overlap_width * overlap_height

                min_area = min(new_w * new_h, ex_w * ex_h)
                if overlap_area > max_overlap * min_area:
                    return True

        return False


class TableRecognizer:
    def __init__(self, config: RoomConfig):
        self.config = config
        self.char_recognizer = CharacterRecognizer(config.template_path)
        self._size_warned = False

    # ---- Geometria ----

    def _check_size(self, image: np.ndarray) -> None:
        """Os ROIs sao pixel-exatos: com outro tamanho de captura os valores saem errados, em silencio."""
        expected = self.config.expected_size
        if not expected or self._size_warned:
            return
        height, width = image.shape[:2]
        if (width, height) != tuple(expected):
            self._size_warned = True
            print(f"AVISO: captura de {width}x{height}, mas os ROIs de {self.config.room_name} foram "
                  f"calibrados para {expected[0]}x{expected[1]}. Os valores lidos tendem a sair errados.")

    @staticmethod
    def _crop(image: np.ndarray, roi) -> np.ndarray:
        x, y, w, h = roi
        return image[y:y + h, x:x + w]

    # ---- Os tres jeitos de ler ----

    def read(self, image: np.ndarray, spec: Glyphs, index: int = 0) -> Union[str, float]:
        """Le o ROI `index` de um Glyphs: texto, ou float se spec.numeric."""
        reader = self.char_recognizer.number if spec.numeric else self.char_recognizer.text
        return self.char_recognizer.recognize_cached(
            ("read", spec, index), self._crop(image, spec.rois[index]), lambda roi: reader(roi, spec))

    def read_glyphs(self, image: np.ndarray, spec: Glyphs, index: int = 0) -> List[Tuple[int, str]]:
        """[(x absoluto, caractere)] do ROI `index` de um Glyphs (para quem precisa da posicao de cada glifo)."""
        x = spec.rois[index][0]
        glyphs = self.char_recognizer.recognize_cached(
            ("glyphs", spec, index), self._crop(image, spec.rois[index]), lambda roi: self.char_recognizer.glyphs(roi, spec))
        return [(x + gx, char) for gx, char in glyphs]

    def probe_pixels(self, image: np.ndarray, spec: Pixels) -> int:
        """Primeiro ponto (na ordem de spec.points) em que a cor casa, ou -1."""
        if image is None or image.ndim < 3:
            return -1
        detections = detect_pixels_in_window(
            image,
            spec.points,
            tuple(reversed(spec.color_rgb)),             # a imagem e BGR, a especificacao e RGB
            threshold=spec.tolerance - 1,                # detect_pixels_in_window usa <=; aqui "menor que" (canais inteiros)
            window_size=(spec.window, spec.window),
            min_matching_ratio=spec.min_ratio,
        )
        return next((index for index, found in detections.items() if found), -1)

    def color_share(self, image: np.ndarray, spec: ColorShare) -> List[float]:
        """Fracao de cada ROI com a cor da especificacao (matiz na faixa, saturacao e brilho minimos)."""
        low, high = spec.hue
        shares = []
        for roi in spec.rois:
            hsv = cv2.cvtColor(self._crop(image, roi), cv2.COLOR_BGR2HSV)
            h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
            shares.append(float(((h >= low) & (h <= high) & (s >= spec.min_saturation) & (v >= spec.min_value)).mean()))
        return shares

    # ---- Jogadores ----

    def _detect_players(self, image: np.ndarray) -> List[Player]:
        """
        Um Player por assento, com is_present pela cor (config.presence) e
        is_active pela deteccao visual de FOLD (core/fold_detector.py).

        Deteccao de fold/sit_out:
          - 'active'  : tem cartas (std alto na regiao das cartas) -> is_active=True
          - 'folded'  : sem cartas, sem texto de sit out -> is_active=False
          - 'sit_out' : sem cartas + texto "FAZENDO SIT OUT" -> is_present=False (ausente)

        Para o heroi (assento 0), a deteccao NAO e aplicada — o motor sabe o estado
        do heroi pelas proprias acoes (street_actions detecta FOLD pela mudanca de
        is_active entre capturas).
        """
        spec = self.config.presence
        name_rois = self.config.name.rois
        players = []
        for seat, share in enumerate(self.color_share(image, spec)):
            present = share >= spec.min_fraction
            is_active = present
            # Deteccao visual de fold/sit_out (apenas para adversarios; o heroi e
            # controlado pelo motor). O assento 0 e o heroi por convencao SwC.
            if present and seat != 0:
                state = detect_player_state(image, name_rois[seat], is_present=True)
                if state in ('folded', 'sit_out'):
                    # Sem cartas: folded ou sit_out. Por enquanto, ambos viram
                    # is_active=False (is_present continua True). A distincao
                    # entre folded (voltara na proxima mao) e sit_out (ausente
                    # ate voltar manualmente) sera refinada quando a deteccao do
                    # texto "FAZENDO SIT OUT" for mais confiavel.
                    is_active = False
                # 'active' e 'unknown' mantem o default (is_active = present)
            players.append(Player(
                name='',
                seat=seat,
                stack=0.0,
                current_bet=0.0,
                is_present=present,
                is_active=is_active,
            ))
        return players

    # ---- Board ----

    def _parse_board(self, ranks: List[Tuple[int, str]], suits: List[Tuple[int, str]]) -> List[Card]:
        """
        Pareia rank e naipe pela CARTA em que cada glifo cai (fatias de board.pitch px a partir de
        board.left). Parear pela ordem de leitura desalinhava tudo quando um glifo nao era lido
        (um 10 sem template fazia 5s Th Kd virar 5s Kh). Aqui, glifo faltando derruba so aquela carta.
        """
        left, pitch = self.config.board.left, self.config.board.pitch
        rank_at: Dict[int, str] = {}
        suit_at: Dict[int, str] = {}
        for gx, char in ranks:
            rank_at.setdefault((gx - left) // pitch, char.upper())
        for gx, char in suits:
            suit_at.setdefault((gx - left) // pitch, char.upper())

        cards: List[Card] = []
        for slot in sorted(rank_at.keys() & suit_at.keys()):
            rank, suit = rank_at[slot], suit_at[slot]
            if 0 <= slot < 5 and rank in VALID_RANKS and suit in VALID_SUITS:
                cards.append(Card(rank=rank, suit=suit))
        return cards

    # ---- Cartas do heroi ----

    def _parse_hero_cards(self, image: np.ndarray, config) -> List[Card]:
        """
        Le as 2 cartas face-up do heroi (assento 0). Cada carta tem um ROI de rank e um
        ROI de naipe, calibrados pelo usuario. Os templates sao os mesmos do board
        (ranks e suits). Devolve no maximo 2 cartas; se um glifo falha, aquela carta
        fica de fora (igual ao _parse_board).
        """
        cards: List[Card] = []
        # Cada carta: (rank_spec, suit_spec)
        for rank_spec, suit_spec in (
            (config.hero_card1_rank, config.hero_card1_suit),
            (config.hero_card2_rank, config.hero_card2_suit),
        ):
            if rank_spec is None or suit_spec is None:
                continue
            rank_glyphs = self.read_glyphs(image, rank_spec)
            suit_glyphs = self.read_glyphs(image, suit_spec)
            # read_glyphs devolve [(x_absoluto, char)]; pegamos o primeiro (so ha 1 ROI).
            rank = rank_glyphs[0][1].upper() if rank_glyphs else ""
            suit = suit_glyphs[0][1].upper() if suit_glyphs else ""
            if rank in VALID_RANKS and suit in VALID_SUITS:
                cards.append(Card(rank=rank, suit=suit))
        return cards

    # ---- Pipeline principal ----

    def process_table(
        self,
        image: np.ndarray,
        snapshot_path: Optional[str] = None,
        title: Optional[str] = None,
    ) -> TableInfo:
        """
        Processa a imagem da mesa e extrai todas as informacoes.

        Args:
            image: screenshot da mesa como numpy array (BGR).
            snapshot_path: caminho do PNG que originou esta leitura (opcional).
            title: titulo da janela; dele saem os valores das blinds (ex.: 'Level 40/80 ante 16').

        Returns:
            TableInfo (core.models) com tudo que foi reconhecido.
        """
        config = self.config
        self._check_size(image)

        # Jogadores: so os assentos ocupados passam por OCR (assento vazio so da lixo e custa tempo).
        players = self._detect_players(image)
        for player in players:
            if player.is_present:
                player.stack = self.read(image, config.stack, player.seat)
                player.current_bet = self.read(image, config.bet, player.seat)
                player.name = self.read(image, config.name, player.seat)
                # All-in: stack ~= 0 + aposta > 0 = apostou tudo.
                # (Regra do usuario: sem dinheiro e com aposta na mesa = all-in.)
                player.is_all_in = is_all_in(player.stack, player.current_bet,
                                              is_present=player.is_present)

        # Mesa
        pot = self.read(image, config.pot)
        small_pot = self.read(image, config.small_pot)
        hand_id = self.read(image, config.hand)
        dealer_position = self.probe_pixels(image, config.dealer)
        community_cards = self._parse_board(self.read_glyphs(image, config.rank), self.read_glyphs(image, config.suit))

        # Cartas do heroi (assento 0): le rank + naipe de cada carta, se a config tiver os ROIs.
        # Os templates sao os mesmos do board (ranks e suits). So le se o hero estiver presente.
        hero_player = next((p for p in players if p.seat == 0 and p.is_present), None)
        if hero_player is not None:
            hero_cards = self._parse_hero_cards(image, config)
            if hero_cards:
                hero_player.hole_cards = hero_cards

        # Posicoes (BTN/SB/BB) pela ordem de jogo a partir do dealer; valores das blinds pelo titulo.
        bb_positions = assign_blinds(players, dealer_position, len(config.presence.rois), config.seat_step)
        sb_amount, bb_amount, ante = parse_blinds(title)

        if config.debug_mode:
            create_debug_image(image, config, dealer_position, players, community_cards)

        return TableInfo(
            hand=hand_id,
            pot=pot,
            small_pot=small_pot,
            dealer_position=dealer_position,
            community_cards=community_cards,
            players=players,
            bb_positions=bb_positions,
            sb_amount=sb_amount,
            bb_amount=bb_amount,
            ante=ante,
            snapshot_path=snapshot_path,
        )


class TableAnalyzer:
    """Facade usado pelo PokerRoom (rooms/poker_room.py)."""

    def __init__(self, config: RoomConfig):
        self.table_config = config
        self.table_recognizer = TableRecognizer(config)

    def analyze_table(
        self,
        snapshot: Optional[np.ndarray] = None,
        snapshot_path: Optional[str] = None,
        title: Optional[str] = None,
    ) -> TableInfo:
        """
        Retorna o TableInfo produzido pelo recognizer (sem re-conversao --
        o processo inteiro vive no process_table do TableRecognizer).

        Sem imagem, usa a de exemplo da config (e o titulo de exemplo, se nenhum for passado).
        """
        if snapshot is None:
            snapshot = read_image(self.table_config.sample_image_path)
            if snapshot is None:
                raise ValueError("No snapshot provided and couldn't load sample image")
            if title is None:
                title = self.table_config.sample_title

        return self.table_recognizer.process_table(snapshot, snapshot_path=snapshot_path, title=title)
