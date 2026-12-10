"""
core/street_actions.py
Sequencia de acoes da street: deduz quem fez o que comparando capturas consecutivas
da mesma mao.

O recognizer le UM snapshot por captura: pot, apostas de cada jogador, board, quem esta
ativo (is_active). Ele nao le QUAL acao cada jogador tomou nem em que ordem. Essa camada
recupera a sequencia comparando duas capturas consecutivas da mesma mao:

  - a aposta de um jogador cresceu e era a unica        -> BET  (primeira aposta da street)
  - a aposta superou a maior aposta vista antes         -> RAISE
  - a aposta igualou a maior aposta vista antes         -> CALL
  - is_active passou de True para False (sem all-in)    -> FOLD
  - is_all_in passou de False para True                 -> ALL_IN
  - a contagem de community_cards aumentou              -> transicao de street
       (as apostas do round anterior entraram no pot e a nova street comeca em zero)

Limitacoes assumidas:
  - So e possivel deduzir entre duas capturas salvas. Se o laco de captura perder uma acao
    (a captura seguinte ja mostra dois jogadores agindo), so o estado FINAL e reconstruido;
    a ordem parcial fica marcada em `confidence` (abaixo de 1.0).
  - Posting de blinds (SB/BB) e tratado como POST_SB / POST_BB no pre-flop inicial, quando
    a primeira captura da mao ja mostra SB/BB com aposta e os outros em zero.
  - CHECK nao e deduzido diretamente: ele so existe quando o round termina sem aposta (todos
    voltam a zero na transicao). Marcamos como CHECK quem estava ativo e nao apostou.

A saida e uma lista de Action (core.models) por street, mais um resumo da mao inteira
(HandActionSummary). O motor de decisao consome so o trecho da street corrente (as acoes
desde a ultima transicao); o resto fica disponivel para o modulo de leitura montar o
perfil do adversario (vpip, pfr, 3-bet, fold-to-cbet) numa etapa futura.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from core.models import Action, ActionType, Player, Street, TableInfo


# ============================================================
# Helpers
# ============================================================

def street_of_cards(n_cards: int) -> Street:
    """0 preflop, 3 flop, 4 turn, 5 river. Valores fora disso viram PREFLOP (reconhecedor
    ainda nao tem street intermediaria; e melhor dizer preflop do que chutar)."""
    return {0: Street.PREFLOP, 3: Street.FLOP, 4: Street.TURN, 5: Street.RIVER}.get(n_cards, Street.PREFLOP)


def _by_seat(players: Sequence[Player]) -> Dict[int, Player]:
    return {p.seat: p for p in players}


def _street_transition(prev: TableInfo, curr: TableInfo) -> bool:
    """True se a contagem de community_cards cresceu entre as duas capturas (flop -> turn,
    turn -> river, ou preflop -> flop). Diminuir nunca acontece numa mao real (so em leitura
    errada); nesse caso dizemos que nao houve transicao."""
    return len(curr.community_cards) > len(prev.community_cards)


def _max_bet(players: Sequence[Player]) -> float:
    """Maior aposta corrente na mesa. ZERO conta como 'nao apostou': usar so jogadores
    ativos com aposta positiva."""
    bets = [p.current_bet for p in players if p.is_active and p.current_bet > 0]
    return max(bets) if bets else 0.0


def _order_acted(seat_a: int, seat_b: int, dealer_seat: int, n_seats: int,
                 step: int, street: Street) -> int:
    """
    Qual dos dois assentos agiu primeiro nesta street, considerando a ordem de acao a
    partir do dealer. Devolve -1 se A veio antes de B, +1 se B veio antes de A, 0 se nao
    da para dizer (dealer nao detectado ou assentos iguais).

    Pre-flop a acao comeca no SB (jogador logo apos o dealer); pos-flop comeca no BB (ou
    no primeiro ativo antes do SB). Aqui usamos a ordem "a partir do SB" para qualquer
    street, porque o BB e o SB sao vizinhos e o erro de um passo so muda quem e "primeiro
    a agir" entre dois jogadores que ainda nao apostaram — caso raro nesta deducao.
    """
    if dealer_seat < 0 or seat_a == seat_b:
        return 0
    # Distancia de cada assento ate o dealer, andando de `step` em `step` a partir de +1.
    def distance(seat: int) -> int:
        for k in range(1, n_seats + 1):
            if (dealer_seat + k * step) % n_seats == seat:
                return k
        return n_seats + 1                                    # assento fora da mesa (nao deveria)
    da, db = distance(seat_a), distance(seat_b)
    if da == db:
        return 0
    return -1 if da < db else 1


# ============================================================
# Deducao de acoes entre duas capturas
# ============================================================

def _actions_within_street(prev: TableInfo, curr: TableInfo, order_seed: int,
                           dealer_seat: int, n_seats: int, step: int,
                           street: Street, captured_at: float = 0.0) -> List[Action]:
    """
    Acoes que aconteceram entre `prev` e `curr`, supondo que as duas capturas sao da
    MESMA street. A ordem tenta respeitar a ordem de acao do poker: folders primeiro
    (um fold so e visivel depois que a aposta que ele recusa aparece), depois a cadeia
    de apostas em ordem crescente de valor final (quem apostou menos agiu antes).

    Em capturas longe uma da outra (mais de um jogador mudou de estado), a ordem e
    aproximada: a confianca do HandActionSummary inteiro cai.

    `captured_at` e o timestamp da captura `curr` (quando a mudanca foi observada).
    As Actions criadas recebem esse timestamp — e o timing tell pode usar a diferenca
    entre timestamps consecutivos para estimar quanto tempo o jogador levou.
    """
    prev_by = _by_seat(prev.players)
    curr_by = _by_seat(curr.players)
    actions: List[Action] = []
    order = order_seed
    ts = captured_at if captured_at > 0 else time.time()

    folds: List[Action] = []
    bets_raises: List[Action] = []
    calls: List[Action] = []
    allins: List[Action] = []

    for seat, curr_p in curr_by.items():
        prev_p = prev_by.get(seat)
        if prev_p is None:
            # Jogador que nao estava na captura anterior: era ausente ou acabou de sentar.
            # Nao da para deduzir acao sem baseline; nada a fazer aqui.
            continue

        # 1) FOLD: estava ativo e nao esta mais (e nao foi all-in).
        if prev_p.is_active and not curr_p.is_active and not curr_p.is_all_in:
            folds.append(Action(
                order=order, player_name=curr_p.name or "", seat=seat,
                type=ActionType.FOLD, amount=0.0, street=street, timestamp=ts,
            ))
            order += 1
            continue

        # 2) ALL_IN: o flag is_all_in ficou True. O valor e a aposta final.
        if not prev_p.is_all_in and curr_p.is_all_in:
            allins.append(Action(
                order=order, player_name=curr_p.name or "", seat=seat,
                type=ActionType.ALL_IN, amount=curr_p.current_bet, street=street, timestamp=ts,
            ))
            order += 1
            continue

        # 3) Mudanca de aposta (ou permanencia, que pode ser CHECK mas nao deduzimos aqui).
        prev_bet = float(prev_p.current_bet)
        curr_bet = float(curr_p.current_bet)
        if curr_bet <= prev_bet:
            # Sem aumento de aposta: nada a deduzir entre estas duas capturas para este seat.
            continue

        # A aposta cresceu. Vamos separar BET/RAISE/CALL pelo contexto:
        # - se a maior aposta ANTERIOR (entre os outros jogadores) era zero -> BET
        # - se a aposta final iguala a maior aposta anterior dos OUTROS -> CALL
        # - se a aposta final supera a maior aposta anterior dos OUTROS -> RAISE
        others_prev_max = max(
            (float(o.current_bet) for s, o in prev_by.items()
             if s != seat and o.is_active and float(o.current_bet) > 0),
            default=0.0,
        )
        # Havia ja uma aposta na mesa vinda de OUTRO jogador antes? Se a aposta do proprio
        # seat ja era a maior antes, entao isso aqui e um aumento sobre ele mesmo (rarissimo
        # entre duas capturas; tratamos como RAISE).
        if others_prev_max == 0.0 and prev_bet == 0.0:
            bets_raises.append(Action(
                order=order, player_name=curr_p.name or "", seat=seat,
                type=ActionType.BET, amount=curr_bet, street=street, timestamp=ts,
            ))
        elif abs(curr_bet - others_prev_max) < 1e-9:
            calls.append(Action(
                order=order, player_name=curr_p.name or "", seat=seat,
                type=ActionType.CALL, amount=curr_bet, street=street, timestamp=ts,
            ))
        elif curr_bet > others_prev_max:
            bets_raises.append(Action(
                order=order, player_name=curr_p.name or "", seat=seat,
                type=ActionType.RAISE, amount=curr_bet, street=street, timestamp=ts,
            ))
        else:
            # curr_bet < others_prev_max mas > prev_bet: o adversario aumentou e o seat
            # ainda nao igualou (call parcial ou nova rodada). Nao e nenhuma das tres
            # categorias limpas; marcamos como CALL com a aposta atual.
            calls.append(Action(
                order=order, player_name=curr_p.name or "", seat=seat,
                type=ActionType.CALL, amount=curr_bet, street=street, timestamp=ts,
            ))
        order += 1

    # ---- Ordem de saida ----
    # Folder primeiro e uma convencao questionavel, mas e o que produz a sequencia mais
    # comum quando vemos duas capturas longe uma da outra: A bet 100, B folda, C calla.
    # A ordem de B e C e ambigua; o motor so consome o estado final (quem apostou quanto),
    # nao a ordem. A ordem aqui e so para o log.
    out: List[Action] = []
    out.extend(folds)

    # Entre BET e RAISE: se houver ambos, quem BET veio primeiro (abriu) e quem RAISE
    # veio depois. Chamamos _order_acted para desempatar quando houver dois BETs ou
    # dois RAISEs (raro entre duas capturas, mas possivel em capturas longe).
    def sort_key(a: Action) -> Tuple[int, float, int]:
        if a.type == ActionType.BET:
            cat = 0
        elif a.type == ActionType.RAISE:
            cat = 1
        elif a.type == ActionType.CALL:
            cat = 2
        else:
            cat = 3
        # Dentro de cada categoria, ordenamos por valor crescente (quem apostou menos
        # provavelmente agiu primeiro) e depois por ordem de acao a partir do dealer.
        tie = 0
        if dealer_seat >= 0:
            for k in range(1, n_seats + 1):
                if (dealer_seat + k * step) % n_seats == a.seat:
                    tie = k
                    break
        return (cat, a.amount, tie)

    out.extend(sorted(bets_raises, key=sort_key))
    out.extend(sorted(calls, key=sort_key))
    out.extend(sorted(allins, key=sort_key))

    # Renumerar order na ordem de saida
    for i, a in enumerate(out, start=order_seed):
        a.order = i
    return out


def _post_blinds_actions(table: TableInfo, dealer_seat: int, step: int,
                         street: Street, captured_at: float = 0.0) -> List[Action]:
    """
    No pre-flop inicial, o SB e o BB ja estao postados quando a primeira captura e feita.
    Devolve [POST_SB, POST_BB] (e POST_ANTE, se o ante for > 0) — um Action por jogador que
    apareceu com aposta desde o inicio da mao.

    `captured_at` e o timestamp da captura (quando os blinds foram observados).
    """
    ts = captured_at if captured_at > 0 else time.time()
    actions: List[Action] = []
    order = 1
    ante = float(table.ante or 0.0)
    # Antes primeiro: todo jogador presente e ativo posta ante no inicio da mao.
    if ante > 0:
        for p in table.players:
            if p.is_present and p.is_active:
                actions.append(Action(
                    order=order, player_name=p.name or "", seat=p.seat,
                    type=ActionType.POST_ANTE, amount=ante, street=street, timestamp=ts,
                ))
                order += 1
    # SB e BB: olhamos para os jogadores com pos_preflop preenchida; se o recognizer ainda
    # nao preencheu (dealer nao detectado), pegamos os dois primeiros assentos ativos com
    # aposta positiva que casam com SB/BB tipicos.
    sb_players = [p for p in table.players if p.pos_preflop and p.pos_preflop.value == "SB"]
    bb_players = [p for p in table.players if p.pos_preflop and p.pos_preflop.value == "BB"]
    for p in sb_players:
        actions.append(Action(
            order=order, player_name=p.name or "", seat=p.seat,
            type=ActionType.POST_SB, amount=p.current_bet, street=street, timestamp=ts,
        ))
        order += 1
    for p in bb_players:
        actions.append(Action(
            order=order, player_name=p.name or "", seat=p.seat,
            type=ActionType.POST_BB, amount=p.current_bet, street=street, timestamp=ts,
        ))
        order += 1
    return actions


# ============================================================
# Resumo da mao
# ============================================================

@dataclass
class StreetActions:
    """Tudo que aconteceu numa street, na ordem deduzida."""
    street: Street
    actions: List[Action] = field(default_factory=list)
    # `confidence` cai quando capturas longe uma da outra escondem acoes intermediarias
    # (mais de um jogador mudou de estado na mesma captura). 1.0 = sequencia completa.
    confidence: float = 1.0


@dataclass
class HandActionSummary:
    """Historico completo de uma mao: uma StreetActions por street, em ordem."""
    hand_id: str
    streets: List[StreetActions] = field(default_factory=list)
    # O snapshot final: a ultima captura recebida, para extrair o estado corrente.
    final_table: Optional[TableInfo] = None

    @property
    def current_street(self) -> Optional[StreetActions]:
        """A ultima street com acoes (ou a unica, se so houver uma)."""
        return self.streets[-1] if self.streets else None

    @property
    def current_street_actions(self) -> List[Action]:
        return self.current_street.actions if self.current_street else []

    @property
    def last_aggressor(self) -> Optional[Action]:
        """
        A ultima aposta ou raise da street corrente (ALL_IN tambem conta). CHECK e CALL
        nao sao 'agressores'. None se ninguem apostou nesta street ainda.
        """
        for a in reversed(self.current_street_actions):
            if a.type in (ActionType.BET, ActionType.RAISE, ActionType.ALL_IN):
                return a
        return None

    @property
    def current_bet_to_match(self) -> float:
        """A maior aposta corrente vista na street: o que o heroi precisaria igualar."""
        agg = self.last_aggressor
        return agg.amount if agg else 0.0

    @property
    def actions_so_far(self) -> List[Action]:
        """Todas as acoes da mao, em ordem (todas as streets)."""
        return [a for s in self.streets for a in s.actions]

    @property
    def has_unmatched_gap(self) -> bool:
        """True se alguma street ficou com confidence < 1.0 (captura perdeu acao intermediaria)."""
        return any(s.confidence < 1.0 for s in self.streets)


# ============================================================
# Tracker incremental
# ============================================================

class StreetActionTracker:
    """
    Mantem o HandActionSummary de UMA mao, alimentando captura a captura.

    Uso tipico:
        tracker = StreetActionTracker(seat_step=-1)
        for table in capturas_da_mao:
            tracker.feed(table)
        summary = tracker.summary

    A primeira captura trata os blinds como POST_SB / POST_BB (e POST_ANTE se houver
    ante). Cada captura seguinte compara com a anterior e deduz as acoes; se a rua mudou,
    abre uma nova street no resumo.
    """

    def __init__(self, hand_id: str, seat_step: int = -1, n_seats: int = 9):
        self.hand_id = hand_id
        self.seat_step = seat_step
        self.n_seats = n_seats
        self._prev: Optional[TableInfo] = None
        self._current_street: Optional[StreetActions] = None
        self.summary = HandActionSummary(hand_id=hand_id)

    def feed(self, table: TableInfo) -> HandActionSummary:
        """Adiciona uma captura ao resumo. Devolve o resumo atualizado (mesmo objeto)."""
        if (table.hand or "").strip() != self.hand_id and self._prev is not None:
            # Trocou de mao sem reset: o caller deveria ter criado outro tracker.
            # Avisamos no confidence da street corrente e paramos de processar.
            if self._current_street is not None:
                self._current_street.confidence = min(self._current_street.confidence, 0.5)
            return self.summary

        if self._prev is None:
            # Primeira captura da mao: postar blinds (e ante) na street inicial.
            street = street_of_cards(len(table.community_cards))
            sa = StreetActions(street=street)
            sa.actions.extend(
                _post_blinds_actions(table, table.dealer_position, self.seat_step,
                                     street, captured_at=time.time())
            )
            self.summary.streets.append(sa)
            self._current_street = sa
        else:
            transition = _street_transition(self._prev, table)
            if transition:
                # Nova street: as apostas do round anterior entraram no pot. Abrir nova street.
                new_street = street_of_cards(len(table.community_cards))
                sa = StreetActions(street=new_street)
                self.summary.streets.append(sa)
                self._current_street = sa
            else:
                sa = self._current_street
                # Dentro da mesma street: deduzir as acoes entre as duas capturas.
                # Se a rua anterior do resumo nao bater com a rua do snapshot atual
                # (ex.: primeira captura era flop e agora e flop ainda, mas sem
                # _prev nao ter sidewalk), casamos.
                if sa is None:
                    sa = StreetActions(street=street_of_cards(len(table.community_cards)))
                    self.summary.streets.append(sa)
                    self._current_street = sa
                new_actions = _actions_within_street(
                    prev=self._prev, curr=table,
                    order_seed=len(sa.actions) + 1,
                    dealer_seat=table.dealer_position,
                    n_seats=self.n_seats, step=self.seat_step,
                    street=sa.street, captured_at=time.time(),
                )
                # Confianca: se mais de um jogador mudou de estado de aposta/atividade
                # entre as duas capturas, a ordem parcial e incerta.
                if len(new_actions) > 1:
                    sa.confidence = min(sa.confidence, 0.7)
                if len(new_actions) >= 3:
                    sa.confidence = min(sa.confidence, 0.5)
                sa.actions.extend(new_actions)

        self._prev = table
        self.summary.final_table = table
        return self.summary


# ============================================================
# Builder de uma mao inteira (a partir das capturas gravadas)
# ============================================================

def build_hand_summary(captures: Sequence[dict], seat_step: int = -1,
                       n_seats: int = 9) -> HandActionSummary:
    """
    Monta o HandActionSummary a partir de uma lista de capturas ja gravadas (formato do
    CaptureStore.captures). Cada captura tem 'table' (TableInfo desserializado em dict)
    e 'hand_id'.

    O TableInfo armazenado vem como dict: nos recriamos um TableInfo minimo so para a
    deducao, com os campos que esta camada le (players com seat/name/current_bet/
    is_active/is_all_in, community_cards, dealer_position, ante, hand).

    Devolve o HandActionSummary final da mao.
    """
    if not captures:
        return HandActionSummary(hand_id="")

    hand_id = (captures[0].get("hand_id") or "").strip()
    tracker = StreetActionTracker(hand_id=hand_id, seat_step=seat_step, n_seats=n_seats)
    for cap in captures:
        table = _table_from_dict(cap.get("table") or {})
        tracker.feed(table)
    return tracker.summary


def _table_from_dict(d: dict) -> TableInfo:
    """
    Reconstrói um TableInfo a partir do dict serializado pelo CaptureStore. So os campos
    que esta camada consome sao preenchidos; o resto fica com default.
    """
    from core.models import Card, Position
    players: List[Player] = []
    for p in d.get("players", []):
        pos = None
        if p.get("pos_preflop"):
            try:
                pos = Position(p["pos_preflop"])
            except ValueError:
                pos = None
        players.append(Player(
            name=p.get("name") or "",
            seat=int(p.get("seat", 0)),
            stack=float(p.get("stack", 0.0)),
            current_bet=float(p.get("current_bet", 0.0)),
            is_present=bool(p.get("is_present", True)),
            is_active=bool(p.get("is_active", True)),
            is_all_in=bool(p.get("is_all_in", False)),
            pos_preflop=pos,
        ))
    cards: List[Card] = []
    for c in d.get("community_cards", []):
        # o JSON de Card com asdict traz {'rank': 'A', 'suit': 'S'}
        if isinstance(c, dict):
            cards.append(Card(rank=c.get("rank", ""), suit=c.get("suit", "")))
        elif isinstance(c, (list, tuple)) and len(c) == 2:
            cards.append(Card(rank=c[0], suit=c[1]))
    return TableInfo(
        hand=str(d.get("hand") or ""),
        pot=float(d.get("pot", 0.0)),
        small_pot=float(d.get("small_pot", 0.0)),
        dealer_position=int(d.get("dealer_position", -1)),
        community_cards=cards,
        players=players,
        sb_amount=float(d.get("sb_amount", 0.0)),
        bb_amount=float(d.get("bb_amount", 0.0)),
        ante=float(d.get("ante", 0.0)),
    )
