"""
Duas mesas reais da SwC v3 lidas contra o que esta ESCRITO nas imagens.

Os valores esperados foram conferidos a olho nas imagens de tests/fixtures/, nao copiados da saida
do programa. Cobre: assentos vazios lidos como ocupados, milhar lido como decimal, apostas e small
pot fora do ROI, blinds no sentido errado ou zeradas, e board.

  TORNEIO  pre-flop. Fichas de SB (20, assento 6) e BB (40, assento 5, em sit out); botao no assento
           7, que esta vazio; o heroi enfrenta 40.
  FLOP     board 9s 7h Ac. Botao no assento 3 (SB = bijan, BB = heroi); ABL3 apostou 252.

Rodar da raiz do projeto:   python tests/test_v3_reading.py
"""
import contextlib
import io

from _common import FLOP, TITLES, TORNEIO, analyze, load_fixture
from config.room_config import get_swc_poker_config_v3
from poker_table_recognizer import TableAnalyzer


def check(name, table, *, hand, pot, small_pot, dealer, board, blinds, present, seats, bb_positions, positions):
    """seats: {assento: (nome ou None se nao conferido, stack, aposta)}."""
    by_seat = {p.seat: p for p in table.players}
    assert table.hand == hand, (name, table.hand)
    assert (table.pot, table.small_pot) == (pot, small_pot), (name, table.pot, table.small_pot)
    assert table.dealer_position == dealer, (name, table.dealer_position)
    assert [str(c) for c in table.community_cards] == board, (name, table.community_cards)
    assert (table.sb_amount, table.bb_amount, table.ante) == blinds, (name, table.sb_amount, table.bb_amount, table.ante)
    assert [s for s, p in by_seat.items() if p.is_present] == present, (name, "presentes")
    for seat in set(by_seat) - set(present):                              # vazios: tudo zerado
        player = by_seat[seat]
        assert (player.stack, player.current_bet, player.name) == (0.0, 0.0, ""), (name, seat)
    for seat, (player_name, stack, bet) in seats.items():
        player = by_seat[seat]
        assert player_name is None or player.name == player_name, (name, seat, player.name)
        assert player.stack == stack, f"{name} seat {seat}: stack {player.stack}, esperado {stack}"    # 3,033 virava 3.033
        assert player.current_bet == bet, f"{name} seat {seat}: aposta {player.current_bet}, esperado {bet}"
    assert table.bb_positions == bb_positions, (name, table.bb_positions)
    got_positions = {p.seat: p.pos_preflop.value for p in table.players if p.pos_preflop}
    assert got_positions == positions, (name, got_positions)


# ---- TORNEIO ----
# O assento 2 mostra o rotulo "IGUALAR AP." no lugar do nome (nome nao conferido).
torneio = analyze(load_fixture(TORNEIO), TITLES[TORNEIO])
check("torneio", torneio, hand="305616387", pot=196.0, small_pot=56.0, dealer=7, board=[], blinds=(20.0, 40.0, 8.0),
      present=[0, 2, 3, 4, 5, 6, 8], bb_positions=[5], positions={6: "SB", 5: "BB"},      # sem BTN: o assento 7 esta vazio
      seats={0: ("jeffpk", 1262, 0), 2: (None, 3033, 40), 3: ("Hosipapa", 6300, 0), 4: ("SaGiTaRiO25", 1862, 40),
             5: ("BlackGaga", 1307, 40), 6: ("Zaebu", 690, 20), 8: ("Swooppy", 6153, 0)})

# ---- FLOP ----
flop = analyze(load_fixture(FLOP), TITLES[FLOP])
check("flop", flop, hand="305617108", pot=504.0, small_pot=252.0, dealer=3, board=["9S", "7H", "AC"],
      blinds=(30.0, 60.0, 12.0), present=[0, 2, 3, 4, 5, 8], bb_positions=[0],
      positions={3: "BTN", 2: "SB", 0: "BB"},
      seats={0: ("jeffpk", 636, 0), 2: ("bijan", 3852, 0), 3: ("thebull", 1057, 0), 4: ("Gerundio", 1072, 0),
             5: ("RiverRick", 3404, 0), 8: ("ABL3", 5858, 252)})

# Sem titulo nao ha como saber as blinds: ficam zeradas, sem erro.
untitled = analyze(load_fixture(TORNEIO), title=None)
assert (untitled.sb_amount, untitled.bb_amount, untitled.ante) == (0.0, 0.0, 0.0)

# Captura com outro tamanho: os ROIs sao pixel-exatos, entao deve avisar (uma vez) em vez de calar.
buffer = io.StringIO()
analyzer = TableAnalyzer(get_swc_poker_config_v3())
with contextlib.redirect_stdout(buffer):
    analyzer.analyze_table(load_fixture(TORNEIO)[:, :-14])
    analyzer.analyze_table(load_fixture(TORNEIO)[:, :-14])
assert buffer.getvalue().count("AVISO") == 1, buffer.getvalue()

print("OK: duas mesas reais conferem com as imagens (presenca, stacks, apostas, small pot, board, blinds, dealer).")
