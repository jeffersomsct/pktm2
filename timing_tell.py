"""
core/timing_tell.py
Timing tell: usa o timestamp de cada Action para inferir caracteristicas do adversario.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from core.models import Action, ActionType


FAST_THRESHOLD_S = 2.0
SLOW_THRESHOLD_S = 8.0


@dataclass
class TimingSignal:
    action_type: ActionType
    duration_s: float
    speed: str
    note: str = ""


def action_durations(actions: List[Action]) -> List[TimingSignal]:
    if not actions:
        return []
    signals: List[TimingSignal] = []
    prev_ts: Optional[float] = None

    for action in actions:
        ts = action.timestamp
        if prev_ts is None:
            duration = 0.0
            speed = 'normal'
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
    opp_actions = [a for a in actions if a.seat == opponent_seat and a.seat != hero_seat]
    if len(opp_actions) < 1:
        return None
    signals = action_durations(actions)
    last_opp_action = opp_actions[-1]
    for i, a in enumerate(actions):
        if a is last_opp_action:
            if i < len(signals):
                return signals[i]
    return None
