# Tempo de ação (timing tell) — pacote de entrega

Este pacote implementa o passo **Tempo de ação** do roadmap de coleta do pktm2 — o
último passo pendente na tabela de coleta.

## O que mudou

### 1. `Action.timestamp` agora é o timestamp da captura (não do momento de criação)

`core/street_actions.py` foi atualizado: ao criar Actions em `_actions_within_street`
e `_post_blinds_actions`, agora passa `timestamp=time.time()` (o momento da captura em
que a mudança foi observada), em vez de usar `time.time()` no `default_factory` da
dataclass (que era o momento de criação em batch).

### 2. `core/timing_tell.py` (NOVO)

Calcula a duração de cada ação (delta entre timestamps consecutivos) e classifica em:
- **fast** (< 2s): decisão automática, mão clara
- **normal** (2-8s): sem informação útil
- **slow** (> 8s): deliberação, decisão marginal ou armadilha

Funções:
- `action_durations(actions) -> List[TimingSignal]`: durações por ação
- `interpret_timing(signal) -> str`: interpretação em texto (ex.: "fold rápido: mão claramente fraca")
- `last_opponent_timing(actions, opponent_seat) -> Optional[TimingSignal]`: timing da última ação do adversário

### 3. Integração no motor

`pk_agent/strategy/reads.py`:
- `LiveSignals` ganhou campo `timing_speed`
- Nova função `add_timing_signal(signals, speed, note)` — anexa o timing tell aos sinais

`pk_agent/strategy/engine.py:_postflop`:
- Quando `table.actions_this_street` está disponível (passado via `HandActionSummary`),
  o motor extrai o timing da última ação do adversário e adiciona aos `LiveSignals`
- O timing aparece no `rationale` da decisão: `"aposta grande: range polarizado | aposta lenta: armadilha (slow play) ou blefe planejado"`

## Interpretações implementadas

| Ação | Rápido | Lento |
|---|---|---|
| FOLD | "mão claramente fraca (range apertado)" | "deliberou antes de desistir (marginal)" |
| CALL | "draw óbvio ou mão média (range capped)" | "bluff-catcher ou draw marginal (decisão difícil)" |
| BET/RAISE/ALL_IN | "mão forte (value) ou blefe planejado" | "armadilha (slow play) ou blefe planejado" |

## Limitações

- O timestamp é da **captura** (quando a mudança foi observada), não do clique exato do jogador.
  Com capturas frequentes (1-2s), a precisão é boa; com capturas raras, é impreciso.
- Time bank: quando o jogador usa o time bank, o tempo real pode ser longo mas não
  indica deliberação. Sem detecção do time bank, não conseguimos distinguir.

## Arquivos

| Arquivo | Status |
|---|---|
| `core/timing_tell.py` | **NOVO** |
| `core/street_actions.py` | alterado — `Action.timestamp` agora é o da captura |
| `pk_agent/strategy/reads.py` | alterado — `LiveSignals.timing_speed` + `add_timing_signal` |
| `pk_agent/strategy/engine.py` | alterado — usa timing tell no `_postflop` |
| `tests/test_timing_tell.py` | **NOVO** (7 cenários) |
| `pktm2_timing_tell.tar.gz` | pacote auto-contido |

## Roadmap completo

Após este passo, todos os 8 itens do roadmap de coleta estão concluídos:

| # | Campo | Status |
|---|---|---|
| 1 | Cartas do herói | ✅ feito pelo usuário |
| 2 | Ações disponíveis, call_amount, min/max raise | ✅ HeroInfo |
| 3 | Sequência de ações da street | ✅ StreetActionTracker |
| 4 | Fold do oponente | ✅ fold_detector |
| 5 | All-in | ✅ allin_detector |
| 6 | Jogadores restantes | ✅ lobby_reader |
| 7 | Estrutura de prêmios | ✅ lobby_reader (junto) |
| 8 | Tempo de ação | ✅ timing_tell (este passo) |

O motor agora tem TODOS os campos de coleta disponíveis para decisão.
