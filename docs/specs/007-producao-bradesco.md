# Spec 007 — Produção Bradesco e carga de arquivos

- **Status:** rascunho
- **Issue:** #31 (produção e dashboard) e #34 (carga dos arquivos)
- **Tamanho (/maestro):** crítica (dados pessoais do segurado, RLS por carteira, migração, fontes externas)
- **Autor / data:** Claude (executor) — 2026-11-30
- **Base:** requisitos do Enzo (30/11) e `docs/specs/007-producao-bradesco/levantamento-prototipo.md` (levantamento do protótipo; leia antes das regras de parsing).

## Objetivo
Dar ao gestor e a cada comercial a produção Bradesco das corretoras da sua carteira (realizado, objetivo, crescimento e prêmio aceito) em um dashboard interativo, alimentado por importação de arquivos hoje e por API depois, sem que schema e telas dependam da origem.

## Regras de negócio
1. **Fontes plugáveis.** Cada fonte é um adapter `detectar(nome, bytes) -> bool` + `ler(bytes) -> LoteNormalizado` em `backend/app/producao/fontes/`. Fontes do MVP, em ordem de confiança:
   1. `mapa_pdf` — PDF "Mapa de Produção Comercial – Visão Assessoria" (**oficial**). Porta `pdf_mapa_para_bi.py` (pypdf modo layout, régua de 12 colunas pela posição final do número), endurecido: preserva `objM`/`objA`, aceita razão social com dígitos (nome = texto até a 1ª coluna da régua, não até o 1º número), produto fora de `{Auto, Residencial, Demais RE}` gera erro de leitura em vez de virar corretor.
   2. `bi_xlsx` — export Power BI (aba `Export`), leitura posicional, *forward-fill* de A/B; só complementa: nunca sobrescreve um snapshot `mapa_pdf` da mesma referência.
   3. `premio_aceito_xls` — `PremioAceito_AAAA-MM.xls` (BIFF8, `xlrd`), parcela × ramo, com segurado.
   4. (depois) `api_bradesco` — adapter de leitura se o spike #37 aprovar; entra sem migração nova.
2. **`LoteNormalizado`** é o único contrato entre fonte e banco: `referencia` (data), `grupo[]`, `producao[]`, `parcelas[]`, `avisos[]`. O dashboard só lê as tabelas abaixo.
3. **Snapshot por data de referência.** Mapa/BI: referência = "Atualizado até" (BI sem data → informada na importação). Prêmio aceito: referência = 1º dia da competência (do nome do arquivo ou escolhida). Um snapshot é a carga inteira de uma fonte para uma referência.
4. **Importação em duas etapas:** upload gera **prévia** (nada visível no dashboard): contagens, soma, `total confere` (|Σ corretores − total do grupo| ≤ max(1; 0,1%)), referência detectada, avisos e lista de não vinculados. **Confirmar** grava o snapshot como `ativo`; reimportar a mesma fonte + referência marca o anterior como `substituido` (mantido no histórico, fora do dashboard). Prévia não confirmada expira em 24 h.
5. **Quem importa:** só papel `gestor`. "Desenvolvedor" importa com uma conta de papel gestor ou pela CLI (`python -m app.cli importar-producao <arquivo>`, roda como `crm_owner`). Nenhum papel novo.
6. **Arquivo original não é guardado** (minimização): guarda-se nome, tamanho e SHA-256. Mesmo SHA-256 já ativo → aviso "arquivo já importado" (pode confirmar mesmo assim).
7. **Valores como vêm:** `% Real/Obj`, `objM`/`objA` e `% Cresc.` são gravados como a fonte publica (pontos percentuais, ex.: `115,4`), sem recálculo. Realizado pode ser negativo; itens pode ser 0 com realizado ≠ 0.
8. **Comparativo 2025 × 2026** usa o `% Cresc. Real` oficial do Mapa: base = `v / (1 + cr/100)` quando `cr > -100`; sem `cr`, base 2025 × fração do ano (marcada como estimada). Modo "ano cheio" exige snapshot `mapa_pdf` com referência 31/12 do ano anterior. Status: `nova`, `parou`, `cresceu`, `caiu` (regras do levantamento §2).
9. **Vínculo com a Carteira (`corretores`):**
   1. Prêmio aceito: `CPF/CNPJ Corretor` (só dígitos, zeros preservados) = `corretores.documento`.
   2. Mapa/BI (só nome cortado em 32 chars): primeiro `vinculos_producao` (de-para salvo); depois o nome completo de um PA já importado cujos 32 primeiros chars normalizados batem e cujo documento está na Carteira; por fim nome normalizado = `left(corretores.nome, 32)` normalizado, **só se único**.
   3. Dois ou mais candidatos, ou nenhum → **não vinculado**: a linha é gravada com `corretor_id` nulo e entra nos totais do grupo. A prévia lista os não vinculados; o gestor escolhe o corretor da Carteira (grava o de-para) ou deixa pendente. Criar o vínculo depois atualiza as linhas antigas daquela chave.
   4. Corretor que não existe na Carteira: o gestor cadastra na Carteira (fluxo da spec 006) e depois vincula. A importação nunca cria corretor.
