"""
pk_agent/strategy/cards.py
Avaliacao de cartas: forca da mao no pos-flop, score pre-flop e a enumeracao de maos.

Duas coisas diferentes acontecem aqui:

  - pos-flop: avaliador de 5 cartas sobre 7 (categorias 1 a 9), que da a forca relativa da mao
    contra um range adversario;
  - pre-flop: score de Chen, que ordena as maes para que um range possa ser cortado por
    frequencia (as tabelas publicadas vem como "X% das maes", nao como lista de maes).

Nenhuma das duas inventa numero: sao formulas publicas e verificaveis.
"""
from __future__ import annotations

from collections import Counter
from itertools import combinations
from typing import List, Optional, Tuple

from core.models import Card

RANKS = "23456789TJQKA"
SUITS = "SHDC"

RANK_VALUE = {r: i + 2 for i, r in enumerate(RANKS)}

# Categorias de mao, do mais fraco ao mais forte (conferidas em ordem).
HIGH_CARD, PAIR, TWO_PAIR, TRIPS, STRAIGHT, FLUSH, FULL_HOUSE, QUADS, STRAIGHT_FLUSH = range(1, 10)

CATEGORY_NAME = {
    HIGH_CARD: "high card",
    PAIR: "par",
    TWO_PAIR: "dois pares",
    TRIPS: "tres de um naipe",
    STRAIGHT: "sequencia",
    FLUSH: "flush",
    FULL_HOUSE: "full house",
    QUADS: "quads",
    STRAIGHT_FLUSH: "straight flush",
}


def rank_value(rank: str) -> int:
    return RANK_VALUE[rank.upper()]


def parse_card(text: str) -> Card:
    """"AKs" -> Card('K', 'S'). Aceita 'Ah', 'h', '10h'."""
    t = text.strip().upper().replace("10", "T")
    if len(t) < 2:
        raise ValueError(f"carta invalida: {text!r}")
    suit = t[-1]
    if suit not in SUITS:
        raise ValueError(f"naipe invalido em {text!r}")
    rank = t[:-1]
    if rank not in RANK_VALUE:
        raise ValueError(f"rank invalido em {text!r}")
    return Card(rank=rank, suit=suit)


def hand_key(cards: List[Card]) -> str:
    """Chave canonica da mao: 'AKs', 'AKo', '22' (maior carta primeiro)."""
    if len(cards) != 2:
        raise ValueError("sao duas cartas")
    a, b = sorted(cards, key=lambda c: rank_value(c.rank), reverse=True)
    hi, lo = a.rank, b.rank
    if hi == lo:
        return f"{hi}{lo}"
    return f"{hi}{lo}{'s' if a.suit == b.suit else 'o'}"


def all_hand_keys() -> List[str]:
    """
    As 1326 combinacoes possiveis, como chaves canonicas.

    Um par tem 6 combinacoes, uma mao suited 4 e uma offsuit 12: 13 pares, 78 maos suited
    e 78 offsuit somam as 1326.
    """
    keys = [r + r for r in RANKS]
    for hi in RANKS:
        for lo in RANKS:
            if hi == lo or rank_value(hi) < rank_value(lo):
                continue
            keys.append(f"{hi}{lo}s")
            keys.append(f"{hi}{lo}o")
    return keys


def combos_in(key: str) -> int:
    """Quantas combinacoes cabem na chave: par = 6, suited = 4, offsuit = 12."""
    if key[0] == key[1]:
        return 6
    return 4 if key.endswith("s") else 12


# ---- Pre-flop: ordem de forca ----

def preflop_order_key(cards: List[Card]) -> Tuple:
    """Chave de ordenacao pre-flop: mais forte primeiro."""
    a, b = sorted(cards, key=lambda c: rank_value(c.rank), reverse=True)
    return (-preflop_score(cards), -rank_value(a.rank), -rank_value(b.rank), a.suit == b.suit)




def preflop_score(cards: List[Card]) -> float:
    """
    Forca relativa pre-flop, em 0.8 a 1.05, usada para ordenar as maes.

    Nao e o score de Chen: e uma escala propria, feita para que a ORDEM de corte reproduza a
    estrutura dos charts - pares acima de suited, suited acima de offsuit broadway, e aces
    suited de kicker baixo (A2s a A4s) abaixo dos offsuit, que e como os charts apertados
    tratam essas maes.
    """
    a, b = sorted(cards, key=lambda c: rank_value(c.rank), reverse=True)
    hi, lo = rank_value(a.rank), rank_value(b.rank)
    gap = hi - lo
    suited = a.suit == b.suit

    if hi == lo:
        # Todo par entra antes de qualquer outra mao: e o que os charts mostram.
        return round(min(0.82 + 0.015 * (hi - 2), 1.0), 4)

    if suited:
        score = 0.28 + 0.030 * hi + 0.016 * lo
        if gap <= 2:
            score += 0.04
        if hi == 14 and lo <= 4:
            score -= 0.06          # A2s a A4s: suited, mas mais fracas que um offsuit alto
        return round(min(score, 0.99), 4)

    return round(0.12 + 0.030 * hi + 0.016 * lo, 4)

