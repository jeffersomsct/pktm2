"""
pk_agent/strategy/reads.py
Modulo de leitura do adversario: perfil, arquetipo e ajuste do baseline.

O motor trata a leitura como camada de primeira classe, porque e ela que paga: o baseline GTO
responde "o que se faz contra um oponente ideal", e a leitura responde "o que se faz contra
este oponente". A formula que organiza o resto e

    estrategia final = baseline GTO + S (ajuste explorativo x confianca)

com S tending a zero quando nao ha evidencia. Duas regras dao o peso certo: o desvio e
proporcional a confianca e inversamente proporcional a capacidade de adaptacao do adversario;
e perto do dinheiro a pressao de icm pesa mais que a maioria dos reads.

O perfil e persistido por nome (SQLite), com as estatisticas minimas para que um numero
valha alguma coisa: VPIP e PFR pedem 50 a 100 maos, 3-bet pede 200 a 300, fold-to-c-bet pede
300 a 500. Abaixo disso e ruido, e o motor marca a confianca como baixa em vez de fingir.
"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import List, Optional, Sequence

from pk_agent.strategy.models import PlayerView

# ---- Amostra minima para um numero valer alguma coisa ----
MIN_HANDS_VPIP = 50
MIN_HANDS_PFR = 50
MIN_HANDS_3BET = 200
MIN_HANDS_FOLD_CBET = 300

# ---- Arquetipos (cash 6-max; em full ring se subtrai 4 a 6 pontos do VPIP) ----
class Archetype(Enum):
    NIT = "nit"
    TAG = "TAG"
    LAG = "LAG"
    MANIAC = "maniac"
    CALLING_STATION = "calling station"
    PASSIVE_FISH = "passive fish"
    UNKNOWN = "desconhecido"


ARCHETYPE_BOUNDS = {
    # (vip_min, vip_max, pfr_min, pfr_max)
    Archetype.NIT: (12, 17, 10, 15),
    Archetype.TAG: (21, 26, 17, 22),
    Archetype.LAG: (28, 35, 23, 30),
    Archetype.MANIAC: (45, 100, 35, 100),
    Archetype.CALLING_STATION: (35, 55, 5, 12),
    Archetype.PASSIVE_FISH: (30, 45, 5, 15),
}


@dataclass
class OpponentProfile:
    """O que o motor sabe sobre um adversario, e o quao confiante esta."""
    name: str
    hands: int = 0
    vpip: float = 0.0
    pfr: float = 0.0
    three_bet: float = 0.0
    fold_to_cbet: float = 0.0
    aggression: float = 0.0
    archetype: Archetype = Archetype.UNKNOWN
    confidence: float = 0.0
    updated_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        """O arquetipo e a confianca saem das proprias estatisticas, sempre consistentes."""
        if self.archetype == Archetype.UNKNOWN and (self.vpip or self.pfr):
            self.archetype = classify_archetype(self.vpip, self.pfr)
        if not self.confidence:
            self.confidence = profile_confidence(self.hands)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "hands": self.hands,
            "vpip": round(self.vpip, 2),
            "pfr": round(self.pfr, 2),
            "three_bet": round(self.three_bet, 2),
            "fold_to_cbet": round(self.fold_to_cbet, 2),
            "aggression": round(self.aggression, 2),
            "archetype": self.archetype.value,
            "confidence": round(self.confidence, 3),
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "OpponentProfile":
        return cls(
            name=data["name"],
            hands=int(data.get("hands", 0)),
            vpip=float(data.get("vpip", 0.0)),
            pfr=float(data.get("pfr", 0.0)),
            three_bet=float(data.get("three_bet", 0.0)),
            fold_to_cbet=float(data.get("fold_to_cbet", 0.0)),
            aggression=float(data.get("aggression", 0.0)),
            archetype=Archetype(data.get("archetype", "desconhecido")),
            confidence=float(data.get("confidence", 0.0)),
            updated_at=float(data.get("updated_at", time.time())),
        )


def classify_archetype(vpip: float, pfr: float) -> Archetype:
    """
    Classifica o arquetipo pelos dois eixos.

    As faixas publicadas de calling station e passive fish se sobrepoem (a calling station
    tem VPIP 35-55 e PFR 5-12; o passive fish, VPIP 30-45 e PFR 5-15), entao o desempate e
    explicito: VPIP muito alto com PFR muito baixo e calling station; VPIP medio com PFR
    baixo e passive fish.
    """
    if vpip >= 45 and pfr <= 12:
        return Archetype.CALLING_STATION
    if 35 <= vpip < 45 and pfr <= 12:
        return Archetype.PASSIVE_FISH
    for archetype, (vmin, vmax, pmin, pmax) in ARCHETYPE_BOUNDS.items():
        if vmin <= vpip <= vmax and pmin <= pfr <= pmax:
            return archetype
    if vpip >= 45 and pfr >= 35:
        return Archetype.MANIAC
    if vpip >= 30 and pfr <= 15:
        return Archetype.PASSIVE_FISH
    if vpip >= 28 and pfr >= 23:
        return Archetype.LAG
    if vpip >= 21 and pfr >= 17:
        return Archetype.TAG
    return Archetype.NIT if vpip <= 17 else Archetype.UNKNOWN


def profile_confidence(hands: int) -> float:
    """
    Confianca no perfil em funcao da amostra. Com menos de 50 maos nao se sabe nada de
    VPIP; com 300 maos ainda se sabe pouco de fold-to-c-bet.
    """
    if hands < MIN_HANDS_VPIP:
        return 0.0
    c = min(1.0, (hands - MIN_HANDS_VPIP) / 300.0)
    return round(0.15 + 0.85 * c, 3)


@dataclass
class ExploitAdjustment:
    """Um desvio do baseline, na direcao do leak do adversario."""
    label: str
    direction: str          # wider, tighter, value, bluff ou call_down
    magnitude: float       # quanto, em fracao do range (0 a 1)
    confidence: float
    note: str = ""


class OpponentStore:
    """Persistencia dos perfis por nome. SQLite, como o resto do projeto."""
    SCHEMA = """
    CREATE TABLE IF NOT EXISTS opponent_profiles (
        name         TEXT PRIMARY KEY,
        hands        INTEGER NOT NULL DEFAULT 0,
        three_bet    REAL    NOT NULL DEFAULT 0,
        fold_to_cbet REAL   NOT NULL DEFAULT 0,
        aggression   REAL    NOT NULL DEFAULT 0,
        data         TEXT    NOT NULL,
        updated_at   REAL    NOT NULL
    )
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.execute(self.SCHEMA)

    @contextmanager
    def _conn(self):
        """
        Conexao com o banco, fechada no fim do bloco. O `with conn:` do sqlite3 cuida
        so da transacao (commit ou rollback): sem o close explicito a conexao continua
        viva, e no Windows o arquivo fica aberto e trava a limpeza da pasta temporaria.
        """
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:              # commit (ou rollback se der erro)
                yield conn
        finally:
            conn.close()

    def load(self, name: str) -> Optional[OpponentProfile]:
        with self._conn() as conn:
            row = conn.execute("SELECT data FROM opponent_profiles WHERE name = ?", (name,)).fetchone()
        if not row:
            return None
        return OpponentProfile.from_dict(json.loads(row["data"]))

    def save(self, profile: OpponentProfile) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO opponent_profiles (name, hands, three_bet, fold_to_cbet, aggression, "
                "data, updated_at) VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET hands=excluded.hands, "
                "three_bet=excluded.three_bet, fold_to_cbet=excluded.fold_to_cbet, "
                "aggression=excluded.aggression, data=excluded.data, updated_at=excluded.updated_at",
                (profile.name, profile.hands, profile.three_bet, profile.fold_to_cbet,
                 profile.aggression, json.dumps(profile.to_dict()), profile.updated_at),
            )

    def all(self) -> List[OpponentProfile]:
        with self._conn() as conn:
            rows = conn.execute("SELECT data FROM opponent_profiles ORDER BY hands DESC").fetchall()
        return [OpponentProfile.from_dict(json.loads(r["data"])) for r in rows]


