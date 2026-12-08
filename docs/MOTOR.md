# Motor de decisão do pktm

Este documento é o guia de uso do motor de decisão (`pk_agent/strategy`). A pesquisa que
motivou o desenho está em [ESTRATEGIA.md](ESTRATEGIA.md).

## O que o motor faz

O motor recebe o que o recognizer leu da mesa e devolve uma **decisão auditável**: ação,
tamanho, EV estimado de cada alternativa, justificativa, nível de confiança e a lista do
que faltou na captura. Ele não chuta: sem as cartas do herói, a confiança é zero e a saída
diz exatamente o que falta.

A decisão é uma composição em camadas, nesta ordem:

1. **Portão de observabilidade** — o que faltou nesta captura derruba a confiança.
2. **Classificação** — fase do torneio, regime de stack, formato da mesa (heads-up/multiway).
3. **Baseline GTO** — frequência de abertura, shove ou call por posição e profundidade.
4. **Modulação de ICM** — risk premium comprime o range onde o prêmio está em jogo.
5. **Overlay de leitura** — o perfil do oponente desloca o baseline na direção do leak.
6. **Dimensionamento** — tamanho da aposta ou do raise a partir do pot, do SPR e das streets.
7. **Saída** — ação, tamanho, EV por opção, justificativa, confiança.

Três regras de precedência resolvem os conflitos:

- perto do dinheiro, **ICM vence leitura**;
- o desvio explorativo é **proporcional à confiança** do perfil e nulo sem amostra;
- **pot multiway reduz o peso da leitura** (cada adversário é um range a acertar).

## Como usar

```python
from core.models import Card
from pk_agent.strategy.engine import DecisionEngine, EngineConfig
from pk_agent.strategy.state import build_table_view

engine = DecisionEngine(EngineConfig(
    game_format="mtt",              # 'mtt' ou 'cash6max100'
    prize_payouts=[...],            # estrutura de premios do torneio (ICM)
    players_remaining=180,
    opponent_store=Path("perfis.db"),   # perfis persistidos por nome
))

view = build_table_view(table_info,
                        hero_cards=[Card(rank="A", suit="S"), Card(rank="K", suit="H")],
                        to_act=True,
                        call_amount=120.0,
                        available_actions=[ActionType.CALL, ActionType.RAISE, ActionType.FOLD])

decisao = engine.decide(view)
print(decisao.to_dict())
```

A demo completa, sobre a mesa real lida do projeto, roda com:

```
python strategy_example.py
```

Ela mostra quatro situações: mesa sem as cartas do herói, a mesma mesa com as cartas
fornecidas, a mesma mão contra um oponente lido como *calling station* e contra um lido
como *nit*.

## Módulo de leitura

`pk_agent/strategy/reads.py` guarda o perfil do oponente em SQLite, por nome:

- **Arquetipos** pelos dois eixos de VPIP/PFR: nit, TAG, LAG, maniac, calling station,
  passive fish.
- **Amostra mínima**: VPIP e PFR pedem 50 a 100 mãos, 3-bet 200 a 300, fold-to-c-bet
  300 a 500. Abaixo disso a confiança do perfil é baixa e o motor quase não desvia.
- **Ajustes** por arquetipo: over-folder ganha mais bluff, calling station perde bluff e
  ganha value bet fino, maniac recebe call down mais leve, nit é roubado mais.
- **Sinais ao vivo** sem histórico: posição, tamanho da aposta (25-40% do pot = range
  merged; 75-150% = range polarizado) e o padrão de ação.

## Contrato de dados: o que falta coletar

O motor já roda, masseveral campos ainda bloqueiam decisão boa:

| Campo | Onde resolver | Impacto |
|---|---|---|
| Cartas do herói | template e ROI novos no recognizer | hoje bloqueia qualquer decisão |
| Ações disponíveis, `call_amount`, min/max raise | `HeroInfo` existe mas não é populado | bloqueia o dimensionamento |
| Sequência de ações da street | diferença entre capturas | impede saber quem betou ou raiseou |
| Fold do oponente | `is_active` hoje é proxy de presença | leitura e contagem de range erradas |
| All-in | campo existe, nunca setado | veto de call/raise |
| Jogadores restantes | lobby do torneio | sem eixo de fase |
| Estrutura de prêmios | tabela de prêmios do torneio | ICM indisponível |
| Tempo de ação | timestamp por captura | timing tell indisponível |
| Histórico por nome | `OpponentStore` | módulo de leitura sem amostra |

Os derivados dispensam coleta nova: stack em BB, stack efetivo, posições a partir do
dealer, pot odds, MDF, alpha e SPR saem do que já é lido.

## Como avaliar

A unidade padrão é **bb/100**, com desvio-padrão típico de 75 a 120 em 6-max e 100 a 140
em heads-up. Com desvio-padrão 90 são cerca de 125 mil mãos para estimar o win rate
dentro de ±5 bb/100 com 95% de confiança. Nenhuma leitura de desempenho do motor vale
alguma coisa antes de dezenas de milhares de mãos — e o log por mão é obrigatório, porque
bb/100 sem log não tem como ser recalculado.

## Limitações conhecidas

- Os charts de range são **calibrados por frequência publicada** (a frequência bate com a
  fonte); a lista de mãos é aproximação ordenada por força, não saída de solver.
- Sem estrutura de prêmios, o motor roda em **chip-EV** e sinaliza isso na confiança.
- O `tightness` do adversário vem do arquétipo lido, não de um range observado.
- A equity é Monte Carlo com 1.200 iterações (≈ 90 ms, erro de ~1 ponto). O motor é
  determinístico por padrão (semente fixa): o mesmo estado devolve a mesma decisão.
