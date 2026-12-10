"""
Sequencia de acoes da street: deduz quem fez o que comparando capturas consecutivas da
mesma mao.

Cobre: postar blinds no pre-flop inicial, transicao de street (pot absorve as apostas),
BET / RAISE / CALL / FOLD / ALL_IN, e o rebaixamento de confianca quando uma captura
esconde acoes intermediarias.

Rodar da raiz do projeto:   python tests/test_street_actions.py
"""
from dataclasses import replace
from typing import List

from _common import ROOT  # noqa: F401  (ajusta sys.path)

from core.models import Action, ActionType, Card, Player, Position, Street, TableInfo
from core.blinds import assign_blinds
from core.street_actions import (
    HandActionSummary, StreetActionTracker, build_hand_summary,
)


# ============================================================
# Builders de teste
# ============================================================

def _player(seat: int, *, name="", stack=1000.0, bet=0.0, present=True, active=True,
            all_in=False, pos=None) -> Player:
    return Player(
        name=name, seat=seat, stack=stack, current_bet=bet,
        is_present=present, is_active=active, is_all_in=all_in, pos_preflop=pos,
    )


def _table(players: List[Player], *, hand="305617108", pot=0.0, dealer=-1, board=None,
           sb=20.0, bb=40.0, ante=0.0) -> TableInfo:
    return TableInfo(
        hand=hand, pot=pot, small_pot=0.0, dealer_position=dealer,
        community_cards=list(board or []),
        players=players, sb_amount=sb, bb_amount=bb, ante=ante,
    )


def _annotate_positions(table: TableInfo, n_seats: int = 9, step: int = -1) -> TableInfo:
    """Marca pos_preflop SB/BB/BTN no player (muta o proprio TableInfo devolvido)."""
    assign_blinds(table.players, table.dealer_position, n_seats, step)
    return table


# ============================================================
# 1. Pre-flop inicial: blinds postados
# ============================================================

# 6 jogadores ativos, dealer no assento 3, SB=4, BB=5 (com seat_step=-1).
players = [
    _player(0, name="hero", bet=0, pos=None),
    _player(1, name="A", bet=0, present=False),
    _player(2, name="B", bet=0),
    _player(3, name="C", bet=0),
    _player(4, name="D", bet=20, pos=Position.SB),
    _player(5, name="E", bet=40, pos=Position.BB),
    _player(6, name="F", bet=0),
    _player(7, name="G", bet=0, present=False),
    _player(8, name="H", bet=0),
]
table0 = _table(players, dealer=3, pot=60.0, sb=20.0, bb=40.0, ante=0.0)

tracker = StreetActionTracker(hand_id="305617108", seat_step=-1, n_seats=9)
tracker.feed(table0)
summary = tracker.summary

assert len(summary.streets) == 1
assert summary.streets[0].street == Street.PREFLOP
# POST_SB e POST_BB (sem ante).
types = [(a.type, a.seat, a.amount) for a in summary.streets[0].actions]
assert (ActionType.POST_SB, 4, 20.0) in types, types
assert (ActionType.POST_BB, 5, 40.0) in types, types
assert ActionType.POST_ANTE not in {t for t, _, _ in types}, types


# ============================================================
# 2. Com ante: POST_ANTE para todos os jogadores ativos
# ============================================================

players_ante = [replace(p, pos_preflop=p.pos_preflop) for p in players]
table_ante = _table(players_ante, dealer=3, pot=140.0, sb=20.0, bb=40.0, ante=8.0)
tracker = StreetActionTracker(hand_id="305617108", seat_step=-1, n_seats=9)
tracker.feed(table_ante)
summary = tracker.summary
types = [(a.type, a.seat) for a in summary.streets[0].actions]
# 7 jogadores ativos (assentos 1 e 7 vazios) -> 7 POST_ANTE.
assert sum(1 for t, _ in types if t == ActionType.POST_ANTE) == 7, types


# ============================================================
# 3. Hero enfrenta um raise pre-flop: someone bet, then raised
# ============================================================

# Captura 1: so SB e BB postados.
p1 = [
    _player(0, name="hero", bet=0),
    _player(2, name="B", bet=0),
    _player(3, name="C", bet=0),
    _player(4, name="D", bet=20, pos=Position.SB),
    _player(5, name="E", bet=40, pos=Position.BB),
]
t1 = _table(p1, dealer=3, pot=60.0, sb=20.0, bb=40.0)

# Captura 2: seat 2 abriu 100 (open-raise sobre o BB), seat 5 deu 3-bet pra 300.
# No pktm, "abrir" pre-flop e RAISE (porque o BB ja e uma aposta posted); "bet" e
# so para o primeiro a agir pos-flop sem ninguem apostar. Veja core/street_actions.py.
p2 = [
    _player(0, name="hero", bet=0),
    _player(2, name="B", bet=100),
    _player(3, name="C", bet=0),
    _player(4, name="D", bet=20, pos=Position.SB),
    _player(5, name="E", bet=300, pos=Position.BB),
]
t2 = _table(p2, dealer=3, pot=420.0, sb=20.0, bb=40.0)

