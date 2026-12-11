"""
core/decision_explainer.py
Gera um relatorio detalhado (audit trail) de como o motor chegou a uma decisao.

Mostra o caminho completo da decisao:
  1.  Estado da mesa (reconhecedor)
  2.  Classificacao da fase
  3.  Perfil do adversario
  4.  Estrategia aplicada (baseline)
  5.  Modulacao ICM
  6.  Ajustes de leitura (exploit)
  7.  Range estimado do adversario
  8.  Equidade calculada + outs
  9.  SPR (Stack-to-Pot Ratio)
  10. Timing tell
  11. Opcoes e EV (com decomposicao)
  12. Decisao final
  13. Auditoria matematica (verificacao automatica)
  14. O que faltou na captura
"""
from __future__ import annotations

from typing import List, Optional

from core.models import ActionType, Card
from pk_agent.strategy.engine import DecisionEngine, TIGHTNESS_BY_ARCHETYPE, archetype_of
from pk_agent.strategy.models import Decision, DecisionOption, TableView
from pk_agent.strategy.phases import PhaseAssessment, StackRegime, TournamentPhase, classify
from pk_agent.strategy.reads import Archetype, OpponentProfile
from pk_agent.strategy.cards import RANKS, SUITS, preflop_score, score_percentile
from pk_agent.strategy import sizing


