"""
strategy_example.py
Como usar o motor de decisao do pktm (pk_agent/strategy) sobre uma mesa lida de verdade.

O exemplo faz quatro coisas, na ordem:

  1. le a mesa da imagem de exemplo e mostra o que o motor responde quando FALTA informacao
     (as cartas do heroi ainda nao sao lidas pelo recognizer) - o motor nao chuta, ele diz
     o que faltou e devolve confianca zero;
  2. repete a decisao com as cartas do heroi fornecidas, para mostrar a saida completa
     (acao, tamanho, EV de cada opcao, justificativa e confianca);
  3. mostra a camada de leitura: com um perfil salvo do adversario, o baseline muda;
  4. compara dois perfis opostos (calling station e nit) contra o mesmo rival, para
     mostrar que a leitura desloca a decisao nos dois sentidos.

Rodar da raiz do projeto:   python strategy_example.py
"""
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.models import Card
from pk_agent.strategy.engine import DecisionEngine, EngineConfig
from pk_agent.strategy.reads import OpponentProfile, OpponentStore
from pk_agent.strategy.state import build_table_view
from rooms.poker_room import PokerRoom


ROOM_NAME = "SwC Poker - Logged in as jeffpk"

# Perfis de exemplo: os numeros caem nas faixas de arquetipo publicadas e a amostra e
# grande o bastante para a confianca do perfil nao ser zero.
PERFIS_EXEMPLO = {
    "calling station": dict(hands=800, vpip=48, pfr=8, three_bet=4,
                            fold_to_cbet=0.28, aggression=0.35),
    "nit": dict(hands=800, vpip=15, pfr=12, three_bet=6,
                fold_to_cbet=0.72, aggression=0.20),
}


def adversario_principal(table_info):
    """
    O mesmo adversario que o motor trata como principal: o maior stack ativo entre os
    rivais. Na SwC o heroi e o assento 0, entao o assento 0 fica de fora.
    """
    rivais = [p for p in table_info.players
              if p.seat != 0 and p.is_present and p.stack > 0]
    return max(rivais, key=lambda p: p.stack) if rivais else None


def mostrar(decisao, titulo):
    print()
    print("=" * 68)
    print(titulo)
    print("=" * 68)
    print(f"acao recomendada : {decisao.action.value}"
          + (f" {decisao.amount:.0f}" if decisao.amount else ""))
    print(f"fase             : {decisao.phase} ({decisao.depth_bb:.1f} BB)")
    print(f"confianca        : {decisao.confidence:.2f}")
    print(f"justificativa    : {decisao.rationale}")
    if decisao.adjustments:
        print("ajustes de leitura:")
        for ajuste in decisao.adjustments:
            print(f"  - {ajuste}")
    if decisao.options:
        print("opcoes:")
        for opcao in decisao.options:
            print(f"  - {opcao.action.value:<7} {opcao.amount:>8.0f}  EV {opcao.ev_bb:>7.2f} BB"
                  f"  ({opcao.rationale})")
    if decisao.missing:
        print("faltou na captura:", ", ".join(decisao.missing))


def main():
    room = PokerRoom(ROOM_NAME)
    table_info = room.update_table_state()
    print(f"mesa lida: pot {table_info.pot}, {len(table_info.players)} assentos, "
          f"board {[str(c) for c in table_info.community_cards]}")

    engine = DecisionEngine(EngineConfig(game_format="mtt"))

    # ---- 1. Sem as cartas do heroi: o motor nao decide ----
    view = build_table_view(table_info)
    mostrar(engine.decide(view), "1. Mesa lida, sem as cartas do heroi")

    # ---- 2. Com as cartas do heroi: a decisao completa ----
    cartas = [Card(rank="A", suit="S"), Card(rank="K", suit="H")]
    view = build_table_view(table_info, hero_cards=cartas, to_act=True, call_amount=0.0)
    mostrar(engine.decide(view), "2. Mesma mesa, com as cartas do heroi (AKs)")

    # ---- 3 e 4. A camada de leitura, com dois perfis opostos ----
    adversario = adversario_principal(table_info)
    if adversario is None:
        print("mesa sem adversario: a camada de leitura nao tem contra quem jogar")
        return

    print(f"\nadversario principal lido na mesa: {adversario.name} "
          f"(stack {adversario.stack:.0f})")

    with tempfile.TemporaryDirectory() as pasta:
        caminho = Path(pasta) / "perfis.db"
        for numero, (rotulo, numeros) in enumerate(PERFIS_EXEMPLO.items(), start=3):
            store = OpponentStore(caminho)
            store.save(OpponentProfile(name=adversario.name, **numeros))
            engine_leitura = DecisionEngine(EngineConfig(game_format="mtt",
                                                         opponent_store=caminho))
            view = build_table_view(table_info, hero_cards=cartas, to_act=True,
                                    call_amount=0.0)
            decisao = engine_leitura.decide(view)
            mostrar(decisao, f"{numero}. Mesma mao contra {adversario.name} "
                             f"lido como {rotulo}")
            print("perfil lido:", store.load(adversario.name).to_dict())


if __name__ == "__main__":
    main()
