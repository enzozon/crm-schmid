# Spec 007 — Produção Bradesco e carga de arquivos

- **Status:** rascunho (revisão adversária do Codex aplicada — ver "Triagem da revisão adversária"; decisões do Enzo de 30/11 registradas — ver "Decisões do Enzo")
- **Issue:** #31 (produção e dashboard) e #34 (carga dos arquivos)
- **Tamanho (/maestro):** crítica (dados pessoais do segurado, RLS por carteira, migração, fontes externas)
- **Autor / data:** Claude (executor) — 2026-11-30
- **Base:** requisitos do Enzo (30/11) e `docs/specs/007-producao-bradesco/levantamento-prototipo.md` (levantamento do protótipo; leia antes das regras de parsing).

## Objetivo
Dar ao gestor e a cada comercial a produção Bradesco das corretoras da sua carteira (realizado, objetivo, crescimento e prêmio aceito) em um dashboard interativo, alimentado por importação de arquivos hoje e por API depois, sem que schema e telas dependam da origem.

## Regras de negócio
1. **Fontes plugáveis.** Cada fonte é um adapter `detectar(nome, bytes) -> bool` + `ler(bytes) -> LoteNormalizado` em `backend/app/producao/fontes/`. Fontes do MVP, em ordem de confiança:
   1. `mapa_pdf` — PDF "Mapa de Produção Comercial – Visão Assessoria" (**oficial**). Porta `pdf_mapa_para_bi.py` (pypdf modo layout, régua de 12 colunas pela posição final do número), endurecido: preserva `objM`/`objA`, aceita razão social com dígitos (nome = texto até a 1ª coluna da régua, não até o 1º número), produto fora de `{Auto, Residencial, Demais RE}` gera erro de leitura em vez de virar corretor.
   2. `bi_xlsx` — export Power BI (aba `Export`), leitura posicional, *forward-fill* de A/B; só complementa o Mapa, pela regra de precedência 1.5.
   3. `premio_aceito_xls` — `PremioAceito_AAAA-MM.xls` (BIFF8, `xlrd`), parcela × ramo, com segurado.
   4. (depois) `api_bradesco` — adapter de leitura se o spike #37 aprovar; entra sem migração nova.
   5. **Precedência por métrica (Mapa × BI).** Resolvida na leitura (visão `producao_vigente`), nunca gravando um valor sobre outro; por isso a ordem de carga não muda o resultado. Para a mesma `referencia`, `periodo`, produto e corretor: cada métrica (`realizado`, `objetivo`, `itens`, `pct_cresc_*`) vem do snapshot ativo `mapa_pdf`; o BI só preenche a métrica que o Mapa **não publica** (nulo), nunca um zero oficial. Complemento só entre populações e datas compatíveis: mesma `referencia` exata e mesmo `periodo`; BI de outra data nunca completa o Mapa. O `% obj.` do BI (participação sobre o objetivo do grupo) fica em coluna própria `pct_obj_grupo_bi` e nunca se mistura com `pct_real_obj` do Mapa nem é somado sob filtro. A API devolve a proveniência por valor (`fonte`) e a tela a rotula.
2. **`LoteNormalizado`** é o único contrato entre fonte e banco: `referencia` (data), `grupo[]`, `producao[]`, `parcelas[]`, `avisos[]`. Cada linha de `producao[]` e `parcelas[]` leva `linha_origem` (ordinal da ocorrência no arquivo). O dashboard só lê as tabelas/visões abaixo.
3. **Snapshot por data de referência.** Mapa/BI: referência = "Atualizado até" (BI sem data → informada na importação). Prêmio aceito: referência = 1º dia da competência (do nome do arquivo ou escolhida). Um snapshot é a carga inteira de uma fonte para uma referência.
4. **Importação em duas etapas.**
   1. Upload gera **prévia** (invisível fora do fluxo de importação de gestor e administrativo): contagens, soma, validação da fonte (4.3), referência detectada, avisos, não vinculados e `substitui` (id do ativo que seria substituído, ou nulo).
   2. **Publicação atômica** por `producao_publicar(p_importacao, p_substitui_esperado, p_forcar_motivo)`, numa transação: `SELECT … FOR UPDATE` na prévia; `pg_advisory_xact_lock` da chave (tenant, fonte, referência); confere que a prévia está em `previa`, não expirou e pertence ao tenant; confere que o ativo atual é exatamente `p_substitui_esperado` (outro ativo, ou ativo surgido depois da prévia → **409**); marca o anterior `substituido` e a prévia `ativo` juntos. Qualquer falha desfaz tudo e o ativo anterior continua ativo. O índice único parcial `(tenant_id, fonte, referencia) WHERE situacao='ativo'` fica como última barreira.
   3. **Validação por fonte.** `mapa_pdf`/`bi_xlsx`: para cada `periodo` (mês e ano) e cada produto com linha Total, |Σ corretores − total do grupo| ≤ max(1; 0,1% × |total|) (o módulo vale também para total negativo); `total_confere` por período e produto. `premio_aceito_xls`: não há total oficial → `total_confere = "nao_aplicavel"`; valida só estrutura (cabeçalho completo, competência única, prêmio numérico).
   4. **Forçar.** Total que não confere só publica com `forcar_motivo` (texto ≥ 10 caracteres), gravado na importação e na auditoria. Lote **estruturalmente incompleto** (falta período, produto, página de resumo ou coluna obrigatória) nunca publica, nem forçado (422), e nunca substitui um ativo.
   5. **Expiração.** Prévia não publicada expira em 24 h. `producao_limpar_previas()` apaga fisicamente as linhas de prévias expiradas e descartadas e mantém só os metadados (`situacao='descartado'`); roda no início de cada upload (escopo do tenant da sessão) e pela CLI. Descartar uma prévia apaga suas linhas na hora.
