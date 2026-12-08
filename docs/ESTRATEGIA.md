# Motor de decisão de poker no pktm: fases de torneio, heads-up e leitura do oponente

O pktm já sabe o que está em cima da mesa: pot, pilhas, apostas, board, botão do dealer, blinds e ante. Falta a camada que transforma essa leitura em decisão: qual ação, de que tamanho, contra quem, e em que momento do torneio.

Um motor de decisão de poker não é uma tabela de ranges. É uma composição em camadas: um baseline de equilíbrio por posição e profundidade de stack, modulado pelo ICM e pela aritmética do ante, e deslocado pela leitura do oponente. A formulação mais limpa que a literatura oferece é aritmética: estratégia final = baseline GTO + Σ (ajuste explorativo × confiança) [1]. Sem nenhuma leitura o motor colapsa no baseline; com leituras fortes ele se afasta, sempre na mesma direção e sempre em escala proporcional à evidência [2][3].

Essa ordem inverte a intuição de que a estratégia padrão vem primeiro. O baseline responde "o que se faz contra um oponente ideal"; a leitura responde "o que se faz contra este oponente". Num sistema automatizado a segunda pergunta é a que paga, e é a que a maioria dos engines ignora. A consequência prática é direta: o módulo de leitura não pode ser um apêndice no fim da pipeline, precisa ser camada de primeira classe, com entrada e saída próprias.

Há ainda uma assimetria de custo que organiza o trabalho. O baseline GTO é de graça — são tabelas publicadas. A leitura exige dados que o reconhecedor do pktm ainda não lê: cartas do herói, sequência de ações da street, marcação de fold. Sem esses campos o motor decide às cegas, e precisa dizer isso na saída em vez de fingir precisão.

## 1. Dois eixos de estado que decidem

Tratar "fase do torneio" como um número único é um erro frequente. São dois eixos independentes: a profundidade em big blinds e a posição no torneio (jogadores restantes, faixa de prêmio, antes). A profundidade é o gatilho primário — decide se o jogo é pré-flop, push/fold ou pós-flop; a fase decide quanto aquele pré-flop vale em dinheiro [4][5].

Os limiares publicados para o primeiro eixo concordam entre si: acima de 80-150 BB o jogo se parece com cash game, paciente, comprando flops baratos; entre 30 e 60 BB, já com antes, o ponto é roubar mais; entre 10 e 15 BB o jogo colapsa para shove/fold; abaixo de 8 BB, shove/fold puro [4][6]. O gatilho, porém, não é um número — a formulação mais útil é "se eu abro e sou 3-bet, ainda tenho uma mão para jogar?", e quando a resposta é não a decisão vira shove ou fold [5].

Para o pktm isso tem consequência de implementação direta. Profundidade de stack é derivável do que já é coletado: stack do herói dividido pelo big blind, que vem do título da janela. O formato da mesa — heads-up ou multiway — é derivável do número de jogadores presentes com fichas. O que não é derivável hoje é o segundo eixo: quantos jogadores restam no torneio e qual a estrutura de prêmios.

## 2. Fases do torneio e ajustes de estratégia

As fases publicadas convergem em macro-blocos — inicial, média com antes, bolha, mesa final — e a transição entre eles se dá por profundidade de stack e por número de jogadores restantes, não por calendário [4][7]. A tabela abaixo consolida as fases e o que cada uma muda:

| Fase | Profundidade típica | O que muda | Efeito no motor |
|---|---|---|---|
| Inicial | 80-150 BB | jogo sólido, comprar flops baratos | aberturas modestas, sem pressão para roubar |
| Média com antes | 30-60 BB | o antes enche o pot antes de qualquer ação | aberturas tardias mais largas, sizing de raise menor |
| Curta | 10-15 BB ou menos | a decisão pré-flop vira a decisão | shove por posição, sem jogo pós-flop |
| Bolha | sem limiar fixo | ICM no pico, prêmio em jogo | ranges comprimidos, alvos trocados |
| No dinheiro | 15-40 BB | reset para acumulação | reabrir o jogo, chamar stacks curtos mais largo |
| Mesa final | abaixo de 25 BB | cada salto de prêmio pesa | laddering contra stacks maiores, pressão contra médios |

