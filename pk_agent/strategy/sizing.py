"""
pk_agent/strategy/sizing.py
A matematica do pot: pot odds, MDF, alpha, sizing geometrico e razao de bluff.

Sao formulas fechadas, derivadas da aritmetica do pot. Nenhuma delas depende de modelo: e o
que permite ao motor dimensionar sem solver e sem chute.
"""
from __future__ import annotations

from typing import List, Tuple


def pot_odds_required(call: float, pot_before: float) -> float:
    """Equity minima para chamar: call / (pot + call)."""
    total = pot_before + call
    if total <= 0:
        return 0.0
    return call / total


def alpha(bet: float, pot: float) -> float:
    """Frequencia minima de fold para o bluff empatar: bet / (bet + pot)."""
    if bet + pot <= 0:
        return 0.0
    return bet / (bet + pot)


def bluff_share(bet: float, pot: float) -> float:
    """Fracao de bluff dentro do range que aposta: bet / (pot + 2*bet)."""
    if pot + 2 * bet <= 0:
        return 0.0
    return bet / (pot + 2 * bet)


def value_share(bet: float, pot: float) -> float:
    """Fracao de value dentro do range que aposta."""
    return 1.0 - bluff_share(bet, pot)


def mdf(pot: float, bet: float) -> float:
    """Minimum defense frequency: pot / (pot + bet)."""
    if pot + bet <= 0:
        return 0.0
    return pot / (pot + bet)


def spr(stack: float, pot: float) -> float:
    """Stack-to-pot ratio."""
    if pot <= 0:
        return float("inf")
    return stack / pot


def geometric_fraction(stack: float, pot: float, streets: int) -> float:
    """
    Fracao do pot a apostar em cada rua para entrar all-in na ultima, no sizing geometrico:
    f = ((2*SPR + 1)^(1/streets) - 1) / 2.
    """
    if streets <= 0 or pot <= 0:
        return 0.0
    ratio = spr(stack, pot)
    return ((2.0 * ratio + 1.0) ** (1.0 / streets) - 1.0) / 2.0


def geometric_schedule(stack: float, pot: float, streets: int) -> List[Tuple[float, float]]:
    """
    Sequencia de sizing geometrico: [(valor da aposta, pot depois), ...].
    A soma das apostas ate o fim e a stack toda, na ultima rua.
    """
    fraction = geometric_fraction(stack, pot, streets)
    schedule: List[Tuple[float, float]] = []
    current_pot = pot
    remaining = stack
    for street in range(streets):
        bet = fraction * current_pot
        bet = min(bet, remaining)
        remaining -= bet
        current_pot += bet * 2
        schedule.append((round(bet, 4), round(current_pot, 4)))
    return schedule


def streets_remaining(street_number: int) -> int:
    """Numero de streets de aposta que faltam: pre-flop = 4, flop = 3, turn = 2, river = 1."""
    return max(1, 4 - street_number)


def open_size_bb(pot_bb: float, big_blind: float, multiway: bool) -> float:
    """
    Raise de abertura padrao: 2,5 BB com pot odds normais; com antes, um pouco menor,
    porque o pot ja comeca maior e a fold equity fica mais barata.
    """
    if big_blind <= 0:
        return 2.5
    size = 2.5
    if pot_bb >= 2.0:      # antes em jogo
        size = 2.2
    if multiway:
        size += 0.3
    return round(size, 2)


def bet_size_bb(pot_bb: float, big_blind: float, street_number: int, aggressive: bool) -> float:
    """
    Tamanho de aposta pos-flop em fração do pot:
      - range do adversario "capped" (nao pode fazer 4-bet): aposta menor;
      - com vantagem de nuts: aposta maior;
      - geometrico: ~3/4 do pot quando se quer entrar all-in na ultima rua.
    """
    if street_number >= 3:
        return 1.0
    if street_number == 2:
        return 0.75 if aggressive else 0.66
    return 0.33 if aggressive else 0.5
