# Base de Corretores — 2ª rodada (regras de verdade, CNPJ por nome, SUSEP) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fazer a conferência sair certa: CNPJ de Mapfre/Zurich resolvido pelo nome (base + SUSEP), AXA/Excelsior/Pottencial importadas, estado único por vínculo (Q28), selo "Sem SUSEP" só quando a SUSEP realmente diz isso (Q31), e um relatório que mostra fonte × regra para cada par.

**Architecture:** Continua o pacote `backend/app/base_corretores/`, com três módulos novos e puros (`resolver_nome.py`, `estado.py`, `adapters/consolidada_xlsx.py`) e mudanças pequenas em `susep.py`, `cruzamento.py`, `relatorios.py`, `exportar_prototipo.py` e `cli.py`. O CNPJ resolvido pelo nome entra em `RegistroFonte.cnpj` antes do `cruzar()`, de modo que o caminho "automático por CNPJ" já existente é reaproveitado sem mudanças.

**Tech Stack:** Python 3.12, SQLAlchemy Core, Postgres (RLS), httpx, openpyxl, pytest. Os comandos rodam no WSL: `cd backend && mise exec -- uv run pytest …`.

**Spec:** `docs/specs/011-base-corretores.md` (decisões Q27–Q35 na seção "Decisões da 2ª rodada").

## Global Constraints
- Nada de dados reais em commit, fixture, log ou prompt de agente externo. As fixtures são fictícias e ficam em `backend/tests/fixtures/base_corretores/`.
- Nunca commitar `dados-reais/`, `.superpowers/`, `mise.local.toml` nem `prototipos/base-corretores/dados.js`.
- Os estados do vínculo são exatamente `confirmado`, `nao_achado_portal`, `outra_assessoria`, `so_planilha` e `sem_cadastro`. Os valores de `susep_alerta` são exatamente `None`, `"nao_encontrada"` e `"suspensa"`.
- SUSEP: `https://www2.susep.gov.br/safe/corretoresapig/dadospublicos/pesquisar`. Pelo menos 1,0 s entre requisições por thread e no máximo 6 threads. Uma resposta com `totalRegistros` acima de `tamanhoPagina` na busca por nome é refinada com 2 palavras; se continuar acima, é **falha**, nunca casamento.
- Vínculo com `fonte = 'manual'` nunca é sobrescrito. Alias `aprovado` nunca é rebaixado.
- Só a decisão de revisão ou uma regra nomeada (`fechado_regra_q27`, `fechado_regra_q31`, `fechado_por_cnpj`) fecha item da fila, e sempre grava `resolvido_por` como o usuário de sistema "Importação planilha".
- ruff + mypy limpos e a suíte inteira verde antes de cada commit.

## Review Focus
1. Nome homônimo ou genérico ("TOP SEGUROS CORRETORA DE SEGUR", 22 candidatos na SUSEP) nunca vira automático. Teste em `test_resolver_nome.py`.
2. Busca SUSEP que devolve a base inteira (filtro ignorado) ou dá timeout é falha, e o registro vai para a fila. Teste em `test_resolver_nome.py`.
3. PF (CPF) consultada na SUSEP não grava o CPF em log ou payload. Teste em `test_susep.py`.
4. Seguradora sem fonte (Darwin) nunca mostra `nao_achado_portal`. Teste em `test_estado.py`.
5. Reexecutar `aplicar-regras` não muda nada (idempotente). Teste em `test_regras_db.py`.

---

### Task 1: Resolver CNPJ pelo nome (puro)

**Files:**
- Create: `backend/app/base_corretores/resolver_nome.py`
- Test: `backend/tests/base_corretores/test_resolver_nome.py`

