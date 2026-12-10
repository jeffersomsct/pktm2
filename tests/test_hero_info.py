"""
HeroInfo: deriva available_actions, call_amount, min/max raise e is_turn a partir do
TableInfo + HandActionSummary.

Cobre: BB facing open-raise, BTN open, hero em all-in, BB option (SB limp), CHECK pos-flop,
is_turn por ordem de acao, sem hand_actions (fallback) e heroi fora da mesa.

Rodar da raiz do projeto:   python tests/test_hero_info.py
"""
from dataclasses import replace

from _common import ROOT  # noqa: F401  (ajusta sys.path)

from core.hero_info import build_hero_info
from core.models import ActionType, Card, Player, Position, Street, TableInfo
from core.street_actions import StreetActionTracker


# ============================================================
# Builders
# ============================================================

def _p(seat, name='', stack=1000.0, bet=0.0, present=True, active=True, all_in=False,
       is_hero=False, hole_cards=None, pos=None):
    return Player(name=name, seat=seat, stack=stack, current_bet=bet,
                  is_present=present, is_active=active, is_all_in=all_in,
                  is_hero=is_hero, pos_preflop=pos, hole_cards=list(hole_cards or []))


def _t(players, hand='42', pot=0.0, dealer=0, board=None, sb=20.0, bb=40.0, ante=0.0):
    return TableInfo(hand=hand, pot=pot, small_pot=0.0, dealer_position=dealer,
                     community_cards=list(board or []), players=list(players),
                     sb_amount=sb, bb_amount=bb, ante=ante)


def _clone_with(table, **overides):
    """Copia o TableInfo substituindo campos; a lista `players` e reconstruida com
    `replace` por seat quando vier como dict de seat -> (campo, valor)."""
    players_overrides = overides.pop('player_overrides', {})
    new_players = []
    for p in table.players:
        if p.seat in players_overrides:
            new_players.append(replace(p, **players_overrides[p.seat]))
        else:
            new_players.append(p)
    return replace(table, players=new_players, **overides)


AK = [Card(rank='A', suit='S'), Card(rank='K', suit='H')]


# ============================================================
# 1. BB facing open-raise: call_amount > 0, available = [FOLD, CALL, RAISE]
# ============================================================
# Configuracao consistente com seat_step=-1:
#   dealer=4, step=-1, n_seats=9: ordem a partir do dealer = [3, 2, 1, 0, 8, 7, 6, 5, 4]
#   Players ativos em seats [0, 2, 3, 4, 5]: ordem filtrada = [3, 2, 0, 5, 4]
#   SB = 3 (1o), BB = 2 (2o), BTN = 4 (dealer sentado), UTG = 0 (3o), UTG+1 = 5 (4o).
# Hero no BB (seat 2). Sem hand_actions: call_amount derivado do max(current_bet dos adversarios).
players1 = [
    _p(0, 'UTG', stack=1000, bet=100),                             # UTG abriu 100
    _p(2, 'hero', stack=1000, bet=40, is_hero=True, hole_cards=AK, pos=Position.BB),
    _p(3, 'SB', stack=1000, bet=20, pos=Position.SB),
    _p(4, 'BTN', stack=1000, bet=0, pos=Position.BTN),
    _p(5, 'UTG1', stack=1000, bet=0),
]
table1 = _t(players1, hand='42', pot=200.0, dealer=4, sb=20.0, bb=40.0)
info = build_hero_info(table1, hand_actions=None, n_seats=9, seat_step=-1)
assert info is not None
assert info.seat == 2
assert info.hole_cards == AK
assert info.call_amount == 60.0, info.call_amount            # 100 (raise) - 40 (BB posted)
assert info.is_turn is False                                  # sem hand_actions, sem saber
assert info.available_actions == []                           # is_turn False => sem acoes
assert info.min_raise >= 40.0                                # minimo 1 BB
assert info.max_raise == 1040.0                              # 1000 stack + 40 bet


