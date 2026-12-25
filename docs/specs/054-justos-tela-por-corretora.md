# Spec 054 — Tela da Justos por corretora

- **Status:** pronta para implementar, depois da PR #496
- **Issue:** #475 (usa a [051](051-justos-por-corretora.md), #455; completa a regra 13 da [050](050-producao-por-seguradora.md))
- **Tamanho (/maestro):** média (só leitura; sem migração)
- **Autor / data:** Claude — 2026-12-23

## Objetivo
Pedido do dono: separar a produção da Justos por corretora e dar os insights por corretora como no Bradesco. A tela atual fica; as partes novas entram nela.

## Regras de negócio
1. **Ranking completo** por mês e por ano, com busca por nome, sem corte nas primeiras posições, com participação e situação de cada corretora.
2. **Ficha** da corretora: evolução mensal da Justos desde janeiro de 2026, com o Bradesco ao lado. Cada seguradora com o seu rótulo e a sua definição (050, regra 2). **Nunca há soma nem comparação entre as duas.**
3. **Não vinculadas** (CNPJ sem cadastro) e **pessoa física**, só para quem já tem essa permissão na 051.
4. **Insights** por regra fixa, sem IA, até 5 frases, sempre com número e período (050, regra 10), mais os dois de cancelamento da #499. Regra sem dado suficiente não gera frase.
5. **Só meses fechados na comparação.** Fechado é o conceito das Metas (045, regra 7), sem critério próprio: é a competência anterior à primeira ainda aberta do tenant, lida por `abertura_justos()` (`backend/app/justos/rotas.py`). O mês corrente é sempre aberto; o anterior segue aberto até a primeira posição conferida do primeiro dia útil ou depois ser publicada. O mês aberto aparece no ranking, mas nunca entra como atual nem como base.
6. **Mês sem detalhe** (`competencias_sem_detalhe`, 051) aparece como "faltando" no ranking, na ficha e no gráfico. Ano com mês faltando traz o aviso "ano incompleto: faltam <meses>" e não gera situação nem insight.
7. **Valores em centavos inteiros.** O prêmio é o emitido (051, regra 1); a tela o rotula "prêmio emitido, sem descontar cancelamentos". Emitida, cancelada e líquida por corretora são outra conta (seção abaixo).

## Definições testáveis
Seja `A` o prêmio da corretora no mês fechado escolhido e `B` o do mês fechado imediatamente anterior, ambos com detalhe gravado.
- **Participação** = `A / total do mês`, em pontos-base inteiros, arredondado meio para cima: `(A*10000 + total//2) // total`. Mostra uma casa decimal ("12,3%"). Total ≤ 0 → sem participação. A soma exibida pode diferir de 100%; não se ajusta. Total = corretoras + não vinculadas + pessoa física (conferido na 051, regra 3). No ano, `A` e o total são a soma de janeiro ao mês escolhido.
- **Situação** (mesmos nomes e ordem de teste de `linha_comparativa`, `backend/app/producao/indicadores.py:502-507`):
  - `B` ausente (mês sem detalhe) → **indisponível**, sem percentual;
  - `B = 0` e `A > 0`, ou corretora sem linha em `B` → **nova** (sem percentual: 050, regra 11);
  - `B > 0` e `A ≤ 0` → **parou**;
  - `A ≥ B` → **cresceu** (igual conta como cresceu, como no Bradesco); `A < B` → **caiu**;
  - `A = 0` e `B = 0` → sem situação.
- **Variação %** = `(A − B) / B`, uma casa decimal, só com `B > 0`.
- **Mês aberto escolhido:** sem situação. Os insights usam os dois últimos meses fechados e dizem quais.
- **Ano:** não há ano anterior no CRM (só 2026). A situação do ano é a do último mês fechado contra o anterior, com rótulo "último mês fechado"; o ranking do ano ordena e mostra participação.
- **Sem produção desde janeiro de 2026:** corretora ativa da base (decisão 1) sem nenhuma linha com `quantidade > 0` em qualquer mês com detalhe desde 2026-01. Se algum mês desde janeiro estiver sem detalhe, a frase diz "nos meses com detalhe" e lista os que faltam. O texto da tela é sempre "sem produção desde janeiro de 2026", nunca "nunca produziu".
- **Insights** (fixos, nesta ordem; cada um cita o mês): (a) a maior alta e a maior queda em reais entre `B` e `A`; (b) quantas pararam e quanto elas somavam em `B`; (c) as 3 maiores respondem por X% do mês; (d) quantas corretoras ativas da base estão sem produção desde janeiro de 2026; (e) mês sem detalhe; (f) e (g), só para quem vê cancelamentos (seção abaixo).

