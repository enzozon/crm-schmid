# Spec 017k — Dashboard do cadastro nas seguradoras (F5)

- **Status:** rascunho (detalha a fase F5 da spec 017, aprovada no PORTÃO 1 em 2026-12-07)
- **Issue:** #109 (fase F5 — issue própria a abrir)
- **Tamanho (/maestro):** média (leitura analítica sob RLS, permissões por papel D4, conferência SQL, telas)
- **Autor / data:** agy — 2026-12-08
- **Depende de:** F1a (`017a`), F1b (`017b`), F1c (`017d`), F2a/F2b1 (`017e` — `eventos_portal`), F3 (extração de documentos e orçamento de IA) e F4a/F4b (envio pelo robô)

## Objetivo

Dar à equipe interna uma visão consolidada e auditável do funil de cadastro de corretoras nas seguradoras: conversão do portal (`eventos_portal`), volume de pedidos e pares por status × seguradora, tempo até envio e por etapa, gargalos (parados há mais de N dias e pendências de documento), motivos de recusa e consumo/custo da IA — respeitando rigorosamente as restrições de papel da tabela D4 e com cada número conferido contra uma consulta SQL de referência.

## Regras de negócio

1. **Período e fuso horário:**
   - Todos os filtros de data usam o fuso `America/Sao_Paulo`, o mesmo de `eventos_portal.dia` (spec `017e`).
   - Período padrão: últimos **30 dias** (inclusivo). Período máximo permitido por requisição: **366 dias** (mesmo limite da spec `015`; acima disso responde `422`).
   - Filtro `origem` (`portal` | `importado` | `todos`) permite separar o funil vivo do histórico importado na F6 (padrão a confirmar em D-F5-4; sugestão: `portal`).
2. **Funil do portal (`eventos_portal`):**
   - Soma `total` por `tipo` (`abriu_landing`, `comecou_cadastro`, `enviou_cadastro`), com quebra por `utm_source` e série diária no período `[de, ate]`.
   - Taxas de conversão calculadas no servidor: `comecou / abriu`, `enviou / comecou` e `enviou / abriu`. Quando o denominador for `0`, retorna `null` (nunca `NaN` nem divisão por zero).
   - Como `eventos_portal` não tem dimensão de seguradora nem de origem, esse bloco responde apenas ao filtro de período `[de, ate]` (e avisa visualmente quando há filtro de seguradora/origem ativo).
3. **Pedidos e pares por status × seguradora:**
   - Contagem de pedidos no período (total, novos com `duplicado_de IS NULL` e duplicados com `duplicado_de IS NOT NULL`, conforme regra 4 da spec 017).
   - Matriz de contagem de pares em `pedido_seguradoras` por `seguradora` × `status` (evolução analítica de `GET /api/cadastros/resumo` da `017b`, que permanece intacto).
4. **Tempo até envio e tempo médio por etapa:**
   - **Tempo até envio:** diferença em horas entre `pedido_seguradoras.criado_em` e o **primeiro** registro em `pedido_historico` com `para = 'enviado'` para o par (pares cujo primeiro envio ocorreu no período `[de, ate]`). Exibe `amostra`, `media_horas`, `mediana_horas` (p50) e `p90_horas`, no geral e por seguradora.
   - **Tempo por etapa:** duração entre uma transição `para = etapa` e a transição real seguinte do mesmo par em `pedido_historico`, ignorando registros de aviso onde `de = para` (conforme desvio registrado na `017a` para `cadastro_registrar_aviso`). Calcula `amostra`, `media_horas` e `mediana_horas` apenas para permanências já encerradas (`saiu_em IS NOT NULL`) em etapas não finais.
5. **Parados há mais de N dias:**
   - Pares em status não final (`NOT IN ('concluido', 'recusado', 'cancelado')`) cujo `atualizado_em < now() - make_interval(days => N)`.
   - `N` é parâmetro de consulta entre `1` e `90` (padrão a confirmar em D-F5-3; sugestão: `5` dias).