# ============================================================
# 2. Com hand_actions: BB facing open-raise, is_turn True apos ordem
# ============================================================
# Tracker: SB post 20 (seat 3), BB post 40 (seat 2), UTG (seat 0) raise 100.
# Apos o raise, todos os ativos antes do BB precisam agir: UTG+1 (5), BTN (4), SB (3).
# Para o hero (BB) ser a vez, todos precisam ter agido apos o raise.
before = _t([_p(0, 'UTG', stack=1000, bet=0),
             _p(2, 'hero', stack=1000, bet=40, is_hero=True, hole_cards=AK, pos=Position.BB),
             _p(3, 'SB', stack=1000, bet=20, pos=Position.SB),
             _p(4, 'BTN', stack=1000, bet=0, pos=Position.BTN),
             _p(5, 'UTG1', stack=1000, bet=0)],
            hand='42', pot=60.0, dealer=4, sb=20.0, bb=40.0)

# Captura 2: UTG (seat 0) abre 100.
after_raise = _clone_with(before, pot=200.0,
                          player_overrides={0: dict(current_bet=100.0)})

tracker = StreetActionTracker(hand_id='42', seat_step=-1, n_seats=9)
tracker.feed(before)
tracker.feed(after_raise)

info = build_hero_info(after_raise, hand_actions=tracker.summary, n_seats=9, seat_step=-1)
assert info.call_amount == 60.0
# UTG+1 (5), BTN (4), SB (3) ainda nao agiram apos o raise — nao e a vez do hero (BB)
assert info.is_turn is False
assert info.available_actions == []

# UTG+1 (5) folda, BTN (4) folda, SB (3) call — agora e a vez do BB
after_calls = _clone_with(after_raise, pot=320.0, player_overrides={
    5: dict(is_active=False),                                 # foldou
    4: dict(is_active=False),                                 # foldou
    3: dict(current_bet=100.0),                              # SB igualou
})
tracker.feed(after_calls)

info = build_hero_info(after_calls, hand_actions=tracker.summary, n_seats=9, seat_step=-1)
assert info.is_turn is True, [(a.type.value, a.seat, a.amount) for a in tracker.summary.streets[-1].actions]
assert set(info.available_actions) == {ActionType.FOLD, ActionType.CALL, ActionType.RAISE}, info.available_actions
assert info.call_amount == 60.0


# ============================================================
# 3. BTN facing open-raise: call_amount > 0, FOLD/CALL/RAISE
# ============================================================
# 9-max, dealer no seat 0 (hero = BTN), SB=1, BB=2. Seat 3 (UTG) abre 100.
# Ordem pre-flop: UTG=3, UTG+1=4, ..., BTN=0, SB=1, BB=2. Todos folded ate o hero.
btn_players = [
    _p(0, 'hero', stack=1000, bet=0, is_hero=True, hole_cards=AK, pos=Position.BTN),
    _p(1, 'SB', stack=1000, bet=20, pos=Position.SB),
    _p(2, 'BB', stack=1000, bet=40, pos=Position.BB),
    _p(3, 'UTG', stack=1000, bet=100),                          # UTG abriu 100
    _p(4, 'UTG1', stack=1000, bet=0, active=False),             # folded
    _p(5, 'UTG2', stack=1000, bet=0, active=False),             # folded
    _p(6, 'MP', stack=1000, bet=0, active=False),               # folded
    _p(7, 'HJ', stack=1000, bet=0, active=False),               # folded
    _p(8, 'CO', stack=1000, bet=0, active=False),               # folded
]
table_btn = _t(btn_players, hand='43', pot=200.0, dealer=0, sb=20.0, bb=40.0)
info_btn = build_hero_info(table_btn, hand_actions=None, n_seats=9, seat_step=-1,
                            to_act_override=True)
assert info_btn.call_amount == 100.0
assert info_btn.is_turn is True
assert set(info_btn.available_actions) == {ActionType.FOLD, ActionType.CALL, ActionType.RAISE}


