# Spec 018 — Relatórios do portal Bradesco e alertas comerciais

- **Status:** rascunho
- **Issue:** #84
- **Tamanho (/maestro):** crítica — mostra produção de corretoras por comercial (permissões/RLS por carteira), cria tabelas novas com dados de corretoras (migração) e, nas fases seguintes, lê o portal Bradesco (integração externa). A própria issue já pede spec crítica.
- **Autor / data:** orquestrador (executor Claude) — 2026-12-09
- **Depende de:** 007 (produção Bradesco: `importacoes_producao`, `premio_aceito_corretor`, `producao_corretor`), 006 (carteira: `corretores.responsavel_id`), 016 (coleta automática `coletas_bradesco`).

> Convenção: **Decisão do usuário (D-18-n)** marca número ou regra de negócio que não está na issue #84. O valor indicado é só proposta; nada disso vale como regra até o usuário confirmar. Lista consolidada no fim.

## Objetivo
Avisar o comercial quando uma corretora da sua carteira dá sinal de perda (queda, parada, renovação baixa, sinistralidade alta), a partir dos relatórios do Portal de Negócios Bradesco, para que ele aja antes de perder a carteira. O gestor vê todos os alertas e ajusta os limiares.

## Relatórios do portal: o que importar e em que ordem
| Ordem | Relatório | Como entra | Alertas que alimenta | Situação |
|---|---|---|---|---|
| 1 (MVP) | **Prêmio Aceito** (Remunerações, XLS) | já importado (007) e coletado todo dia (016) | corretora parada; queda contra o ano anterior (só quando houver o mês do ano anterior com detalhe) | pronto, sem coleta nova |
| 1 (MVP) | **Mapa de Produção** (BI XLSX) | já importado (007/016); acumulado do ano por corretora | queda do acumulado do ano contra o ano anterior (ver regra 6) | pronto |
| 2 | **Resultado Comercial** (Power BI, 18 abas) | leitura da página pelo coletor 016 **ou** export periódico pedido ao gerente Bradesco | queda contra o ano anterior (mês fechado, com histórico); sinistralidade alta (S/P) | spec de coleta própria |
| 3 | **Renovação Auto Individual** e **Renovação RE** (Power BI) | idem ordem 2 | renovação baixa | spec de coleta própria |
| depois | Cotação Diária, Conversão RE, Programa Recompensa, Central de Bônus | idem | parou de cotar, cota e não fecha, elegível sem inscrição, perda de bônus | fora do escopo |

