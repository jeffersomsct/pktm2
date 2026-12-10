"""
storage/capture_store.py
Guarda as capturas de cada mao: a leitura da mesa (JSON, no SQLite) e o PNG de cada captura.

O numero da mao identifica o jogo COMPLETO, do pre-flop ao river: ele so muda quando novas cartas
sao dadas. Por isso uma mao tem VARIAS capturas, em ordem (1, 2, 3...), cada uma com a rua em que
foi feita (pre-flop, flop, turn, river). Nao ha hash nem identificacao de mesa.

Uma captura so e descartada se a leitura for IDENTICA a ultima da mesma mao (ex.: um laco que
captura a cada frame sem que nada tenha mudado na mesa).

    data/pktm.db                            tabela captures: uma linha por captura
    data/snapshots/<mao>/<n>_<rua>.png      a imagem de cada captura
    data/snapshots/sem_mao/<ms>.png|.json   capturas em que o numero da mao nao foi lido (para depurar o OCR)
"""
import json
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import List, NamedTuple, Optional

import numpy as np

from core.imageio import write_image
from core.models import TableInfo
from core.street_actions import HandActionSummary, build_hand_summary
from paths import DATA_DIR

SAVED, UNCHANGED, NO_HAND = "saved", "unchanged", "no_hand"