# ============================================================
# 4. BB option: SB limp, hero (BB) pode CHECK ou RAISE
# ============================================================
# Heads-up: hero no BB (seat 2), adversario no SB+dealer (seat 1).
# SB posted 20, BB posted 40, SB deu call (igualou 40). Agora e a vez do BB.
# call_amount = 0 (BB ja posted = aposta atual). Hero tem "option" de check ou raise.
hu_players = [
    _p(1, 'Villain', stack=1000, bet=40, pos=Position.SB),       # dealer no SB (heads-up)
    _p(2, 'hero', stack=1000, bet=40, is_hero=True, hole_cards=AK, pos=Position.BB),
]
table_hu = _t(hu_players, hand='44', pot=80.0, dealer=1, sb=20.0, bb=40.0)
# Heads-up pre-flop: SB (dealer) age primeiro apos o BB postado. Tracker precisa registrar
# o call do SB. Para simplicidade: tracker.feed mostra SB posted + BB posted (apos o SB igualar).
t_hu = StreetActionTracker(hand_id='44', seat_step=-1, n_seats=9)
t_hu.feed(table_hu)
info_hu = build_hero_info(table_hu, hand_actions=t_hu.summary,
                           n_seats=9, seat_step=-1, to_act_override=True)
assert info_hu.call_amount == 0.0, info_hu.call_amount
assert set(info_hu.available_actions) == {ActionType.CHECK, ActionType.RAISE}, info_hu.available_actions


# ============================================================
# 5. Stack insuficiente: ALL_IN para igualar
# ============================================================
# Hero tem 30 de stack e ja postou 0; aposta para igualar e 100.
short_players = [
    _p(0, 'hero', stack=30, bet=0, is_hero=True, hole_cards=AK, pos=Position.BB),
    _p(3, 'Villain', stack=2000, bet=100),
]
table_short = _t(short_players, hand='45', pot=140.0, dealer=3, sb=20.0, bb=40.0)
info_short = build_hero_info(table_short, hand_actions=None, n_seats=9, seat_step=-1,
                              to_act_override=True)
assert info_short.call_amount == 100.0
assert info_short.max_raise == 30.0                            # so tem 30
assert ActionType.ALL_IN in info_short.available_actions
assert ActionType.CALL not in info_short.available_actions
assert ActionType.RAISE not in info_short.available_actions     # nao tem fichas para o min_raise
assert ActionType.FOLD in info_short.available_actions


# ============================================================
# 6. Pos-flop: hero facing bet — call_amount > 0
# ============================================================
flop = [Card(rank='9', suit='S'), Card(rank='7', suit='H'), Card(rank='A', suit='C')]
flop_players = [
    _p(0, 'hero', stack=1000, bet=0, is_hero=True, hole_cards=AK, pos=Position.BTN),
    _p(3, 'Villain', stack=1000, bet=80),                       # aposta 80 no flop
]
table_flop = _t(flop_players, hand='46', pot=200.0, dealer=0, board=flop, sb=20.0, bb=40.0)
info_flop = build_hero_info(table_flop, hand_actions=None, n_seats=9, seat_step=-1,
                             to_act_override=True)
assert info_flop.call_amount == 80.0
assert set(info_flop.available_actions) == {ActionType.FOLD, ActionType.CALL, ActionType.RAISE}
assert info_flop.min_raise >= 80.0                            # min_raise = aposta + bb


# ============================================================
# 7. Pos-flop sem aposta: hero pode CHECK ou BET
# ============================================================
flop_check_players = [
    _p(0, 'hero', stack=1000, bet=0, is_hero=True, hole_cards=AK, pos=Position.BTN),
    _p(3, 'Villain', stack=1000, bet=0),                        # ambos checked
]
table_check = _t(flop_check_players, hand='47', pot=120.0, dealer=0, board=flop,
                sb=20.0, bb=40.0)
info_check = build_hero_info(table_check, hand_actions=None, n_seats=9, seat_step=-1,
                              to_act_override=True)
assert info_check.call_amount == 0.0
assert set(info_check.available_actions) == {ActionType.CHECK, ActionType.BET}, info_check.available_actions


# ============================================================
# 8. Hero sem fichas e sem aposta (waiting): sem acoes
# ============================================================
no_chips_players = [
    _p(0, 'hero', stack=0, bet=0, is_hero=True, hole_cards=AK, all_in=True),
    _p(3, 'Villain', stack=1000, bet=0),
]
table_no_chips = _t(no_chips_players, hand='48', pot=100.0, dealer=0, board=flop,
                    sb=20.0, bb=40.0)
info_no_chips = build_hero_info(table_no_chips, hand_actions=None, n_seats=9, seat_step=-1,
                                  to_act_override=True)
# Hero ja all-in: sem acoes disponiveis, is_turn vira False
assert info_no_chips.is_turn is False
assert info_no_chips.available_actions == []