**Interfaces:**
- Produces:
  - `chave(nome: str) -> list[str]`: palavras normalizadas sem LTDA/ME/EPP/EIRELI/S/A/SA/SS/DE/DA/DO/E/DOS/DAS. Toda palavra que começa com ADMIN, e também ADMR e ADMC, vira `ADM`; toda palavra que começa com SEGU, e também SEGS, vira `SEG`.
  - `compativel(nome_fonte: str, nome_candidato: str, truncado: bool) -> bool`: regra da Q29.
  - `class Resolucao(NamedTuple): cnpj: str | None; origem: Literal["base+susep","fonte_unica_base","fonte_unica_susep"] | None; candidatos_base: list[str]; candidatos_susep: list[tuple[str, str, str]]` (o último guarda cnpj, nome e situação).
  - `resolver(nome: str, truncado: bool, base: list[tuple[str, str]], buscar: Callable[[str], list[dict] | None]) -> Resolucao | Literal["falha"]`. `base` são pares (documento, nome); o chamador passa nome e razão social da Receita como duas entradas. `buscar` recebe o termo e devolve os registros ou `None` em caso de falha.
  - `buscar_susep_nome(termo: str, cliente: httpx.Client) -> list[dict] | None`, que usa `params={"nome": termo, "page": 1, "tamanhoPagina": 50}`.

- [ ] **Step 1: Write the failing tests** (os nomes são fictícios, exceto os dois casos reais e públicos da SUSEP citados na spec):
```python
def test_compativel_cortado_mapfre():
    assert compativel("PQUATRO CORRETORA DE SEGUROS L", "PQUATRO CORRETORA DE SEGUROS LTDA", True)
    assert not compativel("PQUATRO CORRETORA DE SEGUROS L", "PQUATRO ADMINISTRADORA DE SEGUROS LTDA", True)
def test_compativel_abreviado_fora_de_ordem():
    assert compativel("ROSETTI COR E ADM DE SEGUROS L", "ROSETTI ADMINISTRADORA E CORRETORA DE SEGUROS LTDA", True)
    assert compativel("3I ADM E CORRETORA DE SEGUROS LTDA", "3I ADMINISTRADORA E CORRETORA DE SEGUROS LTDA", False)
def test_primeira_palavra_igual():
    assert not compativel("ROSETTI COR", "JL ROSETTI CORRETORA LTDA", True)
def test_concordam_fidelix():
    base = [("63401639000107", "FIDELIX ESSENCE CORRETORA LTDA")]
    sus = lambda t: [{"cpfCnpj": "63401639000107", "nome": "FIDELIX ESSENCE CORRETORA LTDA", "situacao": "Ativo"}]
    r = resolver("FIDELIX ESSENCE CORRETORA LTDA", False, base, sus)
    assert (r.cnpj, r.origem) == ("63401639000107", "base+susep")
def test_intersecao_desfaz_ambiguidade(): ...   # base {A}, SUSEP {A, B} -> A, base+susep
def test_fonte_unica_susep(): ...              # base vazia, SUSEP {A} -> A, fonte_unica_susep
def test_homonimos_vao_para_fila(): ...        # SUSEP {A, B, C} e base vazia -> cnpj None, 3 candidatos
def test_divergentes_vao_para_fila(): ...      # base {A}, SUSEP {B} -> cnpj None
def test_busca_falha():                       # buscar devolve None -> "falha"
def test_refina_com_duas_palavras(): ...       # 1ª busca devolve 50 registros -> 2ª busca com 2 palavras é chamada
def test_buscar_susep_nome_total_maior_que_pagina_e_falha(): ...  # httpx.MockTransport com totalRegistros 171000 -> None
```
- [ ] **Step 2:** `mise exec -- uv run pytest tests/base_corretores/test_resolver_nome.py -q`. Esperado: FAIL (módulo inexistente).
- [ ] **Step 3: Implement.** A lógica de `compativel` vem do protótipo validado (`chave` dos dois lados, 1ª palavra igual, demais por prefixo em palavras distintas, sobra ≤ 1 palavra quando não está truncado). Busca SUSEP pela 1ª palavra com ≥ 3 letras; se vierem ≥ 50 registros, busca de novo com 2 palavras.
- [ ] **Step 4:** testes PASS; `ruff check`, `mypy app`.
- [ ] **Step 5: Commit** `feat(base-corretores): resolve CNPJ pelo nome via base + SUSEP (Q29)`.

