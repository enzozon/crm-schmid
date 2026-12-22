# Regiões do ES — Entrega 1 (dados, API, planilha e lista): plano de implementação

> **Para agentes:** sub-skill obrigatória: superpowers:executing-plans. Cada passo usa checkbox (`- [ ]`). TDD: o teste vem antes do código, e você o vê falhar.

**Objetivo:** aba Regiões em Produção Bradesco, com a produção por microrregião ou região intermediária do ES, o ranking de corretores, a divisão por responsável e a planilha xlsx. O mapa fica para a Entrega 2.

**Arquitetura:**
- Tabela de referência `municipios_es`, só leitura para o app e sem RLS, porque não tem dado de cliente.
- Módulo novo `app/producao/regioes/` que reaproveita `consultas.py` e `indicadores.py` para os totais baterem com a Visão Geral.
- Duas rotas no router de produção existente.
- Uma página React nova no `ProducaoSubnav`.

**Stack:** FastAPI, SQLAlchemy (text SQL), PostgreSQL 16 com RLS, openpyxl, React, TypeScript, Vitest, ECharts (componente `EChart.tsx` já existente).

**Spec:** `docs/specs/041-mapa-producao-bradesco-es.md`, aprovada em 21/12. Leia a spec inteira antes de começar: as regras 1 a 11 são o contrato. Brief: `docs/superpowers/specs/2026-12-21-mapa-producao-bradesco-es-design.md`.

## Restrições globais

- Use só dados fictícios. Nunca leia `.env*`, `~/.config/secrets/**`, `dados-reais/`, `~/dados/ops-base-dados/` nem `~/.local/state/crm/**`.
- Não afrouxe nenhuma política de RLS existente. O comercial continua vendo só a própria carteira. O filtro da regra 9 vai no SQL das consultas novas.
- Não mexa na CSP (`backend/app/main.py`).
- A tabela de municípios vem de `docs/specs/041-municipios-es.csv` (fonte oficial). Não use outra lista.
- Valores calculados em `Decimal`, respondidos em reais (`float`), como as rotas atuais.
- Nenhum CPF ou CNPJ no JSON nem na planilha.
- Migração com número provisório `0067_municipios_es.py` (o número final é ajustado no merge), com `down_revision = "0065"` e `downgrade` = `DROP TABLE`.
- Commit na branch do worktree. Nunca faça push.

## Pontos de atenção na revisão

Cada item tem teste na tarefa indicada.

1. Comercial que filtra pelo `responsavel_id` de outro recebe tudo vazio, inclusive contagens, responsáveis e alertas (Tarefa 3).
2. Cidade escrita "Vitória - ES", "Vitória/ES", "VITORIA" ou "vitória " casa com Vitória (Tarefa 2).
3. Referência com `producao_grupo` de realizado nulo: total e diferença ficam `null` (Tarefa 3).
4. Corretor sem `pct_cresc_real`: crescimento parcial com `cobertura_cresc` correta, e `null` quando Σ base ≤ 0 (Tarefa 3).
5. Corretor anonimizado e linha não vinculada nunca expõem nome de origem (Tarefas 3 e 4).

---

### Tarefa 1: tabela `municipios_es` com centroides

**Arquivos:**
- Criar `backend/scripts/municipios_es_centroides.py`. O script lê o CSV, busca a malha municipal do ES na API pública do IBGE (`https://servicodados.ibge.gov.br/api/v3/malhas/estados/32?intrarregiao=municipio&formato=application/vnd.geo+json`), calcula o centroide de cada polígono (média ponderada por área, sem dependência nova) e grava as colunas `lat,lng` no próprio CSV, com 6 casas.
- Alterar `docs/specs/041-municipios-es.csv`: o cabeçalho passa a ser `codigo_ibge,nome,microrregiao,intermediaria,lat,lng`.
- Criar `backend/alembic/versions/0067_municipios_es.py`: tabela do "Modelo de dados" da spec, os 78 INSERTs literais gerados do CSV, `GRANT SELECT` para `crm_app` e nenhum grant de escrita.
- Teste: `backend/tests/producao/test_regioes_municipios.py`.

**Produz:** a tabela `municipios_es(codigo_ibge int PK, nome text, nome_normalizado text UNIQUE, microrregiao text, intermediaria text, lat numeric(9,6), lng numeric(9,6))`.

- [ ] Teste `test_municipios_es_contagens`:
  - `count(*) == 78`;
  - contagens por microrregião e por intermediária iguais às da spec, seção "Tabela de referência";
  - todo `lat` entre −21,4 e −17,8 e todo `lng` entre −41,9 e −39,6.
