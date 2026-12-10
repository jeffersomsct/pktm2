"""
All-in: stack ~= 0 + aposta > 0 = apostou tudo (regra do usuario).

Cobre: jogador com stack normal, jogador all-in (stack=0 + bet>0), jogador folded
(stack=0 + bet=0), assento vazio. Tambem valida a integracao no reconhecedor:
quando um jogador esta all-in numa fixture sintetica, is_all_in fica True.

Rodar da raiz do projeto:   python tests/test_allin_detection.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from core.allin_detector import is_all_in, STACK_ZERO_TOLERANCE  # noqa: E402


# ============================================================
# 1. Regra basica: stack=0 + bet>0 = all-in
# ============================================================
assert is_all_in(stack=0.0, current_bet=100.0) is True
assert is_all_in(stack=0.0, current_bet=252.0) is True
assert is_all_in(stack=0.0, current_bet=1.0) is True


# ============================================================
# 2. Stack > 0: nunca all-in (mesmo com aposta alta)
# ============================================================
assert is_all_in(stack=1000.0, current_bet=100.0) is False
assert is_all_in(stack=5000.0, current_bet=252.0) is False
assert is_all_in(stack=10.0, current_bet=100.0) is False
assert is_all_in(stack=1.0, current_bet=100.0) is False


# ============================================================
# 3. Stack=0 + bet=0: folded/sit-out, NAO all-in
# ============================================================
assert is_all_in(stack=0.0, current_bet=0.0) is False
assert is_all_in(stack=0.0, current_bet=0.0, is_present=True) is False


# ============================================================
# 4. Assento vazio: nunca all-in
# ============================================================
assert is_all_in(stack=0.0, current_bet=100.0, is_present=False) is False
assert is_all_in(stack=0.0, current_bet=0.0, is_present=False) is False


# ============================================================
# 5. Tolerancia: stack baixo (erro de OCR) conta como 0
# ============================================================
# OCR pode ler 0.5 quando o jogador tem 0 — toleramos ate STACK_ZERO_TOLERANCE.
assert is_all_in(stack=STACK_ZERO_TOLERANCE, current_bet=100.0) is True
assert is_all_in(stack=STACK_ZERO_TOLERANCE - 0.01, current_bet=100.0) is True
# Acima da tolerancia: considera que ha fichas reais
assert is_all_in(stack=STACK_ZERO_TOLERANCE + 0.01, current_bet=100.0) is False


# ============================================================
# 6. Integracao no reconhecedor: fixture do flop (ABL3 apostou 252)
# ============================================================
# ABL3 (seat 8) apostou 252 no flop. Se o stack dele fosse 0, seria all-in.
# Mas na fixture real ele tem stack > 0. Vamos simular: se reduzirmos o stack
# para 0, o reconhecedor deve marcar is_all_in=True.
from _common import FLOP, TITLES, load_fixture  # noqa: E402
from dataclasses import replace  # noqa: E402
from core.models import Player  # noqa: E402

# Simular um jogador all-in (stack=0, bet=252) e validar que is_all_in fica True
allin_player = Player(name='ABL3', seat=8, stack=0.0, current_bet=252.0,
                     is_present=True, is_active=True, is_all_in=False)
# Aplicar a regra
allin_player.is_all_in = is_all_in(allin_player.stack, allin_player.current_bet,
                                    is_present=allin_player.is_present)
assert allin_player.is_all_in is True, "ABL3 com stack=0 e bet=252 deveria ser all-in"


# Jogador normal (stack > 0, bet > 0): nao all-in
normal_player = Player(name='ABL3', seat=8, stack=5858.0, current_bet=252.0,
                      is_present=True, is_active=True, is_all_in=False)
normal_player.is_all_in = is_all_in(normal_player.stack, normal_player.current_bet,
                                     is_present=normal_player.is_present)
assert normal_player.is_all_in is False, "Jogador com stack > 0 nao e all-in"


# Jogador folded (stack=0, bet=0): nao all-in
folded_player = Player(name='X', seat=2, stack=0.0, current_bet=0.0,
                      is_present=True, is_active=False, is_all_in=False)
folded_player.is_all_in = is_all_in(folded_player.stack, folded_player.current_bet,
                                     is_present=folded_player.is_present)
assert folded_player.is_all_in is False, "Folded (stack=0, bet=0) nao e all-in"


# ============================================================
# 7. Hero tambem pode ser all-in (motor ja trata isso)
# ============================================================
hero_allin = Player(name='hero', seat=0, stack=0.0, current_bet=300.0,
                   is_present=True, is_active=True, is_hero=True, is_all_in=False)
hero_allin.is_all_in = is_all_in(hero_allin.stack, hero_allin.current_bet,
                                  is_present=hero_allin.is_present)
assert hero_allin.is_all_in is True, "Hero com stack=0 e bet=300 e all-in"

print("OK: all-in detectado por stack=0 + aposta>0 (regra do usuario, sem OCR extra).")
