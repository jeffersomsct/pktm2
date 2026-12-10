"""
Armazenamento: uma MAO tem varias capturas (o numero da mao cobre o jogo inteiro, do pre-flop ao
river); cada captura guarda a rua; so uma leitura IDENTICA a anterior e descartada. Tambem: caminho
com acento (cv2.imread/imwrite falham em silencio no Windows) e migracao do esquema antigo.

Rodar da raiz do projeto:   python tests/test_capture_store.py
"""
import sqlite3
import tempfile
from dataclasses import replace
from pathlib import Path

import numpy as np
from _common import FLOP, TITLES, TORNEIO, analyze, load_fixture
from core.imageio import read_image, write_image
from core.models import Card
from storage.capture_store import NO_HAND, SAVED, UNCHANGED, CaptureStore, table_to_json

image = load_fixture(TORNEIO)
preflop = analyze(image, TITLES[TORNEIO])                        # mao 305616387, board vazio
HAND = preflop.hand
flop = replace(analyze(load_fixture(FLOP), TITLES[FLOP]), hand=HAND)    # a mesma mao, ja no flop (9s 7h Ac)
turn = replace(flop, community_cards=flop.community_cards + [Card(rank="2", suit="D")], pot=700.0)
river = replace(turn, community_cards=turn.community_cards + [Card(rank="K", suit="S")], pot=900.0)
assert [len(t.community_cards) for t in (preflop, flop, turn, river)] == [0, 3, 4, 5]

