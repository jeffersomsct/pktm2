"""
core/hero_info.py
Monta o HeroInfo a partir do TableInfo + HandActionSummary.

O recognizer e atomico por captura: le pot, pilhas, apostas, board, dealer e (com a mudanca
do usuario) as cartas do heroi. Ele nao sabe se e a vez do heroi, nem quais acoes estao
disponiveis, nem quanto e o call. Esses campos dependem do historico da mao — exatamente
o que o HandActionSummary (core/street_actions.py) ja deduz.

Esta camada junta os dois: dado o estado instantaneo (TableInfo) e o historico (HandActionSummary),
monta o HeroInfo que o motor de decisao consome via build_table_view.

Regras do poker consideradas:
  - Sem aposta na mesa (call_amount == 0): hero pode CHECK ou BET/RAISE (com fichas).
  - Com aposta na mesa (call_amount > 0): hero pode FOLD, CALL ou RAISE.
  - Quando o call_amount >= stack do hero: CALL vira ALL_IN e RAISE nao esta disponivel.
  - min_raise = max(big_blind, ultimo_raise_amount) — regra padrao do poker.
  - max_raise = stack_total do hero (current_bet + stack) — all-in.
  - is_turn: derivado da ordem de acao a partir do dealer (heuristica enquanto a deteccao
    visual do botao de acao nao esta disponivel).
"""
from __future__ import annotations

from typing import List, Optional

from core.models import ActionType, HeroInfo, Player, Street, TableInfo
from core.street_actions import HandActionSummary


# ============================================================
# Helpers de estado
# ============================================================

def _street_of(n_cards: int) -> Street:
    return {0: Street.PREFLOP, 3: Street.FLOP, 4: Street.TURN, 5: Street.RIVER}.get(
        n_cards, Street.PREFLOP)


def _hero_player(table: TableInfo) -> Optional[Player]:
    """O Player do heroi: marcado por is_hero, ou assento 0 se presente (convencao SwC)."""
    hero = next((p for p in table.players if p.is_hero), None)
    if hero is not None:
        return hero
    return next((p for p in table.players if p.seat == 0 and p.is_present), None)


def _bet_to_match(table: TableInfo, hand_actions: Optional[HandActionSummary],
                  street: Street) -> float:
    """
    A maior aposta corrente nesta street (o que o hero precisaria igualar). Usa o
    HandActionSummary quando disponivel — ele ja computa o last_aggressor. Senao cai no
    maximo de current_bet entre os adversarios ativos (apenas o que o snapshot permite ver).
    """
    if hand_actions is not None and hand_actions.streets:
        return hand_actions.current_bet_to_match
    bets = [float(p.current_bet) for p in table.players
            if p.is_active and float(p.current_bet) > 0
            and not getattr(p, 'is_hero', False)]
    return max(bets) if bets else 0.0


def _last_raise_delta(hand_actions: Optional[HandActionSummary],
                      street: Street, bb_amount: float) -> float:
    """
    O tamanho do ultimo raise (diferenca sobre a aposta anterior) na street corrente.
    Usado para calcular o min_raise do proximo raise. Sem historico, usa o big_blind.
    """
    if hand_actions is None or not hand_actions.streets:
        return bb_amount
    matching = [s for s in hand_actions.streets if s.street == street]
    sa = matching[-1] if matching else hand_actions.streets[-1]
    raises = [a for a in sa.actions
              if a.type in (ActionType.RAISE, ActionType.ALL_IN, ActionType.BET)]
    if not raises:
        return bb_amount

    last_amount = float(raises[-1].amount)

    # Pre-flop: o "aposta anterior" e o BB postado
    if street == Street.PREFLOP and len(raises) == 1:
        posts = [a for a in sa.actions if a.type == ActionType.POST_BB]
        if posts:
            return max(last_amount - float(posts[-1].amount), bb_amount)
        # Sem POST_BB no historico (primeira captura perdeu o post): assume bb_amount
        return max(last_amount - bb_amount, bb_amount)

    # Pos-flop primeira aposta (BET): delta = amount inteiro
    if len(raises) == 1:
        return max(last_amount, bb_amount)

    # Raise sobre raise: delta = amount_final - amount_anterior
    prev_amount = float(raises[-2].amount)
    return max(last_amount - prev_amount, bb_amount)