def exploit_adjustments(profile: Optional[OpponentProfile], multiway: bool,
                         money_phase: bool) -> List[ExploitAdjustment]:
    """
    Ajustes que o perfil do adversario autoriza sobre o baseline.

    Regras da literatura: over-folder ganha mais bluff; calling station perde bluff e ganha
    value bet fino; maniac recebe call down mais leve; nit e roubado mais. E dois limites:
    pot multiway reduz o peso da leitura, e perto do dinheiro o icm pesa mais.
    """
    if profile is None or profile.confidence <= 0:
        return []
    adjustments: List[ExploitAdjustment] = []
    conf = profile.confidence

    if profile.archetype == Archetype.CALLING_STATION:
        adjustments.append(ExploitAdjustment(
            "calling station", "value", 0.12 * conf, conf,
            "value bet mais fino e menos bluff"))
    elif profile.archetype == Archetype.PASSIVE_FISH:
        adjustments.append(ExploitAdjustment(
            "passive fish", "value", 0.08 * conf, conf,
            "value bet fino; ainda da para blefar"))
    elif profile.archetype == Archetype.MANIAC:
        adjustments.append(ExploitAdjustment(
            "maniac", "call_down", 0.10 * conf, conf,
            "menos 3-bet e call down mais leve com bluffcatcher"))
    elif profile.archetype == Archetype.NIT:
        adjustments.append(ExploitAdjustment(
            "nit", "wider", 0.08 * conf, conf,
            "roubar mais e fold mais a apostas grandes"))
    elif profile.archetype == Archetype.LAG:
        adjustments.append(ExploitAdjustment(
            "LAG", "tighter", 0.05 * conf, conf,
            "fold mais a apostas grandes"))

    if profile.hands >= MIN_HANDS_FOLD_CBET:
        over_folds = profile.fold_to_cbet - 0.5
        if over_folds > 0.10:
            adjustments.append(ExploitAdjustment(
                "fold-to-c-bet alto", "bluff", min(0.15, over_folds * 0.3) * conf, conf,
                "fold-to-c-bet alto: mais bluff"))

    if multiway:
        adjustments = [ExploitAdjustment(a.label, a.direction, a.magnitude * 0.5,
                                         a.confidence * 0.5, a.note)
                       for a in adjustments]
    if money_phase:
        adjustments = [ExploitAdjustment(a.label, a.direction, a.magnitude * 0.5,
                                         a.confidence * 0.5,
                                         a.note + " (peso reduzido no dinheiro)")
                       for a in adjustments]
    return adjustments


