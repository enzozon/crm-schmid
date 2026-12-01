# Levantamento do Protótipo — Produção Bradesco (Spec #31)

Levantamento puramente estrutural do protótipo funcional (`demo/index.html`), do conversor de PDF (`demo/pdf_mapa_para_bi.py`), dos protótipos A/B/C (`dashboard-producao-bradesco.html`) e do inventário do portal (`inventario-portal-bradesco.md`). Sem dados reais.

---

## 1. Layouts de entrada

### 1.1 PDF "Mapa de Produção Comercial — Visão Assessoria" (fonte oficial · prioridade 1)
- **Estrutura**: texto extraído com `pypdf` em `extraction_mode="layout"`. Cabeçalho traz a data de corte (`Atualizado até: DD/MM/AAAA`, regex `Atualizado at.:\s*(\d{2}/\d{2}/\d{4})`). Linhas com prefixos `Pro Rata`, `Atualizado`, `Relat`, `O Pr`, `Ordenado` são descartadas.
- **Página 1 (resumo do grupo)**: a primeira linha com exatamente 12 números identifica o nome do grupo/assessoria, os totais (`grupo_vals`) e a **régua horizontal** (`regua`). As linhas de produto (`Auto`, `Residencial`, `Demais RE`) que aparecem *antes* do primeiro corretor (`atual is None`) formam o resumo do grupo por produto (únicas linhas por produto com objetivo e `% Real Obj`).
- **Corpo (corretor × produto)**: linhas cujo texto anterior ao 1º número não pertence a `{"Auto", "Residencial", "Demais RE"}` abrem um corretor (linha de total); linhas seguintes com nome nesse conjunto preenchem os produtos daquele corretor.
- **12 colunas numéricas** (6 do mês + 6 do ano): `realM`, `objM`, `pctM`, `itM`, `crItM`, `crReM`, `realA`, `objA`, `pctA`, `itA`, `crItA`, `crReA` (Realizado, Objetivo, `% Real/Obj`, Itens, `% Cresc. Itens`, `% Cresc. Real.`).
- **Alocação por posição**: regex `r"-?\d{1,3}(?:\.\d{3})*(?:,\d+)?"` captura `(m.end(), texto)` (alinhamento à direita). A linha do grupo define `regua = [fim_0..fim_11]`; nas demais linhas (com colunas vazias), cada número é atribuído à coluna `i` de menor `abs(regua[i] - fim)`.
- **Saída atual do conversor**: gera `.xlsx` aba `Export` com 13 colunas (as 9 do BI + `% Cresc Real Mês/Ano` e `% Cresc Itens Mês/Ano`), linhas extras `Resumo | <produto> | Resumo` no rodapé da tabela e nota `Filtros aplicados:\nFonte: PDF Mapa de Produção (...)\nAtualizado até: DD/MM/AAAA`. **Atenção**: o script lê `objM`/`objA`, mas descarta ambos ao gravar o `.xlsx`.
- **Chave de corretor**: apenas **nome truncado em 32 caracteres** (sem CPF/CNPJ, sem CPD, sem BP).
- **Formatos**: números pt-BR (`1.234,56`, negativos com `-`); data `DD/MM/AAAA`.
- **Armadilhas**:
  - Razão social contendo números (ex.: `"2000"`, `"3M"`) quebra `NUM.split(linha)[0]`, truncando o nome e gerando token numérico espúrio.
  - Coluna ausente próxima da adjacente pode colidir na régua e sobrescrever outra coluna.
  - Conjunto `PRODS` fixo: novo segmento no PDF seria tratado como corretor.
  - Truncamento em 32 chars gera risco de colisão entre corretoras com mesmo prefixo.

### 1.2 Planilha BI — Export Power BI (aba `Export` · prioridade 2 / complemento)
- **Estrutura**: `.xlsx` com 1 aba `Export`, 1 linha de cabeçalho, matriz achatada com **células mescladas** em `A` (grupo) e `B` (corretor). Contém subtotais embutidos: linha 2 `B = Total` (grupo), `C = Total` (subtotal do corretor), linha final de dados `A = Total` com `B = null` (total geral) e rodapé mesclado `Filtros aplicados:`.