### Task 2: Cruzar Mapfre/Zurich com CNPJ resolvido

**Files:**
- Modify: `backend/app/base_corretores/matcher.py` (`RegistroFonte` ganha `origem_cnpj: str | None = None` como último campo, com default)
- Modify: `backend/app/base_corretores/cruzamento.py` (o payload de `match_nome` ganha `candidatos_susep` e `origem_cnpj`; o alias auto grava `confianca` 100 para `base+susep` e 95 para `fonte_unica_*`)
- Modify: `backend/app/cli.py` (`cruzar_cli`: em seguradora de `PARCIAIS` cujos registros não têm CNPJ, chama `resolver` antes de `cruzar`; em `"falha"`, registro segue sem CNPJ; imprime contagem por origem)
- Test: `backend/tests/base_corretores/test_cruzamento_db.py` (novos casos)

**Interfaces:**
- Consumes: `resolver`, `buscar_susep_nome`, `Resolucao` (Task 1).
- Produces: `resolver_registros(registros: list[RegistroFonte], base: list[tuple[str,str]], buscar) -> tuple[list[RegistroFonte], Counter[str]]`, em `resolver_nome.py`. Devolve os registros com `cnpj` e `origem_cnpj` preenchidos e a contagem `base+susep`, `fonte_unica_base`, `fonte_unica_susep`, `fila`, `falha`. Usa ThreadPool de 6.

- [ ] **Step 1: Write the failing tests** (banco de worktree, fixture fictícia):
  - `test_mapfre_nome_resolvido_cria_vinculo_confirmado`: uma corretora da base com o nome cortado no CSV fictício e `buscar` falso devolvendo o mesmo CNPJ → `vinculos_seguradora.status_verificado = 'cadastrado'`, fonte `csv`, alias `auto` com confiança 100, nenhum `match_nome` aberto para o código.
  - `test_nome_resolvido_fecha_match_nome_antigo`: há `match_nome` aberto para o código e, depois de resolver, ele fica `decisao = 'fechado_por_cnpj'`.
  - `test_homonimo_fica_na_fila_com_candidatos_susep`: o payload tem `candidatos_susep` com 2 itens e não há vínculo.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** PASS + suíte inteira.
- [ ] **Step 5: Commit** `feat(base-corretores): Mapfre/Zurich cruzam pelo CNPJ resolvido do nome`.

### Task 3: Adapter da planilha consolidada AXA/Excelsior/Pottencial

**Files:**
- Create: `backend/app/base_corretores/adapters/consolidada_xlsx.py`
- Create: `backend/tests/fixtures/base_corretores/consolidada_ficticia.xlsx`, gerada pelo `gerar_planilha.py` existente (acrescentar a função), com cabeçalho repetido no meio, linha vazia, `Potencial` e `Observação`
- Modify: `backend/app/base_corretores/adapters/__init__.py` (`ADAPTERS["axa"|"excelsior"|"pottencial"]` usando `functools.partial(consolidada_xlsx.ler, seguradora=...)`)
- Modify: `backend/app/base_corretores/cruzamento.py` (se `reg.cnpj_sugerido`, o payload de `match_nome` leva `cnpj_sugerido` e `observacao`)
- Test: `backend/tests/base_corretores/test_adapters_portais.py`

**Interfaces:**
- Produces: `ler(caminho: Path, seguradora: Literal["axa","excelsior","pottencial"]) -> list[RegistroFonte]`. Lê a 1ª aba e acha as colunas pelo nome do cabeçalho (`Corretora`, `CPF/CNPJ`, `Seguradora`, `Observação`). Pula as linhas que repetem o cabeçalho e as linhas sem `Corretora`. Mapeia `AXA`→axa, `Excelsior`→excelsior, `Potencial`/`Pottencial`→pottencial. O `codigo` é o CNPJ (ou `pf-<hash>`, como no `_portal_csv`), `status_no_portal=None`. Com `Observação` preenchida, `cnpj=None` e o CNPJ vai para `RegistroFonte.cnpj_sugerido` (mais um campo novo com default `None`) junto com a observação.
- [ ] Steps TDD como acima. Testes: contagem por seguradora; linhas de cabeçalho repetido ignoradas; CNPJ com máscara normalizado; observação → `cnpj None` e `cnpj_sugerido`; CNPJ com DV inválido → `ValueError` com o número da linha.
- [ ] **Commit** `feat(base-corretores): adapter da planilha consolidada AXA/Excelsior/Pottencial (Q30)`.

