"""Testes da validacao e simulacao do dashboard local."""
from _common import ROOT  # noqa: F401

from types import SimpleNamespace

import numpy as np

from core.models import ActionType, Card, HeroInfo, Player, TableInfo
from dashboard import _build_view, _evaluate_state
from pk_agent.runtime import process_snapshot
from pk_agent.strategy.pipeline import create_decision_engine, evaluate_view

assert (ROOT / "bot.py").exists()


def _state():
    return {
        "hand_id": "simulada",
        "pot": 120,
        "small_pot": 0,
        "sb": 5,
        "bb": 10,
        "ante": 0,
        "dealer_seat": 8,
        "players_remaining": 20,
        "prize_payouts": [100, 50, 25],
        "board": [],
        "players": [
            {"name": "Hero", "seat": 0, "stack": 1000, "bet": 10, "active": True},
            {"name": "Rival", "seat": 8, "stack": 1000, "bet": 10, "active": True},
        ],
        "actions_known": True,
        "actions": [],
        "hero": {
            "seat": 0,
            "hole_cards": ["AS", "KH"],
            "to_act": True,
            "call_amount": 0,
            "min_raise": 10,
            "max_raise": 1000,
            "available_actions": ["CHECK", "BET", "RAISE", "FOLD", "CALL", "ALL_IN"],
        },
    }


state = _state()
view = _build_view(state)
assert view.is_heads_up
assert view.street.value == "Pre-Flop"

result = _evaluate_state(state)
assert result["decision"]["action"] in {"FOLD", "CHECK", "RAISE", "ALL_IN"}
assert result["decision"]["options"]
assert result["state"]["active_opponents"] == 1
assert result["decision"]["missing"] == []

# A captura do bot e a simulacao do painel chegam a mesma decisao pelo pipeline comum.
table = TableInfo(
    hand="simulada",
    pot=120,
    small_pot=0,
    dealer_position=8,
    players=[
        Player(name="Hero", seat=0, stack=1000, current_bet=10, is_hero=True),
        Player(name="Rival", seat=8, stack=1000, current_bet=10),
    ] + [
        Player(name="", seat=seat, stack=0, is_present=False, is_active=False)
        for seat in range(1, 8)
    ],
    sb_amount=5,
    bb_amount=10,
    hero=HeroInfo(
        seat=0,
        hole_cards=[Card(rank="A", suit="S"), Card(rank="K", suit="H")],
        is_turn=True,
        available_actions=[
            ActionType.CHECK, ActionType.BET, ActionType.RAISE,
            ActionType.FOLD, ActionType.CALL, ActionType.ALL_IN,
        ],
        min_raise=10,
        max_raise=1000,
    ),
)
class FakeRoom:
    config = SimpleNamespace(seat_step=-1)
    hand_actions = None
    players_remaining = None

    def update_table_state(self, image, title=None):
        _ = (image, title)
        return table


bot_result = process_snapshot(
    FakeRoom(),
    create_decision_engine(),
    np.zeros((1, 1, 3), dtype=np.uint8),
    title="teste",
)
simulator_result = evaluate_view(
    _build_view({
        **state,
        "actions_known": False,
        "players_remaining": None,
        "prize_payouts": None,
    }),
    create_decision_engine(),
)
assert bot_result.view.hero.hole_cards == simulator_result.view.hero.hole_cards
assert bot_result.prediction is not None
assert bot_result.prediction.decision.to_dict() == simulator_result.decision.to_dict()

class WaitingRoom(FakeRoom):
    def update_table_state(self, image, title=None):
        _ = (image, title)
        table.hero.is_turn = False
        return table


waiting = process_snapshot(
    WaitingRoom(),
    create_decision_engine(),
    np.zeros((1, 1, 3), dtype=np.uint8),
)
assert waiting.prediction is None

# O pot secundario e apresentado, mas nao entra no calculo de EV do motor.
with_side_pot = _state()
with_side_pot["small_pot"] = 40
side_pot_result = _evaluate_state(with_side_pot)
assert "pot secundario nao modelado" in side_pot_result["decision"]["missing"]
assert side_pot_result["decision"]["confidence"] < result["decision"]["confidence"]

# Adicionar um jogador na mao altera o numero de adversarios que o agente considera.
three_way = _state()
three_way["players"].append(
    {"name": "Terceiro", "seat": 4, "stack": 800, "bet": 10, "active": True}
)
assert len(_build_view(three_way).active_opponents) == 2
three_way["players"].append(
    {"name": "All-in", "seat": 5, "stack": 0, "bet": 100, "active": True, "all_in": True}
)
assert len(_build_view(three_way).active_opponents) == 3

# Cartas ausentes sao uma limitacao explicita, nao uma previsao com cartas inventadas.
no_hole_cards = _state()
no_hole_cards["hero"]["hole_cards"] = []
blocked = _evaluate_state(no_hole_cards)
assert blocked["decision"]["confidence"] == 0
assert "cartas do heroi" in blocked["decision"]["missing"]
assert not blocked["decision"]["options"]

duplicate_cards = _state()
duplicate_cards["board"] = ["AS", "2H", "3D"]
try:
    _build_view(duplicate_cards)
except ValueError as exc:
    assert "mais de uma vez" in str(exc)
else:
    raise AssertionError("Cartas repetidas deveriam ser rejeitadas")

print("dashboard: leitura, simulacao e validacao ok")