@dataclass
class LiveSignals:
    """O que da para ler do adversario dentro da mao, sem historico."""
    bet_size_pot: float = 0.0
    note: str = ""
    polarized: bool = False
    merged: bool = False
    timing_speed: str = ""        # 'fast', 'normal', 'slow' — vazio se sem timing tell


def read_live_signals(opponent: Optional[PlayerView], pot_before: float) -> LiveSignals:
    """
    Quatro proxies bastam sem HUD: posicao, tamanho da aposta, tempo de acao e padrao de acao.
    O tempo de acao e lido pelo timing_tell (core/timing_tell.py) a partir do historico
    de acoes; aqui so usamos a aposta. O motor integra o timing quando disponivel.
    """
    if opponent is None or pot_before <= 0:
        return LiveSignals()
    fraction = opponent.bet / pot_before
    signals = LiveSignals(bet_size_pot=round(fraction, 3))
    if fraction >= 0.75:
        signals.polarized = True
        signals.note = "aposta grande: range polarizado, blefe ou nuts"
    elif 0.0 < fraction <= 0.40:
        signals.merged = True
        signals.note = "aposta pequena: range merged ou value fino"
    return signals


def add_timing_signal(signals: LiveSignals, timing_speed: str,
                       timing_note: str) -> LiveSignals:
    """
    Adiciona o sinal de timing (rapido/normal/lento) aos LiveSignals do adversario.

    O motor chama esta funcao quando tem acesso ao HandActionSummary (com timestamps).
    Sem timing, o sinal fica vazio e o motor usa apenas o tamanho da aposta.
    """
    signals.timing_speed = timing_speed
    if timing_note:
        if signals.note:
            signals.note = f"{signals.note} | {timing_note}"
        else:
            signals.note = timing_note
    return signals