## Emitida, cancelada e líquida por corretora (#499)
1. As três saem das apólices (052), nunca de `justos_corretoras`: o prêmio do ranking congela no mês fechado e pode diferir da emitida. A tela avisa disso.
2. O cancelamento vale no mês em que aparece e na corretora da apólice; a de emissão em mês fechado não troca (`justos_apolices.corretora`, 0096). A líquida do mês pode ser negativa.
3. **Percentual cancelado** = cancelada / emitida do período. Emitida zero → sem percentual. Pode passar de 100%.
4. **Sem corretora** junta o que não casa com cadastro: vazia, pessoa física, CNPJ sem cadastro e anonimizada. Corretoras + sem corretora = `/justos/cancelamentos`, em centavos, por mês e no ano.
5. Corretora que só tem valor nas apólices (cancelou agora o que emitiu antes) entra no ranking com prêmio zero.
6. **Insights**, só entre os dois últimos meses fechados: (f) corretoras com percentual cancelado acima da média, que é o percentual do total do mês; (g) corretoras em que a cancelada aumentou de um mês para o outro, em reais.
7. **Permissão:** a RLS da 052 (editor de Metas e titular da posição vigente). O comercial não recebe, nem se for o titular. Para os outros, e enquanto não houver nenhuma conferência com a lista do portal, os campos não vêm e as colunas não aparecem.
8. **API:** `apolices` em cada item do ranking e em cada mês da ficha; `apolices_sem_corretora` e `apolices_total` no ranking; `apolices_ano` na ficha (de janeiro até o mês).