# ============================================================
# 9. Hero fora da mesa: retorna None
# ============================================================
empty_hero_players = [
    _p(0, '', stack=0, bet=0, present=False),
    _p(3, 'Villain', stack=1000, bet=0),
]
table_empty = _t(empty_hero_players, hand='49', pot=0.0, dealer=3, sb=20.0, bb=40.0)
info_empty = build_hero_info(table_empty, hand_actions=None, n_seats=9, seat_step=-1)
assert info_empty is None


# ============================================================
# 10. min_raise considera o tamanho do ultimo raise (regra do poker)
# ============================================================
# Cenario: SB=20, BB=40, UTG (seat 0) abre 100 (delta=60), SB (seat 3) da 3-bet 300 (delta=200).
# Hero (BB, seat 2) facing 3-bet: min_raise = 300 + max(60, 200) = 500.
raises_players = [
    _p(0, 'UTG', stack=2000, bet=100),
    _p(2, 'hero', stack=2000, bet=40, is_hero=True, hole_cards=AK, pos=Position.BB),
    _p(3, 'SB', stack=2000, bet=300, pos=Position.SB),
    _p(4, 'BTN', stack=2000, bet=0, active=False, pos=Position.BTN),
    _p(5, 'UTG1', stack=2000, bet=0, active=False),
]
table_3bet = _t(raises_players, hand='50', pot=440.0, dealer=4, sb=20.0, bb=40.0)

# Simula as capturas no tracker
before_3bet = _t([_p(0, 'UTG', stack=2000, bet=0),
                  _p(2, 'hero', stack=2000, bet=40, is_hero=True, hole_cards=AK, pos=Position.BB),
                  _p(3, 'SB', stack=2000, bet=20, pos=Position.SB),
                  _p(4, 'BTN', stack=2000, bet=0, pos=Position.BTN),
                  _p(5, 'UTG1', stack=2000, bet=0)],
                 hand='50', pot=60.0, dealer=4, sb=20.0, bb=40.0)
t_3bet = StreetActionTracker(hand_id='50', seat_step=-1, n_seats=9)
t_3bet.feed(before_3bet)

# Captura 2: UTG (seat 0) abre 100
mid_3bet = _clone_with(before_3bet, pot=160.0,
                       player_overrides={0: dict(current_bet=100.0)})
t_3bet.feed(mid_3bet)

# Captura 3: UTG+1 (5) fold, BTN (4) fold, SB (3) da 3-bet 300
final_3bet = _clone_with(mid_3bet, pot=440.0, player_overrides={
    5: dict(is_active=False),
    4: dict(is_active=False),
    3: dict(current_bet=300.0),
})
t_3bet.feed(final_3bet)

info_3bet = build_hero_info(final_3bet, hand_actions=t_3bet.summary, n_seats=9, seat_step=-1)
assert info_3bet.call_amount == 260.0                          # 300 - 40 (BB posted)
# min_raise increment = max(200 [ultimo raise delta], 40 [bb]) = 200
assert info_3bet.min_raise >= 200.0, info_3bet.min_raise
assert ActionType.RAISE in info_3bet.available_actions       # hero tem fichas suficientes

print("OK: HeroInfo populado (call_amount, available_actions, min/max raise, is_turn, all-in, BB option).")


# ============================================================
# 11. Distincao PRESENCA vs FOLD (cenario do usuario)
# ============================================================
# Cenario do usuario:
#   dealer=0 (hero e o BTN). seat 8 = SB, seat 7 = BB, seat 6 = UTG.
#   Pre-flop, seat 6 e o primeiro a agir.
#
#   (A) Seat 6 VAZIO (is_present=False): seat 5 vira o primeiro a agir.
#   (B) Seat 6 FOLDOU nesta rodada (is_active=False): seat 5 e o SEGUNDO a agir
#       (porque seat 6 ja contou como "agiu" ao foldar). Na rodada seguinte (flop),
#       seat 5 e o primeiro.
#
# Validamos:
#   1. Em ambos os casos, o _acting_order exclui o seat 6.
#   2. Em (B), o _derive_is_turn respeita que seat 6 ja agiu — so retorna True para
#      seat 5 quando ele e o proximo na ordem (e nao logo no inicio da rodada).
#   3. All-in players tambem sao excluidos da ordem de acao (nao podem agir).
# ============================================================

