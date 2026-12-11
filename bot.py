"""
bot.py
Robo de poker em modo SUGESTAO: captura a mesa em loop, detecta quando e a vez do heroi
e imprime a acao recomendada pelo motor. NAO clica automaticamente — voce executa a acao
manualmente. Use para validar o pipeline antes de automatizar.

Modos:
    LIVE = True   captura ao vivo (Windows, via core/window_handler:detect_windows)
    LIVE = False  roda sobre uma imagem fixa (testar a logica sem mesa aberta)

Uso:
    python bot.py              # modo TEST (imagem de exemplo da config)
    LIVE=True python bot.py    # modo LIVE (janela da SwC aberta)
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np

from core.imageio import read_image
from core.models import Card
from config.room_config import load_room_config
from pk_agent.strategy.engine import DecisionEngine, EngineConfig
from pk_agent.strategy.state import build_table_view
from rooms.poker_room import PokerRoom
from storage.capture_store import CaptureStore, NO_HAND, SAVED, UNCHANGED

from paths import DATA_DIR


# ============================================================
# Configuracao
# ============================================================

PKR_ROOM_NAME = "SwC Poker - Logged in as jeffpk"
LIVE = False
INTERVALO_S = 1.5
SALVAR_CAPTURAS = True

ENGINE_CONFIG = EngineConfig(
    game_format="mtt",
    # players_remaining e prize_payouts ficam None (sem lobby, conforme o usuario pediu).
)


# ============================================================
# Loop principal
# ============================================================

def decidir_e_imprimir(room: PokerRoom, engine: DecisionEngine, table, titulo: str,
                       hero_cards_override=None) -> None:
    """Chama o motor e imprime a decisao. So decide se is_turn=True e ha cartas do heroi."""
    hero = table.hero
    if hero is None:
        print(f"[{titulo}] Sem heroi na mesa (assento 0 vazio)")
        return

    # Status resumido da captura atual
    board_str = ' '.join(str(c) for c in table.community_cards) or '(preflop)'
    print(f"[{titulo}] mao {table.hand} | board {board_str} | pot {table.pot:.0f} "
          f"| is_turn={hero.is_turn} | call {hero.call_amount:.0f} "
          f"| actions={[a.value for a in hero.available_actions]} "
          f"| hole={[(c.rank+c.suit) for c in hero.hole_cards]}")

    if not hero.is_turn:
        return

    # Cartas do heroi: usa as lidas pelo reconhecedor, ou o override (modo TEST)
    hero_cards = hero.hole_cards or hero_cards_override
    if not hero_cards:
        print(f"[{titulo}] vez do heroi mas sem cartas lidas — aguardando captura das cartas")
        return

    # Constroi o TableView para o motor, passando players_remaining e prize_payouts
    # lidos da barra de stats pelo PokerRoom.
    view = build_table_view(
        table,
        hero_cards=hero_cards,
        to_act=hero.is_turn,
        call_amount=hero.call_amount,
        available_actions=hero.available_actions,
        hand_actions=room.hand_actions,
        seat_step=room.config.seat_step,
        players_remaining=room.players_remaining,
        prize_payouts=None,  # estrutura de premios ainda nao lida
    )
    decisao = engine.decide(view)

    # ---- Imprime o audit trail completo ----
    from core.decision_explainer import explain_decision
    print(explain_decision(engine, view, decisao))


def loop_ao_vivo(room: PokerRoom, engine: DecisionEngine,
                store: Optional[CaptureStore] = None) -> None:
    """Loop de captura ao vivo (Windows)."""
    from core.window_handler import detect_windows
    print(f"Detectando mesas da SwC (janela: {PKR_ROOM_NAME!r})...")
    tables = detect_windows(PKR_ROOM_NAME)
    if not tables:
        print("Nenhuma mesa encontrada. Abra a SwC e tente novamente.")
        return

    print(f"Encontradas {len(tables)} mesa(s). Iniciando loop (Ctrl+C para parar)...")
    try:
        while True:
            for table_info in tables:
                title = table_info["title"]
                image = table_info["image"]
                room.update_table_state(image, title=title)
                if SALVAR_CAPTURAS and store is not None:
                    store.save(room.table_info, title, image)
                decidir_e_imprimir(room, engine, room.table_info, title[:30])
            time.sleep(INTERVALO_S)
    except KeyboardInterrupt:
        print("\nRobo interrompido pelo usuario.")


def loop_teste(room: PokerRoom, engine: DecisionEngine) -> None:
    """Modo teste: uma captura da imagem de exemplo da config."""
    config = room.config
    image = read_image(config.sample_image_path)
    if image is None:
        print(f"Nao conseguiu carregar imagem de exemplo: {config.sample_image_path}")
        return
    title = config.sample_title
    print(f"Modo TEST: usando imagem de exemplo ({config.sample_image_path})")
    print(f"Titulo: {title}")
    room.update_table_state(image, title=title)
    hero = room.table_info.hero
    if hero and hero.is_turn and not hero.hole_cards:
        print()
        print("A imagem de exemplo nao tem as cartas do heroi (calibradas pelo usuario")
        print("em mesa real). Para testar o motor, digite as duas cartas do heroi,")
        print("ou ENTER para pular.")
        print("Formato: AS KH (As de espadas, Rei de copas) — rank A23456789TJQK + naipe SHDC")
        try:
            entrada = input("Cartas do heroi (ou ENTER): ").strip().upper()
        except (EOFError, KeyboardInterrupt):
            entrada = ""
        if entrada:
            hero_cards_override = _parse_cartas(entrada)
            if hero_cards_override:
                decidir_e_imprimir(room, engine, room.table_info, "TEST",
                                   hero_cards_override=hero_cards_override)
            else:
                print("Formato invalido. Exemplos validos: AS KH / TD 9C / 2H 7D")
        else:
            print("Sem cartas do heroi — motor nao pode decidir.")
    else:
        decidir_e_imprimir(room, engine, room.table_info, "TEST")


def _parse_cartas(texto: str):
    """Converte 'AS KH' em [Card(rank='A', suit='S'), Card(rank='K', suit='H')]."""
    from core.models import Card
    partes = texto.replace(",", " ").split()
    if len(partes) < 2:
        return None
    cartas = []
    for p in partes[:2]:
        if len(p) < 2:
            return None
        rank = p[0].upper()
        suit = p[1].upper()
        if rank == 'T' or rank == '1':
            rank = 'T' if rank == 'T' else 'T'  # trata 10 como T
        if rank not in "A23456789TJQK" or suit not in "SHDC":
            return None
        cartas.append(Card(rank=rank, suit=suit))
    return cartas


def main():
    room = PokerRoom(PKR_ROOM_NAME)
    engine = DecisionEngine(ENGINE_CONFIG)
    store = CaptureStore(DATA_DIR) if SALVAR_CAPTURAS else None

    if LIVE:
        loop_ao_vivo(room, engine, store)
    else:
        loop_teste(room, engine)


if __name__ == "__main__":
    main()