### Task 4: Estado do vínculo e alerta SUSEP (puro + consulta)

**Files:**
- Create: `backend/app/base_corretores/estado.py`
- Test: `backend/tests/base_corretores/test_estado.py`, `backend/tests/base_corretores/test_estado_db.py`

**Interfaces:**
- Produces:
  - `estado_vinculo(status_planilha: str, status_verificado: str | None, seguradora_tem_fonte: bool) -> str`, com as regras da Q28 na ordem.
  - `susep_alerta(susep_situacao: str | None, susep_consultada_em: datetime | None) -> str | None`: não consultada → `None`; consultada e situação `None` → `"nao_encontrada"`; situação fora de {ATIVO, ATIVA} → `"suspensa"`.
  - `listar_base(conn: Connection, tenant: UUID) -> list[dict]`, no contrato do handoff: `id, razao_social, nome_fantasia, cidade, uf, susep_alerta, susep_situacao, vinculos{codigo: {estado, fonte, texto_planilha}}`. `razao_social` = `coalesce(razao_social_receita, nome)`. `nome_fantasia` = `nome_fantasia_receita`, ou o `nome` quando este difere da razão social.
- [ ] Testes de tabela para cada linha da Q28, incluindo: verificado `cadastrado` com planilha `sem_cadastro` → `confirmado`; planilha `cadastrado`, sem verificado, com fonte → `nao_achado_portal`; o mesmo sem fonte → `so_planilha`; planilha `outra_assessoria` sem verificado → `outra_assessoria`; planilha `nao_tem_interesse` sem fonte → `so_planilha`; `nao_verificado` → `sem_cadastro`. Alerta: ATIVO → `None`; SUSPENSO → `suspensa`; consultada e `None` → `nao_encontrada`; nunca consultada → `None`.
- [ ] `test_estado_db`: `listar_base` respeita o tenant (RLS) e monta o estado com `seguradora_tem_fonte` calculado por seguradora.
- [ ] **Commit** `feat(base-corretores): estado do vínculo e alerta SUSEP (Q28, Q31)`.

### Task 5: SUSEP rigorosa (PF + segunda consulta)

**Files:**
- Modify: `backend/app/base_corretores/susep.py`
- Test: `backend/tests/base_corretores/test_susep.py`

**Interfaces:**
- `cruzar_susep` passa a consultar PF pelo CPF (`documento`) além de PJ. `_interpretar` aceita CPF (11 dígitos) pela mesma regra de igualdade de dígitos. Uma resposta `None` ou com situação fora de ATIVAS é consultada de novo com `renovar=True` antes de gravar; se as duas consultas discordarem, vale a 2ª e a contagem `reconsulta_mudou` sobe. `nao_consultado` passa a contar só as falhas.
- [ ] Testes: PF consultada; 1ª resposta "não encontrada" e 2ª "Ativo" → grava ATIVO e conta `reconsulta_mudou`; o CPF não aparece no payload de `divergencia_susep` (o motivo não leva o documento).
- [ ] **Commit** `feat(base-corretores): SUSEP consulta PF e confirma problemas com 2ª consulta (Q31)`.

### Task 6: CLI `aplicar-regras` (fila + etapa + campos vazios)

**Files:**
- Create: `backend/app/base_corretores/regras.py`
- Modify: `backend/app/cli.py` (subcomando `base-corretores aplicar-regras`)
- Test: `backend/tests/base_corretores/test_regras_db.py`