10. **Produto:** `auto`, `residencial`, `demais_re` (+ `total`). No prêmio aceito, `AUT` → `auto`; `RE` → pelo de-para `Ramo Interno` (pergunta 2); código sem de-para → `re_sem_classificacao`.
11. **Alertas:** produção negativa (período) e queda de prêmio aceito (média das 3 competências anteriores > R$ 5.000 e atual < 70% da média) — limiares em constante única, até a pergunta 5. Insights: os 6 do protótipo, máx. 5 exibidos.

## Modelo de dados
Migração `0004_producao`. Todas as tabelas com `tenant_id`, `ENABLE` + `FORCE ROW LEVEL SECURITY`, FKs compostas `(tenant_id, …)` e funções `app_current_usuario()`/`app_current_papel()` como initplan, padrão da 0003. Valores em `numeric(14,2)`; percentuais em `numeric(9,2)`.

| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| importacoes_producao | id | uuid | não | PK |
| | fonte | enum `fonte_producao` (`mapa_pdf`,`bi_xlsx`,`premio_aceito_xls`,`api_bradesco`) | não | |
| | referencia | date | sim | nula só em `previa` sem data |
| | situacao | enum (`previa`,`ativo`,`substituido`,`descartado`) | não | índice único parcial `(tenant_id, fonte, referencia) WHERE situacao='ativo'` |
| | arquivo_nome, arquivo_sha256, arquivo_bytes | text, text, int | sim | nome do arquivo nunca em log |
| | resumo | jsonb | não | contagens, soma, `total_confere`, avisos (sem nomes de segurado) |
| | importado_por, importado_em, confirmado_em, substituido_por | uuid, timestamptz, timestamptz, uuid | parcial | |
| producao_grupo | importacao_id, produto, periodo (`mes`,`ano`) | uuid, enum, enum | não | PK composta; resumo da página 1 / linha Total |
| | realizado, objetivo, pct_real_obj, itens, pct_cresc_itens, pct_cresc_real | numeric/int | sim (exceto realizado) | como vem |
| producao_corretor | id | bigint identity | não | PK |
| | importacao_id | uuid | não | FK, `ON DELETE CASCADE` |
| | corretor_id | uuid | sim | FK `corretores`; nulo = não vinculado; índice `(tenant_id, corretor_id)` |
| | chave_origem, nome_origem | text | não | nome normalizado 32 chars / texto lido |
| | produto, periodo | enum | não | `UNIQUE (importacao_id, chave_origem, produto, periodo)` |
| | realizado, objetivo, pct_real_obj, itens, pct_cresc_itens, pct_cresc_real | numeric/int | sim | objetivo/% só quando a fonte traz |
| premio_aceito_parcelas | id | bigint identity | não | PK |
| | importacao_id, corretor_id | uuid | não / sim | como acima |
| | competencia | date | não | 1º dia do mês |
| | documento_corretor, bp_corretor, nome_corretor | text | sim | do arquivo |
| | sucursal, ramo, ramo_interno, apolice, item, sub_fatura, endosso, endosso_certificado, proposta, parcela | text/int | sim | texto onde há zero à esquerda |
| | premio | numeric(14,2) | não | |
| | segurado_nome | text | sim | **dado pessoal**; nulo após retenção |
| | | | | `UNIQUE (importacao_id, apolice, item, endosso, parcela, ramo_interno)` |
| vinculos_producao | tenant_id, chave_origem | text | não | PK; de-para nome 32 → corretor |
| | corretor_id, criado_por, criado_em | uuid, uuid, timestamptz | não | |
| ramos_internos | tenant_id, codigo | int | não | PK; de-para `Ramo Interno` → produto |

