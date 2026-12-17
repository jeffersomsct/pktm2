"""Dashboard local para inspecionar a leitura da mesa e simular estados no agente."""
from __future__ import annotations

import argparse
import copy
import json
import math
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import cv2

from core.models import Action, ActionType, Card, Player, Street
from core.imageio import read_image
from config.room_config import get_swc_poker_config_v3
from pk_agent.strategy.models import HeroView, PlayerView, TableView
from pk_agent.strategy.pipeline import (
    create_decision_engine,
    evaluate_view,
)
from pk_agent.runtime import process_snapshot
from pk_agent.strategy.state import assign_positions
from paths import ROOT
from rooms.poker_room import PokerRoom


WEB_DIR = ROOT / "frontend"
ROOM_NAME = "SwC Poker - Logged in as jeffpk"
SAMPLE_IMAGE_PATH = get_swc_poker_config_v3().sample_image_path
VALID_RANKS = set("23456789TJQKA")
VALID_SUITS = set("SHDC")
STREET_BY_BOARD_SIZE = {
    0: Street.PREFLOP,
    3: Street.FLOP,
    4: Street.TURN,
    5: Street.RIVER,
}
_SAMPLE_CACHE: Optional[Dict[str, Any]] = None
_LIVE_ROOM = PokerRoom(ROOM_NAME)
_LIVE_ENGINE = create_decision_engine()
_LIVE_LOCK = threading.Lock()
_LIVE_IMAGE: Optional[bytes] = None


def _card_code(card: Card) -> str:
    return f"{card.rank}{card.suit}"


def _parse_cards(value: Any, label: str, expected: Optional[int] = None) -> List[Card]:
    if not isinstance(value, list):
        raise ValueError(f"{label} deve ser uma lista de cartas.")
    if expected is not None and len(value) != expected:
        raise ValueError(f"{label} deve conter exatamente {expected} cartas.")
    cards: List[Card] = []
    for code in value:
        if not isinstance(code, str):
            raise ValueError(f"Carta invalida em {label}: {code!r}.")
        code = code.strip().upper()
        if len(code) != 2 or code[0] not in VALID_RANKS or code[1] not in VALID_SUITS:
            raise ValueError(f"Carta invalida em {label}: {code!r}. Use AS, TD, 7H etc.")
        cards.append(Card(rank=code[0], suit=code[1]))
    return cards


def _number(value: Any, label: str, *, minimum: Optional[float] = 0.0) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{label} deve ser um numero.")
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} deve ser um numero.") from None
    if not math.isfinite(result) or (minimum is not None and result < minimum):
        raise ValueError(f"{label} deve ser finito e maior ou igual a {minimum}.")
    return result


def _serialize_action(action: Action) -> Dict[str, Any]:
    return {
        "order": action.order,
        "player_name": action.player_name,
        "seat": action.seat,
        "type": action.type.value,
        "amount": action.amount,
    }


def _serialize_view(
    view: TableView,
    hand_id: str,
    small_pot: float = 0.0,
    actions_known: bool = True,
) -> Dict[str, Any]:
    return {
        "hand_id": hand_id,
        "street": view.street.value,
        "pot": view.pot,
        "small_pot": small_pot,
        "sb": view.sb,
        "bb": view.bb,
        "ante": view.ante,
        "street_number": view.street_number,
        "pot_before_action": view.pot_before_action,
        "dealer_seat": view.dealer_seat,
        "seats": view.seats,
        "players_remaining": view.players_remaining,
        "prize_payouts": view.prize_payouts,
        "board": [_card_code(card) for card in view.board],
        "players": [
            {
                "name": player.name,
                "seat": player.seat,
                "stack": player.stack,
                "bet": player.bet,
                "position": player.position,
                "active": player.is_active,
                "all_in": player.is_all_in,
                "is_hero": player.is_hero,
            }
            for player in view.players
        ],
        "hero": {
            "seat": view.hero.seat,
            "hole_cards": [_card_code(card) for card in view.hero.hole_cards],
            "stack": view.hero.stack,
            "bet": view.hero.bet,
            "position": view.hero.position,
            "to_act": view.hero.to_act,
            "call_amount": view.hero.call_amount,
            "min_raise": view.hero.min_raise,
            "max_raise": view.hero.max_raise,
            "available_actions": [action.value for action in view.hero.available_actions],
        },
        "actions_known": actions_known,
        "actions": [_serialize_action(action) for action in view.actions_this_street],
        "current_bet_to_match": view.current_bet_to_match,
        "last_aggressor": _serialize_action(view.last_aggressor) if view.last_aggressor else None,
        "street_actions_confidence": view.street_actions_confidence,
        "active_opponents": len(view.active_opponents),
        "is_heads_up": view.is_heads_up,
        "hero_stack_bb": round(view.hero_stack_bb, 2),
        "effective_stack_bb": round(view.effective_stack_bb, 2),
        "missing": list(view.missing),
    }


