"""
pk_agent/strategy/models.py
Tipos do motor de decisao: o estado normalizado que a decisao consome e a decisao devolvida.

O estado normalizado nao e a captura: e o que a decisao precisa saber, separado do que o
recognizer apenas conseguiu ler. A diferenca entre os dois fica em TableView.missing, que
lista os campos que faltaram - e que, por isso,Alongam a confianca da saida.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from core.models import Action, ActionType, Card, Street


@dataclass
class PlayerView:
    """Um jogador visto pelo motor."""
    name: str
    seat: int
    stack: float = 0.0
    bet: float = 0.0
    position: Optional[str] = None      # 'UTG', 'HJ', 'CO', 'BTN', 'SB', 'BB'
    is_active: bool = True              # nao fez fold nesta mao
    is_all_in: bool = False
    is_hero: bool = False


@dataclass
class HeroView:
    """O heroi: as duas cartas, o investido e o que pode fazer."""
    hole_cards: List[Card] = field(default_factory=list)
    stack: float = 0.0
    bet: float = 0.0
    position: Optional[str] = None
    seat: int = -1
    to_act: bool = False
    call_amount: float = 0.0
    min_raise: float = 0.0
    max_raise: float = 0.0
    available_actions: List[ActionType] = field(default_factory=list)


@dataclass
class TableView:
    """Estado normalizado que o motor consome."""
    street: Street = Street.PREFLOP
    pot: float = 0.0
    board: List[Card] = field(default_factory=list)
    players: List[PlayerView] = field(default_factory=list)
    hero: HeroView = field(default_factory=HeroView)
    sb: float = 0.0
    bb: float = 0.0
    ante: float = 0.0
    dealer_seat: int = -1
    seats: int = 9
    players_remaining: Optional[int] = None      # quantos restam no torneio (eixo de fase)
    prize_payouts: Optional[List[float]] = None  # premios por posicao, 1o lugar primeiro
    # Sequencia de acoes da street corrente (BET/RAISE/CALL/FOLD/ALL_IN/POST_*). Vazia quando
    # ainda nao houve acao nesta street OU quando o caller nao alimentou o build_table_view com
    # o HandActionSummary da mao. Ver core/street_actions.py e pk_agent/strategy/state.py.
    actions_this_street: List[Action] = field(default_factory=list)
    # O ultimo a apostar/aumentar (ou all-in) na street corrente. None se ninguem apostou.
    last_aggressor: Optional[Action] = None
    # Maior aposta corrente nesta street: o que o heroi precisaria igualar. 0.0 se ninguem.
    current_bet_to_match: float = 0.0
    # Confianca da sequencia deduzida: cai quando capturas longe uma da outra escondem acoes
    # intermediarias (mais de um jogador mudou de estado na mesma captura). 1.0 = completa.
    street_actions_confidence: float = 1.0
    missing: List[str] = field(default_factory=list)

    # ---- Derivados ----

    @property
    def street_number(self) -> int:
        """0 pre-flop, 1 flop, 2 turn, 3 river."""
        return {Street.PREFLOP: 0, Street.FLOP: 1, Street.TURN: 2, Street.RIVER: 3}[self.street]

    @property
    def big_blind(self) -> float:
        return self.bb if self.bb > 0 else 1.0

    @property
    def hero_stack_bb(self) -> float:
        """Stack do heroi em big blinds."""
        return self.hero.stack / self.big_blind

    @property
    def effective_stack_bb(self) -> float:
        """Stack efetivo em big blinds: o menor entre o heroi e o maior adversario vivo."""
        rivals = [p.stack for p in self.players if not p.is_hero and p.is_active and p.stack > 0]
        if not rivals:
            return self.hero_stack_bb
        return min(self.hero.stack, max(rivals)) / self.big_blind

    @property
    def opponents(self) -> List[PlayerView]:
        return [p for p in self.players if not p.is_hero]

    @property
    def active_opponents(self) -> List[PlayerView]:
        return [
            p for p in self.opponents
            if p.is_active and (p.stack > 0 or p.is_all_in)
        ]

    @property
    def is_heads_up(self) -> bool:
        """Heads-up: dois jogadores na mesa com fichas."""
        return len(self.active_opponents) == 1

    @property
    def pot_before_action(self) -> float:
        """Pot ja com a aposta do heroi: base das pot odds."""
        return self.pot + self.hero.bet

    @property
    def has_aggressor(self) -> bool:
        """True se alguem apostou ou aumentou nesta street (o heroi esta reagindo, nao abrindo)."""
        return self.last_aggressor is not None

    @property
    def n_raises_this_street(self) -> int:
        """Quantos raises (incluindo open-raises pre-flop) ja ocorreram na street corrente."""
        return sum(1 for a in self.actions_this_street
                   if a.type in (ActionType.RAISE, ActionType.ALL_IN))


@dataclass
class DecisionOption:
    """Uma alternativa de acao, com o porquê e o quanto ela vale."""
    action: ActionType
    amount: float = 0.0
    ev_bb: float = 0.0
    rationale: str = ""
    confidence: float = 0.5


@dataclass
class Decision:
    """A saida do motor."""
    action: ActionType
    amount: float = 0.0
    options: List[DecisionOption] = field(default_factory=list)
    confidence: float = 0.0
    rationale: str = ""
    phase: str = ""
    depth_bb: float = 0.0
    missing: List[str] = field(default_factory=list)
    adjustments: List[str] = field(default_factory=list)

    @property
    def best(self) -> Optional[DecisionOption]:
        return max(self.options, key=lambda o: o.ev_bb) if self.options else None

    def to_dict(self) -> dict:
        """Forma serializavel, para a camada de execucao consumir depois."""
        return {
            "action": self.action.value,
            "amount": self.amount,
            "confidence": round(self.confidence, 3),
            "rationale": self.rationale,
            "phase": self.phase,
            "depth_bb": round(self.depth_bb, 2),
            "missing": list(self.missing),
            "adjustments": list(self.adjustments),
            "options": [
                {
                    "action": o.action.value,
                    "amount": o.amount,
                    "ev_bb": round(o.ev_bb, 3),
                    "confidence": round(o.confidence, 3),
                    "rationale": o.rationale,
                }
                for o in self.options
            ],
        }