O antes merece atenção porque é a mudança com efeito aritmético, não opinativo. Ele entra cedo numa estrutura típica — nível 3 a 6 — e o big blind ante de 1 BB é o padrão dos eventos grandes [8]. Sem antes, o pot nasce com 1,5 BB; com 1 BB de antes, nasce com 2,5 BB. Um raise de 2,2x passa a exigir cerca de 47% de fold equity em vez de 59% — doze pontos percentuais a menos [9][5]. Daí vem, mecanicamente, o alargamento das aberturas no meio do torneio: o preço do steal caiu, não a coragem do jogador.

## 3. Baseline pré-flop por posição e profundidade

O baseline do motor é uma tabela de frequências de abertura por posição, e ela muda com a profundidade e com a estrutura de ante. Os percentuais publicados para abertura em primeira rodada, na ausência de qualquer raise anterior:

| Referência de abertura | UTG | HJ | CO | BTN | SB |
|---|---|---|---|---|---|
| Cash 6-max, 100 BB | 17% | 22% | 28% | 42% | 44% |
| Torneio 9-max, 25 BB, ante 0,125 por jogador | 16,6% | 27,6% | 33,7% | 44,8% | 88,3% |
| Torneio, 10 BB, big blind ante | — | — | — | 41% (33% em shove) | — |

A leitura da tabela precisa de três ressalvas. A primeira: são frequências de chip-EV, sem ICM — o motor aplica a modulação de ICM por cima, não no lugar delas [10][11][12][13]. A segunda: o small blind de torneio aparece com 88,3% porque a coluna inclui o limp, que não é a mesma decisão que abrir. A terceira: em cash o rake altera o número — UTG abre entre 16% e 19,9% conforme a fonte e o teto de rake [10][13][14][15].

O que a profundidade faz é mais expressivo do que o que a posição faz. No botão de torneio com big blind ante, a abertura vai de 41% a 10 BB — dos quais 33 pontos são shove — para 38% a 15 BB, com 19 pontos em shove, até 56% a 100 BB [12]. O motivo é o gatilho já descrito: abaixo de 10-15 BB, um open deixa menos de metade da stack para o pós-flop, e qualquer bet posterior seria all-in de todo modo [5][6]. É por isso que o motor precisa tratar o shove como uma ação de primeira classe e não como sinônimo de raise grande.

## 4. ICM: risk premium, bubble factor e geometria de stacks

O ICM traduz pilhas em participação no prize pool, e a assimetria que ele revela é a razão pela qual "jogue bem com as fichas" não basta em torneio. O bubble factor é a razão entre a equidade de torneio perdida ao ser eliminado e a equidade ganha ao eliminar o adversário; a equidade mínima exigida para um call é BF/(BF+1), e o risk premium é a diferença entre essa exigência e a exigência de chip-EV [16]. Com BF de 1,18 a exigência sobe de 50% para 54,1% — risk premium de 4,1 pontos percentuais. Em spots reais o premium fica tipicamente entre 1,2 e 1,6 vez o chip-EV, com picos na bolha e na mesa final [17].

O que interessa ao motor é a geometria, não a fórmula. A distribuição de stacks na mesa decide a quem o ICM pune [18]:

- **Stack grande**: BF baixo, pode chamar all-in com mais liberalidade, ataca stacks médios e evita confronto com outro stack grande.
- **Stack médio**: tem o BF mais alto de todos. Evita stacks grandes e médios, mira stacks curtos com cautela e busca sobreviver até que os curtos caiam — a situação que a literatura chama de "ICM Coffin", em que nenhuma opção é boa.
- **Stack curto**: BF baixo, joga mais largo que chip-EV, e mira outros stacks curtos, onde o prêmio ganho por eliminar o adversário é maior.

