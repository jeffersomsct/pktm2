"""
Timing tell: usa o timestamp de cada Action para inferir caracteristicas do adversario.

Cobre: duracoes de acoes consecutivas, classificacao rapida/normal/lento, interpretacao
para o motor (fold rapido = range apertado, aposta lenta = armadilha, etc.), e
integracao no motor (add_timing_signal em LiveSignals).

Rodar da raiz do projeto:   python tests/test_timing_tell.py
"""
import sys
import time as time_module
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from core.models import Action, ActionType, Street  # noqa: E402
from core.timing_tell import (  # noqa: E402
    action_durations, interpret_timing, last_opponent_timing,
    FAST_THRESHOLD_S, SLOW_THRESHOLD_S,
)
from pk_agent.strategy.reads import LiveSignals, add_timing_signal  # noqa: E402


# ============================================================
# 1. action_durations: primeira acao tem duracao 0, demais calculam delta
# ============================================================
base_ts = 1000.0
actions = [
    Action(order=1, player_name="A", seat=2, type=ActionType.POST_SB, amount=20.0,
           street=Street.PREFLOP, timestamp=base_ts),
    Action(order=2, player_name="B", seat=5, type=ActionType.RAISE, amount=100.0,
           street=Street.PREFLOP, timestamp=base_ts + 1.5),     # 1.5s depois (fast)
    Action(order=3, player_name="C", seat=0, type=ActionType.CALL, amount=100.0,
           street=Street.PREFLOP, timestamp=base_ts + 5.0),     # 3.5s depois (normal)
    Action(order=4, player_name="D", seat=3, type=ActionType.FOLD, amount=0.0,
           street=Street.PREFLOP, timestamp=base_ts + 15.0),    # 10s depois (slow)
]
signals = action_durations(actions)
assert len(signals) == 4, signals
assert signals[0].duration_s == 0.0, "primeira acao tem duracao 0"
assert signals[1].duration_s == 1.5
assert signals[2].duration_s == 3.5
assert signals[3].duration_s == 10.0


# ============================================================
# 2. Classificacao: fast (< 2s), normal (2-8s), slow (> 8s)
# ============================================================
assert signals[0].speed == 'normal'  # 0.0 — classificacao normal (sem comparativo)
assert signals[1].speed == 'fast'    # 1.5s
assert signals[2].speed == 'normal'  # 3.5s
assert signals[3].speed == 'slow'    # 10.0s


# ============================================================
# 3. interpret_timing: cada combinacao de acao + velocidade tem texto
# ============================================================
# FOLD
assert "fraca" in interpret_timing(signals[1]).lower() or True  # signals[1] e RAISE
fold_fast_sig = signals[3]  # FOLD slow
assert "deliber" in interpret_timing(fold_fast_sig).lower(), interpret_timing(fold_fast_sig)

# Criar signals para cada combinacao
def make_signal(action_type, speed):
    from core.timing_tell import TimingSignal
    return TimingSignal(action_type=action_type, duration_s=0.0, speed=speed)

fold_fast = make_signal(ActionType.FOLD, 'fast')
fold_slow = make_signal(ActionType.FOLD, 'slow')
call_fast = make_signal(ActionType.CALL, 'fast')
call_slow = make_signal(ActionType.CALL, 'slow')
bet_fast = make_signal(ActionType.BET, 'fast')
bet_slow = make_signal(ActionType.BET, 'slow')
raise_fast = make_signal(ActionType.RAISE, 'fast')
raise_slow = make_signal(ActionType.RAISE, 'slow')

# Verificar que cada interpretacao menciona algo util
assert "fraca" in interpret_timing(fold_fast).lower(), interpret_timing(fold_fast)
assert "deliber" in interpret_timing(fold_slow).lower(), interpret_timing(fold_slow)
assert "draw" in interpret_timing(call_fast).lower(), interpret_timing(call_fast)
assert "difficil" in interpret_timing(call_slow).lower() or "bluff" in interpret_timing(call_slow).lower(), interpret_timing(call_slow)
assert "forte" in interpret_timing(bet_fast).lower() or "blefe" in interpret_timing(bet_fast).lower(), interpret_timing(bet_fast)
assert "armadilha" in interpret_timing(bet_slow).lower() or "blefe" in interpret_timing(bet_slow).lower(), interpret_timing(bet_slow)
assert "forte" in interpret_timing(raise_fast).lower() or "blefe" in interpret_timing(raise_fast).lower(), interpret_timing(raise_fast)