from core.hero_info import _acting_order
from core.models import Street as _St

def _all_present(seats=range(9), dealer=0):
    """9 assentos presentes, nenhum folded, nenhum all-in. Hero no seat 0."""
    return [_p(s, stack=2000) for s in seats]


# (A) Seat 6 VAZIO: posicao 5 (UTG apos o vazio) e o primeiro a agir pre-flop.
empty_seat6 = [
    _p(0, 'hero', stack=2000, is_hero=True, hole_cards=AK, pos=Position.BTN),
    _p(1, stack=2000), _p(2, stack=2000), _p(3, stack=2000),
    _p(4, stack=2000), _p(5, stack=2000),
    _p(6, '', stack=0, present=False),          # assento VAZIO
    _p(7, stack=2000, pos=Position.BB),
    _p(8, stack=2000, pos=Position.SB),
]
table_A = _t(empty_seat6, hand='A', pot=60.0, dealer=0, sb=20.0, bb=40.0)
order_A = _acting_order(table_A, _St.PREFLOP, 9, -1)
# Pre-flop, dealer=0, step=-1: ordem do dealer = [8, 7, 6, 5, 4, 3, 2, 1]
# Com seat 6 VAZIO (is_present=False), seated_order = [8, 7, 5, 4, 3, 2, 1]
# Pre-flop: UTG primeiro (seated_order[2:] = [5, 4, 3, 2, 1]), SB/BB por ultimo ([8, 7])
# Resultado: [5, 4, 3, 2, 1, 8, 7] — seat 5 e o PRIMEIRO a agir.
assert order_A[0] == 5, order_A
# Seat 6 (vazio) nao esta na ordem de acao.
assert 6 not in order_A, order_A


# (B) Seat 6 FOLDOU nesta rodada: ordem tambem exclui seat 6, mas o historico
# registra o FOLD dele.
folded_seat6 = [
    _p(0, 'hero', stack=2000, is_hero=True, hole_cards=AK, pos=Position.BTN),
    _p(1, stack=2000), _p(2, stack=2000), _p(3, stack=2000),
    _p(4, stack=2000), _p(5, stack=2000),
    _p(6, 'Folded', stack=2000, active=False),  # FOLDOU (is_active=False)
    _p(7, stack=2000, pos=Position.BB),
    _p(8, stack=2000, pos=Position.SB),
]
table_B = _t(folded_seat6, hand='B', pot=60.0, dealer=0, sb=20.0, bb=40.0)
order_B = _acting_order(table_B, _St.PREFLOP, 9, -1)
# Mesma ordem que (A): [5, 4, 3, 2, 1, 8, 7]
assert order_B == order_A, (order_A, order_B)
assert order_B[0] == 5


# Tracker com o FOLD do seat 6 registrado: SB post, BB post, seat 6 FOLD.
# No preflop, a ordem natural e [6, 5, 4, 3, 2, 1, 0, 8, 7]. Seat 6 e o primeiro;
# ele foldou. O proximo e o seat 5.
# Sem hand_actions, is_turn sempre e False (nao sabemos quem agiu).
# Com hand_actions registrando o fold do seat 6, is_turn para seat 5 deve ser True.
tracker_B = StreetActionTracker(hand_id='B', seat_step=-1, n_seats=9)
# Captura 1: todos presentes, seat 6 ativo
table_B_pre = _t([
    _p(0, 'hero', stack=2000, is_hero=True, hole_cards=AK, pos=Position.BTN),
    _p(1, stack=2000), _p(2, stack=2000), _p(3, stack=2000),
    _p(4, stack=2000), _p(5, stack=2000),
    _p(6, 'Player6', stack=2000),                   # ativo nesta captura
    _p(7, stack=2000, pos=Position.BB),
    _p(8, stack=2000, pos=Position.SB),
], hand='B', pot=60.0, dealer=0, sb=20.0, bb=40.0)
tracker_B.feed(table_B_pre)
# Captura 2: seat 6 foldou
tracker_B.feed(table_B)
summary_B = tracker_B.summary