Duas consequências de projeto. Primeira: o motor precisa de dois limiares, não um — a equidade exigida para um call é o máximo entre o limiar de chip-EV e BF/(BF+1). Segunda: a estrutura de prêmios não é coletável hoje no pktm, e sem ela o ICM não tem como ser calculado. Enquanto isso não existir, o motor roda em chip-EV e precisa sinalizar essa limitação na confiança da decisão, em vez de apresentar um número com a mesma autoridade de um número com payouts reais.

## 5. Push/fold em torneio e em heads-up

Os regimes de profundidade vêm da literatura de final de torneio e são consistentes entre si [6]: até 8 BB, push/fold puro; de 8 a 12 BB, push/fold com limp ocasional do small blind; de 12 a 18 BB, estratégia mista com shove, min-raise-fold e limp-shove; de 18 a 25 BB, raising normal com shove reservado a 3-bets; acima de 25 BB, jogo pós-flop normal. O stack que decide é sempre o efetivo, o menor dos dois em jogo.

No heads-up a estrutura é mais limpa e resolve por tabela. O Nash de push/fold com dois jogadores tem os seguintes percentuais de mãos, com e sem antes [19]:

| Stack | SB shove | BB call | SB shove (com antes) | BB call (com antes) |
|---|---|---|---|---|
| 5 BB | 72,2% | 62,0% | 75,0% | 69,5% |
| 8 BB | 61,7% | 45,4% | 66,8% | 49,9% |
| 10 BB | 58,4% | 37,3% | 62,3% | 42,1% |
| 12 BB | 53,2% | 33,0% | 58,4% | 37,3% |
| 15 BB | 45,7% | 28,8% | 52,3% | 31,8% |

A coluna com antes modela um ante de 1/8 de big blind por jogador; num torneio com big blind ante os ranges ficam mais largos ainda que a coluna mostrada [19]. Os números são consistentes com outra fonte independente, que reporta 62,2% de shove do small blind a 8 BB e 45,7% a 15 BB [20].

Há divergência real entre fontes no push/fold multiway, e ela precisa ser tratada como parâmetro, não escondida. Uma estimativa de chip-EV que não se diz Nash dá a 10 BB cerca de 7% de mãos em UTG, 22% no botão e 32% no small blind [21]; charts de solver dão 26,4%, 59,6% e 68% nos mesmos assentos [22]. A divergência de fator dois é real e o motivo é conhecido: a primeira é estimativa, a segunda é saída de solver. Para o motor, a escolha defensável é usar as tabelas de solver como default e manter as estimativas como alternativa configurável. O mesmo vale para o efeito do antes: algumas fontes estimam alargamento de 5 a 8 pontos percentuais nos shoves [6][19], outras falam em 10-15% [21] — a faixa conservadora é a que o motor deveria assumir por default.

## 6. Inversões de posição e de ICM no heads-up

Heads-up não é o mesmo jogo com menos jogadores. Duas inversões invalidam qualquer tabela de 9-max, e um motor que não as tratar erra de forma sistemática.

A primeira é de posição: no heads-up o botão posta o small blind e age primeiro no pré-flop, mas age por último em todas as ruas pós-flop; o big blind faz o inverso e fica sempre fora de posição depois do flop [23][20]. Toda a lógica de "abrir mais em posição tardia" se mantém, mas os papéis trocam: o botão é a posição boa. A consequência prática é visível nas frequências: o botão abre 70-85% das mãos em configuração típica [24], e o solver de torneio dá 61,5% de raise mais 34,6% de limp a 60 BB, com o limp caindo conforme o stack cresce e dominando os stacks curtos [23].

A segunda inversão é do ICM: com apenas dois prêmios a equidade de torneio é linear nas fichas, $EQ = P2 + (P1 - P2) × (suas fichas / fichas totais) [23]. Todo chip vale a mesma quantia, os charts de chip-EV são também os charts de $EV, e a pressão de ICM da mesa final simplesmente não existe. Consequência de projeto: no heads-up o motor não deve aplicar risk premium, sob pena de estrangular ranges que a equidade justify.

## 7. Dimensionamento de apostas e leitura pela aposta

