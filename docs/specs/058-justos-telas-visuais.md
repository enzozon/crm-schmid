# Spec 058 — Telas da Justos mais visuais

- **Issue:** #563 (complementa a 052 e a 054) · **Tamanho:** média, só frontend · **Data:** 2026-12-24
- Pedido do dono (24/12): menos texto, mais informação à vista e espaço entre os blocos.

## Visão geral
- **Emitida, cancelada e líquida:** bloco próprio, valores grandes do mês e do ano, e gráfico mensal
  (barra emitida, barra cancelada, linha tracejada líquida). Responde: "quanto do que emiti ficou, e está piorando?"
- Espaço maior entre o bloco e os vizinhos. O mês escolhido, quando os dados ainda não chegaram ao fim dele, é marcado
  como "incompleto" (não é o fechamento das Metas, por isso não diz "aberto").
- **Igual:** indicadores, produção mês a mês, insights, tabela dos meses e todos os avisos.

## Corretoras
- **Ranking:** cada corretora em uma faixa: posição, nome, prêmio, barra de participação e selo de situação;
  os demais valores em uma segunda linha. Responde: "quem pesa mais e quem caiu ou parou?" Cabe sem rolagem.
- **Insights:** cartões com título por regra, antes do ranking, números em negrito. A frase é a mesma da API.
- **Sem produção:** nomes em etiquetas.
- **Igual:** filtros, busca, linhas "Sem corretora" e "Total das apólices", não vinculadas.

## Ficha
- **Justos:** prêmio emitido em barras. Quando a API devolve apólices, a barra passa a ser a **emitida das
  apólices** (legenda e texto alternativo dizem isso), com cancelada (barra) e líquida (linha): emitida menos
  cancelada dá a líquida em todo mês. O prêmio emitido segue na tabela.
  Responde: "essa corretora está crescendo na Justos?" Mês faltando e mês aberto marcados no eixo;
  no mês faltando as séries ficam sem valor, nunca zero.
- **Bradesco:** bloco próprio, com o prêmio aceito mensal (Auto e RE) da rota já existente
  `GET /producao/evolucao?corretor_id=`. Responde: "como vai no Bradesco?"
- Sem soma, eixo comum ou comparação entre as duas (054, regra 2).

## Regras que não mudam
- Cálculo, permissão, filtros, rotas e rótulos que explicam o valor.
- Campo que a API não devolve não vira coluna, série, legenda nem gráfico vazio.
- Gráfico com alternativa em texto; séries distintas por forma, além da cor (azul e laranja).
- Claro e escuro, 360 e 1200 px, sem rolagem lateral.