### RLS e privilégios
- **Linhas por corretor** (`producao_corretor`, `premio_aceito_parcelas`): SELECT se `tenant_id = app_current_tenant() AND (papel IN ('gestor','administrativo') OR EXISTS (corretor visível pela política de corretores))`. Linha com `corretor_id` nulo só para gestor/administrativo.
- **`producao_grupo`**: SELECT para os três papéis internos (agregado da assessoria, sem corretor) — sujeito à pergunta 1.
- **`importacoes_producao`**: SELECT para os papéis internos (só metadados; a API expõe `referencia`/"atualizado até" a todos e o histórico só ao gestor).
- **Escrita** (todas as tabelas): INSERT/UPDATE só com `(SELECT app_current_papel()) = 'gestor'`; `vinculos_producao` e `ramos_internos` idem. DELETE sem privilégio para `crm_app`; descartar prévia = `situacao='descartado'` e limpeza das linhas por função SECURITY DEFINER `producao_limpar_previas()` (crm_owner/CLI).
- Troca de vínculo atualiza linhas antigas via função SECURITY DEFINER `producao_vincular(chave, corretor)` que checa papel gestor.
- Migração reversível: `downgrade` remove tabelas, enums e funções (perde a produção importada; reimportável dos arquivos).

## Contrato da API
Todas exigem sessão (401). Prefixo `/producao`. Fora da carteira: **404**. Parâmetros comuns: `referencia` (default = último snapshot ativo de `mapa_pdf`, senão `bi_xlsx`), `periodo=mes|ano`, `produto=auto|residencial|demais_re`.

| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| GET | `/referencias` | internos | — | `{mapa: Ref[], bi: Ref[], premio: Competencia[], atual: Ref}` | — |
| GET | `/visao-geral` | internos (RLS) | comuns | `VisaoGeral` (kpis, ranking, mix, pareto, heatmap, treemap, insights, alertas) | 422 |
| GET | `/evolucao` | internos (RLS) | `produto`, `corretor_id?` | `{serie: [{competencia, auto, re}]}` | 404 |
| GET | `/corretoras` | internos (RLS) | comuns, `busca`, `ordem` | `{itens: LinhaCorretora[], total}` (com sparkline) | 422 |
| GET | `/corretoras.csv` | internos (RLS) | idem | CSV UTF-8 BOM, `;`, vírgula decimal; sem segurado | 422 |
| GET | `/corretoras/{corretor_id}` | quem vê o corretor | `referencia` | `FichaCorretora` (KPIs, produção por produto mês × ano, posição no ranking) | 404 |
| GET | `/corretoras/{corretor_id}/parcelas` | quem vê o corretor | `competencia`, `busca` (segurado/apólice), `pagina` (50) | `{itens: Parcela[], total, resumo}` — **único lugar com `segurado_nome`** | 404 |
| GET | `/comparativo` | internos (RLS) | `modo=proporcional|ano_cheio`, `busca` | `Comparativo` (kpis, por produto, altas/quedas, linhas com `base_estimada`) | 409 base ausente |
| GET | `/comparativo.csv` | internos (RLS) | idem | CSV com `Base estimada` | 409 |
| POST | `/importacoes` | gestor | multipart `arquivo` (≤ 20 MB; `.pdf .xlsx .xls`), `referencia?` | `Previa` 201 | 403, 413, 415, 422 (fonte não reconhecida / leitura falhou, sem eco de conteúdo) |
| POST | `/importacoes/{id}/confirmar` | gestor | `{referencia?, vinculos: [{chave_origem, corretor_id}]}` | `Importacao` | 403, 404, 409 (não é prévia / total não confere sem `forcar`), 422 |
| DELETE | `/importacoes/{id}` | gestor | — | 204 (só prévia) | 403, 404, 409 |
| GET | `/importacoes` | gestor | `fonte?`, `pagina` | `{itens: Importacao[], total}` | 403 |
| GET / PUT | `/vinculos` | gestor | PUT `{chave_origem, corretor_id}` | `Vinculo[]` / `Vinculo` | 403, 404, 422 |
| GET | `/nao-vinculados` | gestor | `referencia?` | `[{chave_origem, nome_origem, realizado_ano}]` | 403 |
| GET / PUT | `/ramos-internos` | GET internos, PUT gestor | `[{codigo, produto}]` | lista | 403, 422 |