6. **Pendências de documento (restrito por D4):**
   - Mede pares ativos em `documentacao_incompleta` e contagem de documentos em `pedido_documentos` com `situacao IN ('recusado', 'quarentena')` por seguradora.
   - Pelo papel D4 (`017a`), o papel `comercial` não tem acesso a `pedido_documentos`; para `comercial`, este bloco vem `null` na API (ele continua vendo a coluna `documentacao_incompleta` na matriz geral de status).
7. **Motivos de recusa:**
   - Agrega pares com `status = 'recusado'` atualizados no período por código estruturado `motivo_recusa` × `seguradora` (catálogo fechado a aprovar em D-F5-2; recusas sem código entram como `'nao_informado'`).
   - O dashboard **nunca** agrega nem exibe o campo de texto livre `pedido_historico.observacao`, evitando exposição acidental de dados pessoais anotados pela equipe.
8. **Custo da IA (`extracoes_documento`, fase F3 — restrito por D4):**
   - Agrega extrações no período `[de, ate]` por dia e modelo (`extracoes`, `tokens_total`, `custo_total`) e exibe o consumo acumulado do **mês corrente** (`America/Sao_Paulo`) comparado ao teto mensal da F3 (`teto_mensal`, `percentual_consumido`) e a contagem de pedidos que seguiram para revisão manual por estouro de teto.
   - Pelo papel D4, o papel `comercial` nunca vê extrações nem custo da IA (`custo_ia: null`). Se `administrativo` também pode ver o custo ou se fica restrito a `gestor` é decisão aberta em D-F5-1.
9. **Conferência obrigatória por consulta SQL de referência:**
   - Toda métrica devolvida pela API possui uma consulta SQL de referência documentada abaixo.
   - A suíte de testes automatizados valida cada número da resposta da API comparando-o diretamente com o resultado da respectiva consulta SQL de referência sobre o mesmo conjunto de dados fictícios.

## Consultas SQL de referência

Todas as consultas rodam no contexto de RLS do tenant (`tenant_id = app_current_tenant()`). O período usa `:de` e `:ate` (`date`, fuso `America/Sao_Paulo`).

### 1. Eventos do portal (totais por etapa e `utm_source`)
```sql
SELECT tipo,
       coalesce(utm_source, 'direto') AS utm_source,
       sum(total)::bigint AS total
FROM eventos_portal
WHERE tenant_id = app_current_tenant()
  AND dia BETWEEN :de AND :ate
GROUP BY tipo, coalesce(utm_source, 'direto')
ORDER BY tipo, total DESC, utm_source;
```

### 2. Eventos do portal (série diária)
```sql
SELECT dia,
       coalesce(sum(total) FILTER (WHERE tipo = 'abriu_landing'), 0)::bigint AS abriu_landing,
       coalesce(sum(total) FILTER (WHERE tipo = 'comecou_cadastro'), 0)::bigint AS comecou_cadastro,
       coalesce(sum(total) FILTER (WHERE tipo = 'enviou_cadastro'), 0)::bigint AS enviou_cadastro
FROM eventos_portal
WHERE tenant_id = app_current_tenant()
  AND dia BETWEEN :de AND :ate
GROUP BY dia
ORDER BY dia;
```

### 3. Pedidos recebidos (novos vs. duplicados)
```sql
SELECT count(*)::bigint AS total,
       count(*) FILTER (WHERE duplicado_de IS NULL)::bigint AS novos,
       count(*) FILTER (WHERE duplicado_de IS NOT NULL)::bigint AS duplicados
FROM pedidos_cadastro
WHERE tenant_id = app_current_tenant()
  AND (criado_em AT TIME ZONE 'America/Sao_Paulo')::date BETWEEN :de AND :ate
  AND (:origem IS NULL OR origem = :origem)
  AND (:seguradora IS NULL OR EXISTS (
        SELECT 1 FROM pedido_seguradoras ps
        WHERE ps.pedido_id = pedidos_cadastro.id AND ps.seguradora = :seguradora));
```

