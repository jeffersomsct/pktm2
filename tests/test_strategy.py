"""
Motor de decisao: ranges, icm, sizing, fases, leitura e o pipeline completo.

Os numeros comparados aqui sao os publicados nas fontes da pesquisa (docs/ESTRATEGIA.md):
frequencias de abertura por posicao, ranges de shove de heads-up, e as formulas de icm e sizing.

Rodar da raiz do projeto:   python tests/test_strategy.py
"""
from _common import ROOT  # noqa: F401  (ajusta sys.path)

import tempfile
from dataclasses import replace
from pathlib import Path

from core.models import ActionType, Card, Player, Street, TableInfo
from pk_agent.strategy import ranges, sizing
from pk_agent.strategy.cards import QUADS, TWO_PAIR, evaluate
from pk_agent.strategy.engine import DecisionEngine, EngineConfig
from pk_agent.strategy.equity import estimate_equity
from pk_agent.strategy.icm import ICMCalculator
from pk_agent.strategy.models import HeroView, PlayerView, TableView
from pk_agent.strategy.phases import StackRegime, TournamentPhase, classify
from pk_agent.strategy.reads import (
    Archetype, OpponentProfile, OpponentStore, classify_archetype, exploit_adjustments,
    profile_confidence,
)
from pk_agent.strategy.state import assign_positions, build_table_view


# ============================================================
# Ranges: a frequencia bate com a fonte
# ============================================================

# Cash 6-max 100 BB: UTG 17 | HJ 22 | CO 28 | BTN 42 | SB 44.
for pos, target in ranges.CASH_100BB.items():
    chart = ranges.open_chart("cash6max100", pos, 100)
    assert chart is not None, f"sem chart para {pos}"
    assert abs(chart.frequency - target) <= 0.6, f"cash {pos}: {chart.frequency} != {target}"

# Torneio por profundidade (beyondgto): BTN 41% a 10 BB e 56% a 100 BB.
for depth, targets in ranges.MTT_BY_DEPTH.items():
    for pos, target in targets.items():
        chart = ranges.open_chart("mtt", pos, depth)
        assert chart is not None, f"sem chart de torneio para {pos}"
        assert abs(chart.frequency - target) <= 0.6, f"torneio {pos} {depth}BB: {chart.frequency} != {target}"

# Push/fold multiway (flopiq): BTN 59,6% a 10 BB, SB 68%.
for depth, targets in ranges.PUSHFOLD_MTT.items():
    for pos, target in targets.items():
        chart = ranges.push_fold_chart(pos, depth)
        assert chart is not None, f"sem chart push/fold para {pos}"
        assert abs(chart.frequency - target) <= 0.6, f"push/fold {pos} {depth}BB: {chart.frequency} != {target}"

# Heads-up Nash (pdc): SB 58,4% e BB 37,3% a 10 BB sem antes.
for depth, (shove, call) in ranges.HU_PUSHFOLD.items():
    assert abs(ranges.hu_shove_chart(depth).frequency - shove) <= 0.6, f"hu shove {depth}BB"
    assert abs(ranges.hu_call_chart(depth).frequency - call) <= 0.6, f"hu call {depth}BB"

# Com antes o range alarga (5 a 8 pontos percentuais).
assert ranges.hu_shove_chart(10, with_ante=True).frequency > ranges.hu_shove_chart(10).frequency
assert ranges.hu_call_chart(10, with_ante=True).frequency > ranges.hu_call_chart(10).frequency

# Estrutura: o botao abre bem mais que o UTG, e pares entram antes de offsuits fracos.
btn = ranges.open_chart("mtt", "BTN", 50)
utg = ranges.open_chart("mtt", "UTG", 50)
assert btn.frequency > utg.frequency
assert btn.contains([Card(rank="A", suit="S"), Card(rank="A", suit="H")])
assert not utg.contains([Card(rank="7", suit="S"), Card(rank="2", suit="H")])


