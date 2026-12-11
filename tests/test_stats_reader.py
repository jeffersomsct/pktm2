"""Leitura dos stats do torneio na barra inferior da mesa."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config.room_config import get_swc_poker_config_v3  # noqa: E402
from core.imageio import read_image  # noqa: E402
from core.stats_reader import read_tournament_stats  # noqa: E402
from poker_table_recognizer import TableRecognizer  # noqa: E402


image = read_image(ROOT / "imgs" / "models" / "swc" / "v3" / "table_example.png")
assert image is not None, "captura calibrada dos stats nao encontrada"
recognizer = TableRecognizer(get_swc_poker_config_v3())
stats = read_tournament_stats(recognizer, image)

assert stats["biggest_stack"] == 5966.0, stats
assert stats["players_remaining"] == 36, stats

print("OK: stats do torneio lidos da captura (biggest_stack=5966, players_remaining=36).")