### 4. Pares por status × seguradora
```sql
SELECT s.seguradora,
       s.status,
       count(*)::bigint AS total
FROM pedido_seguradoras s
JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
WHERE s.tenant_id = app_current_tenant()
  AND (p.criado_em AT TIME ZONE 'America/Sao_Paulo')::date BETWEEN :de AND :ate
  AND (:seguradora IS NULL OR s.seguradora = :seguradora)
  AND (:origem IS NULL OR p.origem = :origem)
GROUP BY s.seguradora, s.status
ORDER BY s.seguradora, s.status;
```

### 5. Tempo até envio (horas, geral e por seguradora)
```sql
WITH primeiro_envio AS (
    SELECT h.tenant_id, h.par_id, min(h.criado_em) AS enviado_em
    FROM pedido_historico h
    WHERE h.tenant_id = app_current_tenant()
      AND h.para = 'enviado'
      AND h.origem <> 'importacao'  -- carga histórica da F6 não é envio medido
      AND h.de IS DISTINCT FROM 'enviado'  -- avisos (de = para = enviado) não são envio
    GROUP BY h.tenant_id, h.par_id
),
duracoes AS (
    SELECT s.seguradora,
           extract(epoch FROM (e.enviado_em - s.criado_em)) / 3600.0 AS horas
    FROM pedido_seguradoras s
    JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
    JOIN primeiro_envio e ON (e.tenant_id, e.par_id) = (s.tenant_id, s.id)
    WHERE s.tenant_id = app_current_tenant()
      AND e.enviado_em >= s.criado_em
      AND (e.enviado_em AT TIME ZONE 'America/Sao_Paulo')::date BETWEEN :de AND :ate
      AND (:seguradora IS NULL OR s.seguradora = :seguradora)
      AND (:origem IS NULL OR p.origem = :origem)
)
SELECT seguradora,
       count(*)::bigint AS amostra,
       round(avg(horas)::numeric, 2) AS media_horas,
       round((percentile_cont(0.5) WITHIN GROUP (ORDER BY horas))::numeric, 2) AS mediana_horas,
       round((percentile_cont(0.9) WITHIN GROUP (ORDER BY horas))::numeric, 2) AS p90_horas
FROM duracoes
GROUP BY ROLLUP (seguradora)
ORDER BY seguradora NULLS FIRST;
```
*(A linha `seguradora IS NULL` do `ROLLUP` fornece o agregado geral.)*

### 6. Tempo médio e mediano por etapa (horas)
```sql
WITH transicoes AS (
    SELECT h.par_id,
           h.para AS etapa,
           h.criado_em AS entrou_em,
           lead(h.criado_em) OVER (PARTITION BY h.par_id ORDER BY h.id) AS saiu_em
    FROM pedido_historico h
    JOIN pedido_seguradoras s ON (s.tenant_id, s.id) = (h.tenant_id, h.par_id)
    JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
    WHERE h.tenant_id = app_current_tenant()
      AND (h.de IS DISTINCT FROM h.para)
      AND (s.criado_em AT TIME ZONE 'America/Sao_Paulo')::date BETWEEN :de AND :ate
      AND (:seguradora IS NULL OR s.seguradora = :seguradora)
      AND (:origem IS NULL OR p.origem = :origem)
)
SELECT etapa,
       count(*)::bigint AS amostra,
       round(avg(extract(epoch FROM (saiu_em - entrou_em)) / 3600.0)::numeric, 2) AS media_horas,
       round((percentile_cont(0.5) WITHIN GROUP (
           ORDER BY extract(epoch FROM (saiu_em - entrou_em)) / 3600.0
       ))::numeric, 2) AS mediana_horas
FROM transicoes
WHERE saiu_em IS NOT NULL
  AND etapa NOT IN ('concluido', 'recusado', 'cancelado')
GROUP BY etapa
ORDER BY etapa;
```