# Acoes: POST_SB (seat 8), POST_BB (seat 7), FOLD (seat 6)
preflop_actions_B = summary_B.streets[0].actions
types_B = [(a.type.value, a.seat) for a in preflop_actions_B]
assert ('FOLD', 6) in types_B, types_B

# is_turn para o hero (seat 0): False (ainda faltam seats 5, 4, 3, 2, 1 agirem)
info_hero = build_hero_info(table_B, hand_actions=summary_B, n_seats=9, seat_step=-1)
assert info_hero.is_turn is False, "hero (BTN) nao e o proximo; seats 5..1 ainda nao agiram"

# is_turn para seat 5: True (seat 6 foldou, seat 5 e o proximo na ordem)
table_B_seat5 = _t([
    _p(0, 'hero', stack=2000, is_hero=True, hole_cards=AK, pos=Position.BTN),
    _p(1, stack=2000), _p(2, stack=2000), _p(3, stack=2000),
    _p(4, stack=2000),
    _p(5, 'Hero5', stack=2000, is_hero=True, hole_cards=AK),  # simular seat 5 como hero
    _p(6, 'Folded', stack=2000, active=False),
    _p(7, stack=2000, pos=Position.BB),
    _p(8, stack=2000, pos=Position.SB),
], hand='B', pot=60.0, dealer=0, sb=20.0, bb=40.0)
# Note: agora ha dois is_hero. _hero_player pega o primeiro. Vamos remover is_hero do seat 0:
table_B_seat5.players[0] = replace(table_B_seat5.players[0], is_hero=False)
info_seat5 = build_hero_info(table_B_seat5, hand_actions=summary_B, n_seats=9, seat_step=-1)
assert info_seat5 is not None
assert info_seat5.seat == 5
assert info_seat5.is_turn is True, \
    f"seat 5 deve ser o proximo apos seat 6 foldar; actions: {types_B}"


# (C) Rodada seguinte (flop): seat 6 continua folded; ordem recomeca sem ele.
# No flop, a ordem comeca no SB (seat 8), depois BB (seat 7), pulando seat 6 (folded),
# chegando em seat 5. Seat 5 e o TERCEIRO a agir pos-flop (apos SB e BB), mas o PRIMEIRO
# entre os que nao sao blind.
flop_board = [Card(rank='9', suit='S'), Card(rank='7', suit='H'), Card(rank='A', suit='C')]
table_B_flop = _t([
    _p(0, 'hero', stack=2000, is_hero=True, hole_cards=AK, pos=Position.BTN),
    _p(1, stack=2000), _p(2, stack=2000), _p(3, stack=2000),
    _p(4, stack=2000),
    _p(5, stack=2000),
    _p(6, 'Folded', stack=2000, active=False),     # continua folded
    _p(7, stack=2000, pos=Position.BB),
    _p(8, stack=2000, pos=Position.SB),
], hand='B', pot=180.0, dealer=0, board=flop_board, sb=20.0, bb=40.0)

order_B_flop = _acting_order(table_B_flop, _St.FLOP, 9, -1)
# Pos-flop: SB -> BB -> (skip folded 6) -> 5 -> 4 -> 3 -> 2 -> 1 -> 0 (BTN)
# Ordem: [8, 7, 5, 4, 3, 2, 1, 0] (seat 6 pulado)
assert order_B_flop == [8, 7, 5, 4, 3, 2, 1, 0], order_B_flop
assert 6 not in order_B_flop


# (D) All-in player: excluido da ordem de acao.
allin_players = [
    _p(0, 'hero', stack=2000, is_hero=True, hole_cards=AK, pos=Position.BTN),
    _p(2, stack=2000),
    _p(6, 'AllIn', stack=0, all_in=True),         # all-in: is_active=True, is_all_in=True
    _p(7, stack=2000, pos=Position.BB),
    _p(8, stack=2000, pos=Position.SB),
]
table_D = _t(allin_players, hand='D', pot=200.0, dealer=0, sb=20.0, bb=40.0)
order_D = _acting_order(table_D, _St.PREFLOP, 9, -1)
# Seat 6 e all-in: excluido da ordem de acao.
assert 6 not in order_D, order_D