Dimensionar é metade da decisão. O sizing geométrico usa a mesma fração do pot em cada rua, escolhida para que o stack entre no river: com SPR igual a 4 e três streets, cada bet é 54,25% do pot [25][26][27]. Em poker sem street control, o valor de uma aposta se traduz em uma razão de bluff: alpha = bet/(bet+pot), então uma aposta de pot exige 50% de fold, uma de um terço de pot exige 25%, e um overbet de 1,5x pot exige 60% [25]. A fração de bluff dentro do range de aposta segue a mesma conta, bet/(pot + 2×bet): 33,3% num pot bet e 37,5% num overbet de 1,5x [25][3]. A razão de valor para bluff fica em torno de 2:1 a 3:1 [28].

O motor precisa disso porque o dimensionamento é a função: ele escolhe o sizing a partir do pot, do SPR e do número de streets restantes, e não fixa um número. E porque o tamanho da aposta do oponente é a leitura mais barata disponível. Uma aposta de 25-40% do pot indica range merged ou value bet fino; uma de 75-150% do pot indica range polarizado [29]. Essa leitura não exige HUD, histórico nem inferência sobre a pessoa: exige apenas o valor da aposta, que o pktm já lê.

## 8. Módulo de leitura do oponente

O centro do pedido está aqui. A leitura do oponente não é um extra: é o que produz lucro quando o baseline já está no lugar.

A tipologia de mais utilidade prática para automação usa dois eixos — VPIP (percentual de mãos que entram com flop) e PFR (percentual de mãos com raise pré-flop) — e produz seis arquétipos com limiares publicados [30]:

| Arquétipo | VPIP | PFR | 3-bet | Ajuste explorativo |
|---|---|---|---|---|
| Nit | 12-17% | 10-15% | 2-4% | roubar mais, fold mais a apostas grandes |
| TAG | 21-26% | 17-22% | 6-9% | baseline, desvio mínimo |
| LAG | 28-35% | 23-30% | 9-14% | valor mais fino, evitar 3-bet |
| Maniac | 45%+ | 35%+ | 15%+ | menos 3-bets, call down mais leve |
| Calling station | 35-55% | 5-12% | 1-3% | cortar bluff, value bet mais fino |
| Passive fish | 30-45% | 5-15% | 2-4% | valor mais fino, ainda blefável |

Dois avisos acompanham a tabela e ambos são consequências de projeto. Primeiro, os limiares são de cash 6-max: em full ring se subtrai 4 a 6 pontos do VPIP, e em torneio os limiares dependem da profundidade — 30% de VPIP a 15 BB pode ser push-fold sólido, e a 100 BB é um LAG [30]. Um motor de torneio que compara VPIP contra a tabela de cash vai errar por construção. Segundo, estatística com pouca amostra é ruído: VPIP e PFR precisam de 50 a 100 mãos, 3-bet de 200 a 300, fold-to-c-bet de 300 a 500 [30].

A direção do exploit por arquétipo é o que separa leitura de estatística: over-folder ganha mais bluff, calling station perde bluff e ganha value bet fino, maniac recebe call down mais leve com bluffcatchers, nit é roubado mais [31]. E há limites explícitos: fica-se perto do baseline contra oponente forte e adaptativo, contra amostra pequena, em pot multiway — cada jogador extra é um range a ler — e perto do dinheiro, onde a pressão de ICM pesa mais que a maioria dos reads [32].

Quando não há histórico, a leitura ao vivo ainda opera com quatro proxies: posição, tamanho da aposta, tempo de ação e padrão de ação [29]. O tempo de ação funciona assim no online: call instantâneo costuma ser mão média; pausa longa seguida de bet costuma ser mão forte; pausa longa seguida de check costuma ser mão fraca [33]. A leitura é cumulativa e em camadas — perfil do jogador como baseline, padrão de betting como a história da mão, sizing como restrictor do range, timing como confirmação ou contradição [34]. Cada ação do oponente remove mãos do range; o que resta se compara com as pot odds.

## 9. Arquitetura de decisão em camadas