def _sample_result() -> Dict[str, Any]:
    global _SAMPLE_CACHE
    if _SAMPLE_CACHE is not None:
        return copy.deepcopy(_SAMPLE_CACHE)
    room = PokerRoom(ROOM_NAME)
    image = read_image(SAMPLE_IMAGE_PATH)
    if image is None:
        raise RuntimeError(f"Nao foi possivel carregar a imagem: {SAMPLE_IMAGE_PATH}")
    analysis = process_snapshot(
        room,
        create_decision_engine(players_remaining=room.players_remaining),
        image,
        title=room.config.sample_title,
    )
    state = _serialize_view(analysis.view, analysis.table.hand, analysis.table.small_pot)
    present_seats = {player.seat for player in analysis.table.players if player.is_present}
    state["players"] = [
        player for player in state["players"]
        if player["seat"] in present_seats
    ]
    _SAMPLE_CACHE = {
        "source": "leitura de exemplo pelo runtime do bot",
        "state": state,
        "decision": analysis.prediction.decision.to_dict() if analysis.prediction else None,
        "audit": analysis.prediction.audit if analysis.prediction
                 else "O bot aguarda: ainda nao e a vez do heroi ou as cartas dele nao foram lidas.",
        "image_url": "/sample.png",
    }
    return copy.deepcopy(_SAMPLE_CACHE)


def _live_result() -> Dict[str, Any]:
    global _LIVE_IMAGE
    from core.window_handler import detect_windows

    with _LIVE_LOCK:
        tables = detect_windows(ROOM_NAME)
        if not tables:
            raise RuntimeError("Nenhuma mesa SwC encontrada. Abra a mesa e tente novamente.")
        captured = tables[0]
        image = captured["image"]
        title = captured["title"]
        ok, encoded = cv2.imencode(".png", image)
        if not ok:
            raise RuntimeError("Nao foi possivel codificar a captura atual da mesa.")
        _LIVE_IMAGE = encoded.tobytes()

        analysis = process_snapshot(_LIVE_ROOM, _LIVE_ENGINE, image, title=title)
        state = _serialize_view(
            analysis.view, analysis.table.hand, analysis.table.small_pot)
        present_seats = {
            player.seat for player in analysis.table.players if player.is_present
        }
        state["players"] = [
            player for player in state["players"]
            if player["seat"] in present_seats
        ]
        return {
            "source": "captura ao vivo pelo runtime do bot",
            "state": state,
            "decision": analysis.prediction.decision.to_dict() if analysis.prediction else None,
            "audit": analysis.prediction.audit if analysis.prediction
                     else "O bot aguarda: ainda nao e a vez do heroi ou as cartas dele nao foram lidas.",
            "image_url": "/live.png",
        }


