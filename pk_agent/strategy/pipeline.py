"""Pipeline compartilhado de normalizacao e decisao do agente."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from core.models import Card, TableInfo
from core.street_actions import HandActionSummary
from pk_agent.strategy.engine import DecisionEngine, EngineConfig
from pk_agent.strategy.models import Decision, TableView
from pk_agent.strategy.state import build_table_view


@dataclass
class DecisionResult:
    view: TableView
    decision: Decision
    audit: str


def create_decision_engine(
    *,
    prize_payouts: Optional[Sequence[float]] = None,
    players_remaining: Optional[int] = None,
) -> DecisionEngine:
    """Cria o motor com as configuracoes que o bot e o simulador compartilham."""
    return DecisionEngine(EngineConfig(
        game_format="mtt",
        prize_payouts=list(prize_payouts) if prize_payouts else None,
        players_remaining=players_remaining,
    ))


def evaluate_view(view: TableView, engine: DecisionEngine) -> DecisionResult:
    """Calcula decisao e trilha de auditoria para um estado ja normalizado."""
    from core.decision_explainer import explain_decision

    decision = engine.decide(view)
    return DecisionResult(
        view=view,
        decision=decision,
        audit=explain_decision(engine, view, decision),
    )


def build_bot_view(
    table: TableInfo,
    *,
    hero_cards: Optional[Sequence[Card]] = None,
    hand_actions: Optional[HandActionSummary] = None,
    seat_step: int = -1,
    players_remaining: Optional[int] = None,
    prize_payouts: Optional[Sequence[float]] = None,
) -> TableView:
    """Normaliza a leitura da mesa como o bot."""
    return build_table_view(
        table,
        hero_cards=hero_cards,
        to_act=table.hero.is_turn if table.hero else False,
        call_amount=table.hero.call_amount if table.hero else 0.0,
        available_actions=table.hero.available_actions if table.hero else None,
        hand_actions=hand_actions,
        seat_step=seat_step,
        players_remaining=players_remaining,
        prize_payouts=prize_payouts,
    )