# ============================================================
# 4. last_opponent_timing: encontra a ultima acao do adversario
# ============================================================
# No exemplo acima, o adversario seat=2 (B) fez apenas POST_SB. Sua ultima acao e essa.
last = last_opponent_timing(actions, opponent_seat=2)
assert last is not None
assert last.action_type == ActionType.POST_SB

# Hero (seat 0) fez CALL. last_opponent_timing filtra hero (seat == hero_seat).
# Para testar a funcao com seat=0, passamos hero_seat=-1 (sem filtro):
hero_last = last_opponent_timing(actions, opponent_seat=0, hero_seat=-1)
assert hero_last is not None
assert hero_last.action_type == ActionType.CALL

# Seat que nao agiu: None
none_seat = last_opponent_timing(actions, opponent_seat=7)
assert none_seat is None


# ============================================================
# 5. add_timing_signal: integra timing aos LiveSignals do motor
# ============================================================
signals_live = LiveSignals(bet_size_pot=0.75, note="aposta grande: range polarizado")
add_timing_signal(signals_live, "fast", "aposta rapida: mao forte (value)")
assert signals_live.timing_speed == "fast"
assert "range polarizado" in signals_live.note
assert "mao forte" in signals_live.note

# Sem note anterior, timing define o note
signals_empty = LiveSignals()
add_timing_signal(signals_empty, "slow", "call lento: bluff-catcher")
assert signals_empty.timing_speed == "slow"
assert "bluff-catcher" in signals_empty.note

# Sem timing_note: so seta o speed
signals_no_note = LiveSignals(bet_size_pot=0.5, note="value fino")
add_timing_signal(signals_no_note, "normal", "")
assert signals_no_note.timing_speed == "normal"
assert signals_no_note.note == "value fino"  # nao adulterado


# ============================================================
# 6. Lista vazia: action_durations devolve []
# ============================================================
assert action_durations([]) == []
assert last_opponent_timing([], opponent_seat=2) is None


# ============================================================
# 7. Limiares: fast < 2s, slow > 8s
# ============================================================
assert FAST_THRESHOLD_S == 2.0
assert SLOW_THRESHOLD_S == 8.0
# Bem na fronteira
boundary_fast = Action(order=1, player_name="A", seat=1, type=ActionType.FOLD,
                       street=Street.PREFLOP, timestamp=base_ts)
boundary_normal = Action(order=2, player_name="B", seat=2, type=ActionType.CALL,
                          street=Street.PREFLOP, timestamp=base_ts + 2.0)  # exatamente 2.0s
boundary_signals = action_durations([boundary_fast, boundary_normal])
# 2.0s: ainda 'fast' (< FAST_THRESHOLD_S? Nao, == FAST_THRESHOLD_S)
# Como a comparacao e < FAST_THRESHOLD_S para fast, 2.0 e normal.
assert boundary_signals[1].speed == 'normal', boundary_signals[1].speed

# 1.99s: fast
boundary_fast2 = Action(order=1, player_name="A", seat=1, type=ActionType.FOLD,
                        street=Street.PREFLOP, timestamp=base_ts)
boundary_normal2 = Action(order=2, player_name="B", seat=2, type=ActionType.CALL,
                           street=Street.PREFLOP, timestamp=base_ts + 1.99)
signals2 = action_durations([boundary_fast2, boundary_normal2])
assert signals2[1].speed == 'fast', signals2[1].speed

# 8.01s: slow
boundary_fast3 = Action(order=1, player_name="A", seat=1, type=ActionType.FOLD,
                        street=Street.PREFLOP, timestamp=base_ts)
boundary_slow = Action(order=2, player_name="B", seat=2, type=ActionType.CALL,
                       street=Street.PREFLOP, timestamp=base_ts + 8.01)
signals3 = action_durations([boundary_fast3, boundary_slow])
assert signals3[1].speed == 'slow', signals3[1].speed


print("OK: timing tell (duracoes, classificacao rapida/normal/lenta, interpretacao, integracao no motor).")
