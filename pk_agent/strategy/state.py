"""
pk_agent/strategy/state.py
Normalizacao: do que o recognizer leu (core.models.TableInfo) para o que a decisao consome
(pk_agent.strategy.models.TableView).

A traducao e onde a honestidade do motor aparece. O recognizer le pot, pilhas, apostas, board,
dealer e blinds, mas nao le as cartas do heroi, nem a sequencia de acoes, nem quem foldou.
Cada lacuna vira uma entrada em TableView.missing, e o motor reduz a confianca e diz o que
faltou em vez de preencher o buraco com chute.
"""
from __future__ import annotations

from typing import List, Optional, Sequence

from core.models import Action, ActionType, Card, Player, Street, TableInfo
from core.street_actions import HandActionSummary
from pk_agent.strategy.models import HeroView, PlayerView, TableView

# Rotulos de posicao, do mais atras para a frente, por numero de jogadores na mesa.
POSITION_LABELS = {
    9: ["UTG", "UTG+1", "UTG+2", "MP", "HJ", "CO"],
    8: ["UTG", "UTG+1", "MP", "HJ", "CO"],
    7: ["UTG", "UTG+1", "HJ", "CO"],
    6: ["UTG", "HJ", "CO"],
    5: ["UTG", "CO"],
    4: ["CO"],
    3: ["CO"],
    2: [],
}


def assign_positions(players: Sequence[Player], dealer_seat: int, n_seats: int,
                     seat_step: int = -1) -> dict:
    """
    Rotula cada assento com a posicao. Mesma logica de core/blinds.py: a ordem de acao
    comeca no small blind e termina no big blind no pre-flop, e se inverte no pos-flop.

    Devolve {seat: rotulo}.
    """
    if dealer_seat < 0:
        return {}
    seated = {p.seat for p in players if p.is_present}
    order = [(dealer_seat + k * seat_step) % n_seats for k in range(1, n_seats + 1)]
    order = [s for s in order if s in seated]
    if len(order) < 2:
        return {}

    sb, bb = order[0], order[1]
    labels = POSITION_LABELS.get(len(order), [])
    result: dict = {sb: "SB", bb: "BB"}

    if dealer_seat in seated:
        result[dealer_seat] = "BTN"

    for seat, label in zip(order[2:2 + len(labels)], labels):
        result[seat] = label
    return result


def _current_street_actions(summary: Optional[HandActionSummary],
                            street: Street) -> tuple:
    """
    Extrai do HandActionSummary o trecho da street corrente (actions, last_aggressor,
    current_bet_to_match, confidence). Sem summary (None) devolve listas vazias; o caller
    sinaliza a falta em `missing`.
    """
    if summary is None or not summary.streets:
        return [], None, 0.0, 1.0
    # Procura a street corrente no resumo. Se houver varias (a mao ja passou de street), pega
    # a ULTIMA que casa com a street passada; se nenhuma casar, pega a ultima do resumo.
    matching = [s for s in summary.streets if s.street == street]
    sa = matching[-1] if matching else summary.streets[-1]
    return (list(sa.actions), summary.last_aggressor, summary.current_bet_to_match,
            sa.confidence)