5. **Quem importa:** papéis `gestor` e `administrativo` (decisão 7): ambos importam, confirmam, descartam, veem prévias/histórico e vinculam. "Desenvolvedor" importa com uma conta de papel gestor ou administrativo, ou pela CLI (`python -m app.cli importar-producao <arquivo> --tenant <id>`, roda como `crm_owner` e passa pelas mesmas funções). Nenhum papel novo.
6. **Arquivo original não é guardado** (minimização): guarda-se nome, tamanho e SHA-256. Mesmo SHA-256 já ativo → aviso "arquivo já importado" (pode confirmar mesmo assim).
7. **Valores como vêm:** `% Real/Obj`, `objM`/`objA` e `% Cresc.` são gravados como a fonte publica (pontos percentuais, ex.: `115,4`), sem recálculo. Realizado pode ser negativo; itens pode ser 0 com realizado ≠ 0. Zero publicado é valor, não ausência.
8. **Comparativo 2025 × 2026** (sempre sobre a população visível pela RLS: corretores visíveis presentes em qualquer dos dois anos, pelo responsável atual).
   1. Base pelo `% Cresc. Real` (`pct_cresc_real`; itens: `pct_cresc_itens`) **oficial do Mapa ou do BI** (Mapa prevalece por métrica): `base = v / (1 + cr/100)` quando `cr > -100`. Com `cr ≤ -100`, ignore a taxa e aplique o fallback de 8.2. Sem fallback, a linha fica com base indisponível (`—`).
   2. Sem `cr`: se existe snapshot ativo (Mapa/BI) do **mesmo dia** no ano anterior (corte equivalente real; 29/02 → 28/02), a base é o realizado dele, sem estimativa. Senão, base = realizado do último snapshot do ano anterior × `f`, com `f = dia_do_ano(referencia) / dias_no_ano(ano da referencia)` (366 em ano bissexto; sem data de corte fixa), marcada `base_estimada`: a API devolve `base_fonte = estimativa`, `base_referencia` (data do corte usado) e `fator_estimativa`, e a tela rotula "Estimativa" com essa data e o fator. Sem `cr` e sem snapshot do ano anterior → "sem base", fora dos KPIs.
      - **Última % oficial + dias úteis (issue #93)**: sem `cr` na referência R e sem corte equivalente, se há um BI ativo **A** do mesmo ano, anterior a R, com `cr` (ano) e o fechamento do ano anterior (Mapa 31/12 ou BI ≥ 30/12), base_R = `realizado_A / (1 + cr_A/100)` + produção do ano anterior entre A−1 ano (exclusive) e R−1 ano, rateada por dia útil (seg–sex sem feriados nacionais, Carnaval incluso) a partir do fechamento: dias de dezembro usam o realizado mês de dezembro ÷ dias úteis de 01/12 até o fechamento; os demais, (ano − dezembro) ÷ dias úteis de 01/01 a 30/11. Vale por corretora, por produto e para o grupo (`producao_grupo`); corretora sem base em A cai na regra acima; sem linha no fechamento, incremento 0. A API devolve `base_fonte = ultima_oficial` e `base_referencia = A`; a tela rotula "Estimada: última % oficial (dd/mm/aaaa) + dias úteis de AAAA". Itens seguem a mesma regra com `pct_cresc_itens`.
      - **Mês atual sem `cr`** (sem corte equivalente): base = realizado mês do último snapshot do mesmo mês no ano anterior × dias úteis decorridos no mês ÷ dias úteis do mês (grupo, ou soma das corretoras).
   3. Modo "ano cheio" usa o snapshot `mapa_pdf` ativo com referência 31/12 do ano anterior. Sem ele, vale como ano fechado o `bi_xlsx` ativo com corte a partir de 30/12 do ano anterior (último dia útil incluído; o mais recente entre 30/12 e 31/12): `base_referencia` traz a data de corte e a tela mostra "AAAA ano cheio · BI até dd/mm/AAAA". O Mapa de 31/12 tem precedência (`base_referencia` nula). Sem nenhum dos dois → 409 dizendo o que falta (Mapa de 31/12 ou BI a partir de 30/12) e toggle desabilitado.
   4. Status: `nova` (sem base e v26 > 0), `parou` (base > 0 e v26 ≤ 0; inclui corretor presente só no ano anterior, com v26 = 0), `cresceu` (v26 ≥ base), `caiu` (v26 < base); base indisponível → sem status.
   5. **Cartão "AAAA até <data>"** (escopo grupo, sem busca): mostra o **total publicado do grupo** (`producao_grupo`, Mapa antes de BI), incluindo corretoras novas, e a variação pela `% Cresc. Real` oficial do grupo (`base = total / (1 + cr/100)`, `variacao_fonte = grupo`). Sem `cr` do grupo, a variação vem do recorte "só corretoras comparáveis" (`variacao_fonte = comparaveis`), rotulada na tela; a base segue 8.1–8.2. Numerador e denominador ficam sempre no mesmo conjunto (issue #93): com base do grupo, total do grupo; com base das comparáveis, o cartão mostra a soma das comparáveis (`realizado_atual_fonte = corretoras`). Sem nenhuma base, mostra o total do grupo; sem total do grupo (carteira ou busca), soma todas as linhas visíveis. O recorte comparável fica em `comparaveis_*` (atual, base, variação, quantidade). Mês e itens seguem a mesma regra com o grupo do período/`pct_cresc_itens`. Uma base comparável mista informa o corte ou a estimativa em `base_fonte` e indica a parcela oficial com `usa_crescimento_oficial`. A nota de método informa quando a variação mensal usa estimativa. **Regra alterada em 21/12/2026:** no modo "ano cheio" (8.3) com escopo grupo (sem busca), o indicador principal também passa a usar o total publicado do grupo (`producao_grupo` de R e do fechamento do ano anterior, `variacao_fonte = grupo`), devolvendo sempre o crescimento das "mesmas corretoras" em `comparaveis_variacao_pct`; quando algum dos anos não tem total publicado do grupo, cai para "mesmas corretoras" (`variacao_fonte = comparaveis`, `realizado_atual_fonte = corretoras`).
9. **Vínculo com a Carteira (`corretores`):**
   1. Prêmio aceito: `CPF/CNPJ Corretor` canônico (só dígitos, zeros preservados) = `corretores.documento` do mesmo tenant.
   2. Mapa/BI (só nome cortado em 32 chars): candidatos = **união** de (a) corretores da Carteira cujo documento está num PA já importado cujo nome normalizado tem os mesmos 32 primeiros chars e (b) corretores com `left(nome, 32)` normalizado igual. Exatamente um candidato → vincula.
   3. De-para salvo (`vinculos_producao`) resolve a ambiguidade: vale quando o corretor dele está na união ou a união é vazia. Se a união tem outro corretor que não o do de-para (ex.: corretor cadastrado depois), a linha fica **não vinculada** com aviso "de-para em conflito" na prévia.
   4. Cada **ocorrência** é uma linha própria (`linha_origem`). No Mapa, prefixos repetidos exigem escolha por ocorrência. No BI, a prévia aplica o mesmo vínculo a todas as ocorrências quando a chave resolve para um só corretor pelas regras 2 e 3. Com múltiplos candidatos para uma chave repetida, a escolha é manual por ocorrência. Títulos e cabeçalhos repetidos do BI ficam fora da produção e da conferência.
   5. Não vinculada: `corretor_id` nulo; entra nos totais só para quem vê não vinculados (regra 12). O gestor ou o administrativo escolhe o corretor (grava o de-para para importações futuras) ou deixa pendente.
   6. **Remapeamento histórico** só com escopo explícito: `producao_vincular(p_chave, p_corretor, p_importacoes uuid[])` altera só as linhas das importações listadas (nunca "todas" implícito) e grava em `auditoria_producao` quem, quando, chave, corretor anterior → novo, escopo e quantidade de linhas.
   7. Ao publicar PA, o sistema grava de-paras para os nomes resolvidos por documento no lote usando a mesma chave de 32 caracteres persistida para o BI. A união de candidatos da regra 2 deve ter um só corretor. Uma colisão impede a gravação e invalida o de-para automático anterior. O de-para manual é preservado e segue a regra 3. Na prévia do BI, um de-para automático com múltiplos candidatos continua pendente.
   8. **PA pendente** (documento sem corretor na Carteira): depois do cadastro (spec 006), `producao_revincular_documento(p_documento)` liga as parcelas e resumos pendentes daquele documento canônico no tenant da sessão, sem reimportar, com auditoria. A importação nunca cria corretor.
10. **Produto:** `auto`, `residencial`, `demais_re` (+ `total`). No prêmio aceito, `AUT` → `auto`; `RE` → pelo de-para `Ramo Interno` (decisão 2: o gestor cadastra em `/ramos-internos` a partir de lista oficial do Bradesco; enquanto isso, PA mostra só `Auto` × `RE`); código sem de-para → `re_sem_classificacao`.
11. **Alertas:** produção negativa (período) e queda de prêmio aceito (média das 3 competências anteriores > R$ 5.000 e atual < 70% da média) — limiares decididos (decisão 5: 3 meses / > R$ 5 mil / < 70%) em constante única, ajustável depois. Insights: os 6 do protótipo, máx. 5 exibidos, calculados só sobre linhas visíveis.
12. **Agregados respeitam a carteira.** Totais, denominadores (`% do total`, pareto, concentração), rankings, posições e insights são calculados **só sobre as linhas visíveis** ao usuário. Comercial não lê `producao_grupo` nem totais do grupo (decisão 1: sem exceção). Gestor e administrativo veem o grupo inteiro, com não vinculados.
13. **Só PA, sem Mapa/BI.** Sem snapshot de PEL na referência: evolução e parcelas de PA aparecem; métricas de PEL (realizado, objetivo, itens, ranking, pareto, comparativo) ficam indisponíveis (`—`), sem desenhar gráfico de produção com PA (PEL ≠ PA, levantamento §4.4).

## Modelo de dados
Migração `0004_producao`. Todas as tabelas com `tenant_id`, `ENABLE` + `FORCE ROW LEVEL SECURITY`, FKs compostas `(tenant_id, …)` e funções `app_current_usuario()`/`app_current_papel()` como initplan, padrão da 0003. Valores em `numeric(14,2)`; percentuais em `numeric(9,2)`.

| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| importacoes_producao | id | uuid | não | PK |
| | fonte | enum `fonte_producao` (`mapa_pdf`,`bi_xlsx`,`premio_aceito_xls`,`api_bradesco`) | não | |
| | referencia | date | sim | nula só em `previa` sem data |
| | situacao | enum (`previa`,`ativo`,`substituido`,`descartado`) | não | índice único parcial `(tenant_id, fonte, referencia) WHERE situacao='ativo'` |
| | substitui_esperado | uuid | sim | ativo visto na prévia; conferido na publicação |
| | arquivo_nome, arquivo_sha256, arquivo_bytes | text, text, int | sim | nome do arquivo nunca em log |
| | resumo | jsonb | não | contagens, soma, `total_confere` por período/produto, avisos (sem nomes de segurado) |
| | forcar_motivo | text | sim | obrigatório quando publicou com total divergente |
| | importado_por, importado_em, expira_em, confirmado_em, substituido_por | uuid, timestamptz ×3, uuid | parcial | |
| producao_grupo | importacao_id, produto, periodo (`mes`,`ano`) | uuid, enum, enum | não | PK composta; resumo da página 1 / linha Total |
| | realizado, objetivo, pct_real_obj, itens, pct_cresc_itens, pct_cresc_real | numeric/int | sim (exceto realizado) | como vem |
| producao_corretor | id | bigint identity | não | PK |
| | importacao_id | uuid | não | FK, `ON DELETE CASCADE` |
| | linha_origem | int | não | `UNIQUE (importacao_id, linha_origem, produto, periodo)` — identidade por ocorrência |
| | corretor_id | uuid | sim | FK `corretores`; nulo = não vinculado; índice `(tenant_id, corretor_id)` |
| | chave_origem, nome_origem | text | não | nome normalizado 32 chars / texto lido; índice `(tenant_id, chave_origem)` (não único) |
| | produto, periodo | enum | não | |
| | realizado, objetivo, pct_real_obj, itens, pct_cresc_itens, pct_cresc_real, pct_obj_grupo_bi | numeric/int | sim | só quando a fonte traz; nulo ≠ zero |
| premio_aceito_parcelas | id | bigint identity | não | PK; **sem SELECT para `crm_app`** |
| | importacao_id, corretor_id, linha_origem | uuid, uuid, int | não / sim / não | `UNIQUE (importacao_id, linha_origem)` |
| | competencia | date | não | 1º dia do mês |
| | documento_corretor, bp_corretor, nome_corretor | text | sim | do arquivo; documento canônico |
| | sucursal, ramo, ramo_interno, apolice, item, sub_fatura, endosso, endosso_certificado, proposta, parcela | text/int | sim | texto onde há zero à esquerda |
| | premio | numeric(14,2) | não | prêmio ausente/não numérico = erro de leitura da linha |
| | segurado_nome | text | sim | **dado pessoal**; nulo após retenção |
| premio_aceito_corretor | importacao_id, linha | uuid, bigint identity | não | resumo sem dado pessoal, gerado na prévia a partir das parcelas |
| | corretor_id, documento_corretor, competencia, produto | uuid, text, date, enum | sim / não | |
| | premio, parcelas, apolices | numeric, int, int | não | base de KPIs, evolução, alertas e `/nao-vinculados` |
| vinculos_producao | tenant_id, chave_origem | text | não | PK; de-para nome 32 → corretor (importações futuras) |
| | corretor_id, criado_por, criado_em | uuid, uuid, timestamptz | não | |
| auditoria_producao | id, tenant_id, usuario_id, acao, alvo, detalhe, criado_em | … | — | publicar, forçar, vincular, revincular, ler parcelas (sem termo de busca nem segurado); só INSERT via funções |
| ramos_internos | tenant_id, codigo | int | não | PK; de-para `Ramo Interno` → produto |

**Duplicatas de parcela.** Não há deduplicação automática: cada linha do arquivo é preservada (`linha_origem`). A prévia avisa linhas com a mesma identidade (`sucursal, apolice, item, sub_fatura, endosso, endosso_certificado, parcela, ramo_interno`) e linhas com `apolice` ou `parcela` ausentes; o gestor decide publicar. A identidade real (inclusive múltiplas coberturas na mesma parcela) só será fixada depois de conferir um arquivo real fora do repo (decisão 8); até lá, soma-se tudo o que o arquivo traz, como o relatório do Bradesco.

### RLS e privilégios
- **Só snapshots ativos na leitura operacional.** Toda política de SELECT de `producao_grupo`, `producao_corretor` e `premio_aceito_corretor` exige `EXISTS (importação do mesmo tenant com situacao='ativo')`, exceto para os papéis `gestor` e `administrativo`, que leem também prévias e histórico (só usados nas rotas de importação/histórico, de gestor e administrativo; decisão 7).
- **Linhas por corretor** (`producao_corretor`, `premio_aceito_corretor`): `tenant_id = app_current_tenant() AND (papel IN ('gestor','administrativo') OR (corretor_id IS NOT NULL AND EXISTS (corretor visível pela política de corretores)))`. Não vinculada (`corretor_id` nulo) só para gestor/administrativo.
- **`producao_grupo`**: SELECT só para gestor e administrativo (regra 12; decisão 1).
- **`premio_aceito_parcelas`**: `REVOKE SELECT … FROM crm_app`. Leitura só por `producao_parcelas_ler(p_corretor, p_competencia, p_busca, p_limite, p_offset)` SECURITY DEFINER, no padrão de `dados_bancarios_ler` da 0003: valida sessão ativa, tenant, visibilidade do corretor (mesma regra de `corretores_ver`) e importação `ativo`; devolve no máximo 50 linhas e audita o acesso. Parcelas não vinculadas nunca expõem segurado.
- **`importacoes_producao`**: SELECT para os papéis internos só de `ativo` (referência/"atualizado até"); prévias e histórico só gestor e administrativo.
- **Escrita.** Toda política de INSERT/UPDATE exige `tenant_id = app_current_tenant()` em `USING` **e** `WITH CHECK`, além de `(SELECT app_current_papel()) IN ('gestor','administrativo')` (exceto `ramos_internos`, que exige `'gestor'`); INSERT de linhas só em importação `previa` do mesmo tenant. Mudança de `situacao` e de `corretor_id` em linhas já gravadas só pelas funções (`producao_publicar`, `producao_vincular`, `producao_revincular_documento`, `producao_limpar_previas`). DELETE sem privilégio para `crm_app`.
- **Funções SECURITY DEFINER:** validam sessão (usuário ativo), papel e que todo alvo (importação, corretor, chave) pertence ao tenant da sessão; `SET search_path = pg_catalog, public, pg_temp`; `REVOKE EXECUTE … FROM PUBLIC`; `GRANT EXECUTE` a `crm_app` só para `producao_publicar`, `producao_vincular`, `producao_revincular_documento`, `producao_parcelas_ler` e `producao_limpar_previas` (esta limitada ao tenant da sessão); `producao_anonimizar_vencidos` só `crm_owner`. A política ampla de `crm_owner` (padrão 0003) só serve às funções e à CLI, que sempre filtram por tenant explícito.
- Migração reversível: `downgrade` remove tabelas, visões, enums e funções (perde a produção importada; reimportável dos arquivos).

## Contrato da API
Todas exigem sessão (401). Prefixo `/producao`. Fora da carteira: **404**. Parâmetros comuns: `referencia` (default = último snapshot ativo de `mapa_pdf`, senão `bi_xlsx`), `periodo=mes|ano`, `produto=auto|residencial|demais_re`, `competencia_pa` (default = última competência ativa), `busca` (nome da corretora). Respostas da produção levam `Cache-Control: no-store`.

| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| GET | `/referencias` | internos | — | `{mapa: Ref[], bi: Ref[], premio: Competencia[], atual: Ref}` (só ativos) | — |
| GET | `/visao-geral` | internos (RLS) | comuns | `VisaoGeral` (kpis, ranking, mix, pareto, heatmap, treemap, insights, alertas; valores com `fonte`) | 422 |
| GET | `/evolucao` | internos (RLS) | `produto`, `corretor_id?` | `{serie: [{competencia, auto, re}]}` | 404 |
| GET | `/corretoras` | internos (RLS) | comuns, `ordem=<coluna>:<asc\|desc>` | `{itens: LinhaCorretora[], total}` (com sparkline) | 422 |
| GET | `/corretoras.csv` | internos (RLS) | idênticos a `/corretoras` | CSV UTF-8 BOM, `;`, vírgula decimal, mesma ordem e filtros da tabela; cabeçalho traz referência, período e competência PA; sem segurado | 422 |
| GET | `/corretoras/{corretor_id}` | quem vê o corretor | `referencia`, `periodo` | `FichaCorretora` (KPIs, produção por produto mês × ano, posição no ranking visível) | 404 |
| POST | `/corretoras/{corretor_id}/parcelas/consulta` | quem vê o corretor | corpo `{competencia, busca?, pagina}` (busca por segurado/apólice no corpo, nunca na URL) | `{itens: Parcela[], total, resumo}` — **único lugar com `segurado_nome`** | 404, 422 |
| GET | `/comparativo` | internos (RLS) | `referencia`, `modo=proporcional\|ano_cheio`, `produto`, `busca` | `Comparativo` (kpis, por produto, altas/quedas, linhas com `base_estimada`/`base_indisponivel`) | 409 base ausente |
| GET | `/comparativo.csv` | internos (RLS) | idênticos a `/comparativo` | CSV com `Base estimada` e `Base indisponível` | 409 |
| POST | `/importacoes` | gestor, administrativo | multipart `arquivo` (≤ 20 MB; `.pdf .xlsx .xls`), `referencia?` | `Previa` 201 | 403, 413, 415, 422 (fonte não reconhecida / leitura falhou, sem eco de conteúdo) |
| POST | `/importacoes/{id}/confirmar` | gestor, administrativo | `{referencia?, substitui_esperado, vinculos: [{linha_origem, corretor_id}], forcar_motivo?}` | `Importacao` | 403, 404, 409 (não é prévia / expirou / ativo mudou / total não confere sem `forcar_motivo`), 422 (estrutura incompleta) |
| DELETE | `/importacoes/{id}` | gestor, administrativo | — | 204 (só prévia) | 403, 404, 409 |
| GET | `/importacoes` | gestor, administrativo | `fonte?`, `pagina` | `{itens: Importacao[], total}` | 403 |
| GET | `/vinculos` | gestor, administrativo | — | `Vinculo[]` | 403 |
| PUT | `/vinculos` | gestor, administrativo | `{chave_origem, corretor_id, importacoes: uuid[]}` (vazio = só futuras) | `{vinculo, linhas_alteradas}` | 403, 404, 422 |
| POST | `/vinculos/reprocessar` | gestor, administrativo | `{documento}` | `{linhas_alteradas}` | 403, 404, 422 |
| GET | `/nao-vinculados` | gestor, administrativo | `referencia?`, `competencia_pa?` | `[{chave_origem, linha_origem, nome_origem, documento?, realizado_ano, premio_pa}]` (sem segurado) | 403 |
| GET / PUT | `/ramos-internos` | GET internos, PUT gestor | `[{codigo, produto}]` | lista | 403, 422 |

- `Previa`: id, fonte, referencia (detectada ou nula), contagens (corretoras, linhas, parcelas), soma, `total_confere` por período/produto ou `nao_aplicavel`, `estrutura_completa`, `substitui` (ativo que será substituído), `expira_em`, `nao_vinculados[]`, `duplicatas`, `avisos[]`. Nunca traz segurado.
- Logs e observabilidade: middleware não registra corpo nem parâmetros de `/parcelas/consulta`, `/importacoes` e `/vinculos`; erros de parsing citam só arquivo/linha/coluna, nunca o conteúdo da célula; exceções dessas rotas são registradas sem `args`/mensagem original.
- Schemas Pydantic em `backend/app/producao/schemas.py`; OpenAPI regenerado e `frontend/src/api/schema.d.ts` atualizado.

## Telas
Visual **Grafite Pro** (tokens já no repo, tema claro/escuro) + **Apache ECharts 5** (renderer `svg`) para gráficos; sparklines em SVG inline. Item "Produção" no `AppShell` para os papéis internos; "Importar", "Histórico" e "Não vinculados" para gestor e administrativo.
- **Visão geral** (`/producao`): barra fixa com `Mês/Ano`, **referência Mapa/BI** (snapshots ativos, mais recente por padrão; permite abrir um BI antigo como 30/12/2025), produto, competência PA (padrão: a mais recente) e busca; **chips** removíveis + "Limpar filtros"; hero + 5 KPIs ("atualizado até" sempre visível; comercial vê "sua carteira", sem total do grupo); ranking empilhado (Top 15/30), mix, insights, evolução PA, pareto (linha 80%), heatmap Top 20 × produto, treemap produto → corretora, tabela "Pede atenção". Valor complementado pelo BI leva rótulo "BI". **Cross-filter**: clique no mix filtra produto; clique na evolução escolhe a competência. **Drill-down**: ranking, heatmap, treemap e alertas abrem a Ficha.
- **Corretoras** (`/producao/corretoras`): competência PA padrão = a mais recente; tabela ordenável (`aria-sort`), barra de mistura, colunas por produto, total, itens, `% obj.` (Mapa) ou "% do objetivo do grupo" (BI), aceito, tendência, status; mesmos chips; botão CSV com os mesmos filtros e ordem; linha abre a Ficha.
- **Ficha** (`/producao/corretoras/:id`): cabeçalho (nome, documento mascarado, link para a Carteira), KPIs, evolução PA, produção por produto, **parcelas aceitas** com segurado (paginada, busca por segurado/apólice enviada no corpo). Sem CSV.
- **Comparativo** (`/producao/comparativo`): seletor de **referência Mapa/BI** (como na Visão geral), toggle proporcional/ano cheio (desabilitado sem base), KPIs (cartão com total do grupo e rótulo da fonte da base: % oficial, corte real ou "Estimativa"; "% do objetivo" usa o `pct_real_obj` publicado do grupo, ano e mês, no escopo grupo sem busca), por produto (total do grupo por produto com a base pela % oficial do produto, `fonte=grupo`; sem ela, recorte comparável, `fonte=comparaveis`, rotulado no gráfico), altas/quedas, tabela com `*` em base estimada e `—` em base indisponível, nota de método, CSV.
- **Importar** (`/producao/importar`, gestor e administrativo): dropzone multiarquivo, fila com progresso, prévia por arquivo (contagens, soma, total confere por período/produto, duplicatas, aviso de substituição e de expiração), seletor de referência quando ausente, vincular não vinculados por ocorrência (combobox da Carteira), campo de motivo ao forçar, Gravar/Descartar. 409 → "a produção mudou desde a prévia; gere a prévia de novo".
- **Histórico** (`/producao/historico`, gestor e administrativo): quando, quem, fonte, referência, arquivo, conteúdo, situação, motivo de forçar; filtro por fonte.
- **Estados vazios:** sem snapshot → card "Nenhuma produção importada" (gestor e administrativo veem CTA Importar; comercial vê "Aguarde a importação"); comercial sem corretores vinculados → "Nenhuma corretora da sua carteira na produção"; só PA → PEL com `—` e aviso "Produção (Mapa/BI) não importada para esta data"; sem PA → placeholder na evolução e na Ficha; sem base → "Falta a base do ano anterior". Carregando: skeleton; erro: mensagem + tentar de novo.

## Casos de borda
- Razão social com dígitos ("2000", "3M") → nome correto pela régua (fixture cobre).
- Coluna vazia que colide na régua → aviso na prévia, não grava valor em coluna errada.
- Produto novo no PDF → erro de leitura na prévia, nada gravado.
- BI sem data → referência obrigatória no confirmar (422 sem ela).
- PA com nome `PremioAceito.xls` sem competência → escolhida na prévia.
- `Ramo Inteno`/`Ramo Interno` (com e sem typo) aceitos; inteiros como `120.0` normalizados; CPF/CNPJ com zero à esquerda preservado.
- Dois corretores com o mesmo prefixo de 32 chars → nunca vínculo automático; de-para salvo em conflito com corretor novo → não vinculado + aviso.
- Duas linhas do Mapa com o mesmo prefixo, produto e período → duas ocorrências gravadas, nenhuma rejeitada.
- BI e Mapa da mesma referência, em qualquer ordem de carga → mesmo resultado (regra 1.5); zero do Mapa não é substituído pelo BI.
- Comercial que perde um corretor (troca de carteira) → deixa de ver a produção dele, inclusive histórica (RLS pelo responsável atual); o novo responsável passa a ver.
- `Realizado` negativo → aparece no ranking como negativo e no alerta; pareto ignora ≤ 0.
- Total do grupo negativo → tolerância pelo módulo.
- Confirmações simultâneas da mesma fonte + referência, ou confirmação de prévia antiga depois de outra publicação → uma publica, a outra recebe 409; nenhuma linha some, o histórico fica íntegro.
- Prévia expirada → 409 no confirmar; linhas apagadas pela limpeza.
- PA cujo documento não está na Carteira → pendente; cadastrado depois → `/vinculos/reprocessar` liga sem reimportar.
- `cr ≤ -100`, ano bissexto, corretor só no ano anterior → regra 8.

## Permissões
| Ação | Comercial | Administrativo | Gestor |
|---|---|---|---|
| Dashboard, Corretoras, Comparativo, CSV (snapshots ativos) | só carteira, totais e rankings da carteira (decisão 1) | tudo, com não vinculados | tudo, com não vinculados |
| Ficha e parcelas com segurado | só carteira | tudo (vinculadas) | tudo (vinculadas) |
| Ver não vinculados e de-paras | não | sim | sim |
| Importar, confirmar, descartar, histórico, prévias | não | sim (decisão 7) | sim |
| Alterar vínculos e reprocessar | não | sim (decisão 7) | sim |
| De-para de ramo (`/ramos-internos`) | não | não (só leitura) | sim |

Garantido no banco (RLS, grants e funções) e na API, com testes como `crm_app` sobre **duas carteiras e dois tenants**: comercial A não vê linhas do corretor de B (produção, resumo PA, parcelas, segurado); linha não vinculada invisível ao comercial; prévia/substituído invisível ao comercial e visível a gestor e administrativo; tenant 2 não vê nada do tenant 1, nem pelas funções; GUC forjado não muda nada; comercial não insere/atualiza nenhuma tabela nem executa as funções de escrita; administrativo importa, publica, descarta e vincula pelas funções, mas não altera `ramos_internos`; `crm_app` não tem SELECT em `premio_aceito_parcelas` nem EXECUTE em `producao_anonimizar_vencidos`.

## Dados pessoais envolvidos
- **Segurado** (`segurado_nome`): finalidade = conferir parcelas com a corretora. Visível só na Ficha, a quem vê o corretor, pela função auditada. Nunca em URL, log, CSV, prévia, `resumo`, mensagens de erro, telemetria nem métricas.
- **Retenção (decisão 6):** anular `segurado_nome` 5 anos após a competência (mesmo prazo da Carteira), mantendo apólice e valores; `producao_anonimizar_vencidos()` pela CLI `anonimizar-producao`, em todas as situações do lote (ativo, substituído, prévia). A regra vale também **na ingestão**: reimportar competência já vencida grava o segurado nulo. Prévia/descartado têm linhas apagadas em até 24 h (regra 4.5). Agendamento da rotina junto com o staging (#15).
- **Corretor** (documento, nome): documento mascarado em listas e CSV; completo só na Ficha.
- Logs da importação: fonte, referência, contagens e duração; nunca nomes, documentos, conteúdo de célula ou nome de arquivo do usuário.
- Fixtures **100% fictícias** em `backend/tests/fixtures/producao/`: PDF gerado por script (reportlab ou PDF mínimo escrito à mão) no layout do Mapa, `.xlsx` BI e `.xls` PA gerados com nomes, CPF/CNPJ válidos e segurados inventados (um deles com o marcador `SEGURADO-MARCADOR-TESTE`). Dados reais nunca no repo, prints, logs ou prompts.

## Fonte de dados
- Bradesco, arquivos baixados manualmente pelo gestor: Mapa (PDF, diário/mensal), BI (`.xlsx`, mensal, sai do ar ~dia 30), Prêmio Aceito (`.xls`, mensal, portal limita 3 meses por consulta).
- BI: aba `Export` com 9 colunas (identificação do grupo, da corretora e do produto, seguidas dos blocos mês e ano de realizado, percentual do objetivo e itens) ou 13 colunas (com quatro percentuais de crescimento). O layout de 9 colunas deixa os crescimentos nulos e, sem data no conteúdo, usa a data completa `AAAA-MM-DD` do nome. Se a referência ficar ausente, é obrigatória na confirmação. Totais duplicados do grupo para o mesmo período e produto invalidam o arquivo. No layout de 9 colunas, quando o total do grupo confere no período, os segmentos ausentes são preenchidos com a soma das corretoras, sem % do objetivo (#376).
- Histórico: importar meses passados é suportado (cada arquivo vira um snapshot da sua referência).
- API: adapter futuro conforme spike #37.
- Dependências novas no backend: `pypdf`, `openpyxl`, `xlrd`; no frontend: `echarts`.

## Critérios de aceite
- **Dado** um PDF fictício do Mapa **quando** o gestor importa **então** a prévia mostra referência, contagens, `objM`/`objA` lidos e `total confere ✓` por período/produto, e nada aparece no dashboard de nenhum papel (nem por SQL como comercial) antes de confirmar.
- **Dado** um snapshot ativo do Mapa de 20/11 **quando** o gestor ou o administrativo confirma outro arquivo da mesma referência **então** o anterior fica `substituido` no histórico e o dashboard usa só o novo.
- **Dado** duas prévias da mesma referência **quando** ambas são confirmadas em paralelo, ou a mais antiga depois da outra **então** uma publica, a outra recebe 409 e o ativo, as linhas e o histórico ficam íntegros.
- **Dado** uma falha no meio da publicação (injetada no teste) **quando** a transação aborta **então** o ativo anterior continua ativo e nenhuma linha da prévia fica visível.
- **Dado** total que não confere **quando** confirma sem `forcar_motivo` **então** 409; com motivo publica e audita; lote estruturalmente incompleto → 422 mesmo forçado.
- **Dado** um `.xls` PA com CPF/CNPJ de corretores da Carteira **quando** confirmado **então** os resumos e parcelas ficam ligados aos corretores certos sem intervenção; PA traz `total_confere = nao_aplicavel`.
- **Dado** parcelas de um documento fora da Carteira **quando** o corretor é cadastrado e o gestor ou o administrativo reprocessa **então** elas passam a apontar para ele sem nova importação.
- **Dado** um nome de 32 chars que bate com dois corretores **quando** importado **então** fica não vinculado e aparece na prévia; **quando** o gestor ou o administrativo vincula com escopo de importações **então** só as linhas dessas importações mudam e a auditoria registra.
- **Dado** BI e Mapa da mesma referência **quando** importados nas duas ordens **então** o dashboard é idêntico, o Mapa prevalece, o zero oficial fica e o valor do BI aparece rotulado.
- **Dado** um comercial A **quando** abre Visão geral, Corretoras, Comparativo, Evolução, os dois CSVs ou a Ficha/parcelas de um corretor de B (API ou SQL direto como `crm_app`) **então** não vê os dados de B / 404, e totais, rankings e percentuais consideram só a carteira de A.
- **Dado** um corretor transferido de A para B **quando** ambos consultam **então** A deixa de ver e B passa a ver, inclusive o histórico.
- **Dado** um usuário do tenant 2 **quando** consulta rotas ou chama as funções com ids do tenant 1 **então** 404 / nada retornado.
- **Dado** linhas não vinculadas **quando** um comercial consulta **então** elas não aparecem; **quando** o gestor ou o administrativo consulta **então** aparecem (sem segurado).
- **Dado** um comercial **quando** chama `POST /importacoes`, `PUT /vinculos`, `GET /importacoes`, faz INSERT direto ou executa as funções de escrita **então** 403 / erro de privilégio; `crm_app` não lê `premio_aceito_parcelas` diretamente.
- **Dado** um administrativo **quando** importa, confirma, descarta, vê o histórico e vincula (API e funções como `crm_app`) **então** funciona como para o gestor; **quando** chama `PUT /ramos-internos` ou escreve direto em `ramos_internos` **então** 403 / erro de privilégio.
- **Dado** uma importação e uma busca com `SEGURADO-MARCADOR-TESTE` **quando** se inspecionam logs, URLs, CSV, prévia, `resumo` e mensagens de erro **então** o marcador não aparece; a resposta de parcelas tem `Cache-Control: no-store`.
- **Dado** `% Real Obj` = `115,4` na fonte **quando** exibido **então** mostra 115,4% (sem recálculo).
- **Dado** Mapa com `% Cresc. Real` **quando** abre o Comparativo proporcional **então** a base é `v / (1 + cr/100)`; sem `cr` aparece com `*` e fração por 365/366; `cr ≤ -100` aparece com `—` fora dos KPIs; corretora que parou aparece como `parou`; modo ano cheio usa o snapshot de 31/12 (ou, sem Mapa de 31/12, o BI com corte a partir de 30/12, com a data de corte na tela).
- **Dado** só PA importado **quando** abre `/producao` **então** evolução e parcelas de PA aparecem e as métricas de PEL mostram `—`.
- **Dado** uma prévia de 25 h **quando** roda a limpeza **então** suas linhas somem e o confirmar devolve 409.
- **Dado** competência mais antiga que o prazo de retenção **quando** reimportada **então** `segurado_nome` fica nulo.
- **Dado** nenhum snapshot **quando** qualquer papel abre `/producao` **então** vê o estado vazio do seu papel.
- **Dado** a migração 0004 **quando** roda upgrade, downgrade e upgrade **então** termina sem erro.

## Fora do escopo
- Robô de captura diária (#38) e disparos automáticos (#39): só issues.
- Adapter de API Bradesco (depende do spike #37).
- Segmentação P/M/G (adiada, decisão 4), agenda inteligente, campanhas, recompensas.
- Guardar o arquivo original importado.
- Criar corretor a partir da importação.

## Triagem da revisão adversária
Revisão do Codex (`p31adv`) sobre esta spec e o levantamento. Itens sobre `matriz-endpoints.md` ficam para outra tarefa.

| Apontamento | Decisão | Motivo |
|---|---|---|
| ALTA — RLS lê prévias/substituídos/descartados | Aplicado: leitura operacional só de ativos; prévia/histórico só gestor e administrativo (RLS e rotas; decisão 7) | Prévia não validada não pode vazar por SQL direto |
| ALTA — segurado legível se `crm_app` tiver SELECT na tabela | Aplicado: SELECT revogado; resumo `premio_aceito_corretor` sem dado pessoal; parcelas só por `producao_parcelas_ler` (padrão `dados_bancarios_*` da 0003) | Defesa no banco, não só no endpoint |
| ALTA — de-para tem prioridade sobre colisão; UNIQUE rejeita linhas legítimas; remapear é retroativo | Aplicado: candidatos pela união, de-para em conflito vira pendente, identidade por `linha_origem`, remapeamento com escopo explícito e auditoria | Evita vínculo errado silencioso e perda de linha |
| ALTA — escrita sem escopo completo; `crm_owner` amplo | Aplicado: tenant em USING e WITH CHECK, funções validam sessão/tenant, `search_path` fixo, EXECUTE só ao necessário | Mesmo padrão endurecido da 0003 |
| ALTA — agregados do grupo para o comercial | Aplicado: padrão = só carteira visível; confirmado pelo Enzo (decisão 1) | Em grupo pequeno, a diferença revela produção alheia |
| ALTA — publicação não atômica | Aplicado: `producao_publicar` com trava, ativo esperado, 409 e rollback | Corrida não pode trocar o lote anunciado |
| ALTA — chave de parcela com NULL e sem sucursal/subfatura | Aplicado: sem deduplicação automática, linhas preservadas, aviso de duplicata; identidade real após conferência com arquivo real (decisão 8) | Não somar duas vezes nem descartar pagamento |
| MÉDIA — busca de segurado na URL e logs | Aplicado: busca no corpo (POST), `no-store`, logs sem corpo/células, teste com marcador | Termo de busca é dado pessoal |
| MÉDIA — "só preenche o que o Mapa não traz" ambíguo | Aplicado: precedência por métrica na leitura, zero oficial preservado, proveniência, mesma referência/período | Resultado independe da ordem de carga |
| MÉDIA — total confere sem escopo; PA; `forcar` | Aplicado: validação por fonte/período/produto, PA `nao_aplicavel`, `forcar_motivo` auditado, incompleto nunca publica | Contrato de confirmação verificável |
| MÉDIA — administrativo lê não vinculados mas 403 na rota | Aplicado: matriz fixada pela decisão 7 (lê tudo e não vinculados, importa, confirma e vincula como o gestor; só o de-para de ramo fica com o gestor), rotas e testes alinhados | Coerência RLS × API |
| MÉDIA — PA pendente sem reprocessamento | Aplicado: `producao_revincular_documento` + `/vinculos/reprocessar`, com teste | Cadastro posterior sem reimportar |
| MÉDIA — parâmetros de rota incompletos | Aplicado: `competencia_pa`/`busca` em todas; CSV com os mesmos filtros e ordem; teste de paridade | Tela, gráfico e CSV iguais |
| MÉDIA — crescimento ≤ −100%, base ausente, bissexto, corretor só no ano anterior | Aplicado: regra 8 detalhada e critérios de aceite | Sem divisão por zero nem população implícita |
| MÉDIA — retenção aberta; reimportação repõe nome; prévia sem limpeza | Aplicado: proposta 5 anos também na ingestão e em todas as situações; limpeza física em 24 h; confirmado na decisão 6 | Minimização do dado pessoal |
| MÉDIA — critérios de aceite sem casos críticos | Aplicado: troca de responsável, 2º tenant, evolução, CSVs, funções, grants, corrida e rollback | Prova o isolamento e a atomicidade |
| BAIXA (levantamento §2) — fallback desenha PEL com PA | Aplicado: regra 13, estado vazio e critério; nota no levantamento | PEL ≠ PA |

## Decisões do Enzo (30/11/2026)
1. **Totais do grupo para o comercial.** Mantido o padrão: o comercial vê só a carteira dele (totais, `% obj.`, rankings e percentuais sobre a carteira); total e `% Real/Obj` do grupo só para gestor e administrativo. Motivo: em grupo pequeno, total do grupo menos a carteira revelaria a produção das outras carteiras.
2. **De-para `Ramo Interno`.** O gestor cadastra na tela (`/ramos-internos`) a partir de uma lista oficial do Bradesco; enquanto isso, PA mostra só `Auto` × `RE` e códigos sem de-para ficam "RE sem classificação".
3. **`objM`/`objA` por corretor.** Gravar sempre que vier e exibir `% obj.` por corretor só quando a fonte é o Mapa; o `% obj.` do BI aparece como "% do objetivo do grupo", em coluna própria, e não é somado sob filtro.
4. **Segmentação P/M/G.** Adiada; quando decidir, usar PEL acumulado do ano com faixas configuráveis pelo gestor (ex.: P < R$ 50 mil, M < R$ 250 mil, G ≥), calculadas na consulta, sem coluna nova.
5. **Limiar de queda do prêmio aceito.** 3 meses / > R$ 5 mil / < 70% (reage mais rápido), em constante única para ajustar depois.
6. **Retenção do nome do segurado.** Anular `segurado_nome` 5 anos após a competência (mesmo prazo da Carteira), também na reimportação de competência vencida e em lotes substituídos; manter apólice e valores; rotina pela CLI, agendamento com o staging (#15).
7. **Papel administrativo.** O administrativo **também importa**: gestor e administrativo importam, confirmam, descartam, veem prévias/histórico e vinculam (inclusive reprocessar documento). O administrativo lê toda a produção ativa, os não vinculados e os de-paras e vê parcelas com segurado de corretores vinculados. O de-para de ramo (`PUT /ramos-internos`) segue só com o gestor (decisão 2).
8. **Identidade da parcela.** Até confirmar com um arquivo real (conferido fora do repo), preservar todas as linhas e só avisar duplicatas na prévia.