# ============================================================
# ICM
# ============================================================

icm = ICMCalculator([100.0, 50.0])

# Heads-up: o dinheiro e linear nas fichas e o BF e 1, entao o jogo volta a chip-EV.
assert abs(icm.equity([50, 50]) - 75.0) < 1e-6, icm.equity([50, 50])
assert abs(icm.bubble_factor([50, 50]) - 1.0) < 1e-6
assert abs(icm.assess([50, 50]).required_equity - 0.5) < 1e-6

# Bolha: o BF sobe de 1 e a exigencia ultrapassa os 50% de chip-EV.
bubble = icm.assess([20, 30, 50], hero_index=0, opponent_index=1, chip_equity_required=0.5)
assert bubble.available
assert bubble.bubble_factor > 1.0, bubble.bubble_factor
assert bubble.required_equity > 0.5, bubble.required_equity
assert bubble.risk_premium > 0.0

# Sem estrutura de premios: o motor sinaliza que esta em chip-EV.
assert not ICMCalculator([]).available
assert ICMCalculator([]).assess([50, 50]).available is False


# ============================================================
# Sizing e matematica do pot
# ============================================================

assert abs(sizing.pot_odds_required(1.0, 3.0) - 0.25) < 1e-9
assert abs(sizing.alpha(1.0, 3.0) - 0.25) < 1e-9
assert abs(sizing.alpha(3.0, 3.0) - 0.5) < 1e-9
assert abs(sizing.bluff_share(3.0, 3.0) - 1.0 / 3.0) < 1e-9
assert abs(sizing.bluff_share(4.5, 3.0) - 0.375) < 1e-9
assert abs(sizing.mdf(3.0, 3.0) - 0.5) < 1e-9
assert abs(sizing.spr(30.0, 10.0) - 3.0) < 1e-9

# Sizing geometrico: a formula f = ((2*SPR + 1)^(1/streets) - 1)/2 da 54,0% do pot por
# rua com SPR 4 e tres streets. A fonte publica 54,25% para o mesmo spot - a diferenca de
# 0,25 ponto e arredondamento da fonte, e o motor segue a formula.
assert abs(sizing.geometric_fraction(40.0, 10.0, 3) - 0.5400) < 0.002
assert abs(sizing.geometric_fraction(40.0, 10.0, 3) - 0.5425) < 0.005
schedule = sizing.geometric_schedule(40.0, 10.0, 3)
assert len(schedule) == 3
assert abs(sum(b for b, _ in schedule) - 40.0) < 0.5


# ============================================================
# Fases: dois eixos independentes
# ============================================================

def _table(stack=6000.0, bb=40.0, players=6, pot=0.0, remaining=None, payouts=None):
    seats = list(range(players))
    players_list = []
    for seat in seats:
        players_list.append(Player(name=f"p{seat}", seat=seat, stack=stack,
                                   current_bet=0.0, is_present=True, is_active=True,
                                   is_hero=(seat == 0)))
    hero = HeroView(hole_cards=[Card(rank="A", suit="S"), Card(rank="K", suit="H")],
                     stack=stack, position="CO", seat=0, to_act=True)
    views = [PlayerView(name=p.name, seat=p.seat, stack=p.stack, bet=p.current_bet,
                        position="BTN" if p.seat == 5 else None, is_hero=p.is_hero)
             for p in players_list]
    return TableView(street=Street.PREFLOP, pot=pot, board=[], players=views, hero=hero,
                     sb=20.0, bb=bb, ante=0.0, dealer_seat=5, seats=9,
                     players_remaining=remaining, prize_payouts=payouts, missing=[])


deep = classify(_table(stack=6000.0, bb=40.0))
assert deep.regime == StackRegime.DEEP
assert deep.phase == TournamentPhase.EARLY
assert abs(deep.depth_bb - 150.0) < 0.01

