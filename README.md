# Pacote FINAL — detector de fold corrigido (bright pixels)

## O que mudou desta vez

### Bug: motor contava 2 oponentes quando deveria ser 1 (heads-up)

O detector de fold anterior usava **desvio padrão (std)** para detectar cartas, mas o limiar
(61) estava muito baixo. O `RiverRick` (seat 5, sem cartas) tinha std=64.5 (falso positivo),
fazendo o motor calcular equidade contra 2 oponentes (11%) em vez de 1 (22%).

### Correção: detector por **bright pixels**

Novo detector em `core/fold_detector.py`:
- Conta pixels com soma B+G+R > 500 nas posições exatas das cartas
- Cartas face-up (herói): ~480 pixels brilhantes (branco)
- Cartas face-down (oponentes): ~130 pixels brilhantes (bordas claras)
- Sem cartas: 0 pixels brilhantes (só fundo escuro da mesa)

Calibrado e validado na fixture `table_example.png`:

| Seat | Bright pixels | Estado detectado | Realidade |
|---|---|---|---|
| 0 (hero, face-up QC 4C) | 481 | active ✓ | ativo |
| 8 (ABL3, face-down) | 132 | active ✓ | ativo (apostou 252) |
| 2 (bijan, sem cartas) | 0 | folded ✓ | sem cartas |
| 5 (RiverRick, sem cartas) | 0 | folded ✓ | sem cartas |
| 3, 4 (sit out) | 0 | folded ✓ | sem cartas |
| 1, 6, 7 (vazio) | 0 | folded ✓ | vazios |

### Impacto na decisão

| Antes (com bug) | Depois (corrigido) |
|---|---|
| n_active_opponents = 2 | n_active_opponents = 1 |
| equity = 11% | equity = 22% |
| fase: stack curto | fase: heads-up |
| EV CALL = -2.80 BB | EV CALL = -1.46 BB |

Decisão continua FOLD (22% < 33%), mas os números agora refletem a realidade.

### Sobre SITTING OUT (conforme sua orientação)

Jogadores em SIT OUT recebem cartas e pagam blinds/ante (obrigatório), mas dão FOLD
em qualquer situação. São marcados como `is_active=False` (não contam como oponentes
para equidade), mas suas apostas/blinds já pagas entram no pot (morto/dark money). O
motor já faz isso naturalmente quando `is_active=False`.

## Como aplicar

```bash
cp -r /home/z/my-project/download/pktm2_bot_final/* <repo>/
cd <repo>
python bot.py
```

## Saída esperada

```
[TEST] mao 305617108 | board 9S 7H AC | pot 504 | is_turn=True | call 252 | actions=['FOLD', 'CALL', 'RAISE'] | hole=['QC', '4C']

======================================================================
MAO 305617108 | 9S 7H AC | pot 504 | call 252
======================================================================
  ACAO: FOLD
  confianca: 0.90 | fase: heads-up | depth: 10.6 BB
  rationale: equity 22% abaixo da exigencia 33%
  opcoes:
    CALL        252  EV   -1.46 BB  (equity 22% contra exigencia 33%)
    FOLD          0  EV    0.00 BB  (equity 22% abaixo da exigencia 33%)
    RAISE       252  EV   -1.88 BB  (aposta de 50% do pot; equity 22%)
  faltou: jogadores restantes no torneio, estrutura de premios
======================================================================
```