- Ordem 2 escolhida como "próximo de maior valor" porque um único painel dá dois alertas (crescimento contra o ano anterior e S/P) e já tem histórico por mês de referência (OUT/2024, OUT/2025, OUT/2026). **Decisão do usuário (D-18-1):** confirmar Resultado Comercial como o próximo (alternativa: Renovação Auto).
- Power BI não exporta dados; leitura de página é frágil (issue #84). **Decisão do usuário (D-18-2):** tentar primeiro a leitura pelo coletor ou primeiro pedir export XLSX/API ao gerente Bradesco.
- Esta spec define as regras dos quatro alertas e o modelo para todos. A coleta das ordens 2 e 3 fica em spec própria; até lá os alertas de renovação e sinistralidade ficam **desligados** (sem fonte), não "zerados".

## Regras de negócio
1. **Geração:** os alertas são calculados por função de banco `alertas_gerar(p_competencia date)` (SECURITY DEFINER, só `crm_owner`/CLI e gestor via rota). Roda: (a) ao final de cada publicação automática ou manual de produção (`importar-producao` e publicação pela tela); (b) por botão do gestor. Idempotente: recalcular a mesma competência atualiza valores dos alertas abertos e não duplica (chave única corretor × tipo × competência).
2. **Base de produção:** só importações `ativo`. Só corretoras vinculadas (`corretor_id` não nulo); linhas sem vínculo não geram alerta. Produto `total` de `premio_aceito_corretor` (ou soma dos produtos, se não houver `total`), salvo regra específica abaixo.
3. **Competência analisada:** o último mês **fechado** com Prêmio Aceito ativo. Mês corrente (ainda em aberto) não gera alerta de queda nem de parada. **Decisão do usuário (D-18-3):** "fechado" = mês anterior ao corrente a partir do dia 1? Ou só após o dia N do mês seguinte (o Bradesco ainda lança parcelas atrasadas)? Proposta: a partir do dia **10** do mês seguinte.
4. **Corretora parada:** corretora ativa na carteira com prêmio aceito = 0 (sem linha) nos últimos **N** meses fechados consecutivos, e que teve prêmio > 0 em algum dos **M** meses anteriores a essa janela (corretora que nunca produziu não é "parada"). **Decisão do usuário (D-18-4):** N padrão **2** meses; M padrão **12** meses.
5. **Queda contra o mesmo mês do ano anterior (mês fechado):** `variacao = (premio_mes − premio_mes_ano_anterior) / premio_mes_ano_anterior`. Alerta quando `variacao ≤ −X` e `premio_mes_ano_anterior ≥ base mínima` (evita alerta de 100% em corretora que produziu R$ 50). **Decisão do usuário (D-18-5):** X padrão **30%**; base mínima padrão **R$ 5.000,00** no mês do ano anterior.
   - Limite de dado: o Prêmio Aceito só tem detalhe a partir de 2026 (issue #84). Pela regra 5 com Prêmio Aceito, o primeiro mês comparável é **jan/2027**. Antes disso, a regra 6 e, quando existir, o Resultado Comercial (ordem 2) cobrem a queda.
6. **Queda do acumulado do ano (MVP, Mapa de Produção):** compara o realizado acumulado do ano (`producao_corretor`, `periodo = 'ano'`, produto `total`) da última importação ativa com o acumulado do ano anterior **até o mesmo mês**. **Decisão do usuário (D-18-6):** o histórico de 2025 por mês só existe no BI de 2025-12 (ano cheio, issue #84); sem o acumulado 2025 mês a mês, esta regra só compara ano cheio contra ano cheio em dezembro. Proposta: ativar a regra 6 só quando houver o BI do mesmo mês do ano anterior; até lá, não gera alerta (fica fora do MVP na prática) — confirmar ou descartar a regra 6.
7. **Renovação baixa (fonte: ordem 3):** índice de renovação (IR) da corretora no mês < limiar, separado em Auto (itens) e RE (financeiro) — **Decisão do usuário (D-18-7):** limiar absoluto (proposta **60%**) ou relativo à média da assessoria no mês (a issue diz "IR abaixo da média"; proposta: abaixo da média em **15 pontos percentuais**); e qual IR usar no Auto (itens ou financeiro). Mínimo de **10** itens a renovar no mês para gerar alerta (**D-18-8**).
8. **Sinistralidade alta (fonte: ordem 2):** S/P da corretora (sinistro/prêmio ganho, como o painel mostra) ≥ limiar no período do painel. **Decisão do usuário (D-18-9):** limiar padrão **70%**; prêmio ganho mínimo **R$ 20.000,00** no período; janela (mês de referência ou 12 meses móveis, conforme o painel entregar).
9. **Limiares por tenant:** cada tipo de alerta tem uma linha em `alertas_limiares` com `ativo`, `limiar`, `base_minima`, `janela_meses` (os que se aplicam). O tenant novo recebe os padrões propostos acima. Só gestor altera; toda alteração vai para a auditoria (spec 012) com valor antes e depois. Alteração não reescreve alertas já gerados (cada alerta guarda o limiar aplicado); vale a partir do próximo cálculo.
10. **Ciclo de vida do alerta:** `aberto` → `visto` (comercial abriu) → `tratado` (comercial registrou ação) ou `descartado` (com motivo de lista fechada). Se no recálculo a condição deixar de valer, o alerta vai para `resolvido` automaticamente. **Decisão do usuário (D-18-10):** catálogo de motivos de descarte (proposta: `sazonal`, `ja_em_tratativa`, `corretora_encerrada`, `dado_errado`, `outro`) e se descarte exige gestor ou o próprio comercial basta (proposta: o comercial basta).
11. **Repetição:** uma corretora tem no máximo um alerta aberto por tipo. Alerta `descartado` não reabre para a mesma competência; competência seguinte com a condição ainda valendo gera alerta novo. **Decisão do usuário (D-18-11):** silenciar por **N** meses após descarte (proposta: não silenciar).
12. **Aviso ao comercial:** no MVP, só na tela (contador no menu). **Decisão do usuário (D-18-12):** e-mail/WhatsApp diário com resumo fica para depois?
13. **Corretora sem responsável** ("A distribuir", spec 017c) → alerta existe e só gestão vê.
14. Sem texto livre no alerta. A ação registrada pelo comercial em `tratado` é um código (`ligou`, `visitou`, `enviou_proposta`, `outro`) — catálogo em **D-18-10**.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| alertas_limiares | tenant_id | uuid | não | PK (tenant_id, tipo); FK inquilinos |
| | tipo | tipo_alerta (enum) | não | `parada`, `queda_mes_ano_anterior`, `queda_acumulado_ano`, `renovacao_baixa_auto`, `renovacao_baixa_re`, `sinistralidade_alta` |
| | ativo | boolean | não | padrão true; false para tipos sem fonte |
| | limiar | numeric(9,4) | sim | fração (0,30 = 30%) ou pontos, conforme o tipo |
| | base_minima | numeric(14,2) | sim | R$ ou itens, conforme o tipo |
| | janela_meses | integer | sim | CHECK 1..24 |
| | atualizado_por / atualizado_em | uuid / timestamptz | sim / não | FK usuarios |
| alertas_comerciais | id | uuid | não | PK |
| | tenant_id | uuid | não | FK inquilinos; RLS |
| | corretor_id | uuid | não | FK (tenant_id, corretor_id) corretores |
| | tipo | tipo_alerta | não | |
| | competencia | date | não | 1º dia do mês; CHECK mês cheio |
| | valor_atual | numeric(14,4) | sim | prêmio do mês, IR ou S/P |
| | valor_referencia | numeric(14,4) | sim | ano anterior, média ou limiar |
| | limiar_aplicado | jsonb | não | cópia da linha de `alertas_limiares` usada |
| | fonte_importacao_id | uuid | sim | FK importacoes_producao (rastreio) |
| | situacao | situacao_alerta (enum) | não | `aberto`, `visto`, `tratado`, `descartado`, `resolvido` |
| | motivo | text | sim | código do catálogo D-18-10; CHECK na lista |
| | gerado_em / atualizado_em | timestamptz | não | |
| | atualizado_por | uuid | sim | FK usuarios; nulo = rotina |
| | | | | UNIQUE (tenant_id, corretor_id, tipo, competencia); índice (tenant_id, situacao, competencia) |
| indicadores_corretor (fase 2) | tenant_id, corretor_id, fonte, competencia, indicador, valor, importacao_id | — | — | IR e S/P vindos dos painéis; criada na spec de coleta das ordens 2/3, não nesta migração |

- **RLS (FORCE, mesmo padrão das 0003/0004):**
  - `alertas_comerciais`: gestor e administrativo leem tudo do tenant; comercial lê e atualiza só linhas cujo corretor tem `responsavel_id = app_current_usuario()` (reusa a política de corretores, como `DA_CARTEIRA` na 0008). Corretor externo (portal, spec 010): sem acesso. INSERT/DELETE só por `alertas_gerar` (SECURITY DEFINER, política extra TO crm_owner). UPDATE do crm_app só nas colunas `situacao`, `motivo`, `atualizado_por`, `atualizado_em` (grant por coluna), via função `alerta_atualizar` que valida a transição.
  - `alertas_limiares`: SELECT para gestor, administrativo, comercial; UPDATE só gestor (via função auditada).
- **Decisão do usuário (D-18-13):** administrativo vê alertas? Proposta: sim, só leitura.
- Migração **0031**: cria enums, as duas tabelas, políticas, funções e semeia os limiares padrão por tenant existente; reversível (drop de funções, tabelas e enums). Teste de isolamento obrigatório (outro tenant e outro comercial não veem).

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| GET | /api/alertas | gestor, administrativo, comercial (RLS) | query: `situacao`, `tipo`, `competencia`, `responsavel_id` (só gestão), paginação | `{itens: AlertaComercial[], total}` | 422 filtro inválido |
| GET | /api/alertas/resumo | idem | — | contagem de abertos por tipo (para o menu) | — |
| PATCH | /api/alertas/{id} | comercial dono da carteira, gestor | `{situacao: visto\|tratado\|descartado, motivo?}` | AlertaComercial | 404 fora da carteira (RLS, não 403); 409 transição inválida; 422 motivo fora do catálogo |
| GET | /api/alertas/limiares | gestor, administrativo, comercial | — | `AlertaLimiar[]` | — |
| PUT | /api/alertas/limiares/{tipo} | gestor | `{ativo, limiar?, base_minima?, janela_meses?}` | AlertaLimiar | 422 fora da faixa; 409 ativar tipo sem fonte |
| POST | /api/alertas/recalcular | gestor | `{competencia?}` | `{gerados, atualizados, resolvidos}` | 409 cálculo já rodando |

- `AlertaComercial`: `id, corretor {id, nome}, responsavel {id, nome}, tipo, competencia, valor_atual, valor_referencia, variacao, limiar_aplicado, situacao, motivo, gerado_em`. **Nunca** CPF/CNPJ da corretora nem dados de segurado.
- CLI de operador: `python -m app.cli alertas-gerar --tenant T [--competencia AAAA-MM]`, chamado pelo `deploy/local/bradesco.sh` depois de publicar.

## Telas
- **Alertas** (menu, comercial e gestão): lista por competência com filtros (tipo, situação; gestão também por comercial). Cada linha: corretora, tipo, valor atual × referência, variação, há quanto tempo aberto, ações "Marcar como tratado" (com código de ação) e "Descartar" (com motivo). Abrir a linha marca `visto` e leva à ficha da corretora (produção). Estados: vazio ("Nenhum alerta na sua carteira"), carregando, erro.
- **Comercial vê só a própria carteira** (RLS; a UI não esconde por conta própria). Filtro por comercial só aparece para gestão.
- **Contador no menu:** abertos da carteira do usuário.
- **Configurações → Limiares de alerta** (gestor edita, demais só leem): um card por tipo com ativo, limiar, base mínima e janela; tipos sem fonte aparecem desligados com o texto "Aguardando relatório do Bradesco".
- **Card na Importar (016):** depois da coleta, "N alertas gerados/resolvidos".

## Casos de borda
- Mês do ano anterior sem detalhe no Prêmio Aceito (todo 2025) → regra 5 não gera alerta; não trata ausência como zero.
- Prêmio negativo (estornos/cancelamentos) no mês → entra na soma; prêmio do mês ≤ 0 conta como "sem produção" para a regra 4. **Decisão do usuário (D-18-14):** confirmar.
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
- Retenção: alertas `resolvido`/`descartado`/`tratado` são apagados após **24 meses** (**Decisão do usuário D-18-15**); a base de produção segue a retenção da 007.
- Finalidade: gestão comercial da carteira da assessoria (legítimo interesse). Testes e fixtures só com corretoras fictícias.

## Fonte de dados
- MVP: `premio_aceito_corretor` e `producao_corretor` já importados (007/016), sem coleta nova.
- Ordens 2 e 3: Power BI do portal (Resultado Comercial, Renovação Auto/RE); forma de captura em spec própria (D-18-2). Fixtures anonimizadas em `backend/tests/fixtures/`.

## Critérios de aceite
- **Dado** uma corretora da carteira do comercial A sem prêmio aceito nos 2 últimos meses fechados e com produção nos 12 anteriores **quando** a coleta publica o Prêmio Aceito **então** surge um alerta `parada` aberto para A, e o comercial B não o vê.
- **Dado** uma corretora que nunca produziu **quando** o cálculo roda **então** não há alerta `parada`.
- **Dado** prêmio de R$ 6.000 em mar/2027 contra R$ 10.000 em mar/2026 com limiar 30% e base R$ 5.000 **quando** o cálculo roda **então** há alerta `queda_mes_ano_anterior` com variação −40%.
- **Dado** prêmio no mês do ano anterior abaixo da base mínima **quando** o cálculo roda **então** não há alerta de queda.
- **Dado** competência de 2026 (ano anterior sem detalhe) **quando** o cálculo roda **então** nenhum alerta de queda pela regra 5.
- **Dado** o mesmo cálculo rodado duas vezes **quando** termina **então** não há alerta duplicado e os contadores batem.
- **Dado** um alerta aberto **quando** a produção volta acima do limiar no recálculo **então** ele vira `resolvido`.
- **Dado** um comercial **quando** descarta um alerta com motivo fora do catálogo **então** 422; com motivo válido **então** fica `descartado` e não reabre na mesma competência.
- **Dado** um comercial **quando** faz PATCH num alerta de outra carteira **então** 404.
- **Dado** um gestor **quando** altera o limiar de queda para 40% **então** a auditoria registra antes/depois e só o próximo cálculo usa 40%.
- **Dado** um comercial **quando** tenta alterar limiar **então** 403.
- **Dado** o tipo `sinistralidade_alta` sem fonte **quando** o gestor tenta ativar **então** 409 e a tela mostra "Aguardando relatório do Bradesco".
- **Dado** dois tenants **quando** cada um lista alertas **então** nenhum vê o do outro (teste de RLS).
- **Dado** qualquer resposta ou log de alertas **quando** inspecionado no teste **então** não contém CPF/CNPJ nem nome de segurado.

## Fora do escopo
- Coleta dos painéis Power BI (Resultado Comercial, Renovação, Cotação Diária) — spec própria por relatório.
- Alertas "parou de cotar", "cota e não fecha", "elegível ao Recompensa sem inscrição", "perda de bônus".
- Envio por e-mail/WhatsApp (D-18-12).
- Remunerações (financeiro da assessoria) e Grade de corretores (conferência de cadastro, #76/#45).
- Mostrar alertas no portal do corretor (spec 010).

## Decisões pendentes do usuário
D-18-1 próximo relatório (Resultado Comercial?) · D-18-2 leitura do Power BI ou export pelo gerente · D-18-3 quando o mês conta como fechado (dia 10?) · D-18-4 parada: N=2, M=12 meses · D-18-5 queda: 30% e base R$ 5.000 · D-18-6 manter ou descartar a regra do acumulado do ano · D-18-7 renovação: limiar absoluto 60% ou média −15 p.p.; IR de itens ou financeiro · D-18-8 mínimo de 10 itens a renovar · D-18-9 S/P: 70%, base R$ 20.000, janela · D-18-10 catálogos de motivo de descarte e de ação; quem pode descartar · D-18-11 silenciar após descarte · D-18-12 aviso por e-mail/WhatsApp · D-18-13 administrativo vê alertas · D-18-14 prêmio ≤ 0 conta como parada · D-18-15 retenção de 24 meses.