def _build_view(payload: Dict[str, Any]) -> TableView:
    if not isinstance(payload, dict):
        raise ValueError("O estado enviado deve ser um objeto JSON.")

    board = _parse_cards(payload.get("board", []), "Board")
    if len(board) not in STREET_BY_BOARD_SIZE:
        raise ValueError("O board deve ter 0, 3, 4 ou 5 cartas.")
    hero_data = payload.get("hero")
    if not isinstance(hero_data, dict):
        raise ValueError("Os dados do heroi estao ausentes.")
    hero_cards = _parse_cards(hero_data.get("hole_cards", []), "Cartas do heroi")
    if len(hero_cards) not in (0, 2):
        raise ValueError("Informe zero ou duas cartas para o heroi.")
    if len(set(board + hero_cards)) != len(board) + len(hero_cards):
        raise ValueError("Uma carta nao pode aparecer mais de uma vez entre o heroi e o board.")

    players_data = payload.get("players")
    if not isinstance(players_data, list) or not players_data:
        raise ValueError("Adicione pelo menos o heroi e um jogador a mesa.")
    if len(players_data) > 9:
        raise ValueError("A mesa aceita no maximo 9 jogadores.")

    hero_seat = hero_data.get("seat", 0)
    if isinstance(hero_seat, bool) or not isinstance(hero_seat, int) or not 0 <= hero_seat < 9:
        raise ValueError("O assento do heroi deve estar entre 0 e 8.")

    raw_players: List[Player] = []
    seats_seen = set()
    for item in players_data:
        if not isinstance(item, dict):
            raise ValueError("Cada jogador deve ser um objeto.")
        seat = item.get("seat")
        if isinstance(seat, bool) or not isinstance(seat, int) or not 0 <= seat < 9:
            raise ValueError("Os assentos devem estar entre 0 e 8.")
        if seat in seats_seen:
            raise ValueError(f"O assento {seat} foi informado mais de uma vez.")
        seats_seen.add(seat)
        name = str(item.get("name", "")).strip() or f"Jogador {seat}"
        raw_players.append(Player(
            name=name,
            seat=seat,
            stack=_number(item.get("stack", 0), f"Stack do assento {seat}"),
            current_bet=_number(item.get("bet", 0), f"Aposta do assento {seat}"),
            is_present=True,
            is_active=bool(item.get("active", True)),
            is_all_in=bool(item.get("all_in", False)),
            is_hero=seat == hero_seat,
        ))
    if hero_seat not in seats_seen:
        raise ValueError("O assento do heroi precisa estar ocupado.")

    dealer_seat = payload.get("dealer_seat", -1)
    if isinstance(dealer_seat, bool) or not isinstance(dealer_seat, int) or not -1 <= dealer_seat < 9:
        raise ValueError("O assento do dealer deve estar entre 0 e 8, ou -1 se desconhecido.")
    positions = assign_positions(raw_players, dealer_seat, 9, seat_step=-1)
    players = [
        PlayerView(
            name=player.name,
            seat=player.seat,
            stack=player.stack,
            bet=player.current_bet,
            position=positions.get(player.seat),
            is_active=player.is_active,
            is_all_in=player.is_all_in,
            is_hero=player.is_hero,
        )
        for player in raw_players
    ]
    hero_player = next(player for player in players if player.is_hero)
    available_values = hero_data.get("available_actions", [])
    if not isinstance(available_values, list):
        raise ValueError("As acoes disponiveis devem ser uma lista.")
    try:
        available_actions = [ActionType(value) for value in available_values]
    except ValueError as exc:
        raise ValueError(f"Acao disponivel desconhecida: {exc}.") from None

    actions_data = payload.get("actions", [])
    if not isinstance(actions_data, list):
        raise ValueError("O historico de acoes deve ser uma lista.")
    actions: List[Action] = []
    for index, item in enumerate(actions_data, start=1):
        if not isinstance(item, dict):
            raise ValueError("Cada acao deve ser um objeto.")
        try:
            action_type = ActionType(item.get("type"))
        except ValueError:
            raise ValueError(f"Tipo de acao invalido no item {index}.") from None
        seat = item.get("seat", 0)
        if isinstance(seat, bool) or not isinstance(seat, int) or not 0 <= seat < 9:
            raise ValueError(f"Assento invalido no item {index} do historico.")
        actions.append(Action(
            order=index,
            player_name=str(item.get("player_name", f"Jogador {seat}")),
            seat=seat,
            type=action_type,
            amount=_number(item.get("amount", 0), f"Valor da acao {index}"),
            street=STREET_BY_BOARD_SIZE[len(board)],
        ))

    remaining = payload.get("players_remaining")
    if remaining in ("", None):
        remaining_value = None
    elif isinstance(remaining, bool) or not isinstance(remaining, int) or remaining < 1:
        raise ValueError("Jogadores restantes deve ser um inteiro positivo.")
    else:
        remaining_value = remaining
    payouts_data = payload.get("prize_payouts")
    if payouts_data in ("", None):
        payouts = None
    elif not isinstance(payouts_data, list):
        raise ValueError("A estrutura de premios deve ser uma lista de valores.")
    else:
        payouts = [_number(value, "Premio") for value in payouts_data]
        if not payouts:
            payouts = None

    known_cards = board + hero_cards
    street_actions_known = bool(payload.get("actions_known", False))
    missing: List[str] = []
    if not hero_cards:
        missing.append("cartas do heroi")
    if not bool(hero_data.get("to_act", False)):
        missing.append("vez do heroi")
    if _number(hero_data.get("call_amount", 0), "Valor para pagar") <= 0 and not hero_data.get("to_act", False):
        missing.append("acao corrente da street")
    if dealer_seat < 0:
        missing.append("botao do dealer")
    if remaining_value is None:
        missing.append("jogadores restantes no torneio")
    if payouts is None:
        missing.append("estrutura de premios")
    small_pot = _number(payload.get("small_pot", 0), "Pot secundario")
    if small_pot > 0:
        missing.append("pot secundario nao modelado")
    if not street_actions_known:
        missing.append("sequencia de acoes da street")
    max_opponents = (52 - len(known_cards) - (5 - len(board))) // 2
    active_opponents = sum(
        1 for player in players
        if not player.is_hero and player.is_active and (player.stack > 0 or player.is_all_in)
    )
    if active_opponents == 0:
        raise ValueError("Mantenha pelo menos um adversario ativo para simular uma decisao.")
    if active_opponents > max_opponents:
        raise ValueError("Ha jogadores ativos demais para as cartas conhecidas.")

    call_amount = _number(hero_data.get("call_amount", 0), "Valor para pagar")
    current_bet_to_match = max(
        (player.bet for player in players if player.is_active and not player.is_hero),
        default=0.0,
    )
    aggressors = [
        action for action in actions
        if action.type in (ActionType.BET, ActionType.RAISE, ActionType.ALL_IN)
    ]
    last_aggressor = aggressors[-1] if aggressors else None
    return TableView(
        street=STREET_BY_BOARD_SIZE[len(board)],
        pot=_number(payload.get("pot", 0), "Pot"),
        board=board,
        players=players,
        hero=HeroView(
            hole_cards=hero_cards,
            stack=hero_player.stack,
            bet=hero_player.bet,
            position=positions.get(hero_seat),
            seat=hero_seat,
            to_act=bool(hero_data.get("to_act", False)),
            call_amount=call_amount,
            min_raise=_number(hero_data.get("min_raise", 0), "Aumento minimo"),
            max_raise=_number(hero_data.get("max_raise", 0), "Aumento maximo"),
            available_actions=available_actions,
        ),
        sb=_number(payload.get("sb", 0), "Small blind"),
        bb=_number(payload.get("bb", 0), "Big blind"),
        ante=_number(payload.get("ante", 0), "Ante"),
        dealer_seat=dealer_seat,
        seats=9,
        players_remaining=remaining_value,
        prize_payouts=payouts,
        actions_this_street=actions,
        last_aggressor=last_aggressor,
        current_bet_to_match=current_bet_to_match,
        street_actions_confidence=1.0 if street_actions_known else 0.0,
        missing=missing,
    )