### 7. Parados há mais de N dias
```sql
SELECT s.status,
       s.seguradora,
       count(*)::bigint AS total,
       min(s.atualizado_em) AS mais_antigo_em
FROM pedido_seguradoras s
JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
WHERE s.tenant_id = app_current_tenant()
  AND s.status NOT IN ('concluido', 'recusado', 'cancelado')
  AND s.atualizado_em < now() - make_interval(days => :dias_parado)
  AND (:seguradora IS NULL OR s.seguradora = :seguradora)
  AND (:origem IS NULL OR p.origem = :origem)
GROUP BY s.status, s.seguradora
ORDER BY total DESC, s.status, s.seguradora;
```

### 8. Pendências de documento (somente `gestor` e `administrativo`)
```sql
SELECT s.seguradora,
       count(DISTINCT s.id) FILTER (
           WHERE s.status = 'documentacao_incompleta'
       )::bigint AS pares_doc_incompleta,
       count(DISTINCT d.id) FILTER (
           WHERE d.situacao = 'recusado'
       )::bigint AS docs_recusados,
       count(DISTINCT d.id) FILTER (
           WHERE d.situacao = 'quarentena'
       )::bigint AS docs_quarentena
FROM pedido_seguradoras s
JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
LEFT JOIN pedido_documentos d
  ON (d.tenant_id, d.pedido_id) = (s.tenant_id, s.pedido_id)
WHERE s.tenant_id = app_current_tenant()
  AND s.status NOT IN ('concluido', 'recusado', 'cancelado')
  AND (:seguradora IS NULL OR s.seguradora = :seguradora)
  AND (:origem IS NULL OR p.origem = :origem)
GROUP BY s.seguradora
ORDER BY s.seguradora;
```

### 9. Motivos de recusa
```sql
SELECT coalesce(s.motivo_recusa, 'nao_informado') AS motivo,
       s.seguradora,
       count(*)::bigint AS total
FROM pedido_seguradoras s
JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
WHERE s.tenant_id = app_current_tenant()
  AND s.status = 'recusado'
  AND (s.atualizado_em AT TIME ZONE 'America/Sao_Paulo')::date BETWEEN :de AND :ate
  AND (:seguradora IS NULL OR s.seguradora = :seguradora)
  AND (:origem IS NULL OR p.origem = :origem)
GROUP BY coalesce(s.motivo_recusa, 'nao_informado'), s.seguradora
ORDER BY total DESC, motivo, s.seguradora;
```

### 10. Custo da IA no período e consumo do mês corrente (fase F3; restrito por D4)
*(Os nomes de colunas `modelo`, `tokens`, `custo` e a tabela de orçamento/teto seguem o resumo da spec 017 e devem ser conferidos contra a migração entregue na fase F3.)*
```sql
-- Série por dia e modelo no período
SELECT (e.criado_em AT TIME ZONE 'America/Sao_Paulo')::date AS dia,
       e.modelo,
       count(*)::bigint AS extracoes,
       coalesce(sum(e.tokens), 0)::bigint AS tokens_total,
       coalesce(sum(e.custo), 0)::numeric(12, 6) AS custo_total
FROM extracoes_documento e
WHERE e.tenant_id = app_current_tenant()
  AND (e.criado_em AT TIME ZONE 'America/Sao_Paulo')::date BETWEEN :de AND :ate
GROUP BY 1, e.modelo
ORDER BY 1, e.modelo;

-- Acumulado do mês corrente (comparado ao teto mensal da F3)
SELECT coalesce(sum(e.custo), 0)::numeric(12, 6) AS custo_mes_atual,
       count(*)::bigint AS extracoes_mes_atual
FROM extracoes_documento e
WHERE e.tenant_id = app_current_tenant()
  AND date_trunc('month', e.criado_em AT TIME ZONE 'America/Sao_Paulo')
      = date_trunc('month', now() AT TIME ZONE 'America/Sao_Paulo');
```

## Modelo de dados

Nenhuma tabela de dados pessoais nova. Migração pequena e reversível da F5 (condicionada à decisão D-F5-2 para `motivo_recusa`):