def explain_decision(engine: DecisionEngine, table: TableView,
                     decision: Optional[Decision] = None) -> str:
    """Gera o audit trail completo da decisao."""
    if decision is None:
        decision = engine.decide(table)

    lines: List[str] = []
    sep = "=" * 70
    subsep = "-" * 70

    lines.append(sep)
    lines.append("  AUDIT TRAIL DA DECISAO")
    lines.append(sep)

    # ---- 1. Estado da mesa ----
    lines.append("")
    lines.append("1. ESTADO DA MESA (reconhecedor)")
    lines.append(subsep)
    street_name = {0: "Pre-flop", 1: "Flop", 2: "Turn", 3: "River"}.get(
        table.street_number, "?")
    lines.append(f"   Street         : {street_name}")
    lines.append(f"   Cartas heroi   : {[str(c) for c in table.hero.hole_cards]}")
    lines.append(f"   Board          : {[str(c) for c in table.board] or '(preflop)'}")
    lines.append(f"   Pot            : {table.pot:.0f}")
    lines.append(f"   Blinds         : SB={table.sb} BB={table.bb} Ante={table.ante}")
    lines.append(f"   Dealer seat    : {table.dealer_seat}")
    lines.append(f"   Hero           : seat={table.hero.seat} stack={table.hero.stack:.0f} "
                 f"bet={table.hero.bet:.0f} pos={table.hero.position or '?'}")
    lines.append(f"   Hero is_turn   : {table.hero.to_act}")
    lines.append(f"   Call amount    : {table.hero.call_amount:.0f}")
    lines.append(f"   Available      : {[a.value for a in table.hero.available_actions]}")
    lines.append(f"   Min/Max raise  : {table.hero.min_raise:.0f} / {table.hero.max_raise:.0f}")
    lines.append(f"   Oponentes ativos: {len(table.active_opponents)}")
    for p in table.active_opponents:
        lines.append(f"     - {p.name} (seat {p.seat}): stack={p.stack:.0f} bet={p.bet:.0f} "
                     f"pos={p.position or '?'} all_in={p.is_all_in}")

    # Stats do torneio (lidos da barra de stats da mesa)
    if table.players_remaining is not None:
        lines.append(f"   Players restantes: {table.players_remaining}")
    else:
        lines.append(f"   Players restantes: (nao visivel — clicar em Stats)")
    if hasattr(table, '_biggest_stack') and table._biggest_stack:
        lines.append(f"   Biggest stack   : {table._biggest_stack:.0f}")

    # ---- 2. Classificacao da fase ----
    lines.append("")
    lines.append("2. CLASSIFICACAO DA FASE")
    lines.append(subsep)
    phase = _classify_safe(table)
    lines.append(f"   Profundidade   : {phase.effective_depth_bb:.1f} BB")
    lines.append(f"   Regime stack   : {phase.regime.value if phase.regime else '?'}")
    lines.append(f"   Heads-up       : {phase.is_heads_up}")
    lines.append(f"   Fase torneio   : {phase.phase.value if phase.phase else '(sem lobby)'}")
    if phase.notes:
        lines.append(f"   Notas          : {'; '.join(phase.notes)}")

    # ---- 3. Perfil do adversario ----
    lines.append("")
    lines.append("3. PERFIL DO ADVERSARIO")
    lines.append(subsep)
    opponent = engine._main_opponent(table)
    profile = engine._profile_for(opponent) if opponent else None

    if opponent is None:
        lines.append("   Nenhum oponente ativo")
    elif profile is None:
        lines.append(f"   Oponente       : {opponent.name} (seat {opponent.seat})")
        lines.append(f"   Perfil salvo   : NAO (sem historico em OpponentStore)")
        lines.append(f"   Arquetipo      : UNKNOWN (default)")
        lines.append(f"   Tightness usado : 0.50 (default para UNKNOWN)")
        lines.append(f"   Confianca perfil: 0.00 (sem amostra)")
        lines.append(f"   Ajustes        : NENHUM (baseline GTO puro)")
    else:
        lines.append(f"   Oponente       : {opponent.name} (seat {opponent.seat})")
        lines.append(f"   Perfil salvo   : SIM ({profile.hands} maos)")
        lines.append(f"   VPIP/PFR       : {profile.vpip:.1f}% / {profile.pfr:.1f}%")
        lines.append(f"   3-bet          : {profile.three_bet:.1f}%")
        lines.append(f"   Fold-to-cbet   : {profile.fold_to_cbet:.1f}%")
        lines.append(f"   Arquetipo      : {profile.archetype.value}")
        lines.append(f"   Confianca      : {profile.confidence:.2f}")

    # ---- 4. Estrategia aplicada ----
    lines.append("")
    lines.append("4. ESTRATEGIA APLICADA (baseline)")
    lines.append(subsep)
    if table.street_number == 0:
        if table.hero.call_amount <= 0:
            lines.append("   Cenario       : Pre-flop sem aposta (uncontested)")
            if phase.regime == StackRegime.PUSH_FOLD:
                lines.append("   Regime        : PUSH/FOLD — shove de Nash")
            else:
                lines.append("   Regime        : open raise por chart")
        else:
            lines.append("   Cenario       : Pre-flop facing bet")
            lines.append("   Baseline      : 3-bet/call/fold por equity vs range")
    else:
        lines.append(f"   Cenario       : Pos-flop ({street_name})")
        if table.hero.call_amount > 0:
            lines.append("   Sub-cenario   : Facing bet — CALL/FOLD/RAISE")
        else:
            lines.append("   Sub-cenario   : Uncontested — CHECK/BET")

    # ---- 5. Modulacao ICM ----
    lines.append("")
    lines.append("5. MODULACAO ICM")
    lines.append(subsep)
    if not engine.icm.available:
        lines.append("   ICM           : INDISPONIVEL (sem estrutura de premios)")
        lines.append("   Impacto       : motor roda em chip-EV")
    else:
        lines.append(f"   ICM           : DISPONIVEL ({len(table.prize_payouts)} premios)")

    # ---- 6. Ajustes de leitura ----
    lines.append("")
    lines.append("6. AJUSTES DE LEITURA (exploit sobre baseline)")
    lines.append(subsep)
    adjustments = engine._read_adjustments(table, phase)
    if not adjustments:
        lines.append("   Nenhum ajuste — sem perfil ou confianca baixa")
    else:
        for adj in adjustments:
            lines.append(f"   - {adj.label} ({adj.direction}, {adj.magnitude:.0%}, "
                         f"conf={adj.confidence:.0%}): {adj.note}")

    # ---- 7. Range estimado do adversario ----
    lines.append("")
    lines.append("7. RANGE ESTIMADO DO ADVERSARIO")
    lines.append(subsep)
    tightness = 0.5
    if profile:
        tightness = TIGHTNESS_BY_ARCHETYPE.get(archetype_of(profile), 0.5)
    cutoff = max(0.0, min(1.0, tightness)) * 0.95
    lines.append(f"   Tightness     : {tightness:.2f}")
    lines.append(f"   Cutoff        : top {cutoff:.1%} das maos")
    lines.append(f"   Arquetipo     : {'UNKNOWN' if profile is None else profile.archetype.value}")
    lines.append(f"   Significado   : o oponente joga ~{cutoff:.0%} das maos possiveis")
    # Listar as top maos no range
    range_hands = _describe_range(cutoff)
    lines.append(f"   Top maos      : {range_hands}")

    # ---- 8. Equidade calculada + outs ----
    lines.append("")
    lines.append("8. EQUIDADE CALCULADA + OUTS")
    lines.append(subsep)
    if table.hero.hole_cards:
        from pk_agent.strategy.equity import estimate_equity
        opponents = max(1, len(table.active_opponents))
        equity = estimate_equity(
            table.hero.hole_cards, table.board, opponents=opponents,
            tightness=tightness, iterations=engine.config.equity_iterations,
            seed=engine.config.seed,
        )
        lines.append(f"   Cartas heroi  : {[str(c) for c in table.hero.hole_cards]}")
        lines.append(f"   Board         : {[str(c) for c in table.board] or '(preflop)'}")
        lines.append(f"   Oponentes     : {opponents}")
        lines.append(f"   Tightness     : {tightness:.2f}")
        lines.append(f"   Iteracoes     : {engine.config.equity_iterations}")
        lines.append(f"   Seed          : {engine.config.seed}")
        lines.append(f"   Equidade      : {equity:.1%}")
        if table.hero.call_amount > 0:
            required = sizing.pot_odds_required(table.hero.call_amount, table.pot_before_action)
            lines.append(f"   Pot odds      : {table.hero.call_amount:.0f} / "
                         f"{table.pot_before_action + table.hero.call_amount:.0f} = {required:.1%}")
            lines.append(f"   Veredito     : equity {equity:.1%} {'>=' if equity >= required else '<'} "
                         f"exigencia {required:.1%} -> "
                         f"{'CALL viavel' if equity >= required else 'FOLD'}")

        # Outs (apenas pos-flop)
        if table.board and len(table.hero.hole_cards) == 2:
            outs_info = _count_outs(table.hero.hole_cards, table.board)
            if outs_info:
                lines.append(f"   Outs          : {outs_info['outs']} cartas")
                if len(table.board) == 3:
                    lines.append(f"   Melhora flop->turn : ~{outs_info['outs']*2:.0f}% "
                                 f"(regra do 2)")
                    lines.append(f"   Melhora flop->river: ~{outs_info['outs']*4:.0f}% "
                                 f"(regra do 4, primeiros 8 outs)")
                elif len(table.board) == 4:
                    lines.append(f"   Melhora turn->river: ~{outs_info['outs']*2:.0f}%")
    else:
        lines.append("   Sem cartas do heroi")

    # ---- 9. SPR ----
    lines.append("")
    lines.append("9. SPR (STACK-TO-POT RATIO)")
    lines.append(subsep)
    spr = sizing.spr(table.hero.stack, table.pot_before_action)
    lines.append(f"   Stack efetivo : {table.hero.stack:.0f}")
    lines.append(f"   Pot atual     : {table.pot_before_action:.0f}")
    lines.append(f"   SPR          : {spr:.2f}")
    if spr > 10:
        lines.append("   Interpretacao: deep — jogo pos-flop completo, implied odds altas")
    elif spr > 3:
        lines.append("   Interpretacao: medio — turn e river viaveis")
    elif spr > 1:
        lines.append("   Interpretacao: baixo — fichas quase comprometidas")
    else:
        lines.append("   Interpretacao: commit threshold — any bet compromete o stack")

    # ---- 10. Timing tell ----
    lines.append("")
    lines.append("10. TIMING TELL")
    lines.append(subsep)
    if hasattr(table, 'actions_this_street') and table.actions_this_street:
        from core.timing_tell import last_opponent_timing, interpret_timing
        if opponent:
            timing = last_opponent_timing(list(table.actions_this_street),
                                          opponent_seat=opponent.seat)
            if timing:
                lines.append(f"   Ultima acao   : {timing.action_type.value} ({timing.speed}, "
                             f"{timing.duration_s:.1f}s)")
                lines.append(f"   Interpretacao : {interpret_timing(timing)}")
            else:
                lines.append("   Sem acao do oponente registrada")
        else:
            lines.append("   Sem oponente")
    else:
        lines.append("   Sem historico de acoes")

    # ---- 11. Opcoes e EV ----
    lines.append("")
    lines.append("11. OPCOES E EV")
    lines.append(subsep)
    if not decision.options:
        lines.append("   Nenhuma opcao calculada")
    else:
        lines.append(f"   {'Acao':<10} {'Valor':>8}  {'EV (BB)':>8}  Justificativa")
        lines.append(f"   {'-'*10} {'-'*8}  {'-'*8}  {'-'*40}")
        for o in decision.options:
            marker = ">>" if o.action == decision.action else "  "
            lines.append(f"   {marker}{o.action.value:<8} {o.amount:>8.0f}  "
                         f"{o.ev_bb:>+8.2f}  {o.rationale}")

    # ---- 12. Decisao final ----
    lines.append("")
    lines.append("12. DECISAO FINAL")
    lines.append(subsep)
    lines.append(f"   ACAO          : {decision.action.value}"
                 + (f" {decision.amount:.0f}" if decision.amount else ""))
    lines.append(f"   Confianca     : {decision.confidence:.2f}")
    lines.append(f"   Fase          : {decision.phase}")
    lines.append(f"   Depth         : {decision.depth_bb:.1f} BB")
    lines.append(f"   Rationale     : {decision.rationale}")

    # ---- 13. Auditoria matematica ----
    lines.append("")
    lines.append("13. AUDITORIA MATEMATICA")
    lines.append(subsep)
    audit = _math_audit(table, decision, equity if table.hero.hole_cards else 0.0,
                        required if table.hero.hole_cards and table.hero.call_amount > 0 else 0.0)
    for item in audit:
        lines.append(f"   {item}")

    # ---- 14. Faltou na captura ----
    lines.append("")
    lines.append("14. O QUE FALTOU NA CAPTURA")
    lines.append(subsep)
    if not decision.missing:
        lines.append("   Nada faltou")
    else:
        for item in decision.missing:
            lines.append(f"   - {item}")
        lines.append(f"   Impacto: -{0.05 * len(decision.missing):.0%}")

    lines.append("")
    lines.append(sep)
    return "\n".join(lines)