def _acting_order(table: TableInfo, street: Street, n_seats: int,
                  seat_step: int) -> List[int]:
    """
    Ordem de acao a partir do dealer, considerando so jogadores ativos. Pre-flop comeca
    apos o BB (UTG); pos-flop comeca no SB (ou primeiro ativo apos o dealer).
    """
    if table.dealer_position < 0:
        return []
    active = {p.seat for p in table.players if p.is_present and p.is_active}
    if len(active) < 2:
        return []

    raw = [(table.dealer_position + k * seat_step) % n_seats
           for k in range(1, n_seats + 1)]
    seated_order = [s for s in raw if s in active]
    if len(seated_order) < 2:
        return []

    # Pre-flop: UTG (depois do BB) primeiro; SB e BB por ultimo
    if street == Street.PREFLOP:
        return seated_order[2:] + seated_order[:2]
    # Pos-flop: SB (ou primeiro ativo) primeiro
    return seated_order


def _derive_is_turn(table: TableInfo, hand_actions: Optional[HandActionSummary],
                    street: Street, hero_seat: int, n_seats: int,
                    seat_step: int) -> bool:
    """
    Heuristica: 'e a vez do heroi?' baseada na ordem de acao e no historico da street.

    Sem hand_actions, nao da para saber — devolve False (o motor emite 'missing vez do heroi').
    Com hand_actions, encontra o ultimo agressor (ou a primeira acao da street se nao houver
    agressor) e percorre a ordem de acao a partir dele ate achar o proximo ativo que ainda
    nao agiu nesta rodada.
    """
    if hand_actions is None or not hand_actions.streets:
        return False
    if table.dealer_position < 0:
        return False

    matching = [s for s in hand_actions.streets if s.street == street]
    sa = matching[-1] if matching else hand_actions.streets[-1]

    order = _acting_order(table, street, n_seats, seat_step)
    if not order or hero_seat not in order:
        return False

    actions_in_street = sa.actions
    if not actions_in_street:
        # Ninguem agiu — o primeiro da ordem esta para agir
        return order[0] == hero_seat

    # Quem ja agiu nesta rodada (apos o ultimo agressor, ou desde o inicio se nao houver agressor)
    last_agg_index = -1
    for i in range(len(actions_in_street) - 1, -1, -1):
        if actions_in_street[i].type in (ActionType.BET, ActionType.RAISE, ActionType.ALL_IN):
            last_agg_index = i
            break
    if last_agg_index < 0:
        # Sem agressor: a "rodada" comeca do inicio da street
        acted_this_round = {a.seat for a in actions_in_street}
        last_actor = actions_in_street[-1].seat
    else:
        # Apos o ultimo agressor: agressor conta como "agiu nesta rodada"
        acted_this_round = {actions_in_street[i].seat for i in range(last_agg_index, len(actions_in_street))}
        last_actor = actions_in_street[-1].seat

    try:
        idx = order.index(last_actor)
    except ValueError:
        # Ultimo ator nao esta mais na ordem (foldou ou saiu): usar o primeiro ativo
        return order[0] == hero_seat and hero_seat not in acted_this_round

    # Procurar o proximo ativo na ordem que ainda nao agiu nesta rodada
    for offset in range(1, len(order) + 1):
        next_seat = order[(idx + offset) % len(order)]
        if next_seat == hero_seat:
            # So e a vez do hero se ele ainda nao agiu apos o ultimo agressor
            return hero_seat not in acted_this_round
        if next_seat in acted_this_round:
            continue
        return False
    return False


