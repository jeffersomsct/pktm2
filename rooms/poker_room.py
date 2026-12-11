"""
rooms/poker_room.py
Interface principal para uma mesa de poker.

Nao duplica campos de TableInfo: guarda apenas _last_table_info e expoe via properties.
get_player_by_position() fica por compat; o nome preferido e get_player_by_seat().
"""
from typing import List, Optional
import numpy as np

from core.models import (
    TableInfo, Player, Position, HeroInfo, Card,
)
from core.hero_info import build_hero_info
from core.hero_turn_detector import is_hero_turn
from core.stats_reader import read_tournament_stats
from core.street_actions import HandActionSummary, StreetActionTracker
from config.room_config import RoomConfig, load_room_config
from poker_table_recognizer import TableAnalyzer

class PokerRoom:
    """
    Wrapper de TableAnalyzer + RoomConfig.

    Mantem o StreetActionTracker interno para que cada chamada de update_table_state
    popule automaticamente o HeroInfo (table.hero) com is_turn, available_actions,
    call_amount, min_raise e max_raise derivados do historico da mao.
    """

    def __init__(self, room_name: str):
        self.room_name = room_name
        self.config = load_room_config(room_name)
        self.analyzer = TableAnalyzer(self.config)
        self._last_table_info: Optional[TableInfo] = None
        # Tracker interno: recriado a cada mao nova (quando hand_id muda).
        self._tracker: Optional[StreetActionTracker] = None
        self._current_hand_id: str = ""
        # Stats do torneio lidos da barra de stats (biggest_stack, players_remaining).
        # None quando o stats nao esta visivel (chat ou notes ativos).
        self.biggest_stack: Optional[float] = None
        self.players_remaining: Optional[int] = None

    def update_table_state(self, snapshot: Optional[np.ndarray] = None,
                           title: Optional[str] = None,
                           to_act_override: Optional[bool] = None) -> TableInfo:
        """
        Atualiza o estado da mesa analisando um snapshot.

        Args:
            snapshot: imagem BGR. Se None, usa sample image da config.
            title: titulo da janela (as blinds saem dele: 'Level 40/80 ante 16').
            to_act_override: True/False quando o caller tem deteccao visual do
                'vez do heroi' (ex.: action bar apareceu no assento do heroi). Quando
                None, o HeroInfo deriva is_turn da ordem de acao via hand_actions.

        Returns:
            TableInfo com tudo extraido desta captura, incluindo o HeroInfo populado
            (table.hero) se houver heroi na mesa.
        """
        table = self.analyzer.analyze_table(snapshot, title=title)
        # Deteccao automatica de "vez do heroi" via pixels (se a config tiver hero_turn).
        if to_act_override is None and self.config.hero_turn is not None and snapshot is not None:
            to_act_override = is_hero_turn(snapshot, self.config.hero_turn)
        self._last_table_info = self._populate_hero_info(table, to_act_override=to_act_override)

        # Ler stats do torneio (biggest_stack, players_remaining) da barra de stats.
        # Aparecem apos clicar em "Stats" na barra inferior da mesa. Se o stats nao
        # estiver visivel (chat ou notes ativos), os valores ficam None.
        if snapshot is not None:
            try:
                stats = read_tournament_stats(self.analyzer.table_recognizer, snapshot)
                if stats['biggest_stack'] is not None:
                    self.biggest_stack = stats['biggest_stack']
                if stats['players_remaining'] is not None:
                    self.players_remaining = stats['players_remaining']
            except Exception:
                pass  # stats e opcional; se falhar, mantem valores anteriores

        return self._last_table_info

    def _populate_hero_info(self, table: TableInfo,
                            to_act_override: Optional[bool] = None) -> TableInfo:
        """
        Popula table.hero via StreetActionTracker + build_hero_info. Recria o tracker
        quando muda o hand_id (uma mao nova comeca do zero).
        """
        hand_id = (table.hand or "").strip()
        if not hand_id or hand_id != self._current_hand_id:
            # Mao nova (ou hand_id ilegivel): comeca um tracker do zero.
            self._current_hand_id = hand_id
            self._tracker = StreetActionTracker(
                hand_id=hand_id, seat_step=self.config.seat_step,
                n_seats=len(self.config.presence.rois) or 9,
            )

        # Alimenta o tracker com a captura atual
        self._tracker.feed(table)
        summary = self._tracker.summary

        # Monta o HeroInfo a partir do estado + historico
        hero_info = build_hero_info(
            table, hand_actions=summary,
            n_seats=len(self.config.presence.rois) or 9,
            seat_step=self.config.seat_step,
            to_act_override=to_act_override,
        )
        if hero_info is not None:
            # Substitui o hero no TableInfo (preserva o resto)
            from dataclasses import replace
            return replace(table, hero=hero_info)
        return table

    def reset_hand(self) -> None:
        """Recria o tracker interno — util quando a mao termina e uma nova comeca."""
        self._tracker = None
        self._current_hand_id = ""

    @property
    def hand_actions(self) -> Optional[HandActionSummary]:
        """Resumo das acoes da mao corrente (HandActionSummary)."""
        return self._tracker.summary if self._tracker is not None else None

    # ---- Acesso ao estado bruto ----

    @property
    def table_info(self) -> Optional[TableInfo]:
        """Ultimo TableInfo observado."""
        return self._last_table_info

    @property
    def players(self) -> List[Player]:
        return self._last_table_info.players if self._last_table_info else []

    @property
    def active_players(self) -> List[Player]:
        """Jogadores ativos: presentes, na mao (is_active), com fichas."""
        if not self._last_table_info:
            return []
        return [
            p for p in self._last_table_info.players
            if p.is_present and p.is_active and p.stack > 0
        ]

    @property
    def dealer_position(self) -> int:
        return self._last_table_info.dealer_position if self._last_table_info else -1

    @property
    def bb_positions(self) -> List[int]:
        return self._last_table_info.bb_positions if self._last_table_info else []

    @property
    def pot(self) -> float:
        return self._last_table_info.pot if self._last_table_info else 0.0

    @property
    def small_pot(self) -> float:
        return self._last_table_info.small_pot if self._last_table_info else 0.0

    @property
    def hand_id(self) -> str:
        return self._last_table_info.hand if self._last_table_info else ""

    @property
    def community_cards(self) -> List[Card]:
        return self._last_table_info.community_cards if self._last_table_info else []

    @property
    def hero(self) -> Optional[HeroInfo]:
        return self._last_table_info.hero if self._last_table_info else None

    @property
    def sb_amount(self) -> float:
        return self._last_table_info.sb_amount if self._last_table_info else 0.0

    @property
    def bb_amount(self) -> float:
        return self._last_table_info.bb_amount if self._last_table_info else 0.0

    @property
    def ante(self) -> float:
        return self._last_table_info.ante if self._last_table_info else 0.0

    # ---- Helpers ----

    def get_player_by_seat(self, seat: int) -> Optional[Player]:
        for p in self.players:
            if p.seat == seat:
                return p
        return None

    # Compatibilidade com nome antigo
    def get_player_by_position(self, position: int) -> Optional[Player]:
        return self.get_player_by_seat(position)

    def get_sb_player(self) -> Optional[Player]:
        for p in self.players:
            if p.pos_preflop == Position.SB:
                return p
        return None

    def get_bb_player(self) -> Optional[Player]:
        for p in self.players:
            if p.pos_preflop == Position.BB:
                return p
        return None

    def get_hero_player(self) -> Optional[Player]:
        for p in self.players:
            if p.is_hero:
                return p
        return None
