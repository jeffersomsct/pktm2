"""
pk_agent/strategy/ranges.py
Baseline do motor: os ranges de abertura, de shove e de defesa, calibrados por frequencia.

Como as fontes publicam os ranges ("BTN abre 42% das maes", "SB faz shove com 58,4% das
maes") e nao como listas de maes, o catalogo aqui trabalha com frequencia: parte de todas as
1326 combinacoes, ordena as maes por forca e remove as mais fracas ate a frequencia
alvo. O resultado casa com o numero publicado e preserva a estrutura do chart - aces suited
entram antes de aces offsuit, conectores suited fracos saem antes de pares, e assim por diante.

O limite deste metodo e explicito: a frequencia e a da fonte, mas a lista de maes e uma
aproximacao ordenada por forca, nao a saida de um solver. Por isso os numeros ficam em
constantes nomeadas, e nao espalhados pelo codigo: ajusta-se la quando uma fonte nova entrar.

Frequencias de referencia:
  cash 6-max 100 BB          UTG 17 | HJ 22 | CO 28 | BTN 42 | SB 44
  torneio por profundidade    (beyondgto) BTN 41% a 10 BB -> 56% a 100 BB
  push/fold multiway          (flopiq)   BTN 59,6% a 10 BB, SB 68%
  heads-up Nash push/fold    (pdc)      SB 58,4% e BB 37,3% a 10 BB sem antes
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, FrozenSet, List, Optional, Tuple

from core.models import Card
from pk_agent.strategy.cards import (
    RANKS, all_hand_keys, combos_in, hand_key, preflop_score, rank_value,
)

TOTAL_COMBOS = 1326

# ---- Frequencias-alvo por fonte ----
# Cash 6-max 100 BB (rake 5%, cap 2-3 bb).
CASH_100BB = {
    "UTG": 17.0, "HJ": 22.0, "CO": 28.0, "BTN": 42.0, "SB": 44.0,
}
# Torneio com big blind ante (beyondgto), por profundidade em big blinds. A coluna do SB
# publica ali e a frequencia de JOGO (abrir ou completar), nao a de abrir; por isso o SB usa
# a frequencia de abertura observada em 50 BB (41,5%) e nao a coluna de 79-87%.
MTT_BY_DEPTH = {
    10: {"UTG": 18.0, "MP": 20.0, "LJ": 23.0, "HJ": 28.0, "CO": 33.0, "BTN": 41.0, "SB": 41.5},
    15: {"UTG": 16.0, "MP": 18.0, "LJ": 20.0, "HJ": 24.0, "CO": 29.0, "BTN": 38.0, "SB": 41.5},
    20: {"UTG": 17.0, "MP": 20.0, "LJ": 22.0, "HJ": 26.0, "CO": 32.0, "BTN": 42.0, "SB": 41.5},
    25: {"UTG": 16.6, "MP": 19.0, "LJ": 23.7, "HJ": 27.6, "CO": 33.7, "BTN": 44.8, "SB": 41.5},
    40: {"UTG": 17.0, "MP": 20.0, "LJ": 24.0, "HJ": 29.0, "CO": 37.0, "BTN": 52.0, "SB": 41.5},
    50: {"UTG": 14.3, "MP": 19.0, "LJ": 23.0, "HJ": 28.0, "CO": 36.0, "BTN": 53.0, "SB": 41.5},
    100: {"UTG": 16.0, "MP": 19.0, "LJ": 23.0, "HJ": 28.0, "CO": 36.0, "BTN": 56.0, "SB": 41.5},
}
# Push/fold multiway (flopiq): frequencia de shove.
PUSHFOLD_MTT = {
    10: {"UTG": 26.4, "HJ": 30.9, "CO": 40.6, "BTN": 59.6, "SB": 68.0},
    15: {"UTG": 16.6, "HJ": 22.8, "CO": 32.4, "BTN": 42.1, "SB": 52.9},
    20: {"UTG": 8.7, "HJ": 14.5, "CO": 22.9, "BTN": 36.2, "SB": 45.1},
}
# Heads-up push/fold Nash (pdc): % de mao do SB que shove, % de mao do BB que call.
HU_PUSHFOLD = {
    5: (72.2, 62.0), 8: (61.7, 45.4), 10: (58.4, 37.3), 12: (53.2, 33.0), 15: (45.7, 28.8),
}
# Alargamento do shove por antes: 5 a 8 pontos percentuais (grindlab, pdc) contra 10-15%
# (deepfold). Fica a faixa conservadora.
ANTE_WIDEN_PCT = 6.0


@dataclass(frozen=True)
class Chart:
    """Um range concreto: as maes incluidas e a frequencia que elas representam."""
    name: str
    hands: FrozenSet[str]
    ordered: Tuple[str, ...]          # do mais forte para o mais fraco
    frequency: float                  # percentual de combinacoes

    def contains(self, cards: List[Card]) -> bool:
        return hand_key(cards) in self.hands


_hand_scores: Optional[List[Tuple[float, str]]] = None


def _scored_hands() -> List[Tuple[float, str]]:
    """Todas as maes com o seu score de forca pre-flop, da mais fraca para a mais forte."""
    global _hand_scores
    if _hand_scores is None:
        scored = []
        for key in all_hand_keys():
            hi, lo = key[0], key[1]
            cards = [Card(rank=hi, suit="S"),
                     Card(rank=lo, suit="S" if key.endswith("s") else "D")]
            scored.append((preflop_score(cards), key))
        scored.sort()
        _hand_scores = scored
    return _hand_scores


def build_chart(name: str, target_pct: float, exclude: Tuple[str, ...] = ()) -> Chart:
    """
    Monta o range removendo as maes mais fracas ate a frequencia-alvo ser alcancada.
    A remocao para quando a proxima mao derrubaria a frequencia abaixo do alvo, entao o
    resultado fica entre o alvo e o alvo mais a menor mao possivel.

    exclude tira maas do range antes do corte (os charts de UTG publicados nao abrem com
    A2s a A4s, por exemplo).
    """
    excluded = set(exclude)
    scored = [(s, k) for s, k in _scored_hands() if k not in excluded]
    target_combos = target_pct / 100.0 * TOTAL_COMBOS
    kept: List[str] = []
    total = 0.0
    # Do mais forte para o mais fraco: entra enquanto couber no alvo. Uma mao que nao cabe
    # (grande demais) e pulada, e as menores continuam tentativas - e assim que o range fica
    # o mais apertado possivel dentro da frequencia-alvo.
    for _score, key in reversed(scored):
        c = combos_in(key)
        if total + c <= target_combos:
            kept.append(key)
            total += c
    hands = frozenset(kept)
    ordered = tuple(k for _s, k in reversed(scored) if k in hands)
    return Chart(name, hands, ordered, round(100.0 * total / TOTAL_COMBOS, 2))


# Os charts de posicao apertada publicados nao abrem com os aces suited de kicker baixo.
_EXCLUDE_BY_POSITION = {
    "UTG": ("A2s", "A3s", "A4s"),
}

_chart_cache: Dict[Tuple[str, str, int], Chart] = {}


def _cached(key: Tuple[str, str, int], builder) -> Chart:
    if key not in _chart_cache:
        _chart_cache[key] = builder()
    return _chart_cache[key]


def _depth_bucket(depth_bb: float) -> int:
    """Ajusta a profundidade ao balde de referencia mais proximo."""
    if depth_bb <= 10:
        return 10
    if depth_bb <= 15:
        return 15
    if depth_bb <= 20:
        return 20
    if depth_bb <= 25:
        return 25
    if depth_bb <= 40:
        return 40
    if depth_bb <= 50:
        return 50
    return 100


def open_chart(format: str, position: str, depth_bb: int) -> Optional[Chart]:
    """
    Range de abertura (raise first in) para o formato, a posicao e a profundidade.
    format: 'cash6max100' ou 'mtt'.
    """
    key = (format, position, depth_bb)
    return _cached(key, lambda: _build_open(format, position, depth_bb))


def _build_open(format: str, position: str, depth_bb: int) -> Optional[Chart]:
    if format == "cash6max100":
        target = CASH_100BB.get(position)
        if target is None:
            return None
        return build_chart(f"cash6max100/{position}/{depth_bb}bb", target,
                           exclude=_EXCLUDE_BY_POSITION.get(position, ()))
    if format == "mtt":
        depth = _depth_bucket(depth_bb)
        target = MTT_BY_DEPTH[depth].get(position)
        if target is None:
            return None
        return build_chart(f"mtt/{position}/{depth}bb", target,
                           exclude=_EXCLUDE_BY_POSITION.get(position, ()))
    return None


def push_fold_chart(position: str, depth_bb: int, format: str = "mtt") -> Optional[Chart]:
    """Range de shove (all-in ou fold) do multiway, por posicao e profundidade."""
    key = ("pushfold", f"{format}/{position}", depth_bb)
    return _cached(key, lambda: _build_push_fold(format, position, depth_bb))


def _build_push_fold(format: str, position: str, depth_bb: int) -> Optional[Chart]:
    if format != "mtt":
        return None
    depth = 10 if depth_bb <= 10 else (15 if depth_bb <= 15 else 20)
    target = PUSHFOLD_MTT[depth].get(position)
    if target is None:
        return None
    return build_chart(f"pushfold/{position}/{depth}bb", target)


def hu_shove_chart(depth_bb: int, with_ante: bool = False) -> Optional[Chart]:
    """Range de shove do small blind no heads-up push/fold de Nash."""
    key = ("hu_shove", str(with_ante), depth_bb)
    return _cached(key, lambda: _build_hu_shove(depth_bb, with_ante))


def hu_call_chart(depth_bb: int, with_ante: bool = False) -> Optional[Chart]:
    """Range de call do big blind no heads-up push/fold de Nash."""
    key = ("hu_call", str(with_ante), depth_bb)
    return _cached(key, lambda: _build_hu_call(depth_bb, with_ante))


def _hu_depth(depth_bb: float) -> int:
    return min(HU_PUSHFOLD, key=lambda d: abs(d - depth_bb))


def _build_hu_shove(depth_bb: int, with_ante: bool) -> Optional[Chart]:
    depth = _hu_depth(depth_bb)
    target = HU_PUSHFOLD[depth][0]
    if with_ante:
        target += ANTE_WIDEN_PCT
    return build_chart(f"hu/shove/{depth}bb{'+ante' if with_ante else ''}", target)


def _build_hu_call(depth_bb: int, with_ante: bool) -> Optional[Chart]:
    depth = _hu_depth(depth_bb)
    target = HU_PUSHFOLD[depth][1]
    if with_ante:
        target += ANTE_WIDEN_PCT
    return build_chart(f"hu/call/{depth}bb{'+ante' if with_ante else ''}", target)


def chart_frequency(chart: Chart) -> float:
    return chart.frequency