short = classify(_table(stack=200.0, bb=40.0))
assert short.regime == StackRegime.PUSH_FOLD
assert short.effective_depth_bb == 5.0

# Com numero de jogadores restantes e premios, a fase do torneio aparece.
# Bolha: o proximo eliminado nao recebe premio (restam 3 para 2 premios).
bubble = classify(_table(stack=800.0, bb=40.0, remaining=3, payouts=[100.0, 50.0]))
assert bubble.phase == TournamentPhase.BUBBLE
assert bubble.is_money_phase

# No dinheiro: todos os que restam ja estao pagando (12 pagam, 12 restam).
money = classify(_table(stack=800.0, bb=40.0, remaining=12,
                         payouts=[100.0, 50.0, 20.0, 10.0, 5.0, 3.0, 2.0, 1.0, 1.0, 1.0, 1.0, 1.0]))
assert money.phase == TournamentPhase.MONEY
assert money.is_money_phase

# Dois jogadores restantes e dois premios: mesa final (e nao heads-up de cash).
duelo = classify(_table(stack=800.0, bb=40.0, remaining=2, payouts=[100.0, 50.0]))
assert duelo.phase == TournamentPhase.FINAL_TABLE

final = classify(_table(stack=800.0, bb=40.0, remaining=8, payouts=[100.0, 50.0, 20.0]))
assert final.phase == TournamentPhase.FINAL_TABLE

# Longe do dinheiro, a fase do torneio e indeterminada e o motor usa o regime de stack.
sem_premios = classify(_table(stack=800.0, bb=40.0, remaining=40, payouts=None))
assert sem_premios.phase == TournamentPhase.MIDDLE
assert any("regime de stack" in n for n in sem_premios.notes)


# ============================================================
# Leitura do adversario
# ============================================================

assert classify_archetype(14, 12) == Archetype.NIT
assert classify_archetype(23, 19) == Archetype.TAG
assert classify_archetype(31, 26) == Archetype.LAG
assert classify_archetype(50, 40) == Archetype.MANIAC
assert classify_archetype(45, 8) == Archetype.CALLING_STATION
assert classify_archetype(35, 10) == Archetype.PASSIVE_FISH

# Amostra pequena nao da confianca: o motor nao desvia do baseline.
assert profile_confidence(30) == 0.0
assert 0.0 < profile_confidence(120) < 1.0
assert profile_confidence(1000) == 1.0

profile = OpponentProfile(name="villain", hands=400, vpip=45, pfr=8,
                           fold_to_cbet=0.75, confidence=profile_confidence(400))
assert profile.archetype == Archetype.CALLING_STATION

adjustments = exploit_adjustments(profile, multiway=False, money_phase=False)
assert adjustments, "a leitura de uma calling station precisa gerar ajuste"
assert any(a.direction == "value" for a in adjustments)

# Perto do dinheiro o icm pesa mais: o mesmo desvio cai pela metade.
money_adjustments = exploit_adjustments(profile, multiway=False, money_phase=True)
assert sum(a.magnitude for a in money_adjustments) < sum(a.magnitude for a in adjustments)

# Multiway reduz o peso da leitura.
multiway = exploit_adjustments(profile, multiway=True, money_phase=False)
assert sum(a.magnitude for a in multiway) < sum(a.magnitude for a in adjustments)

with tempfile.TemporaryDirectory() as tmp:
    store = OpponentStore(Path(tmp) / "perfis.db")
    store.save(profile)
    loaded = store.load("villain")
    assert loaded is not None and loaded.name == "villain"
    assert loaded.archetype == Archetype.CALLING_STATION
    assert store.load("ninguem") is None


# ============================================================
# Posicoes: mesma ordem do core/blinds.py
# ============================================================

