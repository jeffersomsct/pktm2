"""
pk_agent/strategy/icm.py
ICM: quanto vale, em dinheiro, cada chip - e quanto custa perder.

O Independent Chip Model traduz pilhas em participacao no prize pool. A formula e a de
Malmuth-Harville, uma recorrencia sobre quem fica com o primeiro premio: a cada rodada, o
jogador com a maior chance de terminar primeiro leva o primeiro premio, e o resto divide os
premios seguintes.

Duas convencoes importam e valem para todos os calculos:

  - quem busta continua ocupando uma vaga de premio. Com mais jogadores que premios, a
    estrutura e completada com zeros no fim (quem esta fora do dinheiro recebe zero), e quem
    busta no fim fica com a ultima vaga - que e zero se estiver fora do dinheiro;
  - o bubble factor e calculado contra um adversario especifico, porque o premio que voce
    ganha depende de QUEM voce elimina.

Sem estrutura de premios nao ha icm, e o motor nao finge que ha: o calculo devolve
available=False e a decisao sai marcada como chip-EV.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import List, Optional, Sequence


@dataclass
class ICMResult:
    """O resultado do icm para uma situacao concreta."""
    equity: float = 0.0              # valor esperado em dinheiro do heroi
    bubble_factor: float = 1.0       # razao de perda por stack contra ganho por eliminacao
    required_equity: float = 0.5     # BF/(BF+1)
    risk_premium: float = 0.0        # quanto a exigencia fica acima do chip-EV
    available: bool = False
    note: str = ""


class ICMCalculator:
    """
    Calculadora de icm sobre uma estrutura de premios (1o lugar primeiro).

    payouts[0] e o premio do primeiro lugar; o ultimo e o do ultimo pagando.
    """
    def __init__(self, payouts: Optional[Sequence[float]] = None):
        self.payouts = [float(p) for p in payouts] if payouts else []

    @property
    def available(self) -> bool:
        return len(self.payouts) >= 2

    @lru_cache(maxsize=None)
    def _equity_of_first(self, stacks: Tuple[float, ...], payouts: Tuple[float, ...]) -> float:
        """Valor esperado do jogador na posicao 0, com a recorrencia de Malmuth-Harville."""
        n = len(stacks)
        if n == 1:
            return payouts[0]
        total = sum(stacks)
        if total <= 0:
            return 0.0
        ev = 0.0
        for i in range(n):
            share = stacks[i] / total
            if i == 0:
                ev += share * payouts[0]
            else:
                rest = stacks[:i] + stacks[i + 1:]
                ev += share * self._equity_of_first(rest, payouts[1:])
        return ev

    def _padded(self, n_players: int) -> List[float]:
        """Estrutura de premios com o tamanho da mesa: quem esta fora do dinheiro recebe zero."""
        payouts = list(self.payouts[:n_players])
        if len(payouts) < n_players:
            payouts += [0.0] * (n_players - len(payouts))
        return payouts

    def equity(self, stacks: Sequence[float], index: int = 0) -> float:
        """
        Valor esperado em dinheiro do jogador de indice indicado, com as pilhas informadas.
        Com mais jogadores que premios, o excedente fica fora do dinheiro.
        """
        if not self.available:
            raise ValueError("icm sem estrutura de premios")
        stacks = [float(s) for s in stacks]
        n = len(stacks)
        payouts = self._padded(n)
        if index == 0:
            return self._equity_of_first(tuple(stacks), tuple(payouts))
        total = sum(stacks)
        if total <= 0:
            return 0.0
        ev = 0.0
        for i in range(n):
            if i == index:
                continue
            share = stacks[i] / total
            rest = stacks[:i] + stacks[i + 1:]
            ev += share * (payouts[0] + self._equity_of_first(rest, payouts[1:]))
        return ev

    def equity_if_busted(self, stacks: Sequence[float]) -> float:
        """Valor que um jogador eliminado recebe agora: a ultima vaga de premio da estrutura."""
        stacks = [float(s) for s in stacks]
        return self._padded(len(stacks))[-1]

    def equity_if_opponent_busted(self, stacks: Sequence[float], opponent_index: int) -> float:
        """Valor do heroi se o adversario indicado for eliminado agora."""
        stacks = [float(s) for s in stacks]
        zeroed = list(stacks)
        zeroed[opponent_index] = 0.0
        return self.equity(zeroed, 0)

    def bubble_factor(self, stacks: Sequence[float], hero_index: int = 0,
                      opponent_index: int = 1) -> float:
        """
        BF = (equidade perdida ao ser eliminado) / (equidade ganha ao eliminar o adversario).
        Com BF = 1 o jogo volta a ser chip-EV puro - que e o caso de heads-up.
        """
        stacks = [float(s) for s in stacks]
        if len(stacks) < 2:
            return 1.0
        ev_now = self.equity(stacks, hero_index)
        ev_busted = self.equity_if_busted(stacks)
        ev_after = self.equity_if_opponent_busted(stacks, opponent_index)
        loss = ev_now - ev_busted
        gain = ev_after - ev_now
        if gain <= 0:
            return 1.0
        return max(loss / gain, 0.0)

    def assess(self, stacks: Sequence[float], hero_index: int = 0, opponent_index: int = 1,
               chip_equity_required: float = 0.5) -> ICMResult:
        """
        Junta icm e chip-EV: a exigencia final e o maximo das duas, e o risk premium e a
        diferenca entre elas.
        """
        if not self.available:
            return ICMResult(0.0, 1.0, chip_equity_required, 0.0, False,
                             "sem estrutura de premios: rodando em chip-EV")
        bf = self.bubble_factor(stacks, hero_index, opponent_index)
        required = bf / (bf + 1.0)
        return ICMResult(
            equity=round(self.equity(stacks, hero_index), 4),
            bubble_factor=round(bf, 4),
            required_equity=round(required, 4),
            risk_premium=round(required - chip_equity_required, 4),
            available=True,
        )