# Rua pelo numero de cartas no board. 1, 2 ou mais de 5 so acontecem com leitura errada.
STREETS = {0: "preflop", 3: "flop", 4: "turn", 5: "river"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS captures (
    hand_id       TEXT    NOT NULL,
    seq           INTEGER NOT NULL,
    street        TEXT    NOT NULL,
    captured_at   TEXT    NOT NULL,
    title         TEXT,
    snapshot_path TEXT,
    data          TEXT    NOT NULL,
    PRIMARY KEY (hand_id, seq)
)
"""


class SaveResult(NamedTuple):
    status: str          # SAVED, UNCHANGED ou NO_HAND
    path: Path           # PNG da captura (no UNCHANGED, o da captura anterior)
    seq: int             # numero da captura dentro da mao (0 se NO_HAND)
    street: str


def street_of(table: TableInfo) -> str:
    return STREETS.get(len(table.community_cards), "desconhecida")


def _json_default(obj):
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, np.generic):
        return obj.item()
    raise TypeError(f"{type(obj).__name__} nao serializavel")


def table_to_json(table: TableInfo) -> str:
    """TableInfo -> JSON. Dataclasses aninhadas (Player, Card...) saem de graca com asdict."""
    return json.dumps(asdict(table), default=_json_default, ensure_ascii=False)


class CaptureStore:
    def __init__(self, root=DATA_DIR):
        self.root = Path(root)
        (self.root / "snapshots").mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "pktm.db"
        with self._db() as conn:
            self._migrate_one_row_per_hand(conn)
            conn.execute(_SCHEMA)

    @contextmanager
    def _db(self):
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:                      # commit (ou rollback se der erro)
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _migrate_one_row_per_hand(conn) -> None:
        """A 1a versao guardava UMA captura por mao (hand_id como chave, sem seq nem rua). Converte
        essas linhas para o esquema atual como captura 1 de cada mao, sem perder nenhuma."""
        columns = [row[1] for row in conn.execute("PRAGMA table_info(captures)")]
        if not columns or "seq" in columns:
            return
        conn.execute("ALTER TABLE captures RENAME TO captures_um_por_mao")
        conn.execute(_SCHEMA)
        for hand_id, captured_at, title, snapshot_path, data in conn.execute(
                "SELECT hand_id, captured_at, title, snapshot_path, data FROM captures_um_por_mao").fetchall():
            reading = json.loads(data)
            street = STREETS.get(len(reading.get("community_cards", [])), "desconhecida")
            reading["snapshot_path"] = None                  # o caminho mora na coluna, como nas capturas novas
            conn.execute(
                "INSERT INTO captures (hand_id, seq, street, captured_at, title, snapshot_path, data) "
                "VALUES (?, 1, ?, ?, ?, ?, ?)",
                (hand_id, street, captured_at, title, snapshot_path, json.dumps(reading, ensure_ascii=False)))
        conn.execute("DROP TABLE captures_um_por_mao")

    @staticmethod
    def _write_png(path: Path, image) -> None:
        """Perder uma captura em silencio e o pior caso da coleta: se nao der para gravar, levanta."""
        path.parent.mkdir(parents=True, exist_ok=True)
        if not write_image(path, image):
            raise OSError(f"nao consegui gravar a imagem da captura em {path} (imagem vazia ou caminho invalido)")

    def save(self, table: TableInfo, title: Optional[str], image: np.ndarray) -> SaveResult:
        """
        Grava uma captura da mao `table.hand`:
          SAVED      captura nova (a seguinte da mao, com a rua do board atual);
          UNCHANGED  a leitura e identica a ultima captura desta mao: nada foi gravado;
          NO_HAND    o numero da mao nao foi lido: so a imagem e a leitura (JSON) vao para snapshots/sem_mao/.
        Levanta OSError se a imagem nao puder ser gravada (nada e inserido no banco).
        """
        street = street_of(table)
        hand_id = (table.hand or "").strip()
        if not hand_id.isdigit():
            path = self.root / "snapshots" / "sem_mao" / f"{int(time.time() * 1000)}.png"
            self._write_png(path, image)
            path.with_suffix(".json").write_text(table_to_json(table), encoding="utf-8")
            return SaveResult(NO_HAND, path, 0, street)

        reading = table_to_json(replace(table, snapshot_path=None))      # a leitura em si, sem o caminho do PNG
        with self._db() as conn:
            last = conn.execute(
                "SELECT seq, snapshot_path, data FROM captures WHERE hand_id = ? ORDER BY seq DESC LIMIT 1",
                (hand_id,)).fetchone()
            if last and last[2] == reading:
                return SaveResult(UNCHANGED, self.root / last[1], last[0], street)

            seq = (last[0] if last else 0) + 1
            relative = Path("snapshots") / hand_id / f"{seq:02d}_{street}.png"
            self._write_png(self.root / relative, image)                  # antes da linha: sem imagem nao ha captura
            conn.execute(
                "INSERT INTO captures (hand_id, seq, street, captured_at, title, snapshot_path, data) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (hand_id, seq, street, datetime.now().isoformat(timespec="seconds"), title,
                 relative.as_posix(), reading))
        return SaveResult(SAVED, self.root / relative, seq, street)

    def captures(self, hand_id) -> List[dict]:
        """Todas as capturas da mao, em ordem (a leitura da mesa em 'table'). Lista vazia se nao houver."""
        with self._db() as conn:
            rows = conn.execute(
                "SELECT hand_id, seq, street, captured_at, title, snapshot_path, data FROM captures "
                "WHERE hand_id = ? ORDER BY seq", (str(hand_id),)).fetchall()
        return [{"hand_id": r[0], "seq": r[1], "street": r[2], "captured_at": r[3], "title": r[4],
                 "snapshot_path": r[5], "table": {**json.loads(r[6]), "snapshot_path": r[5]}} for r in rows]

    def count(self) -> int:
        """Numero de capturas."""
        with self._db() as conn:
            return conn.execute("SELECT COUNT(*) FROM captures").fetchone()[0]

    def count_hands(self) -> int:
        """Numero de maos distintas."""
        with self._db() as conn:
            return conn.execute("SELECT COUNT(DISTINCT hand_id) FROM captures").fetchone()[0]

    def hand_actions(self, hand_id, seat_step: int = -1, n_seats: int = 9) -> HandActionSummary:
        """
        Monta o HandActionSummary de uma mao a partir das capturas gravadas: uma street por
        transicao de board e uma acao por diferenca de aposta/atividade entre capturas
        consecutivas (ver core/street_actions.py). Lista vazia de streets se a mao nao existir.
        """
        return build_hand_summary(self.captures(hand_id), seat_step=seat_step, n_seats=n_seats)
