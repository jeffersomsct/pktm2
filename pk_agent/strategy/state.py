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

from core.models import ActionType, Card, Player, Street, TableInfo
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


def build_table_view(table: TableInfo, hero_cards: Optional[Sequence[Card]] = None,
                     to_act: bool = False, call_amount: float = 0.0,
                     available_actions: Optional[Sequence[ActionType]] = None,
                     players_remaining: Optional[int] = None,
                     prize_payouts: Optional[Sequence[float]] = None,
                     seat_step: int = -1) -> TableView:
    """
    Traduz a leitura da mesa para o estado do motor.

    hero_cards, to_act, call_amount e available_actions nao vem do recognizer hoje: sao os
    campos que faltam, e quem chama esta funcao decide como obte-los.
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
    hero = HeroView(
        hole_cards=list(hero_cards or []),
        stack=hero_player.stack if hero_player else 0.0,
        bet=hero_player.current_bet if hero_player else 0.0,
        position=positions.get(hero_player.seat) if hero_player else None,
        seat=hero_player.seat if hero_player else -1,
        to_act=to_act,
        call_amount=call_amount,
        min_raise=(table.hero.min_raise if table.hero else 0.0),
        max_raise=(table.hero.max_raise if table.hero else 0.0),
        available_actions=list(available_actions or []),
    )

    if not hero.hole_cards:
        missing.append("cartas do heroi")
    if not to_act:
        missing.append("vez do heroi")
    if call_amount <= 0 and not to_act:
        missing.append("acao corrente da street")
    if table.dealer_position < 0:
        missing.append("botao do dealer")
    if players_remaining is None:
        missing.append("jogadores restantes no torneio")
    if not prize_payouts:
        missing.append("estrutura de premios")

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
        missing=missing,
    )
