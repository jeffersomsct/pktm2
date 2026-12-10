"""
Deteccao visual de FOLD: substitui o proxy is_active = is_present por uma leitura
real da presenca de cartas.

Validado em:
  - 2 fixtures reais (torneio pre-flop, flop) — todos os presentes ativos
  - 24 frames de video real — 4 folded, 20 active, assentos vazios

A deteccao usa o desvio padrao (std) dos pixels na posicao exata das cartas
face-down (calibrada pelo usuario). std alto = cartas presentes (ACTIVE);
std baixo = sem cartas (FOLDED).

Rodar da raiz do projeto:   python tests/test_fold_detection.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from _common import FLOP, TORNEIO, TITLES, load_fixture  # noqa: E402
from config.room_config import get_swc_poker_config_v3  # noqa: E402
from core.fold_detector import (  # noqa: E402
    _card_std, detect_player_state, STD_HAS_CARDS_MIN,
)
from poker_table_recognizer import TableAnalyzer  # noqa: E402


config = get_swc_poker_config_v3()
name_rois = config.name.rois


# ============================================================
# 1. Fixtures reais: todos os presentes sao ativos (tem cartas)
# ============================================================
for name, fixture in [("TORNEIO", TORNEIO), ("FLOP", FLOP)]:
    img = load_fixture(fixture)
    print(f"=== {name} ===")
    for seat in range(9):
        std = _card_std(img, name_rois[seat])
        state = detect_player_state(img, name_rois[seat], is_present=True)
        # Seats 1, 7 (torneio) e 1, 6, 7 (flop) sao vazios — nao tem cartas.
        # Seats 2, 3, 4 no flop podem ter foldado (std < 61).
        # Todos os outros presentes devem ter std > 61 (active).
        print(f"  seat {seat}: std={std:.1f}, state={state}")


# ============================================================
# 2. Torneio fixture: 7 jogadores presentes, TODOS devem ser active
# ============================================================
torneio_img = load_fixture(TORNEIO)
torneio = TableAnalyzer(config).analyze_table(torneio_img, title=TITLES[TORNEIO])
present_seats_torneio = [p.seat for p in torneio.players if p.is_present]
active_seats_torneio = [p.seat for p in torneio.players if p.is_active]
print(f"\nTORNEIO: present={present_seats_torneio}, active={active_seats_torneio}")
# Os 7 presentes devem ser detected como present (ColorShare do stack).
assert present_seats_torneio == [0, 2, 3, 4, 5, 6, 8], present_seats_torneio
# Todos os 7 presentes tem cartas no pre-flop -> todos active.
assert active_seats_torneio == [0, 2, 3, 4, 5, 6, 8], active_seats_torneio


# ============================================================
# 3. Flop fixture: 6 jogadores presentes. Alguns podem ter foldado no flop.
# ============================================================
flop_img = load_fixture(FLOP)
flop = TableAnalyzer(config).analyze_table(flop_img, title=TITLES[FLOP])
present_seats_flop = [p.seat for p in flop.players if p.is_present]
active_seats_flop = [p.seat for p in flop.players if p.is_active]
print(f"FLOP: present={present_seats_flop}, active={active_seats_flop}")
# Presenca nao muda (ColorShare do stack ainda detecta os 6).
assert present_seats_flop == [0, 2, 3, 4, 5, 8], present_seats_flop
# Seat 8 (ABL3) fez bet de 252 -> tem cartas -> active.
assert 8 in active_seats_flop, active_seats_flop
# Hero (seat 0) sempre active (deteccao de fold nao se aplica ao hero).
assert 0 in active_seats_flop, active_seats_flop


# ============================================================
# 4. Posicoes das cartas: std alto para ativos, baixo para vazios
# ============================================================
# Torneio: seats 2-6, 8 (ativos) tem std > 61; seats 1, 7 (vazios) tem std < 10.
for seat in [2, 3, 4, 5, 6, 8]:
    std = _card_std(torneio_img, name_rois[seat])
    assert std > STD_HAS_CARDS_MIN, f"torneio seat {seat}: std={std:.1f} < {STD_HAS_CARDS_MIN}"
for seat in [1, 7]:
    std = _card_std(torneio_img, name_rois[seat])
    assert std < 10, f"torneio seat {seat} (vazio): std={std:.1f} >= 10"


# ============================================================
# 5. Hero (seat 0) nao e afetado pela deteccao de fold
# ============================================================
hero = next(p for p in torneio.players if p.seat == 0)
assert hero.is_active is True, "hero deve ser active (deteccao de fold nao se aplica ao hero)"


# ============================================================
# 6. O proxy antigo (is_active = is_present) nao e mais usado para adversarios
# ============================================================
# No flop, se algum adversario foldou (sem cartas), is_active deve ser False
# mas is_present continua True (o jogador continua sentado).
for p in flop.players:
    if p.seat != 0 and p.is_present:
        # Se tem cartas (std alto), is_active=True; se nao tem (std baixo), is_active=False.
        std = _card_std(flop_img, name_rois[p.seat])
        if std >= STD_HAS_CARDS_MIN:
            assert p.is_active is True, f"flop seat {p.seat}: std={std:.1f} mas is_active={p.is_active}"
        else:
            assert p.is_active is False, f"flop seat {p.seat}: std={std:.1f} (sem cartas) mas is_active={p.is_active}"

print("\nOK: deteccao de fold por presenca de cartas (std nas posicoes exatas, calibradas pelo usuario).")