players = [Player(name="", seat=s, stack=1.0, is_present=True, is_active=True) for s in range(9)]
positions = assign_positions(players, dealer_seat=0, n_seats=9)
assert positions[8] == "SB" and positions[7] == "BB" and positions[0] == "BTN"
assert positions[6] == "UTG" and positions[5] == "UTG+1" and positions[4] == "UTG+2"
assert positions[3] == "MP" and positions[2] == "HJ" and positions[1] == "CO"


# ============================================================
# Pipeline do motor
# ============================================================

def _hero_table(hole, stack=6000.0, bb=40.0, pot=80.0, position="BTN", call=0.0):
    views = [
        PlayerView(name="villain", seat=1, stack=stack, bet=call, position="BB",
                   is_active=True),
        PlayerView(name="heroi", seat=0, stack=stack, bet=0.0, position=position,
                   is_active=True, is_hero=True),
    ]
    hero = HeroView(hole_cards=hole, stack=stack, bet=0.0, position=position, seat=0,
                    to_act=True, call_amount=call)
    return TableView(street=Street.PREFLOP, pot=pot, board=[], players=views, hero=hero,
                     sb=bb / 2, bb=bb, ante=0.0, dealer_seat=2, seats=9, missing=[])


engine = DecisionEngine(EngineConfig(game_format="mtt"))

# Sem as cartas do heroi: o motor nao decide, e diz o que faltou.
sem_cartas = engine.decide(_hero_table([], pot=0.0))
assert sem_cartas.confidence == 0.0
assert "cartas do heroi" in sem_cartas.rationale

# Botao com mao forte: abre.
abertura = engine.decide(_hero_table([Card(rank="A", suit="S"), Card(rank="A", suit="H")]))
assert abertura.action == ActionType.RAISE, abertura.action
assert abertura.amount > 0
assert abertura.options and abertura.options[0].rationale

# Botao com mao fraca: folda.
fraca = engine.decide(_hero_table([Card(rank="7", suit="S"), Card(rank="2", suit="H")]))
assert fraca.action == ActionType.FOLD, fraca.action

# Encarando uma aposta grande: a mao media nao paga a pot odds, o par de ases paga.
grande = _hero_table([Card(rank="K", suit="S"), Card(rank="Q", suit="S")], pot=200.0, call=300.0)
assert engine.decide(grande).action == ActionType.FOLD, engine.decide(grande).rationale
aa = _hero_table([Card(rank="A", suit="S"), Card(rank="A", suit="H")], pot=200.0, call=120.0)
assert engine.decide(aa).action in (ActionType.CALL, ActionType.RAISE), engine.decide(aa).rationale

# Heads-up com stack curto: shove ou fold, nunca raise.
hu = TableView(
    street=Street.PREFLOP, pot=40.0, board=[],
    players=[
        PlayerView(name="villain", seat=1, stack=200.0, bet=0.0, position="BB", is_active=True),
        PlayerView(name="heroi", seat=0, stack=200.0, bet=0.0, position="SB", is_active=True,
                   is_hero=True),
    ],
    hero=HeroView(hole_cards=[Card(rank="A", suit="S"), Card(rank="K", suit="H")],
                  stack=200.0, position="SB", seat=0, to_act=True),
    sb=20.0, bb=40.0, ante=0.0, dealer_seat=0, seats=2, missing=[],
)
hu_decision = engine.decide(hu)
assert hu_decision.action in (ActionType.ALL_IN, ActionType.FOLD), hu_decision.action
assert hu_decision.phase == "heads-up"

# A saida e serializavel, para a camada de execucao consumir depois.
payload = abertura.to_dict()
assert payload["action"] and "options" in payload and "missing" in payload


# ============================================================
# Integracao com o recognizer: a mesa real vira estado do motor
# ============================================================

from _common import load_fixture, quiet, TORNEIO  # noqa: E402
from config.room_config import get_swc_poker_config_v3  # noqa: E402
from poker_table_recognizer import TableAnalyzer  # noqa: E402