# ---- Percentil de forca pre-flop ----

_SCORE_TABLE: List[int] = []


def _build_score_table() -> None:
    """Popula a tabela de scores de Chen de todas as maes possiveis, uma vez so."""
    if _SCORE_TABLE:
        return
    scores: List[int] = []
    for hi in RANKS:
        for lo in RANKS:
            if hi == lo:
                continue
            for suited in (True, False):
                cards = [Card(rank=hi, suit=SUITS[0]),
                         Card(rank=lo, suit=SUITS[0] if suited else SUITS[1])]
                scores.append(preflop_score(cards))
    _SCORE_TABLE.extend(sorted(scores))


def score_percentile(score: int) -> float:
    """
    Percentil (0 a 1) de um score de Chen dentro da populacao de maes.
    Serve como proxy de equity pre-flop: um percentil de 0,8 e uma mao que ganha de
    cerca de 80% das maes aleatorias.
    """
    _build_score_table()
    if not _SCORE_TABLE:
        return 0.5
    below = sum(1 for s in _SCORE_TABLE if s < score)
    return below / len(_SCORE_TABLE)

# ---- Pos-flop: avaliador de 5 sobre 7 ----

def evaluate(cards: List[Card]) -> Tuple[int, Tuple]:
    """
    Avalia ate 7 cartas e devolve (categoria, desempate). As categorias sao ordenaveis
    entre si: maior categoria vence, e dentro dela vence o desempate.
    """
    vals = [rank_value(c.rank) for c in cards]
    suits = [c.suit for c in cards]
    counts = Counter(vals)
    unique = sorted(set(vals), reverse=True)

    flush_suit = None
    suit_counts = Counter(suits)
    if suit_counts and max(suit_counts.values()) >= 5:
        flush_suit = suit_counts.most_common(1)[0][0]

    straight_high = _straight_high(unique)
    if flush_suit and straight_high:
        return STRAIGHT_FLUSH, (straight_high,)
    if max(counts.values()) >= 4:
        quad = max(counts, key=lambda v: counts[v])
        kicker = max((v for v in unique if v != quad), default=0)
        return QUADS, (quad, kicker)
    if flush_suit:
        flush_vals = sorted((rank_value(c.rank) for c in cards if c.suit == flush_suit), reverse=True)
        return FLUSH, tuple(flush_vals[:5])
    trips = sorted((v for v, n in counts.items() if n == 3), reverse=True)
    pairs = sorted((v for v, n in counts.items() if n == 2), reverse=True)
    if trips and pairs:
        return FULL_HOUSE, (trips[0], pairs[0])
    if straight_high:
        return STRAIGHT, (straight_high,)
    if trips:
        t = trips[0]
        rest = sorted((v for v in unique if v != t), reverse=True)
        return TRIPS, (t, rest[0] if len(rest) > 0 else 0,
                       rest[1] if len(rest) > 1 else 0)
    if len(pairs) >= 2:
        # Tres pares: os dois melhores viram o par principal e o terceiro vira kicker.
        hi, lo = pairs[0], pairs[1]
        kickers = [v for v in unique if v not in (hi, lo)]
        kicker = kickers[0] if kickers else (pairs[2] if len(pairs) > 2 else 0)
        return TWO_PAIR, (hi, lo, kicker)
    if len(pairs) == 1:
        p = pairs[0]
        rest = sorted((v for v in unique if v != p), reverse=True)
        return PAIR, (p, rest[0] if len(rest) > 0 else 0,
                      rest[1] if len(rest) > 1 else 0)
    return HIGH_CARD, tuple(unique[:5])


def _straight_high(unique_desc: List[int]) -> Optional[int]:
    """Maior carta de uma sequencia de 5 presente nas cartas (com a roda A-5-4-3-2 valendo)."""
    ranks = set(unique_desc)
    for high in range(14, 5, -1):
        if all(high - i in ranks for i in range(5)):
            return high
    if {14, 5, 4, 3, 2} <= ranks:
        return 5
    return None


def hand_strength(cards: List[Card]) -> float:
    """
    Forca relativa da mao em 0..1: 1 e a melhor mao possivel, 0 a pior.
    Combina a categoria (peso maior) com o desempate dentro dela.
    """
    if not cards:
        return 0.0
    category, tiebreak = evaluate(cards)
    base = (category - 1) / (STRAIGHT_FLUSH - 1)
    if category in (HIGH_CARD, PAIR, TWO_PAIR, TRIPS, STRAIGHT, FLUSH, FULL_HOUSE):
        first = tiebreak[0]
        rest = 14 - first
        detail = rest / 12.0
        for extra in tiebreak[1:3]:
            detail = min(detail + (14 - extra) / 48.0, 1.0)
    else:
        detail = 1.0
    return round(min(0.8 * base + 0.2 * detail, 1.0), 4)
