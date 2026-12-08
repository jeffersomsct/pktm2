"""
pk_agent/strategy/equity.py
Equity do heroi contra o range do adversario, por Monte Carlo.

O motor nao sabe as cartas do adversario. O que ele sabe e o range: quanto mais apertado o
oponente joga, mais alto e o corte de mao sorteada na simulacao. Por isso o parametro
tightness entra direto: ele e o que a leitura do adversario modifica, e o que muda o resultado
da decisao pos-flop.

A simulacao sorteia o tabuleiro, avalia as duas maes pelo avaliador de 5 sobre 7 e conta
vitorias, empates e derrotas. O numero de iteracoes e configuravel porque a decisao tem
prazo: o motor roda em uma mesa viva.

Duas regras evitam a simulacao inventar uma mesa impossivel:
  - tabuleiro e maos dos adversarios sao cortados do mesmo baralho, entao ninguem pode ter
    a mesma carta duas vezes (o tabuleiro nao pode repetir a carta do adversario);
  - o corte do range rejeita a mao e devolve as cartas ao baralho, entao um range largo
    mantem as cartas fracas disponiveis para as proximas iteracoes.
"""
from __future__ import annotations

import random
from typing import List, Optional, Sequence, Tuple

from core.models import Card
from pk_agent.strategy.cards import (
    RANKS, SUITS, evaluate, preflop_score, score_percentile,
)


def _sample_opponent_hand(pool: List[Card], cutoff: float,
                          rng: random.Random) -> Optional[Tuple[Card, Card]]:
    """
    Sorteia a mao do adversario do baralho que sobrou, respeitando o corte de percentil
    do range. As cartas aceitas saem do pool; as recusadas voltam para ele.
    """
    if len(pool) < 2:
        return None
    for _ in range(200):
        i = rng.randrange(len(pool))
        j = rng.randrange(len(pool) - 1)
        if j >= i:
            j += 1
        a, b = pool[i], pool[j]
        if (a.rank, a.suit) == (b.rank, b.suit):
            continue
        if score_percentile(preflop_score([a, b])) < cutoff:
            continue
        # Remove o par aceito, do indice maior para o menor (o menor nao muda de posicao).
        primeiro, segundo = (i, j) if i > j else (j, i)
        pool[primeiro] = pool[-1]
        pool.pop()
        pool[segundo] = pool[-1]
        pool.pop()
        return a, b
    return None


def estimate_equity(hole: Sequence[Card], board: Sequence[Card], opponents: int = 1,
                    tightness: float = 0.5, iterations: int = 300,
                    seed: Optional[int] = None) -> float:
    """
    Probabilidade do heroi ganhar (empate conta metade).

    tightness: 0.0 adversario com range largo (joga qualquer mao), 1.0 range muito apertado
    (so o topo das maos). O valor default e o meio-termo de um adversario desconhecido.

    Com seed fixo a estimativa e reproduzivel; sem seed (None) cada chamada sorteia uma
    amostra nova.
    """
    if not hole or len(hole) != 2:
        return 0.0
    rng = random.Random(seed)
    deck = [Card(rank=r, suit=s) for r in RANKS for s in SUITS]
    known = {(c.rank, c.suit) for c in list(hole) + list(board)}
    deck = [c for c in deck if (c.rank, c.suit) not in known]
    if len(deck) < 5 + 2 * opponents:
        return 0.5

    # Corte de percentil: tightness 1.0 = adversario so joga o topo (~5%); 0.0 = qualquer mao.
    cutoff = max(0.0, min(1.0, tightness)) * 0.95
    wins = ties = 0.0
    validas = 0

    for _ in range(iterations):
        shuffled = deck[:]
        rng.shuffle(shuffled)
        # O tabuleiro sai primeiro do mesmo baralho: assim ninguem pode ter a mesma carta.
        need = 5 - len(board)
        runout = shuffled[:need]
        pool = shuffled[need:]

        opp_hands: List[Tuple[Card, Card]] = []
        ok = True
        for _o in range(opponents):
            hand = _sample_opponent_hand(pool, cutoff, rng)
            if hand is None:
                ok = False
                break
            opp_hands.append(hand)
        if not ok:
            continue

        full_board = list(board) + runout
        hero_value = evaluate(list(hole) + full_board)
        best_opp = None
        for h in opp_hands:
            v = evaluate(list(h) + full_board)
            if best_opp is None or v > best_opp:
                best_opp = v
        if best_opp is None:
            continue
        validas += 1
        if hero_value > best_opp:
            wins += 1.0
        elif hero_value == best_opp:
            ties += 0.5
    if validas == 0:
        return 0.5
    return round((wins + ties) / validas, 4)