| Col | Cabeçalho | Tipo / Formato | Observação |
|---|---|---|---|
| A | `Grupo ou  Assessoria` *(2 espaços)* | texto | Único valor por arquivo; mesclada |
| B | `IPSSOA` | texto | Nome do corretor truncado em 32 chars (ou `Total`) |
| C | `DESC_SGMTO_PROD` | texto | `Total` \| `Auto` \| `Residencial` \| `Demais RE` |
| D–F | `Realizado`, `% Real Obj`, `Itens` | float `#,0` / `#,0.0` / int | **Bloco 1 = mês corrente** (sem rótulo de período) |
| G–I | `Realizado`, `% Real Obj`, `Itens` | float `#,0` / `#,0.0` / int | **Bloco 2 = acumulado do ano** (cabeçalhos repetidos) |
| J–M *(opc.)* | `% Cresc Real Mês/Ano`, `% Cresc Itens Mês/Ano` | float (pontos %) | Só existem quando o `.xlsx` vem do conversor do PDF |

- **Filtros embutidos do Power BI**: `md_qtde_linhas_das_fatos > 1`, `md_valor_pel` preenchido, `ISUP_EXCTV_OV` contém `'BARE'`, `DESC_SGMTO_PROD` nos 3 segmentos, lista de sucursais BARE + matrizes, `Fla_Periodo_Atual = 1`.
- **Chave de corretor**: apenas **nome (`IPSSOA`) cortado em 32 caracteres** (sem CPF/CNPJ nem CPD).
- **Formatos**: numéricos Excel; `% Real Obj` vem em **pontos percentuais** (ex.: `115,4` = 115,4%, não `1,154`); **sem data de referência** nas células.
- **Armadilhas**:
  - Cabeçalhos D–F e G–I são idênticos — leitura deve ser posicional.
  - Células mescladas exigem *forward-fill* de `A` e `B`.
  - `Realizado` (PEL líquido) pode ser **negativo** (cancelamentos > emissões); `Itens` pode ser `0` com `Realizado ≠ 0`.
  - `% Real Obj` por corretor **não é meta individual**: é participação sobre o objetivo do grupo (e com denominador distinto da linha `Total`).
  - Rodapé `Filtros aplicados:` vem com acentuação corrompida (tratar encoding). Relatório sai do ar no fechamento (~dia 30).

### 1.3 `PremioAceito_AAAA-MM.xls` — Relatório de Prêmio Aceito (prioridade 3)
- **Estrutura**: `.xls` binário legado (BIFF/OLE2, não é `.xlsx` nem HTML — backend Python exige `xlrd`). Aba `Prêmio Aceito`, cabeçalho na linha 1, sem rodapé, 21 colunas.
- **Granularidade**: **parcela paga/aceita × ramo interno (cobertura)** por apólice/item/endosso (fluxo de caixa mensal, não emissão).

| Cols | Cabeçalhos | Tipo | Papel |
|---|---|---|---|
| 1–4 | `BP`, `CPF/CNPJ`, `Razão Social`, `Sucursal` | texto | Assessoria + sucursal (preservar zero à esquerda) |
| 5–7 | `BP Corretor`, `CPF/CNPJ Corretor`, `Razão Social Corretor` | texto | **Chave do corretor** (CNPJ/CPF canônico + nome completo) |
| 8–9 | `Ramo`, `Ramo Inteno` *(typo real)* | texto / int | `AUT`\|`RE` + código numérico de cobertura (exige de-para) |
| 10–15 | `Nº Apólice`, `Item`, `Sub Fatura`, `Endosso`, `Endosso/Certificado`, `Proposta` | texto/int | Chave natural de deduplicação (`apólice+item+endosso+parcela+ramo interno`) |
| 16–18 | `Nº form. venda`, `Bandeira`, `Tipo Cartão` | vazios | Ignorar |
| 19 | `Nome Segurado` | texto (LGPD) | Liberado exibir na Ficha (RLS; nunca logar) |
| 20–21 | `Parcela`, `Prêmio` | int / float R$ | Parcela (1–12) e valor pago |

- **Chave de corretor**: **`CPF/CNPJ Corretor`** (preferencial), `BP Corretor` e `Razão Social Corretor` completa (sem truncamento de 32 chars). Não traz CPD.
- **Formatos**: competência **ausente dentro do arquivo** — extraída do nome via regex `/(20\d\d)[-_. ]?(0[1-9]|1[0-2])/` ou escolhida manualmente (portal baixa como `PremioAceito.xls`). Campos inteiros podem vir como float (`120.0`), exigindo normalização.
- **Armadilhas**: formato BIFF8 (`.xls`); typo `Ramo Inteno` (aceitar com e sem `r`); preservação de zeros à esquerda em CPF/CNPJ/Apólice/Sucursal; portal limita consultas a 3 meses por vez (1 download/mês, defasagem mensal); sem separação nativa entre `Residencial` e `Demais RE` (só `AUT` vs `RE`).