| Tabela | Campo / Índice | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| `pedido_seguradoras` *(alteração)* | `motivo_recusa` | `text` | sim | `CHECK` nos códigos aprovados em D-F5-2; preenchido opcionalmente quando `status = 'recusado'`; `NULL` nos demais estados |
| `pedido_seguradoras` *(índice)* | `pedido_seguradoras_dash_idx` | btree | — | `(tenant_id, status, atualizado_em)` para consulta de parados e recusas |
| `pedido_historico` *(índice)* | `pedido_historico_envio_idx` | btree | — | `(tenant_id, para, criado_em)` para consulta de tempo até envio |

**Funções (se `motivo_recusa` aprovado em D-F5-2):** estender `cadastro_mudar_status` com parâmetro opcional `p_motivo_recusa text DEFAULT NULL` (gravado apenas quando `p_para = 'recusado'` e limpo em qualquer outro estado).
**Migração:** reversível (`downgrade` remove os índices, restaura assinatura da função e remove a coluna; exige `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1` se houver `motivo_recusa` preenchido).

## Contrato da API

Prefixo `/api/cadastros`. Somente leitura (`GET`). Atualizar `backend/openapi.json` e `frontend/src/api/schema.d.ts`.

| Método | Rota | Permissão | Request (query) | Response (schema) | Erros |
|---|---|---|---|---|---|
| `GET` | `/api/cadastros/dashboard` | `gestor`, `administrativo`, `comercial` (com recorte por papel abaixo) | `de?: date`, `ate?: date`, `seguradora?: str`, `origem?: "portal" \| "importado"`, `dias_parado?: int (1..90, default 5)` | `DashboardCadastro` (esquema abaixo) | `401`, `403`, `422` `{campo}` (período > 366 dias, `de > ate`, `dias_parado` fora da faixa, `seguradora` ou `origem` inválidos) |
| `GET` | `/api/cadastros/resumo` *(já existe, `017b`)* | todos os internos | — | `list[TotalStatus]` (mantido para compatibilidade) | `401`, `403` |

**Esquema `DashboardCadastro`:**
- `filtros`: `{de: date, ate: date, seguradora: str | null, origem: str | null, dias_parado: int}`
- `funil_portal`: `{totais: {abriu_landing, comecou_cadastro, enviou_cadastro}, taxas: {inicio_sobre_landing: float | null, envio_sobre_inicio: float | null, envio_sobre_landing: float | null}, por_utm: [{tipo, utm_source, total}], por_dia: [{dia, abriu_landing, comecou_cadastro, enviou_cadastro}]}`
- `pedidos`: `{total: int, novos: int, duplicados: int}`
- `por_status_seguradora`: `[{seguradora, status, total}]`
- `tempo_ate_envio`: `{geral: {amostra, media_horas, mediana_horas, p90_horas}, por_seguradora: [{seguradora, amostra, media_horas, mediana_horas, p90_horas}]}`
- `tempo_por_etapa`: `[{etapa, amostra, media_horas, mediana_horas}]`
- `parados`: `{dias_limite: int, total: int, itens: [{status, seguradora, total, mais_antigo_em}]}`
- `motivos_recusa`: `[{motivo, seguradora, total}]`
- `pendencias_documento`: `[{seguradora, pares_doc_incompleta, docs_recusados, docs_quarentena}] | null` (**`null` para `comercial`**)
- `custo_ia`: `{mes_atual: {custo, teto_mensal, percentual, extracoes, pedidos_sem_ia_por_teto}, periodo: {custo_total, tokens_total, extracoes, por_dia_modelo: [{dia, modelo, extracoes, tokens_total, custo_total}]}} | null` (**`null` para `comercial`**; ver D-F5-1 para `administrativo`)

*(Nota: se `motivo_recusa` for aprovado em D-F5-2, `POST /api/cadastros/pares/{id}/status` da `017b` ganha o campo opcional `motivo_recusa?: str` quando `para == "recusado"`.)*

## Telas

