"""
pk_agent/strategy/phases.py
Classificacao do estado em fase de torneio e regime de stack.

Dois eixos independentes, como a pesquisa mostra: a profundidade em big blinds (o que decide
se o jogo e pre-flop, push/fold ou pos-flop) e a posicao no torneio (quanto aquele pre-flop
vale em dinheiro). A profundidade vem sempre do estado; a posicao do torneio so quando o numero
de jogadores restantes e o estrutura de premios existem.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import List, Optional

from pk_agent.strategy.models import TableView


class TournamentPhase(Enum):
    EARLY = "inicial"
    MIDDLE = "media"
    SHORT_STACK = "stack curto"
    BUBBLE = "bolha"
    MONEY = "no dinheiro"
    FINAL_TABLE = "mesa final"
    HEADS_UP = "heads-up"


class StackRegime(Enum):
    DEEP = "fundo"          # jogo pos-flop normal
    MEDIUM = "medio"        # raise normal, antes pressionando
    SHORT = "curto"         # estrategia mista: shove e raise
    PUSH_FOLD = "push/fold" # so shove ou fold


# Profundidades que separam os regimes (big blinds). A virada para push/fold puro e
#uled por volta de 8 BB, e a estrategia mista ocupa a faixa de 8 a 18 BB.
PUSH_FOLD_MAX_BB = 8.0
SHORT_MAX_BB = 18.0
MEDIUM_MAX_BB = 30.0

# Limiares do segundo eixo (posicao no torneio).
MONEY_BOUNDARY = 0.30      # fracao do field ainda no prize pool
FINAL_TABLE_SEATS = 9


@dataclass
class PhaseAssessment:
    """A classificacao do estado, com o que o motor precisa saber depois."""
    phase: TournamentPhase
    regime: StackRegime
    depth_bb: float
    effective_depth_bb: float
    ante_bb: float
    is_heads_up: bool
    label: str
    notes: List[str]

    @property
    def is_money_phase(self) -> bool:
        return self.phase in (TournamentPhase.MONEY, TournamentPhase.FINAL_TABLE, TournamentPhase.BUBBLE)


def classify(table: TableView) -> PhaseAssessment:
    """
    Classifica o estado. Quando o numero de jogadores restantes nao existe, a fase cai no
    regime de stack - que, sozinho, ainda permite a decisao, so que sem icm.
    """
    notes: List[str] = []
    depth = table.hero_stack_bb
    eff = table.effective_stack_bb
    ante_bb = (table.ante / table.big_blind) if table.big_blind else 0.0
    heads_up = table.is_heads_up

    regime = (
        StackRegime.PUSH_FOLD if eff <= PUSH_FOLD_MAX_BB
        else StackRegime.SHORT if eff <= SHORT_MAX_BB
        else StackRegime.MEDIUM if eff <= MEDIUM_MAX_BB
        else StackRegime.DEEP
    )

    phase = _phase_by_tournament(table, notes)
    if phase is None:
        phase = (
            TournamentPhase.SHORT_STACK if eff <= SHORT_MAX_BB
            else TournamentPhase.MIDDLE if eff <= MEDIUM_MAX_BB
            else TournamentPhase.EARLY
        )
        notes.append("fase de torneio indeterminada: usando o regime de stack")

    if heads_up:
        phase = TournamentPhase.HEADS_UP
        notes.append("heads-up: sem icm e com posicao invertida")

    return PhaseAssessment(
        phase=phase,
        regime=regime,
        depth_bb=round(depth, 2),
        effective_depth_bb=round(eff, 2),
        ante_bb=round(ante_bb, 3),
        is_heads_up=heads_up,
        label=phase.value,
        notes=notes,
    )


def _phase_by_tournament(table: TableView, notes: List[str]) -> Optional[TournamentPhase]:
    """
    Fase pelo eixo do torneio. Precisa do numero de jogadores restantes; sem ele (ou sem a
    estrutura de premios) o motor roda sem icm e sinaliza isso.
    """
    remaining = table.players_remaining
    if remaining is None:
        return None
    paid = len(table.prize_payouts) if table.prize_payouts else 0
    # A bolha no dinheiro e o caso mais apertado: o proximo eliminado nao recebe premio.
    if paid and remaining == paid + 1:
        return TournamentPhase.BUBBLE
    if remaining <= FINAL_TABLE_SEATS:
        return TournamentPhase.FINAL_TABLE
    if paid and remaining <= paid:
        return TournamentPhase.MONEY
    if paid:
        notes.append(f"{remaining} jogadores restantes, {paid} pagos")
    return None