def _available_actions(call_amount: float, hero_stack: float, hero_current_bet: float,
                      street: Street, min_raise_total: float,
                      max_raise_total: float, is_turn: bool,
                      hero_is_all_in: bool = False) -> List[ActionType]:
    """
    Lista de ActionType que o hero pode escolher, conforme as regras do poker.

    - Sem aposta (call_amount == 0): CHECK e BET/RAISE.
    - Com aposta (call_amount > 0): FOLD, CALL, RAISE (ou ALL_IN se stack insuficiente).
    - Se o hero nao tem fichas para o min_raise, RAISE sai da lista.
    - Se o hero ja esta all-in, nao pode agir mais (waiting): lista vazia.
    """
    if not is_turn or hero_is_all_in:
        return []

    actions: List[ActionType] = []

    if call_amount <= 0:
        actions.append(ActionType.CHECK)
        if hero_stack > 0:
            # Pre-flop: o "open" e tecnicamente um RAISE sobre o BB. Pos-flop: BET.
            if street == Street.PREFLOP:
                actions.append(ActionType.RAISE)
            else:
                actions.append(ActionType.BET)
        return actions

    # Tem aposta para igualar
    actions.append(ActionType.FOLD)
    if call_amount >= hero_stack:
        # Stack insuficiente para igualar sem all-in
        actions.append(ActionType.ALL_IN)
    else:
        actions.append(ActionType.CALL)
        # RAISE disponivel apenas se o hero tem fichas para o min_raise_total
        if max_raise_total >= min_raise_total > 0:
            actions.append(ActionType.RAISE)

    return actions


# ============================================================
# API publica
# ============================================================

def build_hero_info(table: TableInfo,
                    hand_actions: Optional[HandActionSummary] = None,
                    n_seats: int = 9, seat_step: int = -1,
                    to_act_override: Optional[bool] = None) -> Optional[HeroInfo]:
    """
    Monta o HeroInfo a partir do TableInfo + HandActionSummary.

    Args:
        table: estado bruto da mesa (com players, community_cards, dealer_position, blinds).
            O hero e identificado por is_hero=True ou, na falta, pelo assento 0 presente
            (convencao SwC).
        hand_actions: historico da mao ate esta captura (HandActionSummary). Sem ele, e
            impossivel saber quem apostou e em que ordem — call_amount e is_turn ficam
            aproximados pelo que o snapshot mostra.
        n_seats, seat_step: geometria da mesa (vem da RoomConfig).
        to_act_override: True/False se o chamador tem deteccao visual do "vez do heroi".
            Quando None, deriva da ordem de acao via hand_actions.

    Returns:
        HeroInfo populado, ou None se nao houver heroi na mesa (assento 0 vazio e ninguem
        marcado como is_hero).
    """
    hero_player = _hero_player(table)
    if hero_player is None:
        return None

    street = _street_of(len(table.community_cards))
    bet_to_match = _bet_to_match(table, hand_actions, street)
    hero_bet = float(hero_player.current_bet)
    hero_stack = float(hero_player.stack)
    call_amount = max(0.0, bet_to_match - hero_bet)

    # min_raise: aposta final minima para um raise
    bb_amount = float(table.bb_amount) if table.bb_amount > 0 else 1.0
    last_raise_delta = _last_raise_delta(hand_actions, street, bb_amount)
    min_raise_total = bet_to_match + last_raise_delta            # aposta final minima
    min_raise_increment = max(min_raise_total - hero_bet, bb_amount)  # quanto o hero poe a mais

    # max_raise: all-in (stack + aposta corrente do hero)
    max_raise_total = hero_stack + hero_bet

    # is_turn
    if to_act_override is not None:
        is_turn = bool(to_act_override)
    else:
        is_turn = _derive_is_turn(table, hand_actions, street,
                                   hero_player.seat, n_seats, seat_step)

    available = _available_actions(call_amount, hero_stack, hero_bet, street,
                                   min_raise_total, max_raise_total, is_turn,
                                   hero_is_all_in=bool(hero_player.is_all_in))

    # Se o motor nao teria nenhuma acao (ex.: hero ja all-in), is_turn vira False
    if not available:
        is_turn = False

    return HeroInfo(
        seat=hero_player.seat,
        hole_cards=list(hero_player.hole_cards),
        is_turn=is_turn,
        available_actions=available,
        min_raise=max(0.0, min_raise_increment),
        max_raise=max(0.0, max_raise_total),
        call_amount=call_amount,
    )