- **Navegação:** nova aba **"Dashboard"** em `/cadastros/dashboard` dentro da subnavegação de **Cadastros** (ao lado de Pedidos e Configuração, no grupo "Portal" do `AppShell`), acessível a `gestor`, `administrativo` e `comercial`.
- **Barra de filtros:** atalhos de período (`7 dias`, `30 dias`, `90 dias`), campos `De` e `Até`, seletor de `Seguradora` (Todas ou específica), seletor de `Origem` (`Portal`, `Importado`, `Todos`) e campo numérico `Parados há mais de (dias)`.
- **Bloco 1 — Cards de KPI (topo):**
  1. *Pedidos recebidos:* total de novos + subtexto com contagem de duplicados.
  2. *Conversão do portal:* `enviou_cadastro / abriu_landing` em `%` (ou `—` se zero visitas), com subtexto de total de envios.
  3. *Tempo mediano até envio:* mediana em horas/dias + subtexto com p90 e tamanho da amostra.
  4. *Parados > N dias:* contagem total de pares travados, clicável para abrir `/cadastros` filtrado.
  5. *Custo da IA no mês* (exibido apenas para papéis autorizados — D4/D-F5-1): valor gasto vs. teto mensal e barra percentual; destaque de alerta se ≥ 80% ou se houver pedidos sem IA por estouro de teto.
- **Bloco 2 — Funil do portal:**
  - Gráfico de funil / barras horizontais (ECharts, reaproveitando componentes de `components/producao` como na spec `015`) com os três degraus (`Abriu landing` → `Começou cadastro` → `Enviou cadastro`) e taxas entre degraus;
  - Gráfico de linha/barra diário da série temporal do portal;
  - Tabela compacta por `utm_source` (`instagram`, `google`, `facebook`, `whatsapp`, `linkedin`, `email`, `direto`, `outro`).
  - Quando houver filtro de seguradora ou origem ativo, exibe aviso discreto de que o funil do portal reflete apenas o filtro de período.
- **Bloco 3 — Matriz de pedidos por status × seguradora:**
  - Tabela cruzada com seguradoras nas linhas, status nas colunas (cabeçalhos com `SituacaoChip`) e totais por linha e por coluna.
  - Toda célula > 0 é clicável e navega para `/cadastros?seguradora=<seg>&status=<st>`.
- **Bloco 4 — Tempos e gargalos:**
  - Gráfico horizontal de tempo médio e mediano por etapa (`pendente`, `documentacao_incompleta`, `em_analise`, `pronto_para_envio`, `envio_indeterminado`);
  - Tabela de tempo até envio por seguradora (`amostra`, `média`, `mediana`, `p90`);
  - Tabela de parados há mais de N dias (status, seguradora, quantidade, data do mais antigo), com link direto para a fila filtrada.
- **Bloco 5 — Recusas, documentos e IA:**
  - Gráfico/tabela de motivos de recusa por seguradora (apenas códigos/rótulos padronizados, nunca texto livre);
  - Tabela de pendências de documento por seguradora (`pares_doc_incompleta`, `docs_recusados`, `docs_quarentena`) — **oculta para `comercial`**;
  - Gráfico diário de custo da IA por modelo + resumo de tokens e custo total no período — **oculto para `comercial`** (e conforme D-F5-1 para `administrativo`).
- **Estados:** carregando (skeletons por bloco), vazio (zeros formatados sem `NaN`, mensagem amigável nos gráficos sem pontos), erro (alerta com botão "Tentar novamente"), filtro inválido (`422` com foco no campo).

## Casos de borda

- Tenant sem nenhum evento, pedido ou extração no período → retorna zeros e listas vazias; taxas e tempos retornam `null` (nunca `NaN` nem `500`).
- Período maior que 366 dias ou `de > ate` → `422` `{campo: "periodo"}`.
- Par que recebeu vários avisos (`cadastro_registrar_aviso` com `de = para`) → avisos são filtrados (`de IS DISTINCT FROM para`) e não distorcem o tempo por etapa.
- Par que foi de `envio_indeterminado` → `pronto_para_envio` → `enviado` ou que passou duas vezes por `em_analise` → tempo até envio usa `min(criado_em)` do primeiro `para = 'enviado'`, e tempo por etapa considera cada permanência encerrada.
- Par importado na F6 sem transição `para = 'enviado'` no histórico → não entra na amostra de tempo até envio (evita tempo artificial negativo ou zero).
- Recusas gravadas antes da F5 sem `motivo_recusa` → agrupadas em `nao_informado`.
- Tabela `extracoes_documento` sem registros no período → `custo_ia` (para papéis autorizados) devolve zeros e `por_dia_modelo: []`.
- Consulta por `comercial` → `pendencias_documento` e `custo_ia` vêm `null` e o backend nem sequer executa `SELECT` em `pedido_documentos` nem `extracoes_documento` (provado por RLS).

