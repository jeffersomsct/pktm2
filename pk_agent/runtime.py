"""Execucao compartilhada de uma captura do bot e do painel."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np

from core.models import Card, TableInfo
from pk_agent.strategy.engine import DecisionEngine
from pk_agent.strategy.models import TableView
from pk_agent.strategy.pipeline import DecisionResult, build_bot_view, evaluate_view
from rooms.poker_room import PokerRoom


@dataclass
class SnapshotResult:
    table: TableInfo
    view: TableView
    prediction: Optional[DecisionResult]


def process_snapshot(
    room: PokerRoom,
    engine: DecisionEngine,
    image: np.ndarray,
    title: Optional[str] = None,
    hero_cards_override: Optional[Sequence[Card]] = None,
) -> SnapshotResult:
    """Atualiza a sala e produz prognostico somente quando o bot esta pronto para agir."""
    table = room.update_table_state(image, title=title)
    view = build_bot_view(
        table,
        hero_cards=hero_cards_override,
        hand_actions=room.hand_actions,
        seat_step=room.config.seat_step,
        players_remaining=room.players_remaining,
    )
    prediction = (
        evaluate_view(view, engine)
        if view.hero.to_act and view.hero.hole_cards
        else None
    )
    return SnapshotResult(table=table, view=view, prediction=prediction)
