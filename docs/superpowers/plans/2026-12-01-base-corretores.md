# Base de Corretores Digital — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Orquestração via `/maestro` + `/orq` no WSL.

**Goal:** Carregar a planilha "BASE DE CORRETORES" em `corretores` (spec 006 estendida), enriquecer com Receita e SUSEP, cruzar com Mapfre e portais, e produzir fila de revisão e relatórios xlsx — sem nenhum dado entrar como fato sem prova.

**Architecture:** Módulo `backend/app/base_corretores/` com funções puras (normalização, matcher, observações, dias úteis, adapters) testadas por unidade, e uma camada de banco (importador, revisão) testada contra o banco do worktree com RLS. Tudo exposto por subcomandos do CLI existente; o CLI imprime só contagens (Q24).

**Tech Stack:** Python 3 + uv, SQLAlchemy 2 (SQL textual, padrão do repo), Alembic, Postgres RLS, openpyxl, httpx (já em dev; mover para dependências), rapidfuzz (nova dependência), pytest.

**Spec:** `docs/specs/011-base-corretores.md` (aprovada pelo Enzo em 2026-12-01).

**Fora deste plano:** protótipos de telas pelo agy (plano próprio, após Task 9) e implementação das telas (spec 011b após aprovação dos protótipos).

## Global Constraints
- Dados reais só em `dados-reais/` (gitignored). Nunca em teste, fixture, commit, log, prompt de agente. Fixtures em `backend/tests/fixtures/base_corretores/` com nomes e CNPJs gerados (`gerar_cnpj` de `tests/test_carteira_db.py`).
- Saída de CLI e logs: só contagens e ids internos; nunca nome, CNPJ, telefone ou texto de observação.
- Banco: só o do worktree (`wt-db create base-corretores`). Nada em produção.
- Status de vínculo: `cadastrado`, `filial`, `em_processo`, `outra_assessoria`, `nao_tem_interesse`, `sem_cadastro`, `nao_aprovado`, `produtor`, `nao_verificado`.
- 13 seguradoras, nesta ordem: Bradesco, Suhai, Ezze, Excelsior, Justos, Mapfre, Pottencial, Darwin, Sompo, Youse, Zurich, Axa, MetLife.
- Matcher: automático só por CNPJ igual ou alias `aprovado`; nome sempre `pendente`; pré-marca `aprovar` se score ≥ 92 e candidato único; < 75 = não encontrada; top 3 candidatos.
- Interação: tipo `outro`, resumo ≤ 2000 caracteres.
- Situações Receita que geram `inativar_receita`: `BAIXADA`, `INAPTA`, `SUSPENSA`, `NULA`.
- BrasilAPI `https://brasilapi.com.br/api/cnpj/v1/{cnpj}`; reserva `https://receitaws.com.br/v1/cnpj/{cnpj}` (máx. 3/min); cache `dados-reais/cache_cnpj/<cnpj>.json`.
- Commits pequenos, mensagem em português, rodapé `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus
1. CNPJ vindo como float com 10–13 dígitos (zeros perdidos) → zfill(14) antes de validar; 11 dígitos com CPF válido e CNPJ inválido → `pf`. Teste na Task 1.
2. Observação "01/07 - texto / 27/10 - texto" sem ano → duas interações, ano inferido e marcado. Teste na Task 2.
3. Reimportar depois de editar `cidade` pelo sistema → campo não muda, item `divergencia_planilha` na fila. Teste na Task 5.
4. Nome Mapfre truncado no meio da palavra ("ABREU ADMINISTRADORA E CORRETO") → prefixo casa com "ABREU ADMINISTRADORA E CORRETORA DE SEGUROS LTDA". Teste na Task 3.
5. BrasilAPI 429/timeout no meio do lote → reexecução retoma pelo cache sem repetir consultas feitas. Teste na Task 6.

---

### Task 0: Ambiente (orquestrador, sem subagente)
- [ ] Recuperar `maestro`: `cp -r ~/.claude/skills/.trash/*/maestro ~/.claude/skills/maestro` (copiar, não mover); confirmar que `/maestro` carrega.
- [ ] `wt-db create base-corretores`; colar o bloco no `mise.local.toml`; `cd backend && uv run alembic upgrade head` → sem erro.
- [ ] `uv add rapidfuzz httpx` (httpx sai do grupo dev). `uv run pytest -q` → verde como antes.
- [ ] Commit `chore(base-corretores): dependências rapidfuzz e httpx`.

### Task 1: Normalização de documento e nome
**Files:** Create `backend/app/base_corretores/__init__.py`, `backend/app/base_corretores/normalizacao.py`; Test `backend/tests/base_corretores/test_normalizacao.py`.

**Interfaces — Produces:**
- `Documento = NamedTuple(tipo: Literal["pj","pf"] | None, digitos: str | None, motivo: str | None)` — motivo ∈ `sem_documento`, `invalido`, `ambiguo`.
- `normalizar_documento(valor: object) -> Documento`
- `normalizar_nome(nome: str) -> str` (maiúsculas, sem acento/pontuação, espaços únicos, abreviações expandidas)
- `separar_grupo(nome: str) -> tuple[str, str | None]` — tira sufixo `(GRUPO X)` e espaços/quebras finais.

- [ ] **Step 1: testes**
```python
def test_float_com_zeros_perdidos(): assert normalizar_documento(float(int(CNPJ_ZERO))) == Documento("pj", CNPJ_ZERO, None)  # CNPJ_ZERO começa com "00"
def test_cpf_valido_11_digitos(): assert normalizar_documento(CPF_VALIDO).tipo == "pf"
def test_valido_nos_dois(): assert normalizar_documento(AMBIGUO).motivo == "ambiguo"
def test_vazio(): assert normalizar_documento(None).motivo == "sem_documento"
def test_invalido(): assert normalizar_documento("11111111111111").motivo == "invalido"
def test_abreviacoes(): assert normalizar_nome("MR2 COR SEGUROS CONS PREV LTD") == "MR2 CORRETORA SEGUROS CONSULTORIA PREV LTDA"
def test_admr_e_e_comercial(): assert normalizar_nome("Arte-Forte Corretora & Admr de") == "ARTE FORTE CORRETORA E ADMINISTRADORA DE"
def test_grupo(): assert separar_grupo("XPTO CORRETORA LTDA (GRUPO A12) \n") == ("XPTO CORRETORA LTDA", "A12")
```
(gere `CNPJ_ZERO`, `CPF_VALIDO`, `AMBIGUO` com os geradores de `tests/test_carteira_db.py`; `AMBIGUO` = 11 dígitos válidos como CPF e, com zfill(14), como CNPJ — busque por força bruta no teste.)
- [ ] **Step 2:** `uv run pytest tests/base_corretores/test_normalizacao.py -v` → FAIL (import).
- [ ] **Step 3:** implementar. Ordem: dígitos → se 11 e CPF válido e zfill(14) não é CNPJ válido → pf; ambos válidos → ambiguo; zfill(14) CNPJ válido → pj; senão invalido. Abreviações aplicadas por token: `CORR,COR→CORRETORA; SEGS,SEG→SEGUROS; ADM,ADMR,ADMC→ADMINISTRADORA; CONS→CONSULTORIA; &→E`; último token `LTD,LT,L→LTDA`.
- [ ] **Step 4:** testes PASS. **Step 5:** commit `feat(base-corretores): normalização de documento e nome`.

### Task 2: Observações e próxima visita
**Files:** Create `backend/app/base_corretores/observacoes.py`, `backend/app/base_corretores/dias_uteis.py`; Test `backend/tests/base_corretores/test_observacoes.py`, `test_dias_uteis.py`.

**Interfaces — Produces:**
- `TrechoInteracao = NamedTuple(em: date, texto: str, ano_inferido: bool)`
- `quebrar_observacoes(texto: str | None, ultima_visita: date | None, data_carga: date) -> list[TrechoInteracao]`
- `proxima_visita(ultima: date | None, dias: int | None) -> date | None`

- [ ] **Step 1: testes**
```python
def test_duas_datas_sem_ano():
    r = quebrar_observacoes("01/07 - A / 27/10 - B", None, date(2026,12,1))
    assert [(t.em, t.texto, t.ano_inferido) for t in r] == [(date(2026,7,1),"01/07 - A",True),(date(2026,10,27),"27/10 - B",True)]
def test_data_com_ano(): assert quebrar_observacoes("16/01/26: X", None, date(2026,12,1))[0].em == date(2026,1,16)
def test_sem_data(): assert quebrar_observacoes("RENAN >> Numero incorreto", None, date(2026,12,1)) == [TrechoInteracao(date(2026,12,1),"RENAN >> Numero incorreto",False)]
def test_data_impossivel_vira_texto(): assert len(quebrar_observacoes("31/02 - X", None, date(2026,12,1))) == 1
def test_longo_divide(): assert all(len(t.texto) <= 2000 for t in quebrar_observacoes("x"*4500, None, date(2026,12,1)))
def test_texto_preservado(): s="01/07 - A / 27/10 - B"; assert " / ".join(t.texto for t in quebrar_observacoes(s,None,date(2026,12,1))) == s
def test_proxima_visita_pula_fim_de_semana_e_feriado(): assert proxima_visita(date(2026,12,23), 2) == date(2026,12,28)  # 25/12 feriado
def test_proxima_visita_sem_dados(): assert proxima_visita(None, 5) is None
```
- [ ] **Step 2:** FAIL. **Step 3:** implementar. Ano inferido: sem ano, usa o ano de `ultima_visita` ou `data_carga`; se a data inferida ficar depois de `data_carga`, ano − 1; ordem decrescente no texto também volta um ano. Texto marcado com prefixo `[ano inferido] ` só no `resumo` gravado (Task 5), não aqui. Feriados: nacionais fixos (01/01, 21/04, 01/05, 07/09, 12/10, 02/11, 15/11, 20/11, 25/12), móveis por Páscoa (Carnaval seg/ter, Sexta Santa, Corpus Christi) e ES `FERIADOS_ES = {(5,23)}` (Colonização do Solo Espírito-Santense) — constante única, comentário `# confirmar lista com o Enzo`.
- [ ] **Step 4:** PASS. **Step 5:** commit `feat(base-corretores): quebra de observações e próxima visita em dias úteis`.

### Task 3: Matcher e adapter Mapfre
**Files:** Create `backend/app/base_corretores/matcher.py`, `backend/app/base_corretores/adapters/__init__.py`, `backend/app/base_corretores/adapters/mapfre_csv.py`; Test `backend/tests/base_corretores/test_matcher.py`, `test_adapter_mapfre.py`; Fixture `backend/tests/fixtures/base_corretores/mapfre_ficticio.csv` (com BOM e `​` no início das linhas).

**Interfaces — Produces:**
- `RegistroFonte = NamedTuple(codigo: str, nome: str, cnpj: str | None, status_no_portal: str | None, truncado_em: int | None)`
- `CorretorBase = NamedTuple(id: UUID, documento: str, nome: str)`
- `Candidato = NamedTuple(corretor_id: UUID, score: float)`
- `ResultadoMatch = NamedTuple(registro: RegistroFonte, metodo: Literal["cnpj","alias","nome","nenhum"], corretor_id: UUID | None, status: Literal["auto","pendente","nao_encontrada"], pre_aprovar: bool, candidatos: list[Candidato])`
- `casar(registros: list[RegistroFonte], base: list[CorretorBase], aliases_aprovados: dict[str, UUID]) -> list[ResultadoMatch]`
- `adapters.mapfre_csv.ler(caminho: Path) -> list[RegistroFonte]` (truncado_em=30)

- [ ] **Step 1: testes**
```python
def test_cnpj_auto(): assert casar([reg(cnpj=C1)], BASE, {})[0][1:4] == ("cnpj", ID1, "auto")
def test_alias_auto(): assert casar([reg(codigo="116549")], BASE, {"116549": ID1})[0].status == "auto"
def test_nome_nunca_auto():
    r = casar([reg(nome="ABREU ADMINISTRADORA E CORRETO", truncado_em=30)], [cb(ID1,"ABREU ADMINISTRADORA E CORRETORA DE SEGUROS LTDA")], {})[0]
    assert (r.metodo, r.status, r.pre_aprovar, r.corretor_id) == ("nome","pendente",True,None)
def test_dois_candidatos_nao_pre_aprova(): ...  # duas razões sociais com o mesmo prefixo → pre_aprovar False, len(candidatos)==2
def test_abaixo_de_75(): assert casar([reg(nome="ZZZ QQQ")], BASE, {})[0].status == "nao_encontrada"
def test_top3(): ...  # 5 candidatos parecidos → len(candidatos)==3, ordenados por score desc
def test_mapfre_csv_limpa_bom_e_zwsp(): assert ler(FIXTURE)[0] == RegistroFonte("32185","PQUATRO CORRETORA DE SEGUROS L",None,None,30)
```
- [ ] **Step 2:** FAIL. **Step 3:** implementar. Score = máx(100 se `normalizar_nome(base.nome)[:n]` começa com `normalizar_nome(reg.nome)` sem o último token parcial, `rapidfuzz.fuzz.token_set_ratio(normalizar_nome(reg.nome), normalizar_nome(base.nome)[:n])`), n = `truncado_em` ou len(base). Um código nunca aponta para dois corretores: a Task 9 recusa aprovar alias ambíguo, e a `UNIQUE (tenant_id, seguradora, codigo)` garante no banco.
- [ ] **Step 4:** PASS. **Step 5:** commit `feat(base-corretores): matcher por CNPJ/alias/nome e adapter Mapfre`.

### Task 4: Migração 0008
**Files:** Create `backend/alembic/versions/0008_base_corretores.py`; Modify `backend/tests/test_carteira_db.py` (teste `test_comercial_ve_so_a_propria_carteira` passa a esperar visão de todos — Q21); Test `backend/tests/base_corretores/test_migracao_db.py`.

**Interfaces — Produces (SQL):** colunas novas em `corretores` (spec, seção Modelo de dados: `grupo_economico, multicalculo, ultima_visita, intervalo_visita_dias, origem origem_cadastro, *_receita, situacao_receita, receita_consultada_em, susep_situacao, susep_consultada_em`); colunas `tem_exportacao, tem_api, url_portal, ordem` e as 13 seguradoras no catálogo global `seguradoras` da 0007 (Q25, por `codigo`); tabelas `vinculos_seguradora`, `aliases_seguradora` (ambas com `seguradora text` FK `seguradoras (codigo)`), `contatos_corretor`, `fila_revisao` (enum `tipo_revisao` com os tipos da spec + `divergencia_planilha`, `sumiu_da_planilha`), `solicitacoes_inativacao`, `procedencia_campos`; enums `status_vinculo`, `fonte_vinculo`, `origem_cadastro`, `status_alias`. Políticas: `corretores_ver` passa a `TENANT AND papel interno`; tabelas novas: SELECT para internos; INSERT/UPDATE em `vinculos_seguradora`/`contatos_corretor` conforme Q22; `fila_revisao` UPDATE e `aliases_seguradora` UPDATE só gestor. Grants iguais aos da 0003 (`crm_app`). Downgrade restaura `corretores_ver` da 0003.

- [ ] **Step 1: testes** (fixtures `tenant`, `gestor`, `equipe` existentes):
```python
def test_comercial_ve_corretor_de_outro(...): assert id_outro in ids_visiveis(conn)
def test_comercial_nao_edita_cadastro_de_outro(...): with pytest.raises(DBAPIError): update cidade  # ou rowcount 0
def test_comercial_registra_interacao_em_outro(...): insert interacoes_corretor ok
def test_comercial_nao_ve_dados_bancarios(...): inalterado da 006
def test_comercial_nao_decide_revisao(...): update fila_revisao → rowcount 0 / 42501
def test_13_seguradoras_no_catalogo_global(...): codigo/nome por ordem == as 13
def test_downgrade_upgrade(...): alembic downgrade 0007 && upgrade head sem erro
```
- [ ] **Step 2:** FAIL. **Step 3:** migração. **Step 4:** `uv run pytest -q` → tudo verde (incluindo o teste da 006 ajustado). **Step 5:** commit `feat(base-corretores): migração 0007 (vínculos, revisão, procedência e leitura ampla)`.

### Task 5: Leitor da planilha e importador idempotente
**Files:** Create `backend/app/base_corretores/planilha.py`, `backend/app/base_corretores/importador.py`; Modify `backend/app/cli.py` (subcomando `base-corretores importar <xlsx> --tenant <id> [--data-carga AAAA-MM-DD]`); Test `test_planilha.py`, `test_importador_db.py`; Fixture `backend/tests/fixtures/base_corretores/planilha_ficticia.xlsx` gerada por `backend/tests/fixtures/base_corretores/gerar_planilha.py` (cabeçalho na linha 2, abas OFICIAL/CONTATOS/CORRETORES PARA INATIVAR, CNPJ float, nomes com `\n` final, grupo, observação com datas, linha sem CNPJ, duplicado, status vazio).

**Interfaces — Consumes:** Tasks 1, 2, 4. **Produces:**
- `LinhaPlanilha` (dataclass: `linha: int, nome, grupo, documento: Documento, cidade, bairro, susep: str|None, status: dict[str, str], multicalculo, contato, observacoes, ultima_visita, intervalo_dias`)
- `ler_planilha(caminho: Path) -> tuple[list[LinhaPlanilha], list[tuple[str, str|None, str|None]]]` (linhas OFICIAL, contatos)
- `RelatorioCarga = dataclass(inseridos, atualizados, inalterados, em_revisao: Counter[str], total_linhas)`
- `importar(conn: Connection, tenant: UUID, linhas, contatos, data_carga: date) -> RelatorioCarga` (roda como `crm_owner` com `app.tenant` setado; usuários de sistema "A distribuir" e "Importação planilha" criados se faltarem)

- [ ] **Step 1: testes**
```python
def test_le_cabecalho_linha_2_e_ignora_vazias(): ...
def test_status_vazio_vira_nao_verificado(): ...
def test_carga_soma_confere(conn): r = importar(...); assert r.inseridos + sum(r.em_revisao.values()) == r.total_linhas
def test_reimportar_nao_muda_nada(conn): importar(...); r2 = importar(...); assert (r2.inseridos, r2.atualizados) == (0, 0)
def test_campo_editado_no_sistema_nao_e_sobrescrito(conn):  # Review Focus 3
    importar(...); update cidade='Serra' via owner; planilha muda cidade → importar(...)
    assert cidade == 'Serra' and existe item 'divergencia_planilha'
def test_etapa_ativo_exige_cadastro_e_susep(conn): ...  # Q14
def test_sem_susep_com_cadastro_vai_para_revisao(conn): ...
def test_observacoes_viram_interacoes(conn): ...  # prefixo "[ano inferido] "
def test_contato_sem_corretor_vai_para_revisao(conn): ...
def test_sumiu_da_planilha(conn): ...
def test_cli_nao_imprime_nome(capsys): assert NOME_FICTICIO not in capsys.readouterr().out
```
- [ ] **Step 2:** FAIL. **Step 3:** implementar. Procedência: para cada campo gravado vindo da planilha, upsert em `procedencia_campos` com `sha256(valor)`; na reimportação, só sobrescreve se o hash do valor atual = hash gravado. Status por seguradora → `vinculos_seguradora.status_planilha`, `fonte='planilha'`.
- [ ] **Step 4:** PASS. **Step 5:** commit `feat(base-corretores): importador idempotente da planilha`.
- [ ] **Step 6 (orquestrador, dados reais):** Enzo exporta a planilha para `dados-reais/planilha/base_<data>.xlsx`; rodar `importar`; mostrar ao Enzo só o `RelatorioCarga`.

### Task 6: Receita (BrasilAPI + ReceitaWS)
**Files:** Create `backend/app/base_corretores/receita.py`; Modify `backend/app/cli.py` (`base-corretores enriquecer-receita --tenant <id>`); Test `test_receita.py` (httpx `MockTransport`), `test_receita_db.py`.

**Interfaces — Produces:**
- `DadosReceita = NamedTuple(razao_social, nome_fantasia, municipio, bairro, uf, situacao)`
- `consultar(cnpj: str, cache_dir: Path, cliente: httpx.Client, dormir: Callable[[float], None] = time.sleep) -> DadosReceita | None`
- `enriquecer(conn, tenant, cache_dir, cliente) -> Counter[str]` (chaves: `ativa`, `inativar`, `divergente`, `nao_consultado`)

- [ ] **Step 1: testes**
```python
def test_usa_cache_sem_rede(tmp_path): ...  # transporte que falha se chamado
def test_429_retenta_e_cai_para_receitaws(tmp_path): ...  # 3x 429 BrasilAPI → ReceitaWS 200
def test_retoma_pelo_cache(tmp_path): ...  # Review Focus 5: lote de 3, falha no 2º; 2ª execução só chama o 2º e 3º
def test_baixada_gera_inativar_sem_mudar_etapa(conn): ...
def test_nao_sobrescreve_nome(conn): ...  # grava razao_social_receita; nome igual; divergencia_receita na fila
```
- [ ] **Step 2:** FAIL. **Step 3:** implementar; espera exponencial (1, 2, 4 s) via `dormir`; ReceitaWS respeita 20 s entre chamadas; divergência = `normalizar_nome` diferente, ou cidade/bairro normalizados diferentes. **Step 4:** PASS. **Step 5:** commit `feat(base-corretores): enriquecimento pela Receita com cache e reserva`.
- [ ] **Step 6 (orquestrador):** rodar com dados reais; mostrar só o Counter.

### Task 7: SUSEP
**Files:** Create `backend/app/base_corretores/susep.py`; Modify `cli.py` (`base-corretores cruzar-susep <zip> --tenant <id>`); Test `test_susep.py`, fixture zip fictício.
- [ ] **Step 0 (orquestrador, antes do subagente):** baixar o ZIP (autorizado em Q18) para `dados-reais/susep/` com `curl -fL`; listar só nomes de arquivos, colunas e contagem de linhas (sem conteúdo) e escrever o formato em `docs/portais/susep.md`. O subagente recebe só esse formato.

**Interfaces — Produces:** `ler_zip(caminho: Path) -> list[RegistroSusep(numero, cnpj|None, nome, situacao)]`; `cruzar_susep(conn, tenant, registros) -> Counter[str]` (`regular`, `divergente`, `nao_encontrada`).
- [ ] **Step 1: testes:** casa por CNPJ; sem CNPJ casa por número + `token_set_ratio ≥ 92`; número diferente → `divergencia_susep`; situação ≠ ativa → `divergencia_susep`; grava `susep_situacao` e não altera `susep`.
- [ ] **Steps 2–5:** FAIL → implementar → PASS → commit `feat(base-corretores): cruzamento com a base da SUSEP`.

### Task 8: Cruzamento com seguradora e relatório
**Files:** Create `backend/app/base_corretores/cruzamento.py`, `backend/app/base_corretores/relatorios.py`; Modify `cli.py` (`base-corretores cruzar <seguradora> <arquivo> --tenant <id> [--parcial]`, `base-corretores relatorio carga|conferencia --tenant <id> --saida <xlsx>`); Test `test_cruzamento_db.py`, `test_relatorios.py`.

**Interfaces — Consumes:** `casar`, adapters (`ADAPTERS: dict[str, Callable[[Path], list[RegistroFonte]]]`). **Produces:** `cruzar(conn, tenant, seguradora: str, registros, parcial: bool) -> Counter[str]` (`seguradora` = `seguradoras.codigo` = chave do CLI); `gerar_cruzamento_xlsx(conn, tenant, seguradora, saida: Path)` com abas Casadas, Revisar, Só na seguradora, Só na base (título "Conferir no portal" quando `parcial`), Divergência de status, Resumo; `gerar_conferencia_xlsx(...)` (matriz + KPIs + listas de ação da spec); `gerar_base_digital_xlsx(...)`.
- [ ] **Step 1: testes:** nome nunca cria vínculo; `auto` grava `status_verificado='cadastrado'`, `fonte` do adapter, `codigo_na_seguradora`; alias pendente criado para cada `pendente`; `parcial=True` não gera `divergencia_status` para ausentes; xlsx tem as 6 abas com cabeçalhos exatos.
- [ ] **Steps 2–5:** FAIL → implementar → PASS → commit `feat(base-corretores): motor de cruzamento e relatórios xlsx`.
- [ ] **Step 6 (orquestrador):** `cruzar mapfre <csv> --parcial`; gerar relatório; mostrar Counter ao Enzo.

### Task 9: Ciclo da revisão por xlsx
**Files:** Create `backend/app/base_corretores/revisao.py`; Modify `cli.py` (`base-corretores gerar-revisao --saida`, `aplicar-revisao <xlsx> --tenant <id> --gestor <email>`); Test `test_revisao_db.py`.

**Interfaces — Produces:** `gerar_revisao_xlsx(conn, tenant, saida: Path) -> int`; `aplicar_revisao_xlsx(conn, tenant, gestor_id: UUID, caminho: Path) -> Counter[str]` — tabela de efeitos da spec (seção "Decisões do orquestrador", item 1), uma função por tipo.
- [ ] **Step 1: testes:** um por linha da tabela de efeitos; `DECISAO` vazia = nada; valor inválido = linha ignorada e contada em `erro`; reaplicar o mesmo xlsx = nada muda; decisão grava `resolvido_por/em`; aplicar por usuário não gestor é recusado; código de alias aprovado para dois corretores → recusado (`erro`).
- [ ] **Steps 2–5:** FAIL → implementar → PASS → commit `feat(base-corretores): fila de revisão por xlsx`.
- [ ] **Step 6:** **PARADA — Fase 1/2 concluída.** Mostrar ao Enzo relatórios de carga, Receita, SUSEP e Mapfre; ele preenche `revisao_<data>.xlsx`; aplicar.

### Task 10: Portais (uma seguradora por vez; orquestrador + Enzo; repetir por portal)
Ordem: Bradesco, Mapfre, Zurich, Ezze, Justos, Suhai, Youse.
- [ ] Abrir o portal no grupo de abas da sessão; Enzo loga. Só leitura.
- [ ] Mapear a estrutura (tabela/paginação/endpoint JSON na aba Network) sem ler conteúdo de linhas; escrever `docs/portais/<seguradora>.md`.
- [ ] Extração: script na página (`javascript_tool`) que percorre as páginas ou o endpoint com pausa ≥ 1 s e baixa um CSV `codigo;nome;cnpj;status_no_portal;data_coleta` direto para o disco; o script devolve ao modelo só a contagem de linhas.
- [ ] Subagente cria `adapters/<seguradora>.py` + teste com fixture fictícia no formato documentado; commit `feat(base-corretores): adapter <seguradora>`.
- [ ] `cruzar <seguradora>`; relatório; **PARADA** para o Enzo antes da próxima.

### Task 11: Conferência consolidada e BASE DIGITAL
- [ ] `relatorio conferencia` e `gerar_base_digital_xlsx` em `dados-reais/relatorios/`; Enzo sobe a BASE DIGITAL no Drive.
- [ ] Revisão final do branch (`superpowers:requesting-code-review`), PR para `main`.