- `Previa`: id, fonte, referencia (detectada ou nula), contagens (corretoras, linhas, parcelas), soma, `total_confere`, `substitui` (importação ativa que será substituída), `nao_vinculados[]`, `avisos[]`. Nunca traz segurado.
- Schemas Pydantic em `backend/app/producao/schemas.py`; OpenAPI regenerado e `frontend/src/api/schema.d.ts` atualizado.

## Telas
Visual **Grafite Pro** (tokens já no repo, tema claro/escuro) + **Apache ECharts 5** (renderer `svg`) para gráficos; sparklines em SVG inline. Item "Produção" no `AppShell` para os papéis internos; "Importar" e "Histórico" só para gestor.
- **Visão geral** (`/producao`): barra fixa com `Mês/Ano`, produto, competência PA e busca; **chips** removíveis + "Limpar filtros"; hero + 5 KPIs ("atualizado até" sempre visível); ranking empilhado (Top 15/30), mix, insights, evolução PA, pareto (linha 80%), heatmap Top 20 × produto, treemap produto → corretora, tabela "Pede atenção". **Cross-filter**: clique no mix filtra produto; clique na evolução escolhe a competência. **Drill-down**: ranking, heatmap, treemap e alertas abrem a Ficha.
- **Corretoras** (`/producao/corretoras`): tabela ordenável (`aria-sort`), barra de mistura, colunas por produto, total, itens, `% obj.`, aceito, tendência, status; mesmos chips; botão CSV; linha abre a Ficha.
- **Ficha** (`/producao/corretoras/:id`): cabeçalho (nome, documento mascarado, link para a Carteira), KPIs, evolução PA, produção por produto, **parcelas aceitas** com segurado (paginada, busca por segurado/apólice). Sem CSV.
- **Comparativo** (`/producao/comparativo`): toggle proporcional/ano cheio (desabilitado sem base), KPIs, por produto, altas/quedas, tabela com `*` em base estimada, nota de método, CSV.
- **Importar** (`/producao/importar`, gestor): dropzone multiarquivo, fila com progresso, prévia por arquivo (contagens, soma, total confere, aviso de substituição), seletor de referência quando ausente, vincular não vinculados (combobox da Carteira), Gravar/Descartar.
- **Histórico** (`/producao/historico`, gestor): quando, quem, fonte, referência, arquivo, conteúdo, situação; filtro por fonte.
- **Estados vazios:** sem snapshot → card "Nenhuma produção importada" (gestor vê CTA Importar; comercial vê "Aguarde a importação"); comercial sem corretores vinculados → "Nenhuma corretora da sua carteira na produção"; sem PA → placeholder na evolução e na Ficha; sem base → "Falta a base do ano anterior". Carregando: skeleton; erro: mensagem + tentar de novo.