config = get_swc_poker_config_v3()
with quiet():
    table_info = TableAnalyzer(config).analyze_table(load_fixture(TORNEIO),
                                                      title=config.sample_title)
view = build_table_view(table_info)
assert view.street == Street.PREFLOP
assert view.pot > 0
assert "cartas do heroi" in view.missing
assert view.hero.stack > 0

integrated = engine.decide(view)
assert integrated.confidence == 0.0
assert "cartas do heroi" in integrated.rationale


# ============================================================
# Regressao: o heroi nao pode ser contado como adversario
# ============================================================

# O recognizer ainda nao marca quem e o heroi (is_hero fica False para todo mundo).
# A camada de estado precisa assumir o assento 0 e MARCA-lo: sem isso o heroi entra na
# propria lista de adversarios, conta como multiway, falseia o heads-up e ainda pode ser
# lido como rival pelo motor.
mesa_sem_marca = TableInfo(
    hand="h1", pot=100.0, small_pot=0.0, dealer_position=0,
    players=[
        Player(name="heroi", seat=0, stack=1000.0, current_bet=0.0,
               is_present=True, is_active=True),
        Player(name="rival", seat=1, stack=500.0, current_bet=0.0,
               is_present=True, is_active=True),
    ],
    sb_amount=5.0, bb_amount=10.0, ante=0.0,
)
view_sem_marca = build_table_view(mesa_sem_marca)
assert view_sem_marca.hero.seat == 0, view_sem_marca.hero.seat
herois = [p for p in view_sem_marca.players if p.is_hero]
assert len(herois) == 1 and herois[0].seat == 0, herois
assert len(view_sem_marca.opponents) == 1, view_sem_marca.opponents
assert view_sem_marca.is_heads_up, "sao dois jogadores na mesa: e heads-up"
assert len(view_sem_marca.active_opponents) == 1

# O motor nao pode ler o perfil do proprio heroi: o adversario principal e o rival.
with tempfile.TemporaryDirectory() as tmp:
    caminho = Path(tmp) / "perfis.db"
    store = OpponentStore(caminho)
    store.save(OpponentProfile(name="heroi", hands=800, vpip=48, pfr=8,
                               fold_to_cbet=0.25))
    store.save(OpponentProfile(name="rival", hands=800, vpip=15, pfr=12,
                               fold_to_cbet=0.72))
    motor_leitura = DecisionEngine(EngineConfig(game_format="mtt",
                                                opponent_store=caminho))
    decisao_leitura = motor_leitura.decide(
        build_table_view(mesa_sem_marca,
                         hero_cards=[Card(rank="A", suit="S"), Card(rank="K", suit="H")],
                         to_act=True, call_amount=0.0))
    assert decisao_leitura.adjustments, "com perfil salvo a leitura tem que aparecer"
    assert any("nit" in a for a in decisao_leitura.adjustments), decisao_leitura.adjustments
    assert not any("calling station" in a for a in decisao_leitura.adjustments), \
        "o motor leu o perfil do heroi como se fosse do rival"

# A decisao e reproduzivel: mesmo estado lido, mesma acao e mesmo EV. Sem isso nenhum
# ajuste de leitura pode ser auditado depois.
estado_igual = _hero_table([Card(rank="A", suit="S"), Card(rank="K", suit="H")])
primeira = engine.decide(estado_igual)
segunda = engine.decide(estado_igual)
assert primeira.action == segunda.action
assert abs(primeira.amount - segunda.amount) < 1e-9
assert primeira.rationale == segunda.rationale

# A semente continua sobrescritivel, para quem quiser amostrar alternativas.
motor_aleatorio = DecisionEngine(EngineConfig(game_format="mtt", seed=None))
assert motor_aleatorio.decide(estado_igual).options

# ============================================================
# Equidade: o Monte Carlo mede o que a teoria diz
# ============================================================