- [ ] Teste `test_municipios_es_somente_leitura_para_app`: com o papel `crm_app`, `INSERT` levanta `InsufficientPrivilege`.
- [ ] Rode os dois testes e veja falhar. Depois rode o script, escreva a migração e rode `alembic upgrade head`, `downgrade 0065` e `upgrade head`.
- [ ] Rode os testes e veja passar. Commit: `feat(producao): tabela municipios_es com microrregião e intermediária (#379)`.

### Tarefa 2: normalização e casamento de município

**Arquivos:**
- Criar `backend/app/producao/regioes/__init__.py` (vazio).
- Criar `backend/app/producao/regioes/municipios.py`.
- Teste: `backend/tests/producao/test_regioes_municipios.py`.

**Produz:**
- `normalizar_cidade(texto: str | None) -> str`: tira o sufixo `[-/] ?ES` do fim, os acentos, a caixa e os espaços repetidos, sem cortar o tamanho. Reaproveite `normalizar` de `app/producao/importadores/normalizacao.py` se ela não cortar.
- `@dataclass(frozen=True) class Municipio`: `codigo_ibge`, `nome`, `microrregiao`, `intermediaria`, `lat: float`, `lng: float`.
- `carregar_municipios(db: Session) -> dict[str, Municipio]`, com a chave `nome_normalizado`.

- [ ] Teste parametrizado `test_normalizar_cidade`: `"Vitória - ES"`, `"Vitória/ES"`, `"VITORIA"`, `" vitória "` e `"Vitoria-ES"` viram `"vitoria"`. Os nomes longos `"Cachoeiro de Itapemirim"` e `"São Domingos do Norte"` voltam inteiros.
- [ ] Teste `test_todo_municipio_casa_consigo`: para cada linha da tabela, `normalizar_cidade(nome)` é igual a `nome_normalizado`.
- [ ] Veja falhar, implemente, veja passar. Commit.

### Tarefa 3: cálculo das regiões

**Arquivos:**
- Criar `backend/app/producao/regioes/calculo.py`.
- Alterar `backend/app/producao/schemas.py`: modelos da seção "Contrato da API" da spec, com os nomes exatos `RegioesProducao`, `RegiaoProducao`, `CorretorRegiao`, `ResponsavelRegiao`, `FaixasRegioes` e `KpisRegioes`.
- Teste: `backend/tests/producao/test_regioes_calculo.py`, com fixtures fictícias no padrão de `tests/test_producao_api.py`.

**Consome:**
- Tarefa 2;
- `q.contexto`, `q.pel`, `q.agrupar`, `q.principais`, `q.identidade` e `q.grupo` (de `app/producao/consultas.py`);
- `indicadores.base_oficial`, `variacao` e `mes_anterior`.

**Produz:** `calcular_regioes(db: Session, usuario: UsuarioAtual, filtros: FiltrosRegioes) -> s.RegioesProducao`.
- `FiltrosRegioes` tem `referencia: date | None`, `periodo: PeriodoProducao = "mes"`, `produto: ProdutoProducao | None`, `responsavel_id: UUID | None` e `divisao: Literal["micro", "intermediaria"] = "micro"`.

Regras: as 11 regras da spec, sem exceção. Faça um teste por critério de aceite da spec que toca o cálculo:

- [ ] `test_invariante_gestao`: Σ regiões + `fora_es` + `sem_localizacao` + `diferenca` = total da Visão Geral (`/producao/visao-geral`, mesma referência, período e produto), centavo a centavo.
- [ ] `test_invariante_linhas`: Σ regiões + `fora_es` + `sem_localizacao` = Σ realizado das linhas de `q.principais`.
- [ ] `test_comercial_ve_so_carteira`:
  - o comercial A recebe só os corretores com `responsavel_id = A`;
  - com `responsavel_id = B`, regiões, contagens, `responsaveis` e alertas vêm vazios;
  - `diferenca` e as linhas não vinculadas nunca aparecem para o comercial.
- [ ] `test_grupo_sem_realizado`: `producao_grupo` presente com `realizado` nulo dá `kpis.total is None` e `faixas.diferenca is None`.
- [ ] `test_responsavel_sem_diferenca`: com `responsavel_id`, o total é a soma das linhas e `diferenca is None`.
- [ ] `test_crescimento_parcial`. Corretores com realizado 110 e pct 10, realizado 200 e pct 100, e realizado 50 sem pct:
  - `cresc` = (310 / (100 + 100) − 1) × 100 = 55,0;
  - `cobertura_cresc == {"com_base": 2, "total": 3}`.
- [ ] `test_crescimento_base_nao_positiva`: Σ base ≤ 0 dá `cresc is None`.
- [ ] `test_sem_producao_12_meses`:
  - entra no alerta o corretor com linha no mês −3 e nenhuma na referência;
  - não entra quem nunca produziu;
  - não entra quem só produziu há 13 meses.
