"""
core/timing_tell.py
Timing tell: usa o timestamp de cada Action para inferir caracteristicas do adversario.

O timing tell e um sinal ao vivo (nao persistido no OpponentProfile): cada acao do
adversario tem um timestamp, e a diferenca entre acoes consecutivas indica:

  - ACAO RAPIDA (< 2s):    decisao automatica, geralmente mao clara (forte ou fraca)
                            - fold rapido = mao claramente fraca
                            - call rapido = draw obvio ou mao media
                            - bet/raise rapido = mao forte (value) ou blefe planejado
  - ACAO LENTA (> 8s):    deliberacao, geralmente decisao marginal
                            - call lento = bluff-catcher ou draw marginal
                            - raise lento = armadilha (slow play) ou blefe planejado
  - ACAO NORMAL (2-8s):  sem informacao util

Limitacoes:
  - O timestamp da Action e o momento da CAPTURA em que a mudanca foi observada, nao
    o momento exato em que o jogador clicou. Com capturas frequentes (1-2s), a
    precisao e boa; com capturas raras (5+ s), o timing e impreciso.
  - Time bank: quando o jogador usa o time bank, o tempo real pode ser longo mas
    nao indica deliberacao. Sem deteccao do time bank, nao conseguimos distinguir.

Para o motor de decisao, o timing tell e usado como sinal ao vivo em read_live_signals
(pk_agent/strategy/reads.py), com peso baixo: e um proxy fraco comparado ao perfil
persistente (VPIP/PFR/3-bet).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from core.models import Action, ActionType


# Limiares de timing (em segundos). Calibrados em literaturas de poker online:
# - Acao rapida: geralmente decisao pre-decidida (fold ou all-in strong)
# - Acao normal: decisao padrao
# - Acao lenta: deliberacao (marginal, armadilha ou blefe planejado)
FAST_THRESHOLD_S = 2.0
SLOW_THRESHOLD_S = 8.0


@dataclass
class TimingSignal:
    """Sinal de timing para uma acao do adversario."""
    action_type: ActionType
    duration_s: float            # tempo entre esta acao e a acao anterior
    speed: str                    # 'fast', 'normal', 'slow'
    note: str = ""                # interpretacao em texto (para o motor usar no rationale)


def action_durations(actions: List[Action]) -> List[TimingSignal]:
    """
    Calcula a duracao de cada acao (tempo desde a acao anterior na mesma street).

    Para a primeira acao da street, a duracao e calculada desde a ultima acao da
    street anterior (se houver) ou 0.0 (se for a primeira acao da mao).

    Returns:
        Lista de TimingSignal, um por acao, na mesma ordem.
    """
    if not actions:
        return []
    signals: List[TimingSignal] = []
    prev_ts: Optional[float] = None

    for action in actions:
        ts = action.timestamp
        if prev_ts is None:
            duration = 0.0  # primeira acao da mao
            speed = 'normal'  # sem comparativo: nao ha timing tell
        else:
            duration = max(0.0, ts - prev_ts)
            if duration < FAST_THRESHOLD_S:
                speed = 'fast'
            elif duration > SLOW_THRESHOLD_S:
                speed = 'slow'
            else:
                speed = 'normal'

        signals.append(TimingSignal(
            action_type=action.type,
            duration_s=round(duration, 2),
            speed=speed,
        ))
        prev_ts = ts

    return signals


def interpret_timing(signal: TimingSignal) -> str:
    """
    Interpreta o timing tell em texto, conforme a acao e a velocidade.

    Heuristicas classicas (baseadas em literaturas de poker online):
      - fold rapido: mao claramente fraca (confirma range apertado)
      - fold lento: deliberacao marginal (pode ter had draw, desistiu)
      - call rapido: draw obvio ou mao media (range capped)
      - call lento: bluff-catcher ou draw marginal (decisao dificil)
      - bet/raise rapido: mao forte (value) ou blefe planejado
      - bet/raise lento: armadilha (slow play) ou blefe planejado
    """
    a, s = signal.action_type, signal.speed
    if a == ActionType.FOLD:
        if s == 'fast':
            return "fold rapido: mao claramente fraca (range apertado)"
        if s == 'slow':
            return "fold lento: deliberou antes de desistir (marginal)"
        return "fold normal"
    if a == ActionType.CALL:
        if s == 'fast':
            return "call rapido: draw obvio ou mao media (range capped)"
        if s == 'slow':
            return "call lento: bluff-catcher ou draw marginal (decisao dificil)"
        return "call normal"
    if a in (ActionType.BET, ActionType.RAISE, ActionType.ALL_IN):
        if s == 'fast':
            return "aposta rapida: mao forte (value) ou blefe planejado"
        if s == 'slow':
            return "aposta lenta: armadilha (slow play) ou blefe planejado"
        return "aposta normal"
    return f"{a.value} {s}"


def last_opponent_timing(actions: List[Action], opponent_seat: int,
                          hero_seat: int = 0) -> Optional[TimingSignal]:
    """
    A ultima acao do adversario (mais recente) com sua interpretacao de timing.
    None se o adversario nao agiu ainda ou se so houve uma acao (sem comparativo).
    """
    # Filtrar acoes do oponente (excluindo hero) em ordem
    opp_actions = [a for a in actions if a.seat == opponent_seat and a.seat != hero_seat]
    if len(opp_actions) < 1:
        return None
    signals = action_durations(actions)
    # Encontrar o signal correspondente a ultima acao do oponente
    last_opp_action = opp_actions[-1]
    for i, a in enumerate(actions):
        if a is last_opp_action:
            if i < len(signals):
                return signals[i]
    return None