---

## 2. Regras de cálculo do protótipo

- **Detecção (`detect`)**: normaliza linha 0 (sem acento, maiúsculas); `IPSSOA` + `DESC SGMTO PROD` → `'bi'`; `RAZAO SOCIAL CORRETOR` + `PREMIO` + `APOLICE` → `'pa'`.
- **Chave e unificação (`norm`, `keyOf`, `build`)**: `keyOf(s) = norm(s.slice(0, 32))`. Mescla BI e PA por `keyOf(nome)`, mantendo a razão social mais longa (do PA) e anexando `CPF/CNPJ` do PA. *(Na spec #31: `CPF/CNPJ` como chave primária e 32 chars apenas como fallback.)*
- **`parseBI`**: faz *forward-fill* de `A` e `B`, separa total do grupo (`B === 'Total'` ou `A === 'Total' && B == null`), subtotais por corretor (`C === 'Total'`), linhas de produto, linhas `Resumo` (página 1 do PDF) e `Filtros`. Extrai `ate` (`DD/MM/AAAA`), `fonte` (`pdf`\|`bi`) e valida `ok` se `|sum(corrTot.m.v) - tot.m.v| <= max(1, |tot.m.v| * 0.001)`.
- **`parsePA`**: mapeia colunas pelo cabeçalho normalizado (`RAMO INTENO`/`RAMO INTERNO`, `N APOLICE`/`APOLICE`), limpa `.0` de códigos/números textuais, soma `Prêmio` por corretor × competência em `{ Auto, RE, n }` (`Ramo === 'AUT' ? 'Auto' : 'RE'`) e guarda as linhas de parcela.
- **Acumulado do ano vs Mês (`F.per = 'mes' | 'ano'`)**: com BI presente, `biVal/biItens/biPct` lê o bloco `m` ou `a` (`corrTot` se produto = Todos; `bi[prod]` se filtrado). Sem filtros, os KPIs de total e `% objetivo` usam direto `S.bi.tot[m|a]`; sem BI, gráficos fazem fallback para `paVal`. `% objetivo` é guardado/exibido como vem da fonte (`p / 100`). *(Na spec #31: sem fallback — PEL ≠ PA (§4.4); só com PA, evolução e parcelas de PA aparecem e métricas de PEL ficam indisponíveis, regra 13.)*
- **Comparativo 2025 × 2026 — modo "Mesmo período" (`prop`)**: com `%` oficial do Mapa (`tot.a.cr != null`), reconstrói a base 2025 por `baseOf(v, cr) = v / (1 + cr/100)` (se `cr > -100`); corretoras sem `cr` presentes na base 2025 usam `v25 * f` (marcadas `*`), onde `f = dia_do_ano(data_corte) / 365` (fallback de corte `25/11`). Sem `%` oficial, aplica `v25 * f` linearmente; por produto, prioriza `resumo[p].a.cr`.
- **Comparativo 2025 × 2026 — modo "Ano cheio" (`cheio`)**: exige base fechada do ano anterior (`B.b`); compara acumulado atual contra `v25` anual completo (`var = v26 - v25`, `pctv = v26/v25 - 1`) e exibe `%` já atingido do ano anterior. Status por corretora: `nova` (`!base && v26 > 0`), `parou` (`base > 0 && v26 <= 0`), `cresceu` (`v26 >= base`), `caiu` (`v26 < base`).
- **Pareto**: ordena decrescentemente apenas corretoras com produção `> 0`, acumula `acc / total` e calcula `n80` = menor contagem que atinge `>= 80%` (com linha guia em 80%).
- **Segmentação**: protótipo **não implementa P/M/G**; segmenta apenas por produto (`Auto`, `Residencial`, `Demais RE` no BI; `Auto`/`RE` no PA, onde filtrar `Residencial` retorna `0` no PA e `Demais RE` agrega todo `RE`) e por badges de situação (`negativa`, `fora do BI`, `cresceu/caiu/nova/parou`).
- **Insights (máx. 5 bullets)**: calcula (1) líder e `%` do total; (2) concentração do Top 5; (3) qtd e soma de corretoras com `PEL < 0`; (4) qtd de corretoras só-Auto (oportunidade de cross-sell RE); (5) corretoras com PA no mês anterior e zero no atual; (6) corretoras presentes no PA mas fora do BI.
- **Alertas ("Pede atenção", até 40 linhas, ordem crescente de valor)**: (1) **Produção negativa** (`biVal < 0`, badge `bad`); (2) **Queda no prêmio aceito** (badge `warn`, quando há `> 3` competências: média das 3 anteriores `m > R$ 5.000` e atual `v < 0,70 * m`; no protótipo estático A, era média de 9 meses `> R$ 8.000` e `< 0,75 * m`).

---

## 3. Telas aprovadas e interatividade

- **Biblioteca de gráficos e visual**: **Apache ECharts 5** (`canvas` em `demo/index.html`, `svg` em `dashboard-producao-bradesco.html`) + **sparklines em SVG inline** sem biblioteca. Estilo **Grafite Pro** escuro (`--bg: #1B2028`, `--surface: #232933`, `--gold: #E8B734`, produto `--s-auto: #338ced`, `--s-res: #e76624`, `--s-dre: #00a888`, fonte `Hanken Grotesk`, `tabular-nums`; tokens de tema claro disponíveis no protótipo A/B/C).
- **Fora do escopo aprovado**: tela `Por que API`, login local (SHA-256 + IndexedDB) e botão `Zerar demonstração` são apenas do demo. As visões A/B/C de `dashboard-producao-bradesco.html` já foram consolidadas nas telas abaixo.

| Tela | Componentes principais | Filtros / Chips / Cross-filter | Drill-down / CSV / Estado vazio |
|---|---|---|---|
| **Visão geral** | Hero + 3 mini-stats; 5 KPIs (PEL hero, `% obj` + barra, Itens + ticket, Corretoras ativas/negativas, PA + var. m/m); Ranking horizontal empilhado (`Top 15`/`30`); Mix por produto; Insights (5); Evolução mensal PA (Auto+RE); Pareto; Heatmap Top 20 × produto; Treemap produto → corretora; Tabela "Pede atenção". | Barra sticky: `Mês`/`Ano`, produto (`Todos`/3), select competência PA, busca com `<datalist>` (200ms). **Chips removíveis** (`×`) + `Limpar filtros` para produto e busca. **Cross-filter**: clique no Mix filtra produto; clique na Evolução seleciona competência PA. | **Drill-down**: clique em Ranking, Heatmap, Treemap ou linha de Alerta abre **Ficha**. Sem CSV. **Vazio**: card "Painel vazio" c/ CTA Importar; sem PA mostra placeholder na Evolução; sem BI usa PA nos gráficos e `—` nos KPIs BI. |
| **Corretoras** | Tabela sticky com `#`, `Corretora`, barra `Mistura` (CSS), `Auto`, `Residencial`, `Demais RE`, `Total PEL`, `Itens`, `% obj. grupo`, `Aceito` (última comp.), `Tendência` (sparkline SVG se ≥2 comps), badge status. | Toggle `Mês`/`Ano`, busca por nome, ordenação clicável em colunas numéricas e nome (`aria-sort`, `▲/▼`). Sem chips/cross-filter. | **Drill-down**: clique na linha abre **Ficha**. **CSV**: UTF-8 BOM, `;`, vírgula decimal (`corretoras_<per>_<data>.csv`). **Vazio**: tabela vazia (melhorar com empty state na spec). |
| **Ficha da corretora** | Cabeçalho (nome, `CPF/CNPJ` formatado ou aviso sem doc, badge posição ranking mês); 5 mini-KPIs (PEL mês, ano, itens mês/ano, PA última comp., PA acumulado); gráfico Evolução PA (Auto+RE); gráfico Produção por produto (Ano × Mês); tabela **Parcelas aceitas** (Apólice, Item, Endosso, Ramo, Ramo interno, Parcela, Segurado, Prêmio) paginada (50/pág) com resumo de parcelas/apólices/R$. | Select de competência PA e busca por segurado ou nº de apólice (reseta paginação). | Item dinâmico na sidebar; acesso sem seleção redireciona para `Corretoras`. Sem CSV. **Vazio**: `"Sem prêmio aceito importado"` ou `—` nos KPIs BI se corretora só existir no PA. |
| **Comparativo 2025 × 2026** | Hero + 4 mini-stats (`cresceu`, `caiu`, `nova`, `parou`); 5 KPIs (PEL ano + %, base ano ant., mês × mesmo mês, itens + %, `% obj` ano/mês); barras agrupadas **Por produto** (com rótulo `%`); barras divergentes **Maiores altas e quedas** (Top 10 verdes + Top 10 vermelhas); tabela ordenável 2025 × 2026 com `*` para base estimada. | Toggle `Mesmo período (proporcional)` / `2025 ano cheio` (desabilitado sem base 2025 fechada), busca por corretora, nota metodológica dinâmica. | **Drill-down**: clique em altas/quedas ou tabela abre **Ficha** (se presente no modelo). **CSV**: `comparativo_2025_2026.csv` (inclui flag `Base estimada`). **Vazio**: card `"Falta uma das duas bases"` quando não há base anterior nem `%` oficial. |
| **Importar arquivos** | Dropzone (drag-and-drop global + multi-upload `.xls,.xlsx` → incluir `.pdf` na spec); fila com barra de progresso, detecção por cabeçalho, validação pré-gravação (qtd corretoras/linhas/parcelas, soma e `total confere ✓`), seletor de referência/competência; botões `Gravar`/`Cancelar`; tabela-guia lateral. *(Do protótipo A/B/C: adicionar prévia de corretoras novas para vínculo canônico e aviso explícito de substituição.)* | Seletor de competência/mês de referência por arquivo (obrigatório quando ausente no nome). | Botão `Gravar` bloqueado se houver erro, leitura em curso ou competência vazia; erro exibido inline por arquivo. Reimportar mesma referência substitui snapshot ativo e arquiva o anterior no Histórico. |
| **Histórico** | Tabela cronológica decrescente: `Quando`, `Tipo`, `Referência`, `Arquivo`, `Conteúdo`, badge `Situação` (`ativa`, `comparação`, `substituída`). | Nenhum no protótipo (na spec: considerar filtro por tipo/período). | Sem CSV. **Vazio**: `"Nenhuma importação ainda."` (na spec: empty state com CTA Importar). |

---

## 4. Divergências PDF × BI conhecidas e lacunas

1. **Divergência no acumulado do ano (PDF × BI)**: o BI diverge do PDF do Mapa no acumulado do ano (além de vir sem data de corte explícita e com filtros fixos BARE/sucursais). Decisão vigente: **PDF do Mapa é a fonte oficial**; planilha BI apenas complementa.
2. **Dados presentes só no PDF**: `Objetivo` em R$ (`objM`, `objA`) — hoje descartado pelo conversor Python —, os 4 percentuais oficiais de crescimento (`crReM/A`, `crItM/A`) e o resumo da página 1 por produto. O BI nativo (9 colunas) não traz nenhum deles.
3. **`% Real Obj` por corretor inconsistente entre fontes**: no PDF, só o grupo e o resumo por produto têm `% Real Obj`; no BI, os corretores recebem um `%` de participação sobre o objetivo do grupo com denominador diferente da linha `Total`. Somar `biPct` sob filtro (como faz o protótipo) mistura denominadores.
4. **PEL emitido (PDF/BI) ≠ Prêmio Aceito (`.xls`)**: métricas e populações diferentes (emissão líquida com negativos vs parcelas recebidas sem negativos, com muito mais corretores no PA). Não devem ser reconciliados como soma igual.
5. **Chave de corretor e canonização**: PDF e BI só têm nome cortado em 32 chars; `Grade de corretores` no portal retornou vazia. Apenas `PremioAceito` traz `CPF/CNPJ Corretor` e nome completo. Ligar Mapa/BI ao cadastro do CRM (`corretores`) exigirá vínculo por `CPF/CNPJ` quando disponível + tabela de apelidos/resolução manual na importação para evitar colisões nos 32 chars.
6. **De-para de `Ramo Interno`**: falta tabela oficial mapeando códigos numéricos de `Ramo Inteno` → `{Auto, Residencial, Demais RE}` para que o filtro de produto funcione corretamente sobre o Prêmio Aceito.
7. **Lacunas para a spec #31**:
   - Portar e endurecer `pdf_mapa_para_bi.py` no backend (aceitar upload `.pdf` direto, preservar `objM`/`objA`, corrigir nomes de corretora com dígitos).
   - Definir comportamento de **RLS por carteira** (Comercial vê apenas sua carteira): como calcular/exibir o KPI `% objetivo do grupo` e totais globais sem vazar dados de outras carteiras.
   - Definir regras de **segmentação P/M/G** (citada fora do protótipo, sem faixas definidas).
   - Definir limiares oficiais de alerta de queda de Prêmio Aceito (protótipo A usa 9m/`>R$8k`/`<75%`; demo usa 3m/`>R$5k`/`<70%`) e unificar comportamento de cross-filter/chips entre telas.
   - Governança LGPD do `Nome Segurado` (exibição liberada na Ficha com RLS; definir retenção/anonimização e garantir ausência em logs/exports não autorizados).
