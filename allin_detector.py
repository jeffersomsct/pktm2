"""
core/allin_detector.py
Deteccao de ALL-IN na SwC v3.

Regra (do usuario): quando o jogador esta sem dinheiro (stack=0) e esta com aposta
na mesa (current_bet > 0), e porque esta all-in. Apostou todas as fichas.

Esta deteccao usa apenas os campos que o reconhecedor ja le:
  - stack: valor lido por OCR no ROI do stack (config.stack)
  - current_bet: valor lido por OCR no ROI da aposta (config.bet)

Nao precisa de deteccao visual extra (OCR de "ALL IN" ou cor especial) — a combinacao
stack=0 + bet>0 e inequivoca: o jogador tem fichas apostadas mas nenhuma sobrando.

Casos cobertos:
  - stack > 0                    -> is_all_in = False
  - stack = 0 e current_bet > 0  -> is_all_in = True (apostou tudo)
  - stack = 0 e current_bet = 0  -> is_all_in = False (folded/sit-out, nao all-in)
  - stack = 0 e is_present=False -> is_all_in = False (assento vazio)
"""
from __future__ import annotations


# Tolerancia para considerar stack como 0. O OCR pode ler valores como 0.5 ou 1
# quando o jogador efetivamente tem 0 (erro de leitura). Acima disso, consideramos
# que ha fichas reais.
STACK_ZERO_TOLERANCE = 0.5


def is_all_in(stack: float, current_bet: float, is_present: bool = True) -> bool:
    """
    Decide se o jogador esta all-in nesta captura.

    Args:
        stack: valor do stack lido pelo reconhecedor (config.stack).
        current_bet: valor da aposta corrente lido pelo reconhecedor (config.bet).
        is_present: presenca do assento (ColorShare do stack dourado). Quando False,
            o jogador nao esta sentado — nunca all-in.

    Returns:
        True se o jogador esta all-in (stack ~= 0 e tem fichas apostadas).
    """
    if not is_present:
        return False
    if stack > STACK_ZERO_TOLERANCE:
        return False
    # stack ~= 0: se tem aposta, e all-in; se nao tem, e folded/sit-out.
    return current_bet > 0.0