def _describe_range(cutoff: float) -> str:
    """Descreve o range do oponente em texto (top N% das maos)."""
    # Gerar todas as 1326 maos e ordenar por score
    all_hands = []
    for i, r1 in enumerate(RANKS):
        for s1 in SUITS:
            for r2 in RANKS[i:]:
                for s2 in SUITS:
                    if r1 == r2 and s1 == s2:
                        continue
                    if r1 == r2 and SUITS.index(s1) >= SUITS.index(s2):
                        continue
                    if RANKS.index(r1) < RANKS.index(r2):
                        continue
                    hand = [Card(rank=r1, suit=s1), Card(rank=r2, suit=s2)]
                    pct = score_percentile(preflop_score(hand))
                    all_hands.append((pct, hand))

    all_hands.sort(key=lambda x: -x[0])
    n_in_range = int(len(all_hands) * cutoff)

    # Pegar as top maos (representativas)
    top = all_hands[:n_in_range]
    # Agrupar por par/suited/offsuit
    pairs = set()
    suited = set()
    offsuit = set()
    for _, hand in top:
        r1, r2 = hand[0].rank, hand[1].rank
        if r1 == r2:
            pairs.add(r1)
        elif hand[0].suit == hand[1].suit:
            suited.add(f"{r1}{r2}s")
        else:
            offsuit.add(f"{r1}{r2}o")

    # Resumir
    parts = []
    if pairs:
        parts.append("pares: " + ",".join(sorted(pairs, key=lambda r: -RANKS.index(r))))
    if suited:
        top_suited = sorted(suited, key=lambda h: -RANKS.index(h[0]))[:8]
        parts.append("suited: " + ",".join(top_suited))
    if offsuit:
        top_offsuit = sorted(offsuit, key=lambda h: -RANKS.index(h[0]))[:8]
        parts.append("offsuit: " + ",".join(top_offsuit))

    return f"top {cutoff:.0%} ({n_in_range}/1326 maos) — " + " | ".join(parts[:3])


