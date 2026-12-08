"""Preparo comum dos testes: raiz do projeto no sys.path e atalhos."""
import contextlib
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))                # os caminhos do projeto nao dependem do diretorio atual

from config.room_config import get_swc_poker_config_v3        # noqa: E402
from core.imageio import read_image                            # noqa: E402
from poker_table_recognizer import TableAnalyzer              # noqa: E402

# Imagens REAIS e sem perda da SwC v3, guardadas em tests/fixtures/ para que os testes nao dependam de
# imgs/models/swc/v3/table_example.png, que e a amostra padrao do programa e pode ser trocada a vontade.
FIXTURES = ROOT / "tests" / "fixtures"
TORNEIO = "v3_torneio_20_40"        # pre-flop, 7 jogadores, mao 305616387
FLOP = "v3_flop_30_60"              # flop 9s 7h Ac, 6 jogadores, mao 305617108

# Titulos reais das janelas dessas duas imagens (de onde saem as blinds).
TITLES = {
    TORNEIO: "Hourly Freeroll - NLH [10 Chips]  -  Level 20/40 ante 8;  Next Level 25/50 ante 10",
    FLOP: "Hourly Freeroll - NLH [10 Chips]  -  Level 30/60 ante 12;  Next Level 40/80 ante 16",
}
SAMPLE_TITLE = TITLES[TORNEIO]


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


def load_fixture(name):
    """Imagem de tests/fixtures/<name>.png."""
    image = read_image(FIXTURES / f"{name}.png")
    assert image is not None, f"fixture nao encontrada: {name}"
    return image


def load_sample(name=TORNEIO):
    """(config v3, imagem). Por padrao a fixture do torneio, que varios testes usam como tela de fundo."""
    return get_swc_poker_config_v3(), load_fixture(name)


def analyze(image, title=SAMPLE_TITLE, analyzer=None):
    with quiet():
        return (analyzer or TableAnalyzer(get_swc_poker_config_v3())).analyze_table(image, title=title)


def snapshot(table_info):
    """Tudo o que o reconhecedor produz, em forma comparavel."""
    return (table_info.hand, table_info.pot, table_info.small_pot, table_info.dealer_position,
            tuple(str(c) for c in table_info.community_cards), tuple(table_info.bb_positions),
            (table_info.sb_amount, table_info.bb_amount, table_info.ante),
            tuple((p.seat, p.name, p.stack, p.current_bet, p.is_present, p.is_active,
                   p.pos_preflop.value if p.pos_preflop else None) for p in table_info.players))