# AKs contra mao aleatoria ganha por volta de 65%; contra o topo do range cai para perto
# da metade. Se a simulacao inventar mesa impossivel, esses numeros saem tortos.
ak = [Card(rank="A", suit="S"), Card(rank="K", suit="H")]
largo = estimate_equity(ak, [], opponents=1, tightness=0.0, iterations=1200, seed=11)
apertado = estimate_equity(ak, [], opponents=1, tightness=1.0, iterations=1200, seed=11)
assert 0.55 <= largo <= 0.75, largo
assert apertado < largo, (apertado, largo)

# Apertar o range do adversario nunca aumenta a equity do heroi.
anterior = 1.0
for apertureza in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
    valor = estimate_equity(ak, [], opponents=1, tightness=apertureza,
                            iterations=800, seed=5)
    assert valor <= anterior + 0.03, (apertureza, valor, anterior)
    anterior = valor

# Tabuleiro e maos dos adversarios saem do mesmo baralho: nenhuma carta se repete.
# (o defeito antigo sorteava a mao do adversario fora do baralho do tabuleiro, o que
#  criava mao impossivel e quebrava o avaliador)
for semente in range(20):
    valor = estimate_equity(ak, [Card(rank="A", suit="D"), Card(rank="K", suit="C"),
                                  Card(rank="Q", suit="C")],
                            opponents=2, tightness=0.3, iterations=200, seed=semente)
    assert 0.0 <= valor <= 1.0, valor

# O avaliador nao quebra com mao degenerada: tres pares e cinco de um naipe.
tres_pares = evaluate([Card(rank="A", suit="S"), Card(rank="A", suit="H"),
                        Card(rank="K", suit="S"), Card(rank="K", suit="H"),
                        Card(rank="Q", suit="S"), Card(rank="Q", suit="H"),
                        Card(rank="J", suit="S")])
assert tres_pares[0] == TWO_PAIR, tres_pares
cinco = evaluate([Card(rank="A", suit="S"), Card(rank="A", suit="S"),
                   Card(rank="A", suit="H"), Card(rank="A", suit="D"),
                   Card(rank="A", suit="C")])
assert cinco[0] == QUADS, cinco


# ============================================================
# Sequencia de acoes da street: o motor consome o HandActionSummary
# ============================================================

# Cenario: pre-flop, hero (seat 0) enfrenta open-raise do seat 2 (de 0 para 100).
from core.models import Action, Position
from core.street_actions import StreetActionTracker

pf_players = [
    Player(name="hero", seat=0, stack=1000, current_bet=0, is_present=True, is_active=True,
           pos_preflop=Position.BTN),
    Player(name="A", seat=2, stack=1000, current_bet=100, is_present=True, is_active=True),
    Player(name="B", seat=3, stack=1000, current_bet=0, is_present=True, is_active=True),
    Player(name="D", seat=4, stack=1000, current_bet=20, is_present=True, is_active=True,
           pos_preflop=Position.SB),
    Player(name="E", seat=5, stack=1000, current_bet=40, is_present=True, is_active=True,
           pos_preflop=Position.BB),
]
pf_before = TableInfo(hand="42", pot=60.0, small_pot=0.0, dealer_position=0,
                     players=[replace(p, current_bet=0.0) if p.seat == 2 else p
                              for p in pf_players])
pf_after = TableInfo(hand="42", pot=160.0, small_pot=0.0, dealer_position=0, players=pf_players)

tracker = StreetActionTracker(hand_id="42", seat_step=-1, n_seats=9)
tracker.feed(pf_before)
tracker.feed(pf_after)

# Sem hand_actions: TableView tem actions_this_street vazia e o `missing` inclui
# 'sequencia de acoes da street' (o motor sabe que esta decido as cegas sobre acao passada).
view = build_table_view(pf_after, hero_cards=[Card(rank="A", suit="S"), Card(rank="K", suit="H")],
                        to_act=True, call_amount=100.0,
                        available_actions=[ActionType.FOLD, ActionType.CALL, ActionType.RAISE])