## Contrato da API
**Já existe (051)**, `backend/app/justos/corretoras_rotas.py` (no ramo da PR #496): `GET /justos/corretoras` (linhas 62-78) devolve posição, corretor, prêmio, quantidade, comissão (só editor, linha 27) e o período com `competencias_sem_detalhe` e `atualizado_em` (35-59). `GET /justos/corretoras/nao-vinculadas` (81-95), só gestor e administrativo, inclui a linha de pessoa física (`documento` nulo). Schemas em `schemas.py:200-235`. Falta: total do mês, participação, mês anterior, situação, ficha mensal, insights e as sem produção. Não há migração: tudo sai de `justos_corretoras` e `justos_corretoras_meses`.

**Acréscimo mínimo (campos opcionais, nada quebra):**
| Rota | Acréscimo |
|---|---|
| `GET /justos/corretoras` | `total_centavos` e `total_quantidade` do período (corretoras + não vinculadas + pessoa física); em cada item `participacao_bp`, `anterior_premio_centavos`, `situacao`, `variacao_bp`; `mes_atual`/`mes_base` (competências usadas); `fechado: bool`; `insights: list[{regra, texto}]`; `sem_producao: list[{corretor_id, nome}]` |
| `GET /justos/corretoras/{corretor_id}/meses` (nova) | uma linha por mês desde 2026-01 até o escolhido: competência, prêmio, quantidade, `situacao_mes` (`ok` ou `sem_detalhe`), `fechado`; comissão só do editor |

A conta fica toda no backend (funções puras em um módulo novo), para o comercial nunca receber o necessário para reconstruir o total. O lado Bradesco da ficha vem das rotas atuais `GET /producao/corretoras/{id}` (`backend/app/producao/rotas.py:168-177`), sem mudança.

## Permissões (051)
- **Comissão**: só quem edita Metas, na API e na tela; sem ela, o campo nem vem. Nenhum insight cita comissão.
- **Comercial**: a RLS de `justos_corretoras` já limita às linhas da própria carteira (`backend/alembic/versions/0088*`, política `leitura`). Por isso o total calculado por ele seria falso: para comercial a API devolve `total_*`, `participacao_bp` e os insights (b), (c) e (d) como **nulos ou ausentes**. A posição é dentro da carteira. Sem contagem de corretoras, sem não vinculadas, sem "parou" de corretora alheia. Ele recebe situação, variação e `sem_producao` só das próprias corretoras, sem contagem, e a frase (a) restrita à carteira.
- Gestor e administrativo veem tudo. Dois tenants nunca se misturam.

## Telas
A tela atual (`frontend/src/pages/producao/JustosPage.tsx`, abas Visão geral, Análise e Configurar; `components/producao/justos/`) fica. Entra uma aba **Corretoras** em `/producao/justos/corretoras`, e a ficha em `/producao/justos/corretoras/:id`.
- Ranking: filtros de mês/ano (`SeletorReferencia.tsx`), busca, tabela com posição, nome (`NomeCorretora.tsx`), prêmio, quantidade, participação, situação; aviso de mês faltando. Padrão de `pages/producao/ProducaoCorretorasPage.tsx` e `ProducaoComparativoPage.tsx` (selo cresceu/caiu/parou, linha 64).
- Insights no padrão de `JustosVisaoGeral.tsx`; estados com `ProducaoStates.tsx`.
- Ficha: padrão de `ProducaoFichaPage.tsx`, com dois blocos rotulados "Justos — prêmio emitido" e "Bradesco — realizado do grupo"; gráfico mensal com `EChart.tsx`/`Sparkline.tsx`.
- Não vinculadas: reaproveita `ProducaoNaoVinculadosPage.tsx` na parte visual, com CNPJ e a linha "pessoa física".
- Claro, escuro, 360 e 1200 px, teclado, sem rolagem lateral.

## Casos de borda
- Corretora só com parcelas antigas no mês (prêmio e quantidade zero) → só o editor a vê (`corretoras_rotas.py:32`); nunca conta como "produziu".
- Primeiro mês da série (janeiro de 2026) → sem situação.
- Coleta sem detalhe em um mês fechado (`corretoras_falha`) → mês "faltando", sem palpite.
- Mês escolhido sem nenhum dado → estado vazio explicando o motivo.

## Dados pessoais envolvidos
Só totais por CNPJ já cadastrado; não vinculadas mostram o CNPJ como a 051. CPF nunca. Testes só com dados fictícios.

## Critérios de aceite
- **Dado** um mês com detalhe **quando** gestor consulta **então** corretoras + não vinculadas + pessoa física = `total_centavos` do mês, em centavos, e no ano.
- **Dado** `B = 0`, `B` ausente, `A = 0`, `A = B` e mês aberto **então** a situação é nova, indisponível, parou, cresceu e vazia, respectivamente.
- **Dado** participação 1/3 e 2/3 **então** 3333 e 6667 pontos-base; total zero não gera participação.
- **Dado** ano com mês sem detalhe **então** o aviso lista o mês e não há situação nem insight.
- **Dado** um comercial **então** a resposta não tem total, participação, comissão, contagem, não vinculadas nem sinal de corretora alheia (inclusive nos insights); testado com carteira parcial.
- **Dado** um gestor sem editar Metas **então** não há comissão.
- **Dado** a ficha **então** Justos e Bradesco aparecem separados, sem soma.
- Lint, tipos, testes e cobertura dos arquivos novos; 360 e 1200 px, claro e escuro.

## Divisão em duas tarefas
1. **Backend** (`t054b`): `backend/app/justos/corretoras_calculo.py` (novo, funções puras), `corretoras_rotas.py`, `schemas.py`, `backend/tests/` do ranking, da ficha e do comercial; regenerar o OpenAPI usado pelo frontend.
2. **Frontend** (`t054f`, depois da 1): `pages/producao/JustosCorretorasPage.tsx` e `JustosCorretoraFichaPage.tsx` (novos), `components/producao/justos/` (ranking, insights), `ProducaoSubnav.tsx` (aba), `App.tsx` (rotas), testes.

## Decisões adotadas em 23/12/2026 (o dono pode mudar)
1. **Corretora ativa da base:** não anonimizada, com CNPJ de 14 dígitos e sem `fim_parceria_em`, em qualquer etapa.
2. **No ano**, a situação compara o último mês fechado com o anterior, com o rótulo explícito, até haver 2027.
3. **Igual conta como "cresceu"**, como no Bradesco.
4. **Comercial** vê "sem produção" só das próprias corretoras, sem contagem.

## Fora do escopo
Comissão nos insights, produção anterior a 2026, mapa (F6) e metas por corretora.