# (E) Hero fora da mesa (is_present=False): _acting_order ainda funciona para os outros.
table_E = _t([
    _p(0, '', stack=0, present=False),                  # hero assento vazio
    _p(2, stack=2000), _p(3, stack=2000), _p(4, stack=2000),
    _p(5, stack=2000),
    _p(7, stack=2000, pos=Position.BB),
    _p(8, stack=2000, pos=Position.SB),
], hand='E', pot=60.0, dealer=4, sb=20.0, bb=40.0)
order_E = _acting_order(table_E, _St.PREFLOP, 9, -1)
# Hero (seat 0) nao esta presente: nao esta na ordem.
assert 0 not in order_E
# Os outros formam a ordem normalmente.
assert len(order_E) >= 2

print("OK: distincao presenca vs fold (assento vazio exclui da posicao; fold exclui da ordem de acao; all-in tb).")


# ============================================================
# 12. Dealer sempre pela imagem do botao, NUNCA inferido das acoes
# ============================================================
# Cenario do usuario: "o dealer e sempre quem esta com a imagem do botao ja devidamente
# identificado". Validamos que quando dealer_position < 0 (botao nao detectado):
#   1. _acting_order devolve [] (nao tenta adivinhar a ordem)
#   2. is_turn e False (o motor nao diz "e a vez do heroi" sem saber o dealer)
#   3. build_table_view adiciona "botao do dealer" ao missing
# Mesmo que tenhamos um HandActionSummary completo com raises registrados, o motor NAO
# infere o dealer a partir de quem fez o ultimo raise.
# ============================================================

# Mesa sem botao detectado (dealer_position = -1), mas com raises no historico
no_dealer_players = [
    _p(0, 'hero', stack=2000, is_hero=True, hole_cards=AK),
    _p(2, 'B', stack=2000, bet=100),                 # fez um raise
    _p(5, 'E', stack=2000, bet=20),                 # SB
    _p(7, 'G', stack=2000, bet=40),                 # BB (apostas sem positions)
]
table_no_dealer = _t(no_dealer_players, hand='ND', pot=160.0, dealer=-1,
                     sb=20.0, bb=40.0)
# Ordem de acao: vazia (nao sabemos o dealer)
order_no_dealer = _acting_order(table_no_dealer, _St.PREFLOP, 9, -1)
assert order_no_dealer == [], \
    f"sem dealer detectado, _acting_order deve ser [], nao {order_no_dealer}"

# Mesmo com historico de acoes preenchido, is_turn e False
tracker_nd = StreetActionTracker(hand_id='ND', seat_step=-1, n_seats=9)
# Captura 1: sem apostas
table_nd_pre = _t([
    _p(0, 'hero', stack=2000, is_hero=True, hole_cards=AK),
    _p(2, 'B', stack=2000),
    _p(5, 'E', stack=2000, bet=20),
    _p(7, 'G', stack=2000, bet=40),
], hand='ND', pot=60.0, dealer=-1, sb=20.0, bb=40.0)
tracker_nd.feed(table_nd_pre)
tracker_nd.feed(table_no_dealer)
info_nd = build_hero_info(table_no_dealer, hand_actions=tracker_nd.summary,
                          n_seats=9, seat_step=-1)
# Como dealer = -1, _derive_is_turn retorna False imediatamente
assert info_nd.is_turn is False, \
    "sem dealer detectado, is_turn deve ser False (nao inferimos o dealer das acoes)"

# build_table_view adiciona "botao do dealer" ao missing
from pk_agent.strategy.state import build_table_view
view_nd = build_table_view(table_no_dealer,
                            hero_cards=AK, to_act=True, call_amount=100.0,
                            available_actions=[ActionType.FOLD, ActionType.CALL, ActionType.RAISE],
                            hand_actions=tracker_nd.summary)
assert "botao do dealer" in view_nd.missing, view_nd.missing

# Mesmo com to_act_override=True (deteccao visual do "vez do heroi"), o motor ainda
# sabe que o dealer nao foi detectado — o missing continua
view_nd2 = build_table_view(table_no_dealer,
                              hero_cards=AK, to_act=True, call_amount=100.0,
                              available_actions=[ActionType.FOLD, ActionType.CALL, ActionType.RAISE],
                              hand_actions=tracker_nd.summary)
assert "botao do dealer" in view_nd2.missing

print("OK: dealer sempre pela imagem do botao (sem dealer -> sem ordem, sem is_turn, missing declarado).")