## Casos de borda
- Razão social com dígitos ("2000", "3M") → nome correto pela régua (fixture cobre).
- Coluna vazia que colide na régua → aviso na prévia, não grava valor em coluna errada.
- Produto novo no PDF → erro de leitura na prévia, nada gravado.
- BI sem data → referência obrigatória no confirmar (422 sem ela).
- PA com nome `PremioAceito.xls` sem competência → escolhida na prévia.
- `Ramo Inteno`/`Ramo Interno` (com e sem typo) aceitos; inteiros como `120.0` normalizados; CPF/CNPJ com zero à esquerda preservado.
- Dois corretores com o mesmo prefixo de 32 chars → nunca vínculo automático.
- BI importado para referência que já tem Mapa → só preenche o que o Mapa não traz; o Mapa prevalece.
- Comercial que perde um corretor (troca de carteira) → deixa de ver a produção dele, inclusive histórica (RLS pelo responsável atual).
- `Realizado` negativo → aparece no ranking como negativo e no alerta; pareto ignora ≤ 0.
- Importação simultânea da mesma fonte + referência → a segunda confirmação recebe 409 (índice único parcial).

## Permissões
| Ação | Comercial | Administrativo | Gestor |
|---|---|---|---|
| Dashboard, Corretoras, Comparativo, CSV | só carteira (+ totais do grupo, pergunta 1) | tudo | tudo |
| Ficha e parcelas com segurado | só carteira | tudo | tudo |
| Ver não vinculados | não | sim (só leitura) | sim |
| Importar, confirmar, descartar, histórico | não | não | sim |
| Vínculos e de-para de ramo | não | não | sim |

Garantido no banco (RLS + funções) e na API, com testes de RLS como `crm_app`: comercial A não vê linhas do corretor de B (produção, parcelas, segurado); linha não vinculada invisível ao comercial; GUC forjado não muda nada; comercial não insere/atualiza nenhuma tabela.

## Dados pessoais envolvidos
- **Segurado** (`segurado_nome`): finalidade = conferir parcelas com a corretora. Visível só na Ficha, a quem vê o corretor. Nunca em log, em CSV, na prévia, no `resumo` da importação, em mensagens de erro nem em métricas. Retenção: pergunta 6 (recomendação: anular `segurado_nome` 5 anos após a competência, pela CLI `anonimizar-producao`, mesmo padrão da 006).
- **Corretor** (documento, nome): documento mascarado em listas e CSV; completo só na Ficha.
- Logs da importação: fonte, referência, contagens e duração; nunca nomes, documentos ou nome de arquivo do usuário.
- Fixtures **100% fictícias** em `backend/tests/fixtures/producao/`: PDF gerado por script (reportlab ou PDF mínimo escrito à mão) no layout do Mapa, `.xlsx` BI e `.xls` PA gerados com nomes, CPF/CNPJ válidos e segurados inventados. Dados reais nunca no repo, prints, logs ou prompts.

## Fonte de dados
- Bradesco, arquivos baixados manualmente pelo gestor: Mapa (PDF, diário/mensal), BI (`.xlsx`, mensal, sai do ar ~dia 30), Prêmio Aceito (`.xls`, mensal, portal limita 3 meses por consulta).
- Histórico: importar meses passados é suportado (cada arquivo vira um snapshot da sua referência).
- API: adapter futuro conforme spike #37.
- Dependências novas no backend: `pypdf`, `openpyxl`, `xlrd`; no frontend: `echarts`.

