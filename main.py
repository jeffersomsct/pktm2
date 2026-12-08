"""
main.py
Captura as mesas abertas e guarda a captura em data/ (ver storage/capture_store.py).

Sem hash nem identificacao de mesa: a chave e o numero da mao, que cobre o jogo inteiro (pre-flop ao
river). Uma mao tem varias capturas, uma por momento em que voce capturar. Quem decide QUANDO capturar
(por exemplo, a cada decisao do heroi) e o chamador; aqui cada execucao captura uma vez.

LIVE = False roda sobre a imagem de exemplo, sem mesa ao vivo (qualquer sistema operacional).
"""
from core.imageio import read_image
from paths import DATA_DIR
from core.printer import print_players_table, print_table_status
from rooms.poker_room import PokerRoom
from storage.capture_store import NO_HAND, SAVED, UNCHANGED, CaptureStore


# ============================================================
# Configuracao
# ============================================================

PKR_ROOM_NAME = "SwC Poker - Logged in as jeffpk"
LIVE = False                                      # True = captura ao vivo (Windows)


# ============================================================
# Fluxo principal
# ============================================================

def main():
    store = CaptureStore(DATA_DIR)

    # ---- Captura ----
    if LIVE:
        from core.window_handler import detect_windows   # so Windows (pywin32)
        tables = detect_windows(PKR_ROOM_NAME)
        if not tables:
            print("Nenhuma mesa encontrada.")
            return
    else:
        config = PokerRoom(PKR_ROOM_NAME).config            # a imagem de exemplo e o titulo dela vem da config
        tables = [{"title": config.sample_title, "image": read_image(config.sample_image_path)}]

    for table in tables:
        title, image = table["title"], table["image"]

        # ---- Le a mesa ----
        room = PokerRoom(PKR_ROOM_NAME)
        room.update_table_state(image, title=title)

        # ---- Exibe ----
        print_table_status(room)
        print_players_table(room)
        print(f"Blinds (do titulo): SB={room.sb_amount} BB={room.bb_amount} Ante={room.ante}")

        # ---- Guarda ----
        result = store.save(room.table_info, title, image)
        if result.status == SAVED:
            print(f"[SALVA] mao {room.hand_id}, captura {result.seq} ({result.street}) -> {result.path}")
        elif result.status == UNCHANGED:
            print(f"[SEM MUDANCA] mao {room.hand_id}: igual a captura {result.seq}, nada gravado")
        elif result.status == NO_HAND:
            print(f"[SEM NUMERO DE MAO] o OCR nao leu a mao; imagem e leitura guardadas em {result.path}")

    print(f"\nTotal: {store.count()} capturas de {store.count_hands()} maos")


if __name__ == "__main__":
    main()
