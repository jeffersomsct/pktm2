"""
pk_agent/strategy
Motor de decisão de poker: transforma o estado lido da mesa (core.models.TableInfo) em uma
decisão auditável.

A ordem de execução é a mesma da pesquisa em docs/ESTRATEGIA.md:

    estado -> classificacao (fase/profundidade/formato) -> baseline GTO -> modulacao ICM
          -> overlay de leitura do oponente -> dimensionamento -> decisao

Cada camada é um módulo isolado, para que uma camada possa ser trocada sem mexer nas outras:
o baseline pode vir de tabelas novas, o ICM pode ganhar estrutura de premios nova, e o modulo
de leitura pode trocar o fonte das estatisticas sem tocar no resto.
"""
from pk_agent.strategy.models import (
    Decision, DecisionOption, HeroView, PlayerView, TableView,
)
from pk_agent.strategy.engine import DecisionEngine, EngineConfig

__all__ = [
    "Decision", "DecisionOption", "HeroView", "PlayerView", "TableView",
    "DecisionEngine", "EngineConfig",
]