def build_table_view(table: TableInfo, hero_cards: Optional[Sequence[Card]] = None,
                     to_act: bool = False, call_amount: float = 0.0,
                     available_actions: Optional[Sequence[ActionType]] = None,
                     players_remaining: Optional[int] = None,
                     prize_payouts: Optional[Sequence[float]] = None,
                     hand_actions: Optional[HandActionSummary] = None,
                     seat_step: int = -1) -> TableView:
    """
    Traduz a leitura da mesa para o estado do motor.

    hero_cards, to_act, call_amount, available_actions e hand_actions nao vem do recognizer
    hoje: sao os campos que faltam, e quem chama esta funcao decide como obte-los. O
    hand_actions (HandActionSummary) e construido pelo StreetActionTracker alimentado com as
    capturas da mao (ver core/street_actions.py); dele sai a sequencia de acoes da street
    corrente, o ultimo agressor e a aposta que o heroi precisa igualar.

    Se `table.hero` (HeroInfo) ja estiver populado por core/hero_info.py:build_hero_info,
    os parametros explicitos `to_act`, `call_amount` e `available_actions` sao ignorados —
    o HeroInfo e a fonte canonica. Caso contrario (HeroInfo vazio/None), os parametros
    explicitos sao usados como antes.
    """
    missing: List[str] = []
    street = {0: Street.PREFLOP, 3: Street.FLOP, 4: Street.TURN, 5: Street.RIVER}.get(
        len(table.community_cards), Street.PREFLOP)
    if len(table.community_cards) not in (0, 3, 4, 5):
        missing.append("board com numero de cartas invalido")

    positions = assign_positions(table.players, table.dealer_position,
                                 len(table.players) or 9, seat_step)

    hero_player = next((p for p in table.players if p.is_hero), None)
    if hero_player is None:
        # A SwC numera os assentos com o heroi no 0 (ver config/room_config.py): quando o
        # recognizer ainda nao marca quem e o heroi, o assento 0 e assumido.
        hero_player = next((p for p in table.players if p.seat == 0 and p.is_present), None)

    # O heroi e marcado no PlayerView. Sem isso ele entraria na propria lista de
    # adversarios: contaria como multiway, falsearia o heads-up e, numheroi com o maior
    # stack, o motor leria o perfil do heroi como se fosse do rival.
    players = [
        PlayerView(
            name=p.name,
            seat=p.seat,
            stack=p.stack,
            bet=p.current_bet,
            position=positions.get(p.seat),
            is_active=p.is_active,
            is_all_in=p.is_all_in,
            is_hero=hero_player is not None and p.seat == hero_player.seat,
        )
        for p in table.players
    ]

    # ---- Resolucao dos campos do heroi ----
    # Precedencia: table.hero (HeroInfo populado por build_hero_info) > parametros
    # explicitos > defaults. Quando hand_actions e fornecido sem table.hero, derivamos
    # os campos aqui mesmo (para nao obrigar o caller a chamar build_hero_info antes).
    hero_info = table.hero
    if hero_info is not None and hero_info.available_actions:
        # HeroInfo populado: usar como fonte canonica.
        final_hero_cards = list(hero_info.hole_cards) if hero_info.hole_cards else list(hero_cards or [])
        final_to_act = hero_info.is_turn
        final_call_amount = hero_info.call_amount
        final_available = list(hero_info.available_actions)
        final_min_raise = hero_info.min_raise
        final_max_raise = hero_info.max_raise
    elif hand_actions is not None:
        # Sem HeroInfo mas com hand_actions: derivar aqui. Para nao duplicar a logica do
        # core/hero_info.py, fazemos so o essencial (call_amount + is_turn + available).
        from core.hero_info import build_hero_info
        derived = build_hero_info(table, hand_actions=hand_actions,
                                   n_seats=len(table.players) or 9, seat_step=seat_step)
        if derived is not None:
            final_hero_cards = list(derived.hole_cards) if derived.hole_cards else list(hero_cards or [])
            final_to_act = derived.is_turn
            final_call_amount = derived.call_amount
            final_available = list(derived.available_actions)
            final_min_raise = derived.min_raise
            final_max_raise = derived.max_raise
        else:
            final_hero_cards = list(hero_cards or [])
            final_to_act = to_act
            final_call_amount = call_amount
            final_available = list(available_actions or [])
            final_min_raise = 0.0
            final_max_raise = 0.0
    else:
        # Sem HeroInfo nem hand_actions: parametros explicitos (backward-compat).
        final_hero_cards = list(hero_cards or [])
        final_to_act = to_act
        final_call_amount = call_amount
        final_available = list(available_actions or [])
        final_min_raise = (table.hero.min_raise if table.hero else 0.0)
        final_max_raise = (table.hero.max_raise if table.hero else 0.0)

    hero = HeroView(
        hole_cards=final_hero_cards,
        stack=hero_player.stack if hero_player else 0.0,
        bet=hero_player.current_bet if hero_player else 0.0,
        position=positions.get(hero_player.seat) if hero_player else None,
        seat=hero_player.seat if hero_player else -1,
        to_act=final_to_act,
        call_amount=final_call_amount,
        min_raise=final_min_raise,
        max_raise=final_max_raise,
        available_actions=final_available,
    )

    if not hero.hole_cards:
        missing.append("cartas do heroi")
    if not hero.to_act:
        missing.append("vez do heroi")
    if hero.call_amount <= 0 and not hero.to_act:
        missing.append("acao corrente da street")
    if table.dealer_position < 0:
        missing.append("botao do dealer")
    if players_remaining is None:
        missing.append("jogadores restantes no torneio")
    if not prize_payouts:
        missing.append("estrutura de premios")

    # Sequencia de acoes da street corrente (BET/RAISE/CALL/FOLD/...). Sem hand_actions,
    # o motor nao sabe quem apostou primeiro nem quantos raises ja houve: sinalizamos em
    # `missing` para a confianca da decisao cair como nos outros campos ausentes.
    actions, last_agg, bet_to_match, conf = _current_street_actions(hand_actions, street)
    if hand_actions is None:
        missing.append("sequencia de acoes da street")
    elif not actions:
        # Tem resumo mas a street corrente esta vazia: pode ser legtimo (todo mundo
        # checkou ate agora) ou captura perdida. So sinalizamos falta se houve agressor
        # lido na mesa mas nao no resumo (discordancia entre recognizer e deducao).
        bets_on_table = [p.current_bet for p in table.players
                         if p.is_active and p.current_bet > 0
                         and (hero_player is None or p.seat != hero_player.seat)]
        if bets_on_table:
            missing.append("sequencia de acoes da street")

    return TableView(
        street=street,
        pot=table.pot,
        board=list(table.community_cards),
        players=players,
        hero=hero,
        sb=table.sb_amount,
        bb=table.bb_amount,
        ante=table.ante,
        dealer_seat=table.dealer_position,
        seats=len(table.players) or 9,
        players_remaining=players_remaining,
        prize_payouts=list(prize_payouts) if prize_payouts else None,
        actions_this_street=actions,
        last_aggressor=last_agg,
        current_bet_to_match=bet_to_match,
        street_actions_confidence=conf,
        missing=missing,
    )