- [ ] `test_nomes_protegidos`: corretor com `anonimizado_em` sai como `"Corretor anonimizado"`, e linha não vinculada sai como `"Produção não vinculada"`.
- [ ] `test_sem_documento_no_json`: a regex `\d{3}\.?\d{3}\.?\d{3}-?\d{2}|\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}` não casa com `model_dump_json()`, inclusive em `cidades_nao_reconhecidas`.
- [ ] `test_codigo_regiao_estavel`: `codigo` é slug ASCII (`metropolitana`, `cachoeiro-de-itapemirim`) e é igual nas duas divisões para o mesmo nome.
- [ ] `test_jitter_deterministico`: as coordenadas do mesmo corretor são iguais em duas chamadas e ficam a menos de 0,02° do centroide.
- [ ] Veja falhar, implemente, veja passar. Commit.

### Tarefa 4: rotas, planilha e script de cobertura

**Arquivos:**
- Alterar `backend/app/producao/rotas.py`: `GET /regioes` e `GET /regioes.xlsx`, com a mesma dependência `_interno` das outras rotas.
- Criar `backend/app/producao/regioes/planilha.py`: `planilha_regioes(dados: s.RegioesProducao) -> bytes`, com as 4 abas e o formato da seção "Planilha" da spec. Use openpyxl, que já é dependência.
- Alterar `backend/app/cli.py`: subcomando `regioes-cobertura --tenant <uuid>`, que imprime JSON com contagens. Siga a spec e não imprima nomes de cidade.
- Teste: `backend/tests/producao/test_regioes_api.py`.

- [ ] `test_corretor_recebe_403`: papel `corretor` recebe 403 nas duas rotas.
- [ ] `test_tenants_isolados`: o tenant B não vê nada do tenant A nas duas rotas.
- [ ] `test_xlsx_formato`:
  - o arquivo abre no openpyxl e tem as 4 abas com os nomes da spec;
  - BRL em `'"R$" #,##0.00'` e % em `'0.0%'`;
  - `auto_filter.ref` preenchido e `freeze_panes == "A2"`;
  - nenhuma célula casa com a regex de documento;
  - o nome do arquivo segue `producao-regioes-<referencia>-<periodo>.xlsx`.
- [ ] `test_cli_regioes_cobertura`: a saída é JSON com as chaves da spec e sem nome de cidade.
- [ ] Veja falhar, implemente, veja passar. Commit.

### Tarefa 5: aba Regiões (frontend)

**Arquivos:**
- Criar `frontend/src/pages/producao/ProducaoRegioesPage.tsx` e `ProducaoRegioesPage.test.tsx`.
- Alterar `frontend/src/components/producao/ProducaoSubnav.tsx` (link "Regiões", oculto para `corretor`), a rota em `frontend/src/` (mesmo padrão das outras páginas de produção) e o cliente da API (mesmo padrão de `/producao/corretoras`).

**Tela:** seção "Telas", Entrega 1, da spec.
- KPIs;
- gráfico de barras por região com `EChart.tsx`;
- tabela com top 5 por região e alternância 4/10 (divisão);
- faixas Fora do ES, Sem localização e Diferença (esta só para a gestão);
- crescimento com a cobertura ("+8% (12 de 15 corretores)");
- aviso de % parcial quando `objetivo_cobertura < 1`;
- botão "Baixar planilha".

Siga o visual das outras páginas de Produção (`ProducaoVisaoGeralPage.tsx`). Não crie um sistema visual novo.

- [ ] `renderiza KPIs e regiões`: com resposta fictícia, mostra o nome de cada região e o total formatado em BRL.
- [ ] `alterna divisão`: ao clicar em "Regiões intermediárias", refaz a busca com `divisao=intermediaria`.
- [ ] `comercial não vê diferença`: com `faixas.diferenca` nulo, a faixa "Diferença não discriminada" não aparece.
- [ ] `crescimento parcial`: mostra "(2 de 3 corretores)".
- [ ] `estado vazio`: sem regiões, mostra a mensagem de vazio de `ProducaoStates.tsx`.
- [ ] Rode `pnpm vitest run src/pages/producao`, `pnpm lint` e `pnpm tsc --noEmit`, e veja passar. Commit.

### Verificação final

- Backend:
  - `FRONTEND_ORIGIN=http://localhost:5173 AUTH_SECRET=segredo-de-teste-do-ci mise exec -- uv run pytest -q tests/producao tests/test_producao_api.py`;
  - `ruff check`, `ruff format --check` e `mypy app`;
  - alembic up, down e up.
- Frontend: vitest, lint, tsc e build.
- Rode `gitleaks protect --staged` antes de cada commit; o lefthook já roda.
