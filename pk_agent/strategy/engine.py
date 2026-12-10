"""
pk_agent/strategy/engine.py
O motor: estado -> decisao, com as camadas na ordem que a pesquisa define.

    1. portao de observabilidade  - o que faltou nesta captura derruba a confianca
    2. classificacao             - fase do torneio, regime de stack, formato da mesa
    3. baseline GTO              - frequencia de abertura, shove ou call por posicao
    4. modulacao ICM             - risk premium comprime o range onde o premio esta em jogo
    5. overlay de leitura         - o perfil do adversario desloca o baseline
    6. dimensionamento           - tamanho da aposta ou do raise
    7. saida                     - acao, tamanho, EV de cada opcao, justificativa, confianca

A ordem importa: perto do dinheiro o icm vence a leitura; pot multiway reduz o peso da
leitura; e o desvio explorativo e sempre proporcional a confianca do perfil.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core.models import ActionType, Card
from pk_agent.strategy import sizing
from pk_agent.strategy.cards import preflop_score, score_percentile
from pk_agent.strategy.equity import estimate_equity
from pk_agent.strategy.icm import ICMCalculator
from pk_agent.strategy.models import Decision, DecisionOption, TableView
from pk_agent.strategy.phases import PhaseAssessment, StackRegime, TournamentPhase, classify
from pk_agent.strategy.ranges import Chart, hu_call_chart, hu_shove_chart, open_chart, push_fold_chart
from pk_agent.strategy.reads import (
    Archetype, ExploitAdjustment, OpponentProfile, OpponentStore, exploit_adjustments,
    read_live_signals, add_timing_signal,
)


def archetype_of(profile: Optional[OpponentProfile]) -> Archetype:
    """O arquetipo do perfil, ou desconhecido quando nao ha perfil."""
    return profile.archetype if profile else Archetype.UNKNOWN


def format_adjustment(adjustment: ExploitAdjustment) -> str:
    """Um ajuste de leitura em texto auditavel: rotulo, direcao e tamanho."""
    return (f"{adjustment.label} ({adjustment.direction}, {adjustment.magnitude:.0%}, "
            f"confianca {adjustment.confidence:.0%}): {adjustment.note}")

# Percentil minimo para 3-bet, por comportamento do adversario. O baseline fica em 85.
THREEBET_BASE = 0.85
THREEBET_BY_ARCHETYPE = {
    Archetype.NIT: 0.78,             # nit folda: mais 3-bet compensa
    Archetype.TAG: 0.85,
    Archetype.LAG: 0.85,
    Archetype.MANIAC: 0.93,          # maniac raise: 3-bet vira Call Down
    Archetype.CALLING_STATION: 0.90,
    Archetype.PASSIVE_FISH: 0.88,
    Archetype.UNKNOWN: 0.85,
}

# Tightness do range adversario, por arquetipo (0 = qualquer mao, 1 = so mao forte).
TIGHTNESS_BY_ARCHETYPE = {
    Archetype.NIT: 0.80,
    Archetype.TAG: 0.62,
    Archetype.LAG: 0.45,
    Archetype.MANIAC: 0.30,
    Archetype.CALLING_STATION: 0.18,
    Archetype.PASSIVE_FISH: 0.25,
    Archetype.UNKNOWN: 0.50,
}


# Semente padrao da amostragem Monte Carlo. A decisao precisa ser reproduzivel: o
# mesmo estado lido tem que devolver a mesma acao e o mesmo EV, senao nenhum ajuste pode
# ser auditado depois. Para buscar alternativas, seed=None.
DEFAULT_SEED = 42


@dataclass
class EngineConfig:
    """Ajustes do motor. Tudo que a pesquisa expoe como parametro fica aqui."""
    game_format: str = "mtt"                 # 'mtt' ou 'cash6max100'
    prize_payouts: Optional[List[float]] = None
    players_remaining: Optional[int] = None
    opponent_store: Optional[Path] = None
    equity_iterations: int = 1200            # ~90 ms por estimativa; erro de ~1 ponto
    exploit_weight: float = 1.0              # quanto a leitura pesa sobre o baseline
    require_icm_for_money_phase: bool = False
    seed: Optional[int] = DEFAULT_SEED       # None = amostragem aleatoria


class DecisionEngine:
    """O motor. Decide com o que a mesa oferece e diz o que faltou."""

    def __init__(self, config: Optional[EngineConfig] = None):
        self.config = config or EngineConfig()
        self.icm = ICMCalculator(self.config.prize_payouts)
        self.store = OpponentStore(self.config.opponent_store) if self.config.opponent_store else None

    # ---- Entrada ----

    def decide(self, table: TableView) -> Decision:
        """Decide a acao do heroi com o estado lido da mesa."""
        phase = classify(table)
        if not table.hero.hole_cards:
            return self._blocked(table, phase)

        adjustments = self._read_adjustments(table, phase)
        opponent = self._main_opponent(table)

        if table.street_number == 0:
            decision = self._preflop(table, phase, adjustments, opponent)
        else:
            decision = self._postflop(table, phase, adjustments, opponent)

        decision.phase = phase.label
        decision.depth_bb = phase.effective_depth_bb
        decision.missing = list(table.missing)
        decision.adjustments = [format_adjustment(a) for a in adjustments]
        decision.confidence = self._confidence(table, phase, adjustments, decision)
        return decision

    def _blocked(self, table: TableView, phase: PhaseAssessment) -> Decision:
        """Sem as cartas do heroi nao ha decisao: o motor diz isso em vez de chutar."""
        return Decision(
            action=ActionType.FOLD,
            amount=0.0,
            options=[],
            confidence=0.0,
            rationale="sem as cartas do heroi nao ha decisao possivel; faltou: "
                      + ", ".join(table.missing),
            phase=phase.label,
            depth_bb=phase.effective_depth_bb,
            missing=list(table.missing),
        )

    # ---- Camada 5: leitura ----

    def _main_opponent(self, table: TableView):
        """O adversario que mais importa: o maior stack ativo (e o que pode bustar o heroi)."""
        rivals = table.active_opponents
        if not rivals:
            return None
        return max(rivals, key=lambda p: p.stack)

    def _profile_for(self, opponent) -> Optional[OpponentProfile]:
        if opponent is None or not opponent.name or self.store is None:
            return None
        return self.store.load(opponent.name)

    def _read_adjustments(self, table: TableView, phase: PhaseAssessment) -> List[ExploitAdjustment]:
        opponent = self._main_opponent(table)
        profile = self._profile_for(opponent)
        return exploit_adjustments(profile, multiway=not table.is_heads_up,
                                   money_phase=phase.is_money_phase)

    # ---- Camada 3/4/5: pre-flop ----

    def _preflop(self, table: TableView, phase: PhaseAssessment,
                 adjustments: List[ExploitAdjustment], opponent) -> Decision:
        hole = table.hero.hole_cards
        percentile = score_percentile(preflop_score(hole))
        pot_bb = table.pot_before_action / table.big_blind
        position = table.hero.position or "CO"

        if table.hero.call_amount <= 0:
            return self._preflop_uncontested(table, phase, percentile, position)

        return self._preflop_facing_bet(table, phase, percentile, position, adjustments, opponent)

    def _preflop_uncontested(self, table: TableView, phase: PhaseAssessment,
                             percentile: float, position: str) -> Decision:
        """Ninguem apostou: abrir, fazer shove ou foldar."""
        hole = table.hero.hole_cards
        big_blind = table.big_blind
        pot_bb = table.pot_before_action / big_blind

        # CHECK e uma opcao legtima quando o hero pode check (call_amount == 0 e CHECK em
        # available_actions) — tipicamente a "BB option" apos um SB limp. EV do CHECK = 0.
        options: List[DecisionOption] = []
        available = set(table.hero.available_actions)
        if ActionType.CHECK in available:
            options.append(DecisionOption(ActionType.CHECK, 0.0, 0.0,
                                          "check: manter o pot pequeno e ver uma carta de graca"))

        if table.is_heads_up:
            if phase.regime in (StackRegime.PUSH_FOLD, StackRegime.SHORT):
                chart = hu_shove_chart(int(phase.effective_depth_bb),
                                       with_ante=table.ante > 0)
                if chart and chart.contains(hole):
                    options.append(self._option(ActionType.ALL_IN, table.hero.stack,
                                                "heads-up push/fold: shove de Nash"))
                else:
                    options.append(self._option(ActionType.FOLD, 0.0,
                                                "fora do range de shove de Nash"))
            else:
                # Heads-up deep: abre com range normal (mesmo branch do nao-heads-up).
                chart = open_chart(self.config.game_format, position, int(phase.effective_depth_bb))
                if chart and chart.contains(hole):
                    size_bb = sizing.open_size_bb(pot_bb, big_blind, multiway=False)
                    amount = size_bb * big_blind
                    amount = min(amount, table.hero.stack)
                    options.append(self._option(ActionType.RAISE, amount,
                                                f"abertura de {chart.name} ({chart.frequency:.1f}% das maes)"))
                else:
                    options.append(self._option(ActionType.FOLD, 0.0,
                                                f"fora do range de abertura ({chart.name})"
                                                if chart else "sem chart para esta posicao"))

        elif phase.regime == StackRegime.PUSH_FOLD:
            chart = push_fold_chart(position, int(phase.effective_depth_bb),
                                    format=self.config.game_format)
            if chart and chart.contains(hole):
                options.append(self._option(ActionType.ALL_IN, table.hero.stack,
                                            "regime push/fold: shove de Nash"))
            else:
                options.append(self._option(ActionType.FOLD, 0.0,
                                            "fora do range de shove"))

        else:
            chart = open_chart(self.config.game_format, position, int(phase.effective_depth_bb))
            if chart and chart.contains(hole):
                size_bb = sizing.open_size_bb(pot_bb, big_blind, multiway=not table.is_heads_up)
                amount = size_bb * big_blind
                amount = min(amount, table.hero.stack)
                options.append(self._option(ActionType.RAISE, amount,
                                            f"abertura de {chart.name} ({chart.frequency:.1f}% das maes)"))
            else:
                options.append(self._option(ActionType.FOLD, 0.0,
                                            f"fora do range de abertura ({chart.name})"
                                            if chart else "sem chart para esta posicao"))

        # Se nao ha opcao explicita e CHECK esta disponivel, o CHECK vira o piso (EV=0)
        if not options and ActionType.CHECK in available:
            options.append(DecisionOption(ActionType.CHECK, 0.0, 0.0,
                                          "check: fallback quando nenhum range casa"))

        # Filtra pelo available_actions (se populado)
        filtered = self._filter_by_available(options, available)
        if not filtered:
            # Sem acoes validas: devolve CHECK se disponivel, senao FOLD
            if ActionType.CHECK in available:
                return self._decision(ActionType.CHECK, 0.0,
                                      [DecisionOption(ActionType.CHECK, 0.0, 0.0, "check forçado")],
                                      "check: nenhuma das opcoes calculadas estava disponivel",
                                      percentile, table)
            return self._decision(ActionType.FOLD, 0.0,
                                  [self._option(ActionType.FOLD, 0.0, "sem acao disponivel")],
                                  "sem acao disponivel", percentile, table)

        best = max(filtered, key=lambda o: o.ev_bb)
        return self._decision(best.action, best.amount, filtered,
                              best.rationale, percentile, table)

    def _preflop_facing_bet(self, table: TableView, phase: PhaseAssessment,
                            percentile: float, position: str,
                            adjustments: List[ExploitAdjustment], opponent) -> Decision:
        """Ha aposta na mesa: 3-bet, call ou fold."""
        hole = table.hero.hole_cards
        big_blind = table.big_blind
        call = table.hero.call_amount
        pot_before = table.pot_before_action
        pot_bb = pot_before / big_blind
        opponents = max(1, len(table.active_opponents))

        required = sizing.pot_odds_required(call, pot_before)
        required = self._apply_icm(table, phase, required, opponents)

        # Equity do heroi contra o range do adversario: a mesma estimacao Monte Carlo do
        # pos-flop, com o range apertado ou largo conforme o perfil lido.
        tightness = TIGHTNESS_BY_ARCHETYPE.get(archetype_of(self._profile_for(opponent)),
                                                0.5)
        equity = estimate_equity(hole, [], opponents=opponents, tightness=tightness,
                                 iterations=self.config.equity_iterations,
                                 seed=self.config.seed)

        profile = self._profile_for(opponent)
        archetype = profile.archetype if profile else Archetype.UNKNOWN
        threebet_threshold = THREEBET_BY_ARCHETYPE.get(archetype, THREEBET_BASE)
        for adj in adjustments:
            if adj.direction == "tighter":
                threebet_threshold += adj.magnitude
            elif adj.direction == "wider":
                threebet_threshold -= adj.magnitude

        options: List[DecisionOption] = []
        if percentile >= threebet_threshold:
            amount = min(3.0 * big_blind * (2.0 if percentile >= 0.95 else 1.0),
                         table.hero.stack)
            # O raise e avaliado contra o range de CALL do adversario, que e bem mais
            # apertado que o range de continuacao: e por isso que subir o valor com uma mao
            # boa mas nao premium nao se paga.
            equity_tight = estimate_equity(hole, [], opponents=opponents, tightness=0.9,
                                           iterations=self.config.equity_iterations,
                                           seed=self.config.seed)
            options.append(DecisionOption(ActionType.RAISE, amount,
                                          self._ev_bet(table, equity_tight, amount),
                                          f"3-bet com mao no top {percentile:.0%}"))
        if equity >= required:
            options.append(DecisionOption(ActionType.CALL, call,
                                          self._ev_call(table, equity, call),
                                          f"equity {equity:.0%} contra exigencia {required:.0%}"))
        options.append(DecisionOption(ActionType.FOLD, 0.0, 0.0,
                                      f"equity {equity:.0%} abaixo da exigencia {required:.0%}"))

        # Filtra pelo available_actions (se populado)
        available = set(table.hero.available_actions)
        filtered = self._filter_by_available(options, available)
        if not filtered:
            return self._decision(ActionType.FOLD, 0.0, options,
                                  "sem acao disponivel: fallback FOLD", percentile, table)

        best = max(filtered, key=lambda o: o.ev_bb)
        rationale = best.rationale
        notes = "; ".join(a.note for a in adjustments)
        if notes:
            rationale += f" | leitura: {notes}"
        return Decision(action=best.action, amount=best.amount, options=filtered,
                        rationale=rationale)

    # ---- Camada 3/4/5: pos-flop ----

    def _postflop(self, table: TableView, phase: PhaseAssessment,
                  adjustments: List[ExploitAdjustment], opponent) -> Decision:
        hole = table.hero.hole_cards
        big_blind = table.big_blind
        pot_before = table.pot_before_action
        call = table.hero.call_amount
        opponents = max(1, len(table.active_opponents))

        profile = self._profile_for(opponent)
        tightness = TIGHTNESS_BY_ARCHETYPE.get(
            profile.archetype if profile else Archetype.UNKNOWN, 0.5)

        equity = estimate_equity(
            hole, table.board, opponents=opponents, tightness=tightness,
            iterations=self.config.equity_iterations, seed=self.config.seed,
        )

        required = sizing.pot_odds_required(call, pot_before) if call > 0 else 0.0
        if call > 0:
            required = self._apply_icm(table, phase, required, opponents)

        signals = read_live_signals(opponent, pot_before)

        # Timing tell: se o motor tem acesso ao HandActionSummary (via table), usa o
        # timing da ultima acao do adversario como sinal adicional. Sem historico, fica vazio.
        if hasattr(table, 'actions_this_street') and table.actions_this_street and opponent is not None:
            try:
                from core.timing_tell import last_opponent_timing, interpret_timing
                timing = last_opponent_timing(list(table.actions_this_street),
                                                opponent_seat=opponent.seat)
                if timing is not None:
                    timing_note = interpret_timing(timing)
                    add_timing_signal(signals, timing.speed, timing_note)
            except Exception:
                pass  # timing e um sinal fraco; se falhar, sem timing

        options: List[DecisionOption] = []
        # CHECK e uma opcao quando nao ha aposta para igualar (call == 0). EV do CHECK = 0:
        # ganha nada agora, mas perde nada — e o piso contra o qual BET/RAISE tem que competir.
        # Isso resolve o bug do "BET com EV −3,7 BB": o motor agora escolhe CHECK se BET e negativo.
        if call <= 0:
            options.append(DecisionOption(ActionType.CHECK, 0.0, 0.0,
                                          "check: ver a proxima carta de graca"))
        else:
            options.append(DecisionOption(ActionType.CALL, call,
                                          self._ev_call(table, equity, call),
                                          f"equity {equity:.0%} contra exigencia {required:.0%}"))
            options.append(DecisionOption(ActionType.FOLD, 0.0, 0.0,
                                          f"equity {equity:.0%} abaixo da exigencia {required:.0%}"))

        # Aposta: valor quando a mao e forte, blefe quando o adversario folda demais.
        pot_bb = pot_before / big_blind
        fraction = sizing.bet_size_bb(pot_bb, big_blind, table.street_number,
                                      aggressive=equity >= 0.65)
        bet_amount = fraction * pot_before
        if table.hero.stack < bet_amount:
            bet_amount = table.hero.stack

        bluff_edge = 0.0
        if profile and profile.hands >= 300 and profile.fold_to_cbet > 0.6:
            bluff_edge = (profile.fold_to_cbet - 0.6) * 0.5
        bet_equity = equity + bluff_edge
        # A aposta tambem e avaliada contra o range de call: quem vai pagar a aposta tem
        # uma mao melhor que a media do range de continuacao.
        equity_tight = estimate_equity(hole, table.board, opponents=opponents,
                                       tightness=min(0.95, tightness + 0.3),
                                       iterations=self.config.equity_iterations,
                                       seed=self.config.seed)
        bet_type = ActionType.BET if call <= 0 else ActionType.RAISE
        options.append(DecisionOption(bet_type, bet_amount,
                                      self._ev_bet(table, equity_tight, bet_amount),
                                      f"aposta de {fraction:.0%} do pot; "
                                      f"equity {equity:.0%}"
                                      + (f"; fold alto permite bluff" if bluff_edge else "")))

        if table.hero.stack > 0 and equity >= 0.80 and call <= 0:
            raise_amount = min(2.5 * big_blind, table.hero.stack)
            options.append(DecisionOption(ActionType.RAISE, raise_amount,
                                          self._ev_bet(table, equity_tight, raise_amount),
                                          f"raise com equity {equity:.0%}"))

        # Filtra pelo available_actions (se populado). Quando a lista esta vazia
        # (recognizer sem HeroInfo), o motor continua como antes — backward-compat.
        available = set(table.hero.available_actions)
        filtered = self._filter_by_available(options, available)
        if not filtered:
            # Sem acoes validas: fallback CHECK (se disponivel) ou FOLD
            if ActionType.CHECK in available or call <= 0:
                return Decision(action=ActionType.CHECK, amount=0.0, options=options,
                                rationale="check forçado: nenhuma das opcoes calculadas estava disponivel")
            return Decision(action=ActionType.FOLD, amount=0.0, options=options,
                            rationale="fold forçado: nenhuma das opcoes calculadas estava disponivel")

        best = max(filtered, key=lambda o: o.ev_bb)
        adjustments_note = "; ".join(a.note for a in adjustments)
        rationale = best.rationale + (f" | leitura: {adjustments_note}" if adjustments_note else "")
        if signals.note:
            rationale += f" | leitura viva: {signals.note}"
        return Decision(action=best.action, amount=best.amount, options=filtered,
                        rationale=rationale)

    def _filter_by_available(self, options: List[DecisionOption],
                             available: set) -> List[DecisionOption]:
        """
        Filtra as opcoes calculadas pelo `available_actions` do HeroInfo. Quando
        `available` esta vazio (reconhecedor sem HeroInfo), todas as opcoes passam —
        backward-compat com o fluxo antigo. ALL_IN e tratado como substituto de CALL/RAISE
        quando o hero so tem fichas para igualar.
        """
        if not available:
            return list(options)
        filtered = [o for o in options if o.action in available]
        # Se ALL_IN esta disponivel mas CALL/RAISE nao (stack insuficiente), mapeia o
        # CALL/RAISE para ALL_IN — o motor tem que apostar tudo o que tem.
        if ActionType.ALL_IN in available and ActionType.CALL not in available:
            for o in options:
                if o.action == ActionType.CALL:
                    filtered.append(DecisionOption(ActionType.ALL_IN, o.amount,
                                                   o.ev_bb, o.rationale + " (all-in)"))
        if ActionType.ALL_IN in available and ActionType.RAISE not in available:
            for o in options:
                if o.action == ActionType.RAISE:
                    filtered.append(DecisionOption(ActionType.ALL_IN, o.amount,
                                                   o.ev_bb, o.rationale + " (all-in)"))
        return filtered

    # ---- Camada 4: ICM ----

    def _apply_icm(self, table: TableView, phase: PhaseAssessment, required: float,
                   opponents: int) -> float:
        """
        O icm nunca afrouxa a exigencia: ele a aperta. E em heads-up nao ha icm - com dois
        premios, o valor do dinheiro e linear nas fichas.
        """
        if table.is_heads_up or not self.icm.available:
            return required
        if not phase.is_money_phase:
            return required
        stacks = [table.hero.stack] + [p.stack for p in table.active_opponents]
        result = self.icm.assess(stacks, hero_index=0, opponent_index=1,
                                 chip_equity_required=required)
        if not result.available:
            return required
        return max(required, result.required_equity)

    # ---- Camada 6/7: EV, confianca e saida ----

    def _ev_call(self, table: TableView, equity: float, call: float) -> float:
        """EV do call em big blinds: ganha o pot, perde o call."""
        pot = table.pot_before_action
        return (equity * (pot + call) - call) / table.big_blind

    def _ev_bet(self, table: TableView, equity: float, amount: float) -> float:
        """EV aproximado de uma aposta: quem ganha leva o pot, quem perde perde a aposta."""
        pot = table.pot_before_action
        return (equity * (pot + amount) - amount) / table.big_blind

    def _option(self, action: ActionType, amount: float, rationale: str) -> DecisionOption:
        return DecisionOption(action, amount, 0.0, rationale)

    def _decision(self, action: ActionType, amount: float, options: List[DecisionOption],
                  rationale: str, percentile: float, table: TableView) -> Decision:
        return Decision(action=action, amount=amount, options=options, rationale=rationale)

    def _confidence(self, table: TableView, phase: PhaseAssessment,
                    adjustments: List[ExploitAdjustment], decision: Decision) -> float:
        """
        Confianca da saida: cai com o que faltou na captura, com a ausencia de icm no dinheiro
        e com a falta de amostra do perfil do adversario.
        """
        critical = {"cartas do heroi", "vez do heroi"}
        missing = set(table.missing)
        if critical & missing:
            return 0.0
        confidence = 1.0
        confidence -= min(0.30, 0.05 * len(missing))
        if phase.is_money_phase and not self.icm.available:
            confidence -= 0.15
        if adjustments:
            confidence -= 0.05 * len(adjustments)
        if not table.hero.position:
            confidence -= 0.10
        return round(max(0.0, min(1.0, confidence)), 3)