assert view.actions_this_street == []
assert "sequencia de acoes da street" in view.missing, view.missing
assert view.last_aggressor is None and view.current_bet_to_match == 0.0

# Com hand_actions: TableView tem a acao de raise do seat 2 como last_aggressor e o
# current_bet_to_match = 100. O `missing` NAO inclui mais 'sequencia de acoes da street'.
view = build_table_view(pf_after, hero_cards=[Card(rank="A", suit="S"), Card(rank="K", suit="H")],
                        to_act=True, call_amount=100.0,
                        available_actions=[ActionType.FOLD, ActionType.CALL, ActionType.RAISE],
                        hand_actions=tracker.summary)
assert view.last_aggressor is not None and view.last_aggressor.seat == 2
assert view.last_aggressor.type == ActionType.RAISE
assert view.current_bet_to_match == 100.0
assert view.actions_this_street, view.actions_this_street
# O POST_SB e o POST_BB tambem entram na lista de acoes da street corrente (preflop).
assert any(a.type == ActionType.POST_SB for a in view.actions_this_street)
assert any(a.type == ActionType.POST_BB for a in view.actions_this_street)
assert "sequencia de acoes da street" not in view.missing, view.missing
assert view.n_raises_this_street == 1
assert view.has_aggressor

# Se a mesa nao tem apostas adversarias (todo mundo checkou) e ha hand_actions, nao ha
# agressor e o `missing` nao reclama (a street vazia e legitima aqui).
check_players = [
    Player(name="hero", seat=0, stack=1000, current_bet=0, is_present=True, is_active=True,
           pos_preflop=Position.BTN),
    Player(name="A", seat=2, stack=1000, current_bet=0, is_present=True, is_active=True,
           pos_preflop=Position.BB),
]
check_table = TableInfo(hand="43", pot=60.0, small_pot=0.0, dealer_position=0,
                       community_cards=[Card(rank="2", suit="S"), Card(rank="3", suit="H"),
                                        Card(rank="4", suit="C")],
                       players=check_players)
tracker2 = StreetActionTracker(hand_id="43", seat_step=-1, n_seats=9)
tracker2.feed(check_table)
view = build_table_view(check_table, hero_cards=[Card(rank="A", suit="S"), Card(rank="K", suit="H")],
                        to_act=True, call_amount=0.0,
                        available_actions=[ActionType.CHECK, ActionType.BET],
                        hand_actions=tracker2.summary)
assert view.last_aggressor is None
assert view.current_bet_to_match == 0.0
assert "sequencia de acoes da street" not in view.missing, view.missing


# ============================================================
# HeroInfo respeitado pelo motor: CHECK vira opcao quando nao ha aposta
# ============================================================

# Cenario: pos-flop, sem aposta na mesa, equity muito baixa. Sem CHECK disponivel,
# o motor escolhe BET (EV negativo, mas era a unica opcao antes). Com CHECK disponivel,
# o motor escolhe CHECK (EV=0) — e isso resolve o bug do "BET com EV -3,7 BB".
from core.models import Card as _C, Player as _P, TableInfo as _T
from pk_agent.strategy.models import HeroView as _HV, PlayerView as _PV, TableView as _TV

