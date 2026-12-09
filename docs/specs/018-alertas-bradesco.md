# Spec 018 — Relatórios do portal Bradesco e alertas comerciais

- **Status:** aprovada
- **Issue:** #84
- **Tamanho (/maestro):** crítica — mostra produção de corretoras por comercial (permissões/RLS por carteira), cria tabelas novas com dados de corretoras (migração) e, nas fases seguintes, lê o portal Bradesco (integração externa). A própria issue já pede spec crítica.
- **Autor / data:** orquestrador (executor Claude) — 2026-12-09
- **Depende de:** 007 (produção Bradesco: `importacoes_producao`, `premio_aceito_corretor`, `producao_corretor`), 006 (carteira: `corretores.responsavel_id`), 016 (coleta automática `coletas_bradesco`).

> Convenção: **D-18-n** marca regra decidida pelo usuário em 09/12/2026 (não estava na issue #84). Todas decididas. Tabela no fim.

## Objetivo
Avisar o comercial quando uma corretora da sua carteira dá sinal de perda (queda, parada, renovação baixa, sinistralidade alta), a partir dos relatórios do Portal de Negócios Bradesco, para que ele aja antes de perder a carteira. O gestor vê todos os alertas e ajusta os limiares.

## Relatórios do portal: o que importar e em que ordem
| Ordem | Relatório | Como entra | Alertas que alimenta | Situação |
|---|---|---|---|---|
| 1 (MVP) | **Prêmio Aceito** (Remunerações, XLS) | já importado (007) e coletado todo dia (016) | corretora parada; queda contra o ano anterior (só quando houver o mês do ano anterior com detalhe) | pronto, sem coleta nova |
| 1 (MVP) | **Mapa de Produção** (BI XLSX) | já importado (007/016); acumulado do ano por corretora | queda do acumulado do ano contra o ano anterior (ver regra 6) | pronto |
| 2 | **Resultado Comercial** (Power BI, 18 abas) | robô exporta o xlsx do visual ("Export data → Data with current layout") e o CRM importa pelo mesmo caminho do upload manual (D-18-2) | queda contra o ano anterior (mês fechado, com histórico); sinistralidade alta (S/P) | spec de coleta própria |
| 3 | **Renovação Auto Individual** e **Renovação RE** (Power BI) | idem ordem 2 | renovação baixa; renovação de valor alto | spec de coleta própria |
| depois | Cotação Diária, Conversão RE, Programa Recompensa, Central de Bônus | idem | parou de cotar, cota e não fecha, elegível sem inscrição, perda de bônus | fora do escopo |

- Ordem 2 escolhida como "próximo de maior valor" porque um único painel dá dois alertas (crescimento contra o ano anterior e S/P) e já tem histórico por mês de referência (OUT/2024, OUT/2025, OUT/2026). **D-18-1:** Resultado Comercial é o próximo relatório.
- **D-18-2:** o robô lê o Power BI. O painel permite "Export data → Data with current layout" (xlsx); o "Underlying data" está desligado pelo autor. Então: (a) o robô exporta o xlsx do visual; (b) o CRM importa a planilha pelo mesmo caminho do upload manual. Liga com a #38 (robô do Mapa de Produção).
- Esta spec define as regras dos quatro alertas e o modelo para todos. A coleta das ordens 2 e 3 fica em spec própria; até lá os alertas de renovação e sinistralidade ficam **desligados** (sem fonte), não "zerados".

## Regras de negócio
1. **Geração:** os alertas são calculados por função de banco `alertas_gerar(p_competencia date)` (SECURITY DEFINER, só `crm_owner`/CLI e gestor via rota). Roda: (a) ao final de cada publicação automática ou manual de produção (`importar-producao` e publicação pela tela); (b) por botão do gestor. Idempotente: recalcular a mesma competência atualiza valores dos alertas abertos e não duplica (chave única corretor × tipo × competência).
2. **Base de produção:** só importações `ativo`. Só corretoras vinculadas (`corretor_id` não nulo); linhas sem vínculo não geram alerta. Produto `total` de `premio_aceito_corretor` (ou soma dos produtos, se não houver `total`), salvo regra específica abaixo.
3. **Competência analisada:** o último mês **fechado** com Prêmio Aceito ativo. Mês corrente (ainda em aberto) não gera alerta de queda nem de parada. **D-18-3:** um mês conta como fechado a partir do dia **10** do mês seguinte (o Bradesco ainda lança parcelas atrasadas).
4. **Corretora parada:** corretora ativa na carteira sem produção (prêmio aceito ≤ 0 ou sem linha, D-18-14) nos últimos **N** meses fechados consecutivos, e que teve prêmio > 0 em algum dos **M** meses anteriores a essa janela (corretora que nunca produziu não é "parada"). **D-18-4:** N = **2** meses; M = **12** meses.
5. **Queda contra o mesmo mês do ano anterior (mês fechado):** `variacao = (premio_mes − premio_mes_ano_anterior) / premio_mes_ano_anterior`. Alerta quando `variacao ≤ −X` e `premio_mes_ano_anterior ≥ base mínima` (evita alerta de 100% em corretora que produziu R$ 50). **D-18-5:** X = **20%**; base mínima = **R$ 1.000,00** no mês do ano anterior.
   - Limite de dado: o Prêmio Aceito só tem detalhe a partir de 2026 (issue #84). Pela regra 5 com Prêmio Aceito, o primeiro mês comparável é **jan/2027**. Antes disso, a regra 6 e, quando existir, o Resultado Comercial (ordem 2) cobrem a queda.
6. **Queda do acumulado do ano (MVP, Mapa de Produção):** compara o realizado acumulado do ano (`producao_corretor`, `periodo = 'ano'`, produto `total`) da última importação ativa com o acumulado do ano anterior **até o mesmo mês**. **D-18-6:** a regra 6 fica. O histórico de 2025 por mês só existe no BI de 2025-12 (ano cheio, issue #84), então a regra só gera alerta quando houver o BI do mesmo mês do ano anterior. Os **insights do acumulado do ano serão gerados por IA** em fase futura, com spec própria; o MVP só guarda os dados (`producao_corretor` por importação) para essa fase.
7. **Renovação baixa (fonte: ordem 3):** índice de renovação (IR) da corretora no mês < **60%** (limiar fixo, **D-18-7**), contado sempre **por valor** (financeiro: prêmio renovado ÷ prêmio a renovar), tanto no Auto quanto no RE. Gera alerta **sempre**, sem mínimo de itens a renovar (**D-18-8**).
7a. **Renovação de valor alto (fonte: ordem 3, tipo `renovacao_valor_alto`, D-18-8):** cada renovação (apólice a renovar da corretora) com prêmio ≥ limiar de "valor alto" gera alerta de **urgência alta** em três marcos: **90, 60 e 30 dias** antes do vencimento. Cada marco é um alerta próprio (o marco entra na chave única); o marco seguinte não reabre um alerta descartado do marco anterior, gera outro. Renovação efetivada antes do marco → o alerta aberto vira `resolvido` e os marcos seguintes não são gerados. Limiar de "valor alto" (**D-18-16**, decidida em 09/12): prêmio ≥ **R$ 20.000,00** ou entre os **5% maiores** da carteira do tenant, configurável por tenant.
8. **Sinistralidade alta (fonte: ordem 2):** S/P da corretora (sinistro/prêmio ganho, como o painel mostra) ≥ limiar no período do painel. **D-18-9:** limiar **70%**; prêmio ganho mínimo **R$ 20.000,00** no período; janela conforme o painel entregar (mês de referência ou 12 meses móveis).
9. **Limiares por tenant:** cada tipo de alerta tem uma linha em `alertas_limiares` com `ativo`, `limiar`, `base_minima`, `janela_meses` (os que se aplicam). O tenant novo recebe os padrões abaixo. Só gestor altera; toda alteração vai para a auditoria (spec 012) com valor antes e depois. Alteração não reescreve alertas já gerados (cada alerta guarda o limiar aplicado); vale a partir do próximo cálculo.
   - **Limiares padrão:**

     | tipo | ativo | limiar | base_minima | janela_meses | marcos_dias |
     |---|---|---|---|---|---|
     | `parada` | sim | — | — | 2 (N; M = 12 fixo na regra) | — |
     | `queda_mes_ano_anterior` | sim | 0,20 | 1.000,00 | — | — |
     | `queda_acumulado_ano` | sim (só gera com BI do ano anterior) | 0,20 | 1.000,00 | — | — |
     | `renovacao_baixa_auto` | não (sem fonte) | 0,60 (IR por valor) | — | 1 | — |
     | `renovacao_baixa_re` | não (sem fonte) | 0,60 (IR por valor) | — | 1 | — |
     | `renovacao_valor_alto` | não (sem fonte até a ordem 3) | prêmio ≥ R$ 20.000 ou top 5% (D-18-16) | — | — | {90,60,30} |
     | `sinistralidade_alta` | não (sem fonte) | 0,70 | 20.000,00 | conforme painel | — |
10. **Ciclo de vida do alerta:** `aberto` → `visto` (comercial abriu) → `tratado` (comercial registrou ação) ou `descartado` (com motivo de lista fechada). Se no recálculo a condição deixar de valer, o alerta vai para `resolvido` automaticamente. **D-18-10:** catálogo de motivos de descarte: `sazonal`, `ja_em_tratativa`, `corretora_encerrada`, `dado_errado`, `outro`; o próprio comercial pode descartar (não exige gestor).
11. **Repetição:** uma corretora tem no máximo um alerta aberto por tipo (em `renovacao_valor_alto`, por renovação e marco). Alerta `descartado` não reabre para a mesma competência; competência seguinte com a condição ainda valendo gera alerta novo. **D-18-11:** não há silêncio depois de um descarte. **Virada de competência:** se no recálculo a condição continua valendo e a corretora já tem alerta `aberto` ou `visto` do mesmo tipo, esse alerta é **levado adiante** (atualiza `competencia`, `valor_atual`, `valor_referencia`, `limiar_aplicado` e `atualizado_em`; mantém `situacao`), sem criar outro. Só nasce alerta novo quando não há alerta `aberto`/`visto` do tipo (o anterior foi tratado, descartado ou resolvido).
12. **Aviso ao comercial:** no MVP, só na tela (contador no menu). **D-18-12:** aviso por e-mail/WhatsApp (resumo diário) **será implementado** na fase 2 planejada, com spec própria.
12a. **Urgência:** todo alerta tem `urgencia` (`normal` ou `alta`). `renovacao_valor_alto` é sempre `alta`; os demais tipos são `normal`. A lista ordena por urgência e depois pela data (vencimento mais próximo primeiro).
13. **Corretora sem responsável** ("A distribuir", spec 017c) → alerta existe e só gestão vê.
14. Sem texto livre no alerta. A ação registrada pelo comercial em `tratado` é um código (`ligou`, `visitou`, `enviou_proposta`, `outro`) — catálogo em **D-18-10**.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| alertas_limiares | tenant_id | uuid | não | PK (tenant_id, tipo); FK inquilinos |
| | tipo | tipo_alerta (enum) | não | `parada`, `queda_mes_ano_anterior`, `queda_acumulado_ano`, `renovacao_baixa_auto`, `renovacao_baixa_re`, `renovacao_valor_alto`, `sinistralidade_alta` |
| | ativo | boolean | não | padrão true; false para tipos sem fonte |
| | limiar | numeric(14,4) | sim | fração (0,20 = 20%) ou R$ (valor alto), conforme o tipo |
| | base_minima | numeric(14,2) | sim | R$ |
| | janela_meses | integer | sim | CHECK 1..24 |
| | marcos_dias | integer[] | sim | só `renovacao_valor_alto`; padrão {90,60,30}; CHECK valores 1..365 |
| | atualizado_por / atualizado_em | uuid / timestamptz | sim / não | FK usuarios |
| alertas_comerciais | id | uuid | não | PK |
| | tenant_id | uuid | não | FK inquilinos; RLS |
| | corretor_id | uuid | não | FK (tenant_id, corretor_id) corretores |
| | tipo | tipo_alerta | não | |
| | competencia | date | não | 1º dia do mês; CHECK mês cheio (em `renovacao_valor_alto`, mês do vencimento) |
| | urgencia | urgencia_alerta (enum) | não | `normal`, `alta`; padrão `normal` |
| | referencia_renovacao | text | sim | só `renovacao_valor_alto`: chave da renovação no relatório (nº da apólice mascarado ou hash), nunca dado de segurado |
| | vencimento | date | sim | só `renovacao_valor_alto` |
| | marco_dias | integer | sim | só `renovacao_valor_alto`: 90, 60 ou 30 |
| | valor_atual | numeric(14,4) | sim | prêmio do mês, IR ou S/P |
| | valor_referencia | numeric(14,4) | sim | ano anterior, média ou limiar |
| | limiar_aplicado | jsonb | não | cópia da linha de `alertas_limiares` usada |
| | fonte_importacao_id | uuid | sim | FK importacoes_producao (rastreio) |
| | situacao | situacao_alerta (enum) | não | `aberto`, `visto`, `tratado`, `descartado`, `resolvido` |
| | motivo | text | sim | só em `descartado`: código do catálogo de descarte D-18-10 (`sazonal`, `ja_em_tratativa`, `corretora_encerrada`, `dado_errado`, `outro`); CHECK na lista; CHECK `motivo IS NOT NULL` ⇔ `situacao = 'descartado'` |
| | acao | text | sim | só em `tratado`: código da ação (`ligou`, `visitou`, `enviou_proposta`, `outro`); CHECK na lista; CHECK `acao IS NOT NULL` ⇔ `situacao = 'tratado'` |
| | gerado_em / atualizado_em | timestamptz | não | |
| | atualizado_por | uuid | sim | FK usuarios; nulo = rotina |
| | | | | UNIQUE NULLS NOT DISTINCT (tenant_id, corretor_id, tipo, competencia, referencia_renovacao, marco_dias); índice (tenant_id, situacao, urgencia, competencia) |
| indicadores_corretor (fase 2) | tenant_id, corretor_id, fonte, competencia, indicador, valor, importacao_id | — | — | IR e S/P vindos dos painéis; criada na spec de coleta das ordens 2/3, não nesta migração |

- **RLS (FORCE, mesmo padrão das 0003/0004):**
  - `alertas_comerciais`: gestor e administrativo leem tudo do tenant; comercial lê e atualiza só linhas cujo corretor tem `responsavel_id = app_current_usuario()` (reusa a política de corretores, como `DA_CARTEIRA` na 0008). Corretor externo (portal, spec 010): sem acesso. INSERT/DELETE só por `alertas_gerar` (SECURITY DEFINER, política extra TO crm_owner). UPDATE do crm_app só nas colunas `situacao`, `motivo`, `atualizado_por`, `atualizado_em` (grant por coluna), via função `alerta_atualizar` que valida a transição.
  - `alertas_limiares`: SELECT para gestor, administrativo, comercial; UPDATE só gestor (via função auditada).
- **D-18-13:** o administrativo vê os alertas, só leitura.
- Migração **(próximo número livre na main; 0031–0033 já usados)**: cria enums, as duas tabelas, políticas, funções e semeia os limiares padrão por tenant existente; reversível (drop de funções, tabelas e enums; enums `tipo_alerta`, `situacao_alerta`, `urgencia_alerta`). Teste de isolamento obrigatório (outro tenant e outro comercial não veem).

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| GET | /api/alertas | gestor, administrativo, comercial (RLS) | query: `situacao`, `tipo`, `urgencia`, `competencia`, `responsavel_id` (só gestão), paginação | `{itens: AlertaComercial[], total}` | 422 filtro inválido |
| GET | /api/alertas/resumo | idem | — | contagem de abertos por tipo e de urgência alta (para o menu) | — |
| PATCH | /api/alertas/{id} | comercial dono da carteira, gestor | `{situacao: visto\|tratado\|descartado, acao?, motivo?}`: `acao` obrigatória só com `tratado`, `motivo` obrigatório só com `descartado` | AlertaComercial | 404 fora da carteira (RLS, não 403); 409 transição inválida; 422 `acao`/`motivo` ausente, fora do catálogo ou enviado com a situação errada |
| GET | /api/alertas/limiares | gestor, administrativo, comercial | — | `AlertaLimiar[]` | — |
| PUT | /api/alertas/limiares/{tipo} | gestor | `{ativo, limiar?, base_minima?, janela_meses?, marcos_dias?}` | AlertaLimiar | 422 fora da faixa; 409 ativar tipo sem fonte |
| POST | /api/alertas/recalcular | gestor | `{competencia?}` | `{gerados, atualizados, resolvidos}` | 409 cálculo já rodando |

- `AlertaComercial`: `id, corretor {id, nome}, responsavel {id, nome}, tipo, urgencia, competencia, vencimento, marco_dias, valor_atual, valor_referencia, variacao, limiar_aplicado, situacao, motivo, gerado_em`. **Nunca** CPF/CNPJ da corretora nem dados de segurado.
- CLI de operador: `python -m app.cli alertas-gerar --tenant T [--competencia AAAA-MM]`, chamado pelo `deploy/local/bradesco.sh` depois de publicar.

## Telas
- **Alertas** (menu, comercial e gestão): lista por competência com filtros (tipo, situação; gestão também por comercial). Urgência alta primeiro, com selo "Urgente" e dias até o vencimento. Cada linha: corretora, tipo, valor atual × referência, variação, há quanto tempo aberto, ações "Marcar como tratado" (com código de ação) e "Descartar" (com motivo). Abrir a linha marca `visto` e leva à ficha da corretora (produção). Estados: vazio ("Nenhum alerta na sua carteira"), carregando, erro.
- **Comercial vê só a própria carteira** (RLS; a UI não esconde por conta própria). Filtro por comercial só aparece para gestão.
- **Contador no menu:** abertos da carteira do usuário; destaque quando houver urgência alta.
- **Configurações → Limiares de alerta** (gestor edita, demais só leem): um card por tipo com ativo, limiar, base mínima e janela; tipos sem fonte aparecem desligados com o texto "Aguardando relatório do Bradesco".
- **Card na Importar (016):** depois da coleta, "N alertas gerados/resolvidos".

## Casos de borda
- Mês do ano anterior sem detalhe no Prêmio Aceito (todo 2025) → regra 5 não gera alerta; não trata ausência como zero.
- Prêmio negativo (estornos/cancelamentos) no mês → entra na soma; prêmio do mês ≤ 0 conta como "sem produção" para a regra 4 (**D-18-14**).
- Renovação de valor alto já a menos de 90 dias do vencimento na primeira coleta → gera só o marco vigente (o mais próximo já atingido), não os anteriores.
- Vencimento da renovação alterado pelo Bradesco → recalcula os marcos; alertas abertos de marcos que deixaram de valer vão para `resolvido`.
- Corretora vinculada depois (vínculo manual na revisão, 007) → próximo recálculo considera o histórico já vinculado.
- Corretora inativada ou removida da carteira → alertas abertos dela vão para `resolvido` no recálculo.
- Troca de responsável → o alerta passa a ser visto pelo novo comercial (segue a RLS do corretor); o antigo deixa de ver.
- Importação substituída (Bradesco reprocessou o mês) → recálculo da competência ajusta `valor_atual` e pode resolver o alerta.
- Duas publicações seguidas → `alertas_gerar` com trava (advisory lock por tenant); a segunda espera ou sai com 409 pela rota.
- Limiar alterado no meio do mês → alertas já gerados mantêm `limiar_aplicado`; próximos usam o novo.
- Tipo de alerta sem fonte ativado pelo gestor → 409.
- Base mínima não atingida → sem alerta (não é "queda de 100%").

## Permissões
- Ler alertas: gestor e administrativo (todos, D-18-13), comercial (só carteira própria). Atualizar situação: comercial dono e gestor. Limiares: gestor altera; internos leem. Recalcular: gestor e CLI. Corretor externo e público: nada.
- Tudo por RLS no banco; a API não filtra por conta própria.

## Dados pessoais envolvidos
- Corretora PF: nome (titular) e produção. Alertas guardam só `corretor_id` e valores agregados; nome vem por join sob RLS. Nenhum CPF/CNPJ, segurado ou apólice em alerta, resposta, log ou resumo.
- Logs e auditoria: ids, tipo e contagens; nunca nome nem documento.
- Retenção: alertas `resolvido`/`descartado`/`tratado` são apagados após **24 meses** (**D-18-15**); a base de produção segue a retenção da 007.
- Finalidade: gestão comercial da carteira da assessoria (legítimo interesse). Testes e fixtures só com corretoras fictícias.

## Fonte de dados
- MVP: `premio_aceito_corretor` e `producao_corretor` já importados (007/016), sem coleta nova.
- Ordens 2 e 3: Power BI do portal (Resultado Comercial, Renovação Auto/RE); o robô exporta o xlsx do visual e o CRM importa pelo caminho do upload manual (D-18-2, ligado à #38); detalhes em spec própria. Fixtures anonimizadas em `backend/tests/fixtures/`.

## Critérios de aceite
- **Dado** uma corretora da carteira do comercial A sem prêmio aceito nos 2 últimos meses fechados e com produção nos 12 anteriores **quando** a coleta publica o Prêmio Aceito **então** surge um alerta `parada` aberto para A, e o comercial B não o vê.
- **Dado** uma corretora que nunca produziu **quando** o cálculo roda **então** não há alerta `parada`.
- **Dado** prêmio de R$ 8.000 em mar/2027 contra R$ 10.000 em mar/2026 com limiar 20% e base R$ 1.000 **quando** o cálculo roda **então** há alerta `queda_mes_ano_anterior` com variação −20% e urgência `normal`.
- **Dado** prêmio de R$ 400 em mar/2026 (abaixo da base R$ 1.000) e zero em mar/2027 **quando** o cálculo roda **então** não há alerta de queda (pode haver `parada`).
- **Dado** hoje 09/04/2027 **quando** o cálculo roda **então** a competência analisada é fev/2027; em 10/04/2027 passa a ser mar/2027.
- **Dado** corretora com prêmio −R$ 200 (estorno) e R$ 0 nos 2 últimos meses fechados e produção nos 12 anteriores **quando** o cálculo roda **então** há alerta `parada`.
- **Dado** renovação de valor alto (fixture acima do limiar de teste) vencendo em 100 dias **quando** o cálculo roda nos dias 90, 60 e 30 antes do vencimento **então** surge, em cada marco, um alerta `renovacao_valor_alto` com urgência `alta` e `marco_dias` 90, 60 e 30; antes do dia 90 não há alerta; rodar de novo no mesmo marco não duplica (teste automatizado com data simulada).
- **Dado** um alerta do marco 90 descartado **quando** chega o marco 60 **então** surge alerta novo do marco 60.
- **Dado** a renovação efetivada antes do marco 30 **quando** o cálculo roda **então** o alerta aberto vira `resolvido` e o marco 30 não é gerado.
- **Dado** IR por valor de 55% no Auto, com só 2 itens a renovar **quando** o cálculo roda **então** há alerta `renovacao_baixa_auto` (sem mínimo de itens); com IR 60% não há.
- **Dado** alertas de urgência alta e normal **quando** o comercial lista **então** os de urgência alta vêm primeiro.
- **Dado** um usuário administrativo **quando** lista alertas **então** vê todos do tenant; **quando** faz PATCH **então** 403.
- **Dado** prêmio no mês do ano anterior abaixo da base mínima **quando** o cálculo roda **então** não há alerta de queda.
- **Dado** competência de 2026 (ano anterior sem detalhe) **quando** o cálculo roda **então** nenhum alerta de queda pela regra 5.
- **Dado** o mesmo cálculo rodado duas vezes **quando** termina **então** não há alerta duplicado e os contadores batem.
- **Dado** um alerta aberto **quando** a produção volta acima do limiar no recálculo **então** ele vira `resolvido`.
- **Dado** um comercial **quando** descarta um alerta com motivo fora do catálogo **então** 422; com motivo válido **então** fica `descartado` e não reabre na mesma competência.
- **Dado** um comercial **quando** faz PATCH num alerta de outra carteira **então** 404.
- **Dado** um gestor **quando** altera o limiar de queda para 30% **então** a auditoria registra antes/depois e só o próximo cálculo usa 30%.
- **Dado** um comercial **quando** tenta alterar limiar **então** 403.
- **Dado** o tipo `sinistralidade_alta` sem fonte **quando** o gestor tenta ativar **então** 409 e a tela mostra "Aguardando relatório do Bradesco".
- **Dado** dois tenants **quando** cada um lista alertas **então** nenhum vê o do outro (teste de RLS).
- **Dado** qualquer resposta ou log de alertas **quando** inspecionado no teste **então** não contém CPF/CNPJ nem nome de segurado.

## Fora do escopo
- Coleta dos painéis Power BI (Resultado Comercial, Renovação, Cotação Diária) — spec própria por relatório.
- Alertas "parou de cotar", "cota e não fecha", "elegível ao Recompensa sem inscrição", "perda de bônus".
- Envio por e-mail/WhatsApp: fase 2 planejada, será implementado em spec própria (D-18-12).
- Insights do acumulado do ano gerados por IA: fase futura com spec própria (D-18-6); o MVP só guarda os dados.
- Remunerações (financeiro da assessoria) e Grade de corretores (conferência de cadastro, #76/#45).
- Mostrar alertas no portal do corretor (spec 010).

## Decisões
| ID | Tema | Decisão (09/12/2026) | Status |
|---|---|---|---|
| D-18-1 | Próximo relatório | Resultado Comercial | resolvida |
| D-18-2 | Captura do Power BI | robô exporta o xlsx do visual ("Data with current layout"); CRM importa pelo caminho do upload manual; liga com #38 | resolvida |
| D-18-3 | Mês fechado | a partir do dia 10 do mês seguinte | resolvida |
| D-18-4 | Corretora parada | N = 2 meses sem produção; produziu em algum dos M = 12 anteriores | resolvida |
| D-18-5 | Queda contra ano anterior | 20% ou mais; base mínima R$ 1.000 no mês do ano anterior | resolvida |
| D-18-6 | Acumulado do ano | regra 6 mantida; insights por IA em fase futura (spec própria); MVP só guarda os dados | resolvida |
| D-18-7 | Renovação baixa | 60% fixo, sempre por valor (financeiro), Auto e RE | resolvida |
| D-18-8 | Mínimo de itens / valor alto | renovação baixa sempre alerta, sem mínimo; novo tipo `renovacao_valor_alto`, urgência alta, marcos 90/60/30 dias | resolvida |
| D-18-9 | Sinistralidade alta | 70% ou mais; base R$ 20.000; janela conforme o painel | resolvida |
| D-18-10 | Catálogos e descarte | catálogos de descarte e de ação como propostos; o comercial pode descartar | resolvida |
| D-18-11 | Silenciar após descarte | não silenciar | resolvida |
| D-18-12 | Aviso por e-mail/WhatsApp | fase 2 planejada; será implementado | resolvida |
| D-18-13 | Administrativo | vê os alertas, só leitura | resolvida |
| D-18-14 | Prêmio ≤ 0 | conta como "parada" | resolvida |
| D-18-15 | Retenção | 24 meses | resolvida |
| D-18-16 | Limiar de "valor alto" | prêmio ≥ R$ 20.000 ou top 5% da carteira, configurável por tenant | resolvida |

## Notas da implementação do backend (t180)

- As mutações passam por funções auditadas com validação de papel, carteira e transição. O papel `crm_app` recebe leitura com RLS e execução das funções públicas. A escrita direta fica restrita ao dono para que um grant por coluna não contorne o ciclo de vida.
- A publicação manual e a automática disparam o cálculo por trigger dentro da transação, sem alterar scripts de coleta. Os critérios de geração dos alertas de renovação e sinistralidade ficam para a fase dos respectivos relatórios. O MVP valida a ordenação de alta urgência com alertas sintéticos.