O motor recebe o estado bruto da mesa e devolve uma decisão auditável. A ordem de aplicação das camadas é o que resolve os conflitos entre GTO, ICM e leitura:

| # | Camada | Entrada | Saída |
|---|---|---|---|
| 1 | Portão de observabilidade | campos lidos nesta captura | marca o que falta e derruba a confiança |
| 2 | Classificação | stack em BB, nº de jogadores, antes, pot | fase do torneio, profundidade, formato |
| 3 | Baseline GTO | posição, street, profundidade | frequência recomendada por ação |
| 4 | Modulação ICM | BF, risk premium | compressão ou alargamento do range |
| 5 | Overlay de leitura | perfil do oponente, sinais da mão | deslocamento do range na direção do leak |
| 6 | Dimensionamento | pot, SPR, streets restantes | tamanho de bet/raise |
| 7 | Saída | camadas 1-6 | ação, tamanho, EV por opção, justificativa, confiança |

Três regras de precedência resolvem os conflitos e valem mais do que qualquer tabela isolada. Primeira: perto do dinheiro e na mesa final, ICM vence leitura — a pressão sobre o call custa mais que o ganho do exploit [32]. Segunda: o desvio é proporcional à confiança e inversamente proporcional à capacidade de adaptação do oponente; se o ganho esperado do desvio não for pelo menos o dobro do custo de estar errado, fica-se no baseline [3][2]. Terceira: pot multiway reduz o peso da leitura, porque cada adversário adicional é um range a acertar [32].

A saída do motor não é apenas uma ação. Cada decisão carrega a ação recomendada, o tamanho, o EV estimado de cada alternativa disponível, a justificativa em uma linha legível, o nível de confiança e a lista de campos que faltaram na captura. Essa estrutura é o que permite auditar a decisão depois — e é o que permite calibrar o motor contra o resultado real das mãos.

## 10. Contrato de dados e lacunas de coleta

Comparando o que a literatura exige com o que o recognizer do pktm lê hoje:

| Campo | Situação | Impacto na decisão | Ação |
|---|---|---|---|
| Cartas do herói | não coletado | bloqueia qualquer decisão | template e ROI novos |
| Ações disponíveis, call amount, min/max raise | HeroInfo existe, não populado | bloqueia o dimensionamento | ler da interface |
| Sequência de ações da street | não coletado | impede saber quem bets, quem raise | inferir de diferenças entre capturas |
| Fold do oponente | is_active é proxy de presença | leitura e contagem de range erradas | detecção de fold |
| All-in | campo existe, nunca setado | veto de call/raise | leitura de stack zerado |
| Jogadores restantes no torneio | não coletado | sem eixo de fase | ler o lobby do torneio |
| Estrutura de prêmios | não coletado | ICM indisponível | ler a tabela de prêmios |
| Antes por nível | só o nível do título | fases incompletas | título traz ante; falta o nível |
| Tempo de ação | não coletado | timing tell indisponível | timestamp por captura |
| Histórico por nome | não coletado | módulo de leitura sem amostra | persistir stats por nome |

Os derivados dispensam coleta nova e resolvem boa parte do resto: stack em BB, stack efetivo, posições pós-flop a partir do dealer, pot odds, MDF, alpha e SPR saem todos do que já é lido [25].

## 11. Métricas de avaliação do motor

Sem métrica o motor não pode ser julgado. A unidade padrão é bb/100 — big blinds por 100 mãos — e o desvio-padrão típico é 75 a 120 para 6-max, 60 a 80 para full ring e 100 a 140 para heads-up [35][36][37]. O tamanho de amostra necessário é consequência disso: com desvio-padrão 90, são cerca de 125 mil mãos para estimar a win rate dentro de ±5 bb/100 com 95% de confiança, e 50 mil mãos ainda deixam uma margem de ±8,8 bb/100 [35][37].

Duas implicações práticas para o motor. Primeira: o registro por mão é obrigatório, porque bb/100 sem o log de mãos não tem como ser recalculado. Segunda: nenhuma leitura de desempenho do motor vale alguma coisa antes de dezenas de milhares de mãos — um resultado de 20 mil mãos com desvio-padrão 100 tem margem de ±7 bb/100, ou seja, um número de 4 bb/100 aparece normalmente entre -10 e +18 [37]. O mesmo vale para o módulo de leitura: um perfil construído com 30 mãos de um oponente não é um perfil, é ruído [30].