## Permissões

Conforme tabela D4 da spec 017:

| Bloco do dashboard | gestor | administrativo | comercial |
|---|---|---|---|
| Funil do portal (`eventos_portal`) | sim | sim | sim |
| Pedidos e pares por status × seguradora | sim | sim | sim |
| Tempo até envio, tempo por etapa e parados > N dias | sim | sim | sim |
| Motivos de recusa (agregados, sem observação livre) | sim | sim | sim |
| Pendências de documento (`pedido_documentos`) | sim | sim | não (`null` na API; RLS bloqueia leitura) |
| Custo da IA (`extracoes_documento`) | sim | ver D-F5-1 | não (`null` na API; RLS bloqueia leitura) |

Isolamento multi-tenant garantido por `FORCE ROW LEVEL SECURITY` em todas as tabelas consultadas sob `crm_app`; `crm_publico` não acessa o dashboard.

## Dados pessoais envolvidos

- **Nenhum dado pessoal individual** entra na resposta do dashboard nem nos logs: apenas contagens agregadas, médias/percentis de duração, códigos de status/seguradora/motivo e custos/tokens de IA.
- Observações livres (`pedido_historico.observacao`, `corretor_avisado_obs`) nunca são expostas no dashboard para evitar vazamento de dados pessoais anotados pela equipe.
- Eventos do portal já nascem sem IP e sem dado pessoal (`eventos_portal`, `017e`).
- Testes usam exclusivamente massa de dados fictícia.

## Fonte de dados

Tabelas internas do banco do CRM: `eventos_portal`, `pedidos_cadastro`, `pedido_seguradoras`, `pedido_historico`, `pedido_documentos` (somente `gestor`/`administrativo`) e `extracoes_documento` / orçamento mensal da fase F3 (somente papéis autorizados). Sem integração externa.

## Critérios de aceite

- **Dado** massa fictícia com eventos de portal, pedidos novos e duplicados, pares em vários status, histórico com avisos (`de = para`), recusas e extrações de IA **quando** o gestor consulta `GET /api/cadastros/dashboard` **então** cada número devolvido (funil, pedidos, matriz status × seguradora, tempo até envio, tempo por etapa, parados > N dias, pendências de documento, motivos de recusa e custo da IA) coincide exatamente com a respectiva consulta SQL de referência executada no teste.
- **Dado** um usuário `comercial` **quando** consulta `GET /api/cadastros/dashboard` **então** recebe `200` com o funil, status, tempos, parados e motivos de recusa, mas `pendencias_documento` e `custo_ia` vêm `null`, e a tela oculta esses blocos.
- **Dado** dois tenants A e B com dados distintos **quando** o gestor de A consulta o dashboard **então** nenhum registro de B entra nas somas ou percentis.
- **Dado** um período de 400 dias ou `de > ate` ou `dias_parado = 0` **quando** chama `/api/cadastros/dashboard` **então** recebe `422` `{campo}` sem ecoar valores.
- **Dado** um tenant sem dados no período **quando** consulta o dashboard **então** recebe `200` com zeros e taxas/tempos `null`, sem erro na API nem na tela.
- **Dado** registros de aviso (`de = para`) no histórico de um par **quando** o tempo por etapa é calculado **então** o aviso não quebra nem encurta a duração da etapa.
- **Dado** a tela `/cadastros/dashboard` **quando** o usuário clica em uma célula da matriz status × seguradora **então** navega para `/cadastros` com os filtros correspondentes preenchidos.
- `test_openapi`, `ruff`, `pytest`, `pnpm lint`, `pnpm typecheck` e `vitest` verdes.