# Mesa heads-up no flop, hero em BB com 2 cartelhos (equity ~5% contra 1 oponente)
flop_board = [_C(rank="9", suit="S"), _C(rank="7", suit="H"), _C(rank="A", suit="C")]
flop_table = _TV(
    street=Street.FLOP, pot=120.0, board=flop_board,
    players=[
        _PV(name="villain", seat=1, stack=1000, bet=0, position="SB", is_active=True),
        _PV(name="hero", seat=0, stack=1000, bet=0, position="BB", is_active=True, is_hero=True),
    ],
    hero=_HV(hole_cards=[_C(rank="2", suit="D"), _C(rank="3", suit="D")],
             stack=1000, bet=0, position="BB", seat=0, to_act=True,
             call_amount=0.0, available_actions=[ActionType.CHECK, ActionType.BET]),
    sb=20.0, bb=40.0, ante=0.0, dealer_seat=1, seats=9, missing=[],
)
decisao_flop = engine.decide(flop_table)
# Com equity baixa, CHECK (EV=0) deve bater BET (EV negativo).
assert decisao_flop.action in (ActionType.CHECK, ActionType.BET), decisao_flop.action
# Se o motor escolheu CHECK, foi porque BET tinha EV < 0 — exatamente o bug que o user relatou.
check_option = next((o for o in decisao_flop.options if o.action == ActionType.CHECK), None)
bet_option = next((o for o in decisao_flop.options if o.action == ActionType.BET), None)
assert check_option is not None, "motor deve considerar CHECK como opcao quando call == 0"
assert bet_option is not None, "motor deve considerar BET como opcao mesmo quando call == 0"
# Se o BET tem EV negativo, o motor deve escolher CHECK.
if bet_option.ev_bb < 0:
    assert decisao_flop.action == ActionType.CHECK, \
        f"BET EV={bet_option.ev_bb} < 0 mas motor escolheu {decisao_flop.action}"

# Sem available_actions (reconhecedor sem HeroInfo), o motor continua como antes
# (backward-compat): CHECK nao e considerado, mas BET ainda e (mesmo com EV negativo).
flop_no_info = _TV(
    street=Street.FLOP, pot=120.0, board=flop_board,
    players=[
        _PV(name="villain", seat=1, stack=1000, bet=0, position="SB", is_active=True),
        _PV(name="hero", seat=0, stack=1000, bet=0, position="BB", is_active=True, is_hero=True),
    ],
    hero=_HV(hole_cards=[_C(rank="2", suit="D"), _C(rank="3", suit="D")],
             stack=1000, bet=0, position="BB", seat=0, to_act=True, call_amount=0.0,
             available_actions=[]),     # vazio = sem HeroInfo
    sb=20.0, bb=40.0, ante=0.0, dealer_seat=1, seats=9, missing=[],
)
decisao_no_info = engine.decide(flop_no_info)
# Mesmo sem HeroInfo, agora CHECK e adicionado pelo motor (EV=0) e vence sobre BET negativo.
assert any(o.action == ActionType.CHECK for o in decisao_no_info.options), \
    "motor deve adicionar CHECK mesmo sem available_actions preenchido (EV=0 e sempre valido)"

# Hero facing all-in com stack insuficiente: disponivel so FOLD e ALL_IN
allin_view = _TV(
    street=Street.PREFLOP, pot=140.0, board=[],
    players=[
        _PV(name="villain", seat=1, stack=2000, bet=100, position="UTG", is_active=True),
        _PV(name="hero", seat=0, stack=30, bet=0, position="BB", is_active=True, is_hero=True),
    ],
    hero=_HV(hole_cards=[_C(rank="A", suit="S"), _C(rank="K", suit="H")],
             stack=30, bet=0, position="BB", seat=0, to_act=True, call_amount=100.0,
             available_actions=[ActionType.FOLD, ActionType.ALL_IN]),
    sb=20.0, bb=40.0, ante=0.0, dealer_seat=2, seats=9, missing=[],
)
decisao_allin = engine.decide(allin_view)
# O motor deve respeitar: nao deve escolher CALL (nao disponivel, stack insuficiente).
assert decisao_allin.action in (ActionType.FOLD, ActionType.ALL_IN), \
    f"motor escolheu {decisao_allin.action} mas so FOLD/ALL_IN estavam disponiveis"

print("OK: motor de decisao (ranges, icm, sizing, fases, leitura, pipeline e integracao).")