## Critérios de aceite
- **Dado** um PDF fictício do Mapa **quando** o gestor importa **então** a prévia mostra referência, contagens, `objM`/`objA` lidos e `total confere ✓`, e nada aparece no dashboard antes de confirmar.
- **Dado** um snapshot ativo do Mapa de 20/11 **quando** o gestor confirma outro arquivo da mesma referência **então** o anterior fica `substituido` no histórico e o dashboard usa só o novo.
- **Dado** um `.xls` PA com CPF/CNPJ de corretores da Carteira **quando** confirmado **então** as parcelas ficam ligadas aos corretores certos sem intervenção.
- **Dado** um nome de 32 chars que bate com dois corretores **quando** importado **então** fica não vinculado e aparece na prévia; **quando** o gestor vincula **então** as linhas antigas daquela chave passam a apontar para o corretor.
- **Dado** um comercial A **quando** abre Visão geral, Corretoras, Comparativo, CSV ou a Ficha/parcelas de um corretor de B (API ou SQL direto como `crm_app`) **então** não vê os dados de B / 404.
- **Dado** linhas não vinculadas **quando** um comercial consulta **então** elas não aparecem; **quando** o gestor consulta **então** aparecem.
- **Dado** um comercial ou administrativo **quando** chama `POST /importacoes`, `/vinculos` ou faz INSERT direto **então** 403 / erro de privilégio.
- **Dado** uma importação com segurado **quando** se inspecionam logs, CSV, prévia e `resumo` **então** nenhum nome de segurado aparece.
- **Dado** `% Real Obj` = `115,4` na fonte **quando** exibido **então** mostra 115,4% (sem recálculo).
- **Dado** Mapa com `% Cresc. Real` **quando** abre o Comparativo proporcional **então** a base é `v / (1 + cr/100)`; corretora sem `cr` aparece com `*`.
- **Dado** nenhum snapshot **quando** qualquer papel abre `/producao` **então** vê o estado vazio do seu papel.
- **Dado** a migração 0004 **quando** roda upgrade, downgrade e upgrade **então** termina sem erro.

## Fora do escopo
- Robô de captura diária (#38) e disparos automáticos (#39): só issues.
- Adapter de API Bradesco (depende do spike #37).
- Segmentação P/M/G (pergunta 4), agenda inteligente, campanhas, recompensas.
- Guardar o arquivo original importado.
- Criar corretor a partir da importação.

## Perguntas para o Enzo
1. **RLS × `% objetivo do grupo`.** O comercial vê o total e o `% Real/Obj` do grupo (agregado da assessoria) ou só a soma da carteira dele? *Recomendação:* mostrar o agregado do grupo (página 1 do Mapa, sem corretor) a todos, e a parte da carteira como "sua carteira: R$ X (Y% do grupo)". Não revela nenhuma corretora de outra carteira.
2. **De-para `Ramo Interno`.** Quem fornece a tabela código → Auto/Residencial/Demais RE? *Recomendação:* o gestor cadastra na tela (`/ramos-internos`) a partir de uma lista oficial do Bradesco; enquanto isso, PA mostra só `Auto` × `RE` e códigos sem de-para ficam "RE sem classificação".
3. **`objM`/`objA` por corretor.** O Mapa traz objetivo por corretor ou só do grupo/produto? *Recomendação:* gravar sempre que vier e exibir `% obj.` por corretor só quando a fonte é o Mapa; o `% obj.` do BI (participação sobre o objetivo do grupo) aparece com outro rótulo, "% do objetivo do grupo", e não é somado sob filtro.
4. **Segmentação P/M/G.** Quais faixas e por qual métrica? *Recomendação:* adiar; quando decidir, usar PEL acumulado do ano com faixas configuráveis pelo gestor (ex.: P < R$ 50 mil, M < R$ 250 mil, G ≥), calculadas na consulta, sem coluna nova.
5. **Limiar de queda do prêmio aceito.** Demo usa 3 meses / > R$ 5 mil / < 70%; protótipo A usa 9 meses / > R$ 8 mil / < 75%. *Recomendação:* 3 meses / > R$ 5 mil / < 70% (reage mais rápido), em constante única para ajustar depois.
6. **Retenção do nome do segurado.** *Recomendação:* anular `segurado_nome` 5 anos após a competência (mesmo prazo da Carteira), mantendo apólice e valores para o histórico; rotina pela CLI, agendamento com o staging (#15).