tracker = StreetActionTracker(hand_id="305617108", seat_step=-1, n_seats=9)
tracker.feed(t1)
tracker.feed(t2)
summary = tracker.summary

# Apos t1: POST_SB (D) e POST_BB (E).
# Apos t2: RAISE (B, 100 — open-raise pre-flop) e RAISE (E, 300 — 3-bet).
actions = summary.streets[0].actions
raises = [a for a in actions if a.type == ActionType.RAISE]
assert len(raises) == 2, [(a.type, a.seat, a.amount) for a in actions]
open_raise = next(a for a in raises if a.seat == 2)
three_bet = next(a for a in raises if a.seat == 5)
assert open_raise.amount == 100.0
assert three_bet.amount == 300.0

# last_aggressor = o 3-bet do seat 5.
agg = summary.last_aggressor
assert agg is not None and agg.type == ActionType.RAISE and agg.seat == 5 and agg.amount == 300.0, agg
assert summary.current_bet_to_match == 300.0

# Como mais de um jogador mudou entre as capturas, a confianca cai.
assert summary.streets[0].confidence < 1.0


# ============================================================
# 4. Hero call o raise: action CALL
# ============================================================

p3 = [
    _player(0, name="hero", bet=300),
    _player(2, name="B", bet=100),
    _player(3, name="C", bet=0),
    _player(4, name="D", bet=20, pos=Position.SB),
    _player(5, name="E", bet=300, pos=Position.BB),
]
t3 = _table(p3, dealer=3, pot=720.0, sb=20.0, bb=40.0)
tracker.feed(t3)
summary = tracker.summary

# CALL do hero (seat 0).
calls = [a for a in summary.streets[0].actions if a.type == ActionType.CALL]
assert any(a.seat == 0 and a.amount == 300.0 for a in calls), [(a.type, a.seat, a.amount) for a in calls]


# ============================================================
# 5. Transicao de street: flop cai, apostas voltam a zero, pot absorve
# ============================================================

# Captura 5: flop apareceu, ninguem apostou ainda (todos ativos, bets em 0).
p_flop = [
    _player(0, name="hero", bet=0),
    _player(2, name="B", bet=0),
    _player(3, name="C", bet=0),
    _player(4, name="D", bet=0),
    _player(5, name="E", bet=0),
]
t_flop = _table(p_flop, dealer=3, pot=720.0, sb=20.0, bb=40.0,
                board=[Card(rank="9", suit="S"), Card(rank="7", suit="H"), Card(rank="A", suit="C")])
tracker.feed(t_flop)
summary = tracker.summary

assert len(summary.streets) == 2
assert summary.streets[1].street == Street.FLOP
# Nenhuma acao no flop ainda.
assert summary.streets[1].actions == []
# last_aggressor ainda aponta pro raise do pre-flop (e o current_bet_to_match 0 no flop).
assert summary.current_street.street == Street.FLOP
assert summary.current_street_actions == []
assert summary.last_aggressor is None            # nada na street corrente


# ============================================================
# 6. C-bet no flop: BET por um jogador
# ============================================================

p_flop_bet = [replace(p, current_bet=100) if p.seat == 5 else p for p in p_flop]
t_flop_bet = _table(p_flop_bet, dealer=3, pot=720.0, sb=20.0, bb=40.0,
                    board=[Card(rank="9", suit="S"), Card(rank="7", suit="H"), Card(rank="A", suit="C")])
tracker.feed(t_flop_bet)
summary = tracker.summary

bet_flop = next(a for a in summary.streets[1].actions if a.type == ActionType.BET)
assert bet_flop.seat == 5 and bet_flop.amount == 100.0
assert summary.last_aggressor.seat == 5 and summary.current_bet_to_match == 100.0


# ============================================================
# 7. FOLD e ALL_IN entre capturas
# ============================================================

# Reset tracker para um novo cenario: heads-up apos flop, all-in.
hu_p1 = [
    _player(0, name="hero", bet=0),
    _player(2, name="B", bet=0),
]
hu_t1 = _table(hu_p1, hand="999", dealer=0, pot=80.0, sb=20.0, bb=40.0,
               board=[Card(rank="2", suit="S"), Card(rank="3", suit="H"), Card(rank="4", suit="C")])

hu_p2 = [
    _player(0, name="hero", bet=0),                        # hero foldou? nao: ele continua ativo
    _player(2, name="B", bet=500, all_in=True),             # B all-in
]
hu_t2 = _table(hu_p2, hand="999", dealer=0, pot=580.0, sb=20.0, bb=40.0,
               board=[Card(rank="2", suit="S"), Card(rank="3", suit="H"), Card(rank="4", suit="C")])