## 12. Bibliografia de referência

As fontes primárias de estratégia de torneio e heads-up citadas ao longo do texto vêm da literatura impressa e dos solvers, e a lista abaixo é a espinha dorsal do motor.

- **Torneio:** Harrington on Hold'em Vol. I e II (Harrington e Robertie), Kill Everyone 2ª edição (Gordon), Secrets of Professional Tournament Poker volumes 1 e 2 (Little), Modern Poker Theory: The Tournament Workbook (Acevedo), Endgame Poker Strategy: The ICM Book (O'Kearney e Carter), Poker Tournament Strategies (Suzuki) e Thinking Tournament Poker (Brokos e colaboradores) [38][39][40][41].
- **Teoria e equilibrium:** Modern Poker Theory (Acevedo), Applications of No-Limit Hold'em (Janda), No-Limit Hold'em for Advanced Players (Janda), Play Optimal Poker 1 e 2 (Brokos), The Theory of Poker (Sklansky), No Limit Hold'em: Theory and Practice (Sklansky e Miller), The Mathematics of Poker (Chen e Straus) e Essential Poker Math (Hardin) [38][39].
- **Cash:** Mastering Small Stakes Cash Games (Jarvis), Professional No-Limit Hold'em (Sklansky) e The Course (Ed Miller) [38][39].

Para consulta pontual de números, as ferramentas de solver que servem de referência de cross-check — GTO Wizard, GTOBase, PioSOLVER, MonkerSolver, PokerSnowie, FreeBetRange, SimpleGTO e RangeConverter — são de consulta, não de dependência: o motor funciona com as tabelas fixas descritas acima.

## Referências

[1] GTO vs Exploitative Poker: When to Balance and When to Deviate. DeepFold. https://deepfold.co/en/blog/exploitative-vs-gto

[2] GTO vs Exploitative Poker: When to Deviate and How Far. GTO Mentor. https://www.gtomentor.com/insights/gto-vs-exploitative-poker

[3] Poker Bet Sizing: Size Your Bets Like a Solver. GTO Gecko. https://gtogecko.com/blog/poker-bet-sizing-strategy

[4] MTT Poker Strategy: Phase-by-Phase Plan to a Final Table. Poker Skill. https://www.pokerskill.com/blog/mtt-poker-strategy/

[5] Online Poker Tournament Strategy By Stage. Stacks Poker / Poker Academy. https://www.andypoker.com/en/online-mtt-strategy/

[6] Push or Fold Poker: the Short Stack Strategy. GrindLab. https://www.grindlab.gg/en/blog/push-fold-poker

[7] Poker Tournament Strategy: A Stage-by-Stage MTT Guide. CCGTCC. https://www.ccgtcc-ccn.com/poker-tournament-strategy/

[8] Poker tournament blind structure: complete guide. Lynx Poker. https://lynx.poker/en/blog/poker-blind-structure-guide

[9] The Ante Effect: How Big Antes Reshape Poker Strategy. Poker Daze. https://www.pokerdaze.net/2026/09/28/ante-effect-tournament-poker-strategy/

[10] Preflop ranges by position - 6-max GTO opening chart, 100bb cash. ART/GTO. https://artgto.com/learn/ranges/by-position/

[11] GTO Library: free preflop charts for cash and tournaments. Acesolver. https://acesolver.com/preflop-charts

[12] Poker Opening Ranges by Position: 17% Lojack to 42% Button. BeyondGTO. https://beyondgto.com/ranges

[13] Free Poker Range Charts: 6-Max 100bb GTO Charts. RePokerPro. https://www.repokerpro.com/en/preflop-ranges

[14] Preflop Opening Ranges by Position: 6-Max Charts (100bb). OrcaGTO. https://orcagto.com/en/guides/preflop-opening-ranges