def _count_outs(hole: List[Card], board: List[Card]) -> dict:
    """Contagem aproximada de outs (cartas que melhoram a mao do hero)."""
    # Avaliar mao atual
    from pk_agent.strategy.cards import evaluate
    current = evaluate(hole + board)
    current_rank = current[0] if current else 0

    # Contar cartas que melhoram a mao
    known = {(c.rank, c.suit) for c in hole + board}
    outs = 0
    improving_cards = []
    for r in RANKS:
        for s in SUITS:
            if (r, s) in known:
                continue
            new_card = Card(rank=r, suit=s)
            new_hand = evaluate(hole + board + [new_card])
            new_rank = new_hand[0] if new_hand else 0
            if new_rank > current_rank:
                outs += 1
                improving_cards.append(str(new_card))

    return {"outs": outs, "cards": improving_cards[:10]}


def _math_audit(table: TableView, decision: Decision, equity: float,
                required: float) -> List[str]:
    """Verificacoes matematicas automaticas."""
    items = []
    ok = "[OK]"
    fail = "[FALHA]"

    # 1. Pot odds
    if table.hero.call_amount > 0:
        pot_total = table.pot_before_action + table.hero.call_amount
        calc_required = table.hero.call_amount / pot_total if pot_total > 0 else 0
        match = abs(calc_required - required) < 0.01
        items.append(f"   {ok if match else fail} Pot odds: {table.hero.call_amount:.0f}/"
                     f"{pot_total:.0f} = {calc_required:.1%} (esperado {required:.1%})")

    # 2. Min raise legal
    if table.hero.call_amount > 0 and table.hero.min_raise > 0:
        # Min raise deve ser >= call_amount + bet_to_match (regra do poker)
        # min_raise = bet_to_match + last_raise_delta >= 2 * bet_to_match (quando hero bet=0)
        legal = table.hero.min_raise >= table.hero.call_amount * 2 - table.hero.bet
        items.append(f"   {ok if legal else fail} Min raise: {table.hero.min_raise:.0f} >= "
                     f"call*2 = {(table.hero.call_amount * 2):.0f} "
                     f"({'legal' if legal else 'ILEGAL — abaixo do minimo do poker'})")

    # 3. Max raise = all-in
    max_legal = table.hero.stack + table.hero.bet
    match = abs(max_legal - table.hero.max_raise) < 1
    items.append(f"   {ok if match else fail} Max raise: {table.hero.max_raise:.0f} = "
                 f"stack+bet = {max_legal:.0f}")

    # 4. EV do FOLD = 0
    fold_option = next((o for o in decision.options if o.action == ActionType.FOLD), None)
    if fold_option:
        match = abs(fold_option.ev_bb) < 0.01
        items.append(f"   {ok if match else fail} EV(FOLD) = {fold_option.ev_bb:.2f} "
                     f"({'= 0' if match else '!= 0 — INCONSISTENTE'})")

    # 5. EV do CHECK = 0 (se disponivel)
    check_option = next((o for o in decision.options if o.action == ActionType.CHECK), None)
    if check_option:
        match = abs(check_option.ev_bb) < 0.01
        items.append(f"   {ok if match else fail} EV(CHECK) = {check_option.ev_bb:.2f} "
                     f"({'= 0' if match else '!= 0 — INCONSISTENTE'})")

    # 6. Decisao escolhida tem maior EV?
    if decision.options:
        best_ev = max(o.ev_bb for o in decision.options)
        chosen_ev = next((o.ev_bb for o in decision.options
                          if o.action == decision.action), 0)
        match = abs(chosen_ev - best_ev) < 0.01
        ev_note = "= maior EV" if match else f"< maior EV={best_ev:.2f} — INCONSISTENTE"
        items.append(f"   {ok if match else fail} Decisao escolhida ({decision.action.value}) "
                     f"tem EV={chosen_ev:.2f} {ev_note}")

    # 7. Equity vs pot odds
    if equity > 0 and required > 0:
        if equity >= required:
            has_call = any(o.action == ActionType.CALL for o in decision.options)
            items.append(f"   {ok if has_call else '?'} Equity {equity:.1%} >= exigencia "
                         f"{required:.1%} — CALL deveria ser opcao")
        else:
            is_fold = decision.action == ActionType.FOLD
            items.append(f"   {ok if is_fold else '?'} Equity {equity:.1%} < exigencia "
                         f"{required:.1%} — FOLD e correto")

    return items


def _classify_safe(table: TableView) -> PhaseAssessment:
    try:
        return classify(table)
    except Exception as e:
        return PhaseAssessment(
            phase=TournamentPhase.EARLY, regime=StackRegime.DEEP,
            depth_bb=0.0, effective_depth_bb=0.0, ante_bb=0.0,
            is_heads_up=False, label="(erro)", notes=[f"erro: {e}"],
        )