## Plano de tarefas

| ID | Responsável | Arquivos | Critério de pronto |
|---|---|---|---|
| `F5-1` | claude (executor) | `backend/alembic/versions/<rev>_dashboard_cadastro.py`, `backend/tests/test_cadastro_dashboard_db.py` | Migração up/down/up (índices de apoio e `motivo_recusa`, se aprovado em D-F5-2); testes de RLS e validação das consultas de referência verdes. |
| `F5-2` | claude (executor) | `backend/app/cadastros/dashboard.py`, `backend/app/cadastros/rotas.py`, `backend/app/cadastros/schemas.py`, `backend/openapi.json`, `frontend/src/api/schema.d.ts`, `backend/tests/test_cadastro_dashboard_api.py` | Rota `GET /api/cadastros/dashboard` com recorte por papel D4, validação de filtros (`422`), teste automatizado batendo cada número com a consulta SQL de referência, isolamento multi-tenant e `test_openapi` verde. |
| `F5-3` | claude (executor) + revisão UI (agy só leitura) | `frontend/src/pages/cadastros/DashboardCadastroPage.tsx`, `frontend/src/pages/cadastros/DashboardCadastroPage.test.tsx`, rotas e subnavegação de `Cadastros` | Tela `/cadastros/dashboard` com filtros, cards KPI, gráficos ECharts, matriz clicável, respeito visual ao papel (`comercial` sem blocos restritos), estados carregando/vazio/erro; `pnpm lint`, `typecheck` e `vitest` verdes. |

## Decisões do usuário (08/12/2026)

1. **D-F5-1:** custo da IA / teto mensal **só para `gestor`**. `administrativo` e `comercial` recebem `custo_ia: null`.
2. **D-F5-2:** `motivo_recusa` obrigatório ao marcar `recusado`, lista fechada: `documentacao_incompleta` (Documentação incompleta), `restricao_cadastral` (Restrição cadastral/financeira), `susep_irregular` (SUSEP irregular), `fora_do_perfil` (Fora do perfil da seguradora), `ja_cadastrada` (Corretora já cadastrada), `outro` (Outro, com texto livre curto).
3. **D-F5-3:** "parado" = **30 dias**, em **dois cartões separados**:
   - **Pedidos parados:** par de cadastro sem mudança de status há 30 dias (consulta 7 com `N = 30`).
   - **Corretoras sem produção:** corretora cadastrada no tenant sem cotação nem venda registrada há 30 dias, a partir dos dados de produção já importados. Só conta quem já tem o cadastro concluído **no Bradesco**, única seguradora com produção importada (decisão de 22/12/2026).
4. **D-F5-4 (decisão do orquestrador, revisável):** o dashboard abre em **Todos** (portal + importado), com filtro para alternar.

## Fora do escopo

- Exportação do dashboard em PDF/Excel ou envio automático por e-mail.
- Rastreamento individual de visitantes, Google Analytics ou Meta Pixel (decisão D5).
- Ranking por comercial ou metas de comissão.
- Leitura de observações livres ou conteúdo de documentos no dashboard.

### Acompanhamento por pedido

A aba Acompanhamento abre Cadastros com os indicadores do dashboard para gestor e administrativo e a matriz das 13 seguradoras cadastradas, com Swiss Re representada pela Bradesco. A célula abre o histórico, a recusa quando houver, o robô Excelsior para quem pode operá-lo e o link do pedido. Em telas pequenas, os pares aparecem como chips.

`GET /cadastros/acompanhamento` pagina 50 pedidos. Aceita `q`, `seguradora`, `status`, `desde`, `ate`, `dias_parado`, `comercial` e `pagina`. Os filtros de par selecionam pedidos com alguma célula correspondente. Cada linha preserva as demais células para mostrar o progresso, e os totais por seguradora e status cobrem todos os pedidos do recorte. A idade usa a última mudança de status e ignora avisos no mesmo status. A sessão aplica RLS por tenant e a matriz do comercial se limita aos pedidos sob sua responsabilidade ou vinculados à sua carteira.