**Interfaces:**
- Produces: `aplicar_regras(conn: Connection, tenant: UUID) -> Counter[str]`, que roda como crm_owner numa transação e:
  1. Fecha `susep_faltando` aberto (`fechado_regra_q31`).
  2. Fecha `divergencia_status` aberto com motivo `*_na_fonte` (o portal confirmou), com `fechado_regra_q27`. O vínculo já tem `status_verificado`, então o estado vira `confirmado`.
  3. Fecha `divergencia_susep` aberto cujo corretor hoje tem `susep_alerta` `None` e motivo ≠ `numero` (`fechado_regra_q31`).
  4. Preenche `cidade`/`bairro`/`uf` **vazios** com `municipio_receita`/`bairro_receita`/`uf_receita` (só vazios; registra a procedência `receita`).
  5. Etapa: `prospecto` → `ativo` quando há ≥ 1 vínculo `confirmado` e `susep_alerta` é `None` com SUSEP consultada (Q14 com a SUSEP oficial). Nunca rebaixa.
  - As chaves da contagem levam o nome de cada regra.
- [ ] Testes: cada regra isolada; segunda execução devolve tudo 0 (idempotente); campo preenchido manualmente não é tocado; corretor anonimizado é ignorado.
- [ ] **Commit** `feat(base-corretores): aplicar-regras fecha fila resolvida e ajusta etapa (Q27, Q31)`.

### Task 7: Relatório de conferência por regra + dados.js com estados

**Files:**
- Modify: `backend/app/base_corretores/relatorios.py` (tipo `regras` → `conferencia_regras_<data>.xlsx`)
- Modify: `backend/app/base_corretores/exportar_prototipo.py` (usa `listar_base`: cada vínculo leva `estado`; o corretor leva `susep_alerta` e `razao_social`)
- Modify: `backend/app/cli.py` (`relatorio regras`)
- Test: `backend/tests/base_corretores/test_relatorios.py`, `test_exportar_prototipo_db.py`

**Interfaces:**
- Aba `Conferência`: uma linha por corretor × seguradora, com as colunas `razao_social, cnpj, seguradora, status_planilha, status_fonte, fonte, origem_cnpj, susep_situacao, situacao_receita, estado, regra`. A coluna `regra` traz a linha da Q28 que decidiu, por exemplo `Q28.1 confirmado pela fonte`.
- Aba `Resumo`: contagem estado × seguradora, `susep_alerta` e origem do CNPJ.
- Aba `Sem SUSEP`: corretoras com alerta, com a situação real.
- [ ] Testes com banco fictício: colunas exatas, a contagem do resumo bate com as linhas e a regra vem certa para cada estado.
- [ ] **Commit** `feat(base-corretores): relatório de conferência por regra (Q33)`.

### Task 8: Execução real e verificação (controlador, sem subagente de código)

Roda no banco `crm_base_corretores_dados`, nesta ordem:
1. `cruzar-susep --renovar`
2. `cruzar mapfre` e `cruzar zurich` (resolver)
3. `cruzar axa|excelsior|pottencial`
4. `aplicar-regras`
5. `relatorio regras`
6. `exportar-prototipo`
7. `gerar-revisao`

Verificação:
- A FIDELIX sai com `confirmado` em mapfre e zurich e `susep_alerta` `None`.
- Sorteio de 30 pares corretor × seguradora: cada um conferido contra o arquivo da fonte e a SUSEP; precisa dar 30/30.
- Contagens antes e depois registradas no `progress.md`.
- A segunda execução de `aplicar-regras` dá tudo 0.

---

## Acréscimo (2026-12-02): recados e revisão do orquestrador (`.orq/revisao-feat-010-base-corretores.md`)

### Task 9: Migração `0008a` — segurança da revisão, desfazer, ordem das seguradoras

**Files:**
- Create: `backend/alembic/versions/0008a_base_corretores_ajustes.py` (`revision = "0008a"`, `down_revision = "0008"`; a spec 012 do orquestrador usará `down_revision = "0008a"`)
- Modify: `backend/app/base_corretores/revisao.py` (chamadas à função nova)
- Test: `backend/tests/base_corretores/test_migracao_db.py`, `test_revisao_db.py`