def _evaluate_state(payload: Dict[str, Any], source: str = "simulacao") -> Dict[str, Any]:
    view = _build_view(payload)
    engine = create_decision_engine(
        prize_payouts=view.prize_payouts,
        players_remaining=view.players_remaining,
    )
    result = evaluate_view(view, engine)
    state = _serialize_view(
        view,
        str(payload.get("hand_id", "")),
        _number(payload.get("small_pot", 0), "Pot secundario"),
        actions_known=bool(payload.get("actions_known", False)),
    )
    return {
        "source": source,
        "state": state,
        "decision": result.decision.to_dict(),
        "audit": result.audit,
        "image_url": "/sample.png",
    }


def _read_json(handler: BaseHTTPRequestHandler) -> Dict[str, Any]:
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError:
        raise ValueError("Tamanho do pedido invalido.") from None
    if length <= 0 or length > 1_000_000:
        raise ValueError("O pedido deve conter JSON com ate 1 MB.")
    try:
        payload = json.loads(handler.rfile.read(length).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("JSON invalido.") from None
    if not isinstance(payload, dict):
        raise ValueError("O estado enviado deve ser um objeto JSON.")
    return payload


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "PokerDashboard/1.0"

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, data: Dict[str, Any]) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send(status, "application/json; charset=utf-8", body)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            file_path = WEB_DIR / "index.html"
            self._send(200, "text/html; charset=utf-8", file_path.read_bytes())
            return
        if path == "/sample.png":
            image_file = Path(SAMPLE_IMAGE_PATH)
            self._send(200, "image/png", image_file.read_bytes())
            return
        if path == "/live.png":
            with _LIVE_LOCK:
                if _LIVE_IMAGE is None:
                    self._send_json(404, {"error": "Nenhuma captura ao vivo disponivel."})
                    return
                self._send(200, "image/png", _LIVE_IMAGE)
            return
        if path == "/api/state":
            try:
                self._send_json(200, _sample_result())
            except Exception as exc:
                self.log_error("Falha ao carregar a leitura de exemplo: %s", exc)
                self._send_json(500, {"error": str(exc)})
            return
        if path == "/api/live":
            try:
                self._send_json(200, _live_result())
            except Exception as exc:
                self.log_error("Falha na leitura ao vivo: %s", exc)
                self._send_json(503, {"error": str(exc)})
            return
        self._send_json(404, {"error": "Rota nao encontrada."})

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/simulate":
            self._send_json(404, {"error": "Rota nao encontrada."})
            return
        try:
            payload = _read_json(self)
            result = _evaluate_state(payload)
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
            return
        except Exception as exc:
            self.log_error("Falha ao executar a simulacao: %s", exc)
            self._send_json(500, {"error": str(exc)})
            return
        self._send_json(200, result)

    def log_message(self, format: str, *args: Any) -> None:
        print("%s - %s" % (self.address_string(), format % args))


def main() -> None:
    parser = argparse.ArgumentParser(description="Dashboard local do agente de poker")
    parser.add_argument("--port", type=int, default=8765, help="Porta HTTP (padrao: 8765)")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port deve estar entre 1 e 65535")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), DashboardHandler)
    print(f"Dashboard disponivel em http://127.0.0.1:{args.port}")
    print("Apenas sugestoes/simulacoes locais; nenhuma acao e executada na mesa.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDashboard encerrado.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