with tempfile.TemporaryDirectory(prefix="pktm_çãé_") as tmp:           # caminho com acento
    root = Path(tmp) / "data"
    store = CaptureStore(root)
    assert store.count() == 0 and store.count_hands() == 0

    # --- uma mao atravessando as ruas: cada momento vira uma captura, em ordem ---
    for expected_seq, (street, table) in enumerate(
            [("preflop", preflop), ("flop", flop), ("turn", turn), ("river", river)], start=1):
        result = store.save(table, TITLES[TORNEIO], image)
        assert result.status == SAVED and (result.seq, result.street) == (expected_seq, street), result
        assert result.path == root / "snapshots" / HAND / f"{expected_seq:02d}_{street}.png" and result.path.is_file()
    assert store.count() == 4 and store.count_hands() == 1          # 4 capturas de UMA mao (antes: so a 1a)

    # --- leitura identica a ultima da mao: descartada (um laco que captura a cada frame) ---
    first_bytes = result.path.read_bytes()
    again = store.save(river, "outro titulo", (image // 2).astype(np.uint8))
    assert again.status == UNCHANGED and again.seq == 4 and again.path == result.path
    assert result.path.read_bytes() == first_bytes and store.count() == 4
    # ...mas uma mudanca na MESMA rua (outra aposta) e uma captura nova
    changed = store.save(replace(river, pot=1200.0), TITLES[TORNEIO], image)
    assert changed.status == SAVED and (changed.seq, changed.street) == (5, "river") and store.count() == 5

    # --- consulta: todas as capturas da mao, em ordem, com a leitura da mesa ---
    captures = store.captures(HAND)
    assert [(c["seq"], c["street"]) for c in captures] == [(1, "preflop"), (2, "flop"), (3, "turn"), (4, "river"), (5, "river")]
    assert [len(c["table"]["community_cards"]) for c in captures] == [0, 3, 4, 5, 5]
    assert all((root / c["snapshot_path"]).is_file() and c["table"]["snapshot_path"] == c["snapshot_path"] for c in captures)
    assert captures[0]["title"] == TITLES[TORNEIO] and captures[0]["table"]["hand"] == HAND
    assert np.array_equal(read_image(root / captures[0]["snapshot_path"]), image)      # round-trip com acento no caminho
    seats = {p["seat"]: p for p in captures[0]["table"]["players"]}
    assert seats[6]["pos_preflop"] == "SB" and seats[5]["pos_preflop"] == "BB"            # Enum vira texto
    assert (seats[4]["name"], seats[4]["stack"], seats[4]["current_bet"]) == ("SaGiTaRiO25", 1862.0, 40.0)
    assert store.captures("999") == []

    # --- outra mao: sequencia propria ---
    other = store.save(replace(preflop, hand="305616388", dealer_position=np.int64(3)), TITLES[TORNEIO], image)
    assert other.status == SAVED and other.seq == 1 and store.count_hands() == 2
    assert store.captures("305616388")[0]["table"]["dealer_position"] == 3                # tipos numpy nao quebram o JSON

    # --- numero da mao nao lido: guarda a imagem E a leitura em sem_mao/, sem linha no banco ---
    for unreadable in ("", "  ", "30x"):
        orphan = store.save(replace(preflop, hand=unreadable), TITLES[TORNEIO], image)
        assert orphan.status == NO_HAND and orphan.seq == 0 and orphan.path.parent.name == "sem_mao"
        assert orphan.path.is_file() and orphan.path.with_suffix(".json").is_file()
    assert store.count() == 6

    # --- sem imagem: falha ALTO, sem linha no banco e sem gastar o numero da captura ---
    for broken in (None, np.zeros((0, 0, 3), np.uint8)):
        try:
            store.save(replace(river, pot=5.0), TITLES[TORNEIO], broken)
        except OSError:
            pass
        else:
            raise AssertionError("save() deveria levantar OSError sem imagem")
    assert store.count() == 6 and store.save(replace(river, pot=5.0), TITLES[TORNEIO], image).seq == 6
    assert write_image(Path(tmp) / "vazia.png", None) is False

    # --- um novo CaptureStore na mesma pasta enxerga tudo ---
    assert CaptureStore(root).count() == 7

    # --- migracao: o esquema antigo (uma captura por mao, hand_id como chave) vira a captura 1 ---
    old_root = Path(tmp) / "antigo"
    (old_root / "snapshots").mkdir(parents=True)
    conn = sqlite3.connect(old_root / "pktm.db")
    conn.execute("CREATE TABLE captures (hand_id TEXT PRIMARY KEY, captured_at TEXT NOT NULL, title TEXT, "
                 "snapshot_path TEXT, data TEXT NOT NULL)")
    legacy = replace(flop, hand="111", snapshot_path="snapshots/111.png")
    conn.execute("INSERT INTO captures VALUES (?, ?, ?, ?, ?)",
                 ("111", "2026-11-17T01:00:00", "titulo", "snapshots/111.png", table_to_json(legacy)))
    conn.commit()
    conn.close()
    migrated = CaptureStore(old_root)
    rows = migrated.captures("111")
    assert len(rows) == 1 and (rows[0]["seq"], rows[0]["street"]) == (1, "flop")
    assert rows[0]["snapshot_path"] == "snapshots/111.png" and rows[0]["table"]["pot"] == 504.0
    assert migrated.save(replace(flop, hand="111"), "titulo", image).status == UNCHANGED   # mesma leitura: nao duplica
    assert migrated.save(replace(flop, hand="111", pot=1.0), "titulo", image).seq == 2     # a proxima e a 2

    # --- historico de acoes da mao: a partir das capturas gravadas, o store monta o resumo ---
    from core.models import Action as _A, ActionType as _AT
    from core.street_actions import build_hand_summary

    # As capturas do bloco acima sao artificiais (a 'turn' e a 'river' so trocam community_cards e
    # pot, sem mexer em bets). Cada transicao de board abre uma street nova; duas capturas da
    # mesma street (a 'river' repetida com pot diferente) somam na mesma street, sem abrir outra.
    summary = store.hand_actions(HAND, seat_step=-1, n_seats=9)
    assert summary.hand_id == HAND
    assert [s.street.value for s in summary.streets] == ["Pre-Flop", "Flop", "Turn", "River"], \
        [s.street.value for s in summary.streets]

    # Mao inexistente: resumo vazio, sem quebrar.
    empty = store.hand_actions("999999")
    assert empty.streets == [] and empty.last_aggressor is None

    # Uma mao NOVA com duas capturas de pre-flop: SB/BB posted, depois seat 3 da open-raise.
    new_hand = "305699999"
    before = replace(preflop, hand=new_hand)
    saved_before = store.save(before, TITLES[TORNEIO], image)
    assert saved_before.status == SAVED and saved_before.seq == 1

    after_raise = replace(preflop, hand=new_hand, pot=600.0)
    for p in after_raise.players:
        if p.seat == 3:
            p.current_bet = 120.0
            break
    saved_after = store.save(after_raise, TITLES[TORNEIO], image)
    assert saved_after.status == SAVED and saved_after.seq == 2

    summary = store.hand_actions(new_hand, seat_step=-1, n_seats=9)
    assert [s.street.value for s in summary.streets] == ["Pre-Flop"]
    # O pre-flop deve ter POST_ANTE (7 jogadores ativos x ante 8), POST_SB, POST_BB, e RAISE.
    preflop_actions = summary.streets[0].actions
    assert sum(1 for a in preflop_actions if a.type == _AT.POST_ANTE) == 7
    assert any(a.type == _AT.POST_SB and a.seat == 6 and a.amount == 20.0 for a in preflop_actions), \
        [(a.type.value, a.seat, a.amount) for a in preflop_actions]
    assert any(a.type == _AT.POST_BB and a.seat == 5 and a.amount == 40.0 for a in preflop_actions)
    open_raise = next((a for a in preflop_actions if a.type == _AT.RAISE and a.seat == 3), None)
    assert open_raise is not None and open_raise.amount == 120.0, \
        [(a.type.value, a.seat, a.amount) for a in preflop_actions]
    assert summary.last_aggressor.seat == 3 and summary.current_bet_to_match == 120.0

print("OK: uma mao com varias capturas (pre-flop ao river), sem duplicar leitura igual; caminho com acento; migracao; historico de acoes.")