hu_p3 = [
    _player(0, name="hero", bet=0, active=False),          # hero foldou
    _player(2, name="B", bet=500, all_in=True),
]
hu_t3 = _table(hu_p3, hand="999", dealer=0, pot=580.0, sb=20.0, bb=40.0,
               board=[Card(rank="2", suit="S"), Card(rank="3", suit="H"), Card(rank="4", suit="C")])

tracker = StreetActionTracker(hand_id="999", seat_step=-1, n_seats=9)
tracker.feed(hu_t1)
tracker.feed(hu_t2)
tracker.feed(hu_t3)
summary = tracker.summary

# Primeira captura do flop nao tem acao (transicao implicita ja que era a primeira).
# Entre hu_t1 e hu_t2: ALL_IN do seat 2.
# Entre hu_t2 e hu_t3: FOLD do seat 0.
flop_actions = summary.streets[-1].actions
assert any(a.type == ActionType.ALL_IN and a.seat == 2 and a.amount == 500.0 for a in flop_actions), \
    [(a.type, a.seat, a.amount) for a in flop_actions]
assert any(a.type == ActionType.FOLD and a.seat == 0 for a in flop_actions), \
    [(a.type, a.seat, a.amount) for a in flop_actions]


# ============================================================
# 8. Builder a partir de capturas gravadas (formato do CaptureStore)
# ============================================================

# Simula 3 capturas: pre-flop, flop, flop+bet. Cada uma como dict (o CaptureStore guarda
# assim).
def to_dict(t: TableInfo) -> dict:
    import json
    from dataclasses import asdict
    from enum import Enum
    import numpy as np
    def default(o):
        if isinstance(o, Enum):
            return o.value
        if isinstance(o, np.generic):
            return o.item()
        raise TypeError
    return json.loads(json.dumps(asdict(t), default=default))


captures = [
    {"hand_id": "305617108", "seq": 1, "street": "preflop", "table": to_dict(t1)},
    {"hand_id": "305617108", "seq": 2, "street": "preflop", "table": to_dict(t2)},
    {"hand_id": "305617108", "seq": 3, "street": "preflop", "table": to_dict(t3)},
    {"hand_id": "305617108", "seq": 4, "street": "flop", "table": to_dict(t_flop)},
    {"hand_id": "305617108", "seq": 5, "street": "flop", "table": to_dict(t_flop_bet)},
]
summary = build_hand_summary(captures, seat_step=-1, n_seats=9)

# Duas streets: preflop (com POST_SB/BB + 2x RAISE + CALL) e flop (com 1 BET).
assert len(summary.streets) == 2
preflop_types = [(a.type, a.seat, a.amount) for a in summary.streets[0].actions]
assert (ActionType.POST_SB, 4, 20.0) in preflop_types
assert (ActionType.POST_BB, 5, 40.0) in preflop_types
assert (ActionType.RAISE, 2, 100.0) in preflop_types          # open-raise pre-flop
assert (ActionType.RAISE, 5, 300.0) in preflop_types          # 3-bet
assert (ActionType.CALL, 0, 300.0) in preflop_types

flop_types = [(a.type, a.seat, a.amount) for a in summary.streets[1].actions]
assert (ActionType.BET, 5, 100.0) in flop_types                # c-bet no flop: primeiro a apostar

assert summary.current_bet_to_match == 100.0
assert summary.last_aggressor.seat == 5


# ============================================================
# 9. Lista vazia: nao quebra
# ============================================================
empty = build_hand_summary([], seat_step=-1, n_seats=9)
assert empty.streets == [] and empty.last_aggressor is None and empty.current_bet_to_match == 0.0


# ============================================================
# 10. has_unmatched_gap sinaliza confianca parcial
# ============================================================
assert summary.has_unmatched_gap          # a street 0 teve capturas longe (2+ acoes entre elas)

# Capturas frame-a-frame (uma acao por vez) mantem confianca 1.0
tracker = StreetActionTracker(hand_id="42", seat_step=-1, n_seats=9)
a = _table([_player(0, name="hero", bet=0), _player(2, name="B", bet=0)],
           hand="42", dealer=0, pot=30.0, sb=10.0, bb=20.0,
           board=[Card(rank="2", suit="S"), Card(rank="3", suit="H"), Card(rank="4", suit="C")])
b = _table([_player(0, name="hero", bet=0), _player(2, name="B", bet=50)],
           hand="42", dealer=0, pot=30.0, sb=10.0, bb=20.0,
           board=[Card(rank="2", suit="S"), Card(rank="3", suit="H"), Card(rank="4", suit="C")])
tracker.feed(a)
tracker.feed(b)
assert tracker.summary.has_unmatched_gap is False
assert tracker.summary.streets[-1].confidence == 1.0

print("OK: sequencia de acoes da street (post blinds, transicao, BET/RAISE/CALL/FOLD/ALL_IN, confianca).")