[15] Preflop Charts: Every 6-Max Poker Range, Free. PlusEV Poker. https://plusev.poker/charts/

[16] What is the Bubble Factor in poker tournaments?. GTO Wizard. https://blog.gtowizard.com/what-is-the-bubble-factor-in-poker-tournaments/

[17] ICM vs Chip EV in Poker: Understanding the Difference. GTO Lab. https://gtolab.com/tournament-poker-strategy/icm-strategy/icm-vs-chip-ev/

[18] ICM Strategy in Tournament Poker: GTO vs Exploitative Play. GTO Lab. https://gtolab.com/tournament-poker-strategy/icm-strategy/

[19] Push/fold chart: short stack shove ranges. PDC Poker. https://pdcpoker.ag/strategy/push-fold-chart/

[20] Heads-Up Strategy: Ranges, Position, and Aggression. GTO Mentor. https://www.gtomentor.com/encyclopedia/heads-up-strategy

[21] Push/Fold Complete Guide: Nash Charts, ICM Adjustments, MTT Late-Stage Play. DeepFold. https://deepfold.co/en/blog/push-fold-complete-guide

[22] Free Preflop Poker Ranges: open, 3-bet, defense and push/fold. FlopIQ. https://flopiq.fr/en/range-preflop

[23] Heads-up poker strategy in tournaments: solver ranges from 10bb to 100bb. Poker Academy. https://poker.academy/blog/post/how-to-play-heads-up-poker-in-tournaments

[24] Heads-up strategy fundamentals. Weebet. https://weebet.com/poker/guides/heads-up-strategy-fundamentals

[25] Poker Math Formulas & Equations Encyclopedia: GTO & ICM invariants. Smarter.Poker. https://smarter.poker/learn/formulas

[26] Poker Geometric Bet Sizing Formula Guide. Smarter.Poker. https://smarter.poker/learn/formulas/geometric-bet-sizing

[27] OTB #049: What is geometric bet sizing and when should you use it?. MTT Poker School. https://www.mttpokerschool.com/single-post/what-is-geometric-bet-sizing-and-when-should-you-use-it

[28] How to Double Barrel the Turn in Poker. BeyondGTO. https://beyondgto.com/guides/how-to-double-barrel-the-turn

[29] Poker Hand Reading - How to Put Opponents on a Range. River Odds. https://riverodds.app/poker-hand-reading/

[30] Poker Player Types: TAG, LAG, Nit, Fish and How to Exploit Each One. GrindLab. https://www.grindlab.gg/en/blog/poker-player-types

[31] GTO vs Exploitative Poker: When to Deviate From Equilibrium. ART/GTO. https://artgto.com/docs/gto-vs-exploitative/

[32] Exploitative poker: when to leave GTO and how far to go. TryPoker. https://try-poker.com/exploitative-play-vs-gto/

[33] Reading Opponents - Poker Tells, Ranges & Player Types. Oasis Poker. https://oasispoker.com/learn/reading-opponents

[34] Reading Opponents in Poker - Beyond Physical Tells. Rare Pike. https://rarepike.com/poker/reading-opponents/

[35] Poker Win Rate Calculator: bb/100 and Hourly. PokerPro Tools. https://pokerpro.tools/tools/win-rate-calculator

[36] Poker Win Rate Explained - What Is bb/100 and What's Good?. River Odds. https://riverodds.app/poker-win-rate/

[37] Understanding Poker Variance: Standard Deviation, Confidence Intervals, and Sample Size. PokerJudge. https://pokerjudge.com/blog/understanding-poker-variance/

[38] Books. 52 Deep. https://52deep.com/books

[39] Best Poker Books 2026: 46 Worth Reading, by Level. YourHandSucks. https://www.yourhandsucks.com/poker-books/

[40] Endgame Poker Strategy: The ICM Book. Dara O'Kearney, Barry Carter. Amazon. https://www.amazon.com/Endgame-Poker-Strategy-Book-Solved/dp/B0BSWS61VZ

[41] Books. Jonathan Little. https://jonathanlittlepoker.com/books/