**Interfaces / requisitos:**
1. `GRANT SELECT (ordem) ON seguradoras TO crm_app` (recado 2).
2. **[ALTA]** Substituir `revisao_gravar_vinculo` por `revisao_gravar_vinculo(p_fila bigint, p_corretor uuid)`. Todo efeito (status, código, fonte e sobrescrever ou não o manual) é derivado **no banco**, a partir do item da fila (`tipo`, `decisao`, `payload`). Para `match_nome`, `p_corretor` tem de ser um dos `payload.candidatos[].corretor_id` ou o corretor cujo documento é o CNPJ de `decisao = 'trocar:<cnpj>'`; status `cadastrado`, fonte `manual`, código `payload.codigo`. Para `divergencia_status`, o corretor é o do item e o status é `payload.status_verificado`. Vínculo `manual` só é sobrescrito quando o item tem `motivo = 'manual_diverge'`. Testes de recusa: corretor fora dos candidatos, item de outro tipo, papel não gestor e item não resolvido nesta transação.
3. **Desfazer (recado 1):** coluna `fila_revisao.antes jsonb`, que guarda as linhas afetadas antes da decisão (vínculo, alias e campos do corretor), gravada pela própria função de decisão. Nova função `revisao_desfazer(p_fila bigint)`, só para gestor, que restaura `antes` **apenas se** o valor atual ainda for o que a decisão gravou (senão `CR409` "alterado depois da decisão") e volta `decisao`/`resolvido_*` para `NULL`. Tipos sem `antes` → `CR409` "decisão final".
4. **[MEDIA]** Unicidade da fila aberta: índice único parcial na chave lógica usada por `importador.inserir_revisao` (ler a função e usar a mesma chave), `WHERE resolvido_em IS NULL`; `inserir_revisao` passa a usar `ON CONFLICT DO NOTHING`.
5. **[MEDIA]** No downgrade da 0008, remover só as seguradoras que a 0008 inseriu: a 0008a cria `_seguradoras_da_0008(codigo)` preenchida com os códigos sem vínculo anterior (tolerar a tabela ausente no downgrade da 0008, mantendo o comportamento atual).
- Upgrade → downgrade → upgrade limpo em banco de teste; snapshot de schema atualizado.
- **Commit** `feat(base-corretores): 0008a — revisão derivada no banco, desfazer, ordem das seguradoras`.

### Task 10: Correções de aplicação da revisão do orquestrador

**Files:** `backend/app/base_corretores/receita.py`, `susep.py`, `cli.py`, `prototipos/base-corretores/dados.exemplo.js`, `docs/specs/011-base-corretores.md`, testes correspondentes.
1. **[ALTA]** `receita.py:196` e `susep.py:155`: depois do HTTP, gravar só depois de reler o corretor com `FOR UPDATE` e conferir que `documento` não mudou e que `anonimizado_em IS NULL`. Senão, pular e contar `mudou_durante_consulta`. O item de revisão só é criado depois de uma gravação válida. Testes simulam a mudança entre a consulta e a gravação.
2. **[MEDIA]** Os logs do httpx (`httpx`/`httpcore`) ficam em nível WARNING durante as consultas, e nenhuma URL com documento é logada. O teste usa `caplog` e confere que nenhum documento aparece.
3. **[MEDIA]** `aplicar-revisao` sai com código 1 quando alguma linha foi recusada (as contagens e os commits por linha continuam). Testar.
4. **[MEDIA]** `dados.exemplo.js`: regenerar os CNPJs fictícios com o dígito verificador **inválido**, para não coincidir com empresas reais, e manter o aviso "dados fictícios". A validação de DV do cadastro vale só para o que o usuário digita.
5. **[MEDIA]** Spec 011: a regra 9 e a Q9 passam a descrever a fonte efetiva (consulta pública por CPF/CNPJ; o ZIP respondeu 401) e a Q29 (busca por nome).
- **Commit** `fix(base-corretores): correções da revisão do orquestrador`.
