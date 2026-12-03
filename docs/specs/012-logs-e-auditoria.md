# Spec 012 — Logs estruturados com mascaramento e auditoria só por função

- **Status:** aprovada (portão 1, Enzo, P1 = 30 dias) — revisão adversarial incorporada
- **Issue:** #16 (logs) e #42 (auditoria só por função)
- **Tamanho (/maestro):** crítica (dados pessoais, permissões, migração de banco)
- **Autor / data:** Claude (executor) — 2026-12-02

## Objetivo
Logs da API em JSON, correlacionáveis por request id e sem dado pessoal ou segredo em claro
(#16). Tabelas de auditoria gravadas só por funções `SECURITY DEFINER`, nunca por DML direto
de `crm_app` (#42).

## O que já existe (reaproveitar, não duplicar)
- `app/main.py`: `sem_query_string` (filtro só em `uvicorn.access`) e `validacao_sem_eco`
  (422 sem `input`/`ctx`/`url`; chave extra vira `campo_desconhecido`).
- `app/db.py` e `app/cli.py`: `create_engine(..., hide_parameters=True)`.
- `integracoes/bradesco/adapters.py`: `httpx`/`httpcore` em `WARNING` no mínimo.
- `Settings.app_env` (`development` por padrão).
- Auditoria: `auditoria_dados_bancarios` (0003), `auditoria_producao` (0004) e
  `auditoria_portal` (0007) já com `REVOKE ALL` de `crm_app` e escrita só por funções.
  **Exceção:** `auditoria_auth` (0002) tem `GRANT INSERT ... TO crm_app`; a escrita legítima já
  passa por `auth_auditar` (interna, chamada pelas funções `auth_*`). Nenhum código do app
  faz INSERT direto (conferido com `rg`).

## Regras de negócio
1. Todo log da API sai em uma linha JSON: `ts`, `nivel`, `logger`, `msg`, `request_id` e,
   no log de acesso, `metodo`, `rota` (sem query string), `status`, `duracao_ms`.
2. Middleware ASGI (`Observabilidade`) gera **sempre** um `request_id` UUID4 interno por
   requisição, guarda em `contextvars` e devolve no cabeçalho `X-Request-ID`. O `X-Request-ID`
   do cliente é ignorado (nem reaproveitado, nem logado: evita ID alheio, CPF no ID e cabeçalho
   duplicado). O CORS expõe `X-Request-ID` (`expose_headers`).
3. Nível da raiz por ambiente: `development` = `DEBUG`; `test`/`production` = `INFO`; `LOG_LEVEL`
   sobrepõe só a raiz. `httpx`, `httpcore`, `sqlalchemy.engine` e `sqlalchemy.pool` ficam sempre
   em `WARNING` e um filtro por origem descarta o que vier deles abaixo de `WARNING`, **mesmo
   com `LOG_LEVEL=DEBUG`** (URL, SQL, parâmetros e linhas de resultado nunca saem).
4. Um único handler JSON na raiz (`app/logs.py`, `configurar_logs`) é usado pela API, pela CLI
   e pelo `alembic/env.py` (o `fileConfig` do `alembic.ini` saiu). `uvicorn`/`uvicorn.error`
   perdem os handlers próprios e propagam para a raiz; `uvicorn.access` é desligado e o acesso
   sai do middleware (`app.acesso`). O formatter mascara `msg`, cada argumento (com contexto),
   campos `extra` (por chave) e `stack_info`.
4a. Exceção no log (API, CLI e alembic): só classe, SQLSTATE e frames (`arquivo:linha em
   função`) de toda a cadeia (`__cause__`/`__context__`); nunca a mensagem, o SQL, o
   DETAIL/CONTEXT do driver, a linha de código nem variáveis locais.
4b. Modelos com segredo/dado pessoal têm `repr` protegido (`Field(repr=False)`): `LoginIn`
   (email, senha), `AceitarConviteIn`/`ConviteTokenIn` (token, senha), `ConviteIn` e
   `ConviteCorretorIn` (email). Objeto qualquer em `args` vira `repr` mascarado; falha no
   próprio `repr` cai na regra 6.
5. O que é mascarado (ordem: decodifica `%xx`, corta query, segredos chave=valor e Bearer,
   e-mail, CNPJ/CPF pontuados, telefone formatado e, por último, sequências puras de dígitos):
   - CPF/CNPJ pontuados → `***.***.***-NN` / `**.***.***/****-NN`.
   - Sequência pura (ambígua): 14 dígitos → CNPJ; 11 dígitos com CPF válido → CPF; senão, se
     tiver forma de telefone (DDD sem zero e 9 + 8 dígitos, ou fixo 2–5) → telefone; `55` +
     telefone → telefone; o resto fica (apólice/proposta).
   - Contexto de campo (`extra` e chaves de dict): `cpf`/`cnpj`/`documento*` → máscara de
     documento; `telefone`/`celular`/`fone`/`whatsapp` → telefone; `apolice`/`proposta` → sem
     máscara.
   - E-mail (inclusive com `+`) → mesmo formato de `auth_mascarar_email` (`a***@g***.com`).
   - Telefone BR (com `+55`, parênteses, espaço ou hífen) → `(**) *****-NNNN`.
   - Cabeçalhos/chaves `authorization`, `cookie`, `set-cookie`, `token`, `access_token`,
     `refresh_token`, `client_secret`, `senha`, `password`, `segredo` → `[omitido]`
     (em dict/lista por chave que contenha esses termos, sem diferenciar maiúsculas; em texto,
     `chave=valor`/`chave: valor` dessas chaves e `Bearer <x>` → `[omitido]`).
   - Query string de qualquer URL (`?…`) é removida (generaliza `sem_query_string`); CNPJ/CPF
     no caminho da URL (ex.: Bradesco) também é mascarado pelo padrão acima.
   - Nome de segurado/cliente: não há detecção por regex. Regra: nunca logar nomes; campos
     `extra` com chave `nome`, `nome_segurado`, `segurado`, `cliente` viram `[omitido]`.
6. Falha do filtro nunca derruba a requisição nem descarta o log: em erro, a mensagem vira
   `[log omitido: falha no mascaramento]` com o `request_id`.
7. Erro não tratado → 500 `{"detail": "Erro interno", "request_id": "<id>"}` (mesmo id do
   cabeçalho e do log de acesso), sem stack, tipo ou mensagem. O middleware ASGI loga **uma**
   vez (`app.erro`, regra 4a) e engole a exceção: o `ServerErrorMiddleware`/Uvicorn não loga de
   novo. Se o corpo já começou (streaming, tarefa de fundo), só loga. `debug=False` sempre.
7a. Log de acesso (`app.acesso`): `metodo`, `rota` = template da rota (`/corretores/{corretor_id}`)
   ou `<nao_mapeada>` (404), `status`, `duracao_ms`, `request_id`. Nunca caminho bruto, query
   ou IP/porta do cliente.
7b. 422 (`validacao_sem_eco`): cada erro só com `type`, `loc` e `msg`. `loc` mantém a origem
   (`body`/`query`/…), índices e nomes de campo estáticos do contrato (OpenAPI); o resto
   (chave de dict, campo extra) vira `campo_desconhecido`. `msg` vem de tabela por `type`;
   `value_error`/`assertion_error` (texto escrito por nós, UX) só passa se não contiver valor
   da entrada e não mudar ao mascarar; senão `Valor inválido`.
8. Retenção documentada em `docs/produto/lgpd.md` (novo): **logs de aplicação 30 dias**
   (decisão P1 do Enzo); auditorias 5 anos, por tabela, executadas só pelo operador com
   `python -m app.cli expurgar-auditoria` (`auditoria_expurgar()`, `crm_owner`), agendado no
   deploy. `auth_limpar` (crm_auth, chamada no login) e `portal_cota_consumir` (requisição do
   corretor) deixam de expurgar auditoria. *Decisão do orquestrador, confirmar com o Enzo.*
   Logs do próprio PostgreSQL: política do servidor documentada no mesmo arquivo
   (`log_statement = none`, `log_error_verbosity = terse`, `log_min_error_statement = panic`).
9. Auditoria (#42): `crm_app`, `crm_auth` e `PUBLIC` não têm **nenhum** privilégio (inclusive
   SELECT, TRUNCATE, REFERENCES, TRIGGER e por coluna) em `auditoria_*` nem nas sequências; as
   tabelas são do `crm_owner`; nenhum dos dois é membro do `crm_owner`; e não executam as
   internas `auth_auditar`, `auditoria_ip` e `auditoria_expurgar`. A escrita é só pelas funções
   `SECURITY DEFINER` existentes, que já validam sessão/tenant antes de gravar.
9a. Fronteira SQL da auditoria: `auth_auditar` grava `auditoria_ip(p_ip)` (inet válido truncado
   em /24 ou /48; texto inválido ou > 64 caracteres → NULL); `portal_cota_consumir` grava só
   seguradora cadastrada em `seguradoras` (senão NULL). Não se cria função nova sem
   chamador (se um dia o app precisar auditar fora das funções, cria-se `app_auditar_*` com
   `app_current_tenant()` e sessão validadas).

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| auditoria_* | — | — | — | sem mudança de coluna; `REVOKE ALL` de `crm_app`/`crm_auth`/`PUBLIC` (tabela e sequência) |

Migração: `0009_auditoria_so_funcao` com `down_revision = "0007"`. O número 0008 está
reservado ao branch da base de corretores (ainda não mesclado); se ele entrar antes,
esta migração é rebaseada para `down_revision = "0008"` (renumerar não é preciso).
Nota: após o rebase a cadeia terminou como 0007 -> 0009 -> 0008 -> 0008a (a 0009 ficou
antes da 0008).
- Upgrade: cria `auditoria_ip` e `auditoria_expurgar`; troca `auth_auditar`, `auth_limpar` e
  `portal_cota_consumir`; `REVOKE EXECUTE ... FROM PUBLIC` nas internas; `REVOKE ALL` nas
  quatro auditorias e sequências; ao fim, **inventário da ACL efetiva** (regra 9) em `DO`:
  diverge → a migração falha.
- Downgrade (para 0007, o pai efetivo): restaura as definições da 0002/0007 (lidas dos
  arquivos), remove as funções novas e devolve `GRANT INSERT ON auditoria_auth` e
  `USAGE, SELECT` na sequência para `crm_app`. Reversível.

## Contrato da API
| Método | Rota | Permissão | Request (schema) | Response (schema) | Erros |
|---|---|---|---|---|---|
| * | todas | inalterada | (`X-Request-ID` do cliente é ignorado) | + cabeçalho `X-Request-ID` (exposto no CORS) | 500 = `{detail, request_id}`; 422 = `[{type, loc, msg}]` |

## Telas
- N/A (só backend). O frontend pode exibir o `request_id` do 500 numa issue futura.

## Casos de borda
- Log com `%` args contendo CPF (`logger.info("cpf %s", cpf)`) → mascarado após formatar.
- Exceção cuja mensagem contém e-mail/CPF (ex.: `IntegrityError` com valor) → texto da
  exceção e stack mascarados no log; resposta 500 genérica.
- 11 dígitos que não são CPF válido (ex.: telefone, número de apólice) → mascarar como
  telefone se casar o padrão; apólice/proposta não é mascarada (não é dado pessoal).
- Log fora de requisição (CLI, lifespan, alembic) → `request_id: null`.
- `X-Request-ID` com 10 KB, com CPF, repetido ou de outra requisição → ignorado; sempre UUID novo.
- CPF codificado na URL (`123%2E456…`) → decodificado antes de mascarar; 404 loga `<nao_mapeada>`.
- Falha de migração/CLI com DETAIL do PostgreSQL → stderr só com classe/SQLSTATE/frames;
  recusa escrita por nós (`RuntimeError` exato) sobe com a mensagem própria.
- URL do `httpx` com CNPJ no caminho e token na query → caminho mascarado, query removida.

## Permissões
- Sem mudança de RLS. `auditoria_*`: leitura e escrita só por funções `SECURITY DEFINER` do
  `crm_owner`; `crm_app`/`crm_auth` sem DML e sem uso das sequências.

## Dados pessoais envolvidos
- CPF, CNPJ, e-mail, telefone, nome, tokens/cookies/senhas podem chegar ao logging; esta spec
  garante que não saiam em claro. Auditoria guarda só e-mail mascarado e IP truncado (0002).
- Testes usam só marcadores fictícios (CPF válido gerado, `fulano@exemplo.test`, token `tok-ficticio-…`).

## Fonte de dados
- N/A.

## Critérios de aceite
- **Dado** um log `logger.info("cpf %s email %s", "123.456.789-09", "fulano@exemplo.test")` (fictícios)
  **quando** capturado no handler JSON **então** nem os dígitos do CPF nem o e-mail aparecem;
  aparecem `***.***.***-09` e `f***@e***.test`.
- **Dado** `extra={"authorization": "Bearer tok-ficticio-123", "cookie": "crm_sessao=abc"}`
  **quando** logado **então** a saída tem `[omitido]` e não contém `tok-ficticio-123` nem `abc`.
- **Dado** uma rota de teste que lança `ValueError("falhou para fulano@exemplo.test cpf 12345678909")`
  **quando** chamada **então** responde 500 `{"detail": "Erro interno", "request_id": …}` sem o
  e-mail, o CPF, `ValueError` ou `Traceback`; o log capturado tem a stack com ambos mascarados.
- **Dado** um POST com campo `senha: "tok-ficticio-xyz"` e um campo extra com chave CPF
  **quando** falha a validação **então** o 422 e o log capturado não contêm o marcador nem o CPF.
- **Dado** erros 422 aninhados com chave dinâmica CPF, `value_error` que ecoa a entrada ou traz
  e-mail **quando** respondidos **então** `loc` vira `campo_desconhecido` e `msg` vira `Valor
  inválido`; `value_error` sem eco (ex.: "SUSEP obrigatória") é mantido.
- **Dado** `GET /corretores?busca=<CPF>`, `/corretores/{uuid}?token=…` e um 404 com CPF
  codificado **quando** logados **então** `rota` = `/corretores`, `/corretores/{corretor_id}` e
  `<nao_mapeada>`, sem query, CPF, token nem IP.
- **Dado** o servidor real (`uvicorn app.main:app`) **quando** recebe essas URLs **então** toda
  linha de stdout/stderr é JSON, não há `uvicorn.access` e nenhum marcador aparece.
- **Dado** uma `IntegrityError` encadeada com DETAIL/SQL/CPF/e-mail fictícios **quando** logada
  **então** só aparecem `IntegrityError`, `Causada por: RuntimeError` e frames.
- **Dado** exceção em middleware, tarefa de fundo e streaming **quando** ocorrem **então** há
  exatamente um log `app.erro` por exceção e nenhum de `uvicorn.error`.
- **Dado** `LoginIn`/`AceitarConviteIn` com marcadores, dict com `authorization` e texto com
  `senha=`/`cookie:`/`Bearer` **quando** logados (args posicionais ou mapeados) **então** nenhum
  marcador sai; objeto cujo `repr` lança → `[log omitido: falha no mascaramento]`.
- **Dado** CPF pontuado, e-mail com `+`, `+55 (11) 98765-4321`, `(11) 3456-7890` e
  `5511987654321` **quando** mascarados **então** saem as máscaras da regra 5; `apólice
  10000000001`, `0123456789` e textos comuns ficam como estão.
- **Dado** `LOG_LEVEL=DEBUG` e as origens forçadas em DEBUG **quando** `httpx` faz uma requisição
  real (transporte mock) e o SQLAlchemy executa SQL **então** nada deles sai; um `WARNING` do
  `httpx` com URL sai mascarado e em JSON único.
- **Dado** a CLI (`python -m app.cli expurgar-auditoria`) e o `alembic current` com URL de banco
  contendo marcadores **quando** falham **então** o stderr não tem os marcadores nem
  `Traceback` da CLI (só JSON com `OperationalError`).
- **Dado** um log do `httpx` com URL `.../cnpj/11222333000181?token=tok-ficticio` **quando**
  capturado **então** não contém `11222333000181` completo nem `tok-ficticio`.
- **Dado** requisições sem `X-Request-ID`, com UUID alheio, com CPF, repetido ou com 10 KB
  **quando** respondidas **então** cada uma recebe UUID4 novo, igual ao do log de acesso e do
  corpo do 500; 20 requisições concorrentes têm 20 ids distintos; o CORS expõe `X-Request-ID`.
- **Dado** `APP_ENV=production` **quando** a app sobe **então** a raiz está em `INFO` e
  `httpx`/`httpcore`/`sqlalchemy.engine` em `WARNING`; `LOG_LEVEL=DEBUG` sobrepõe só a raiz.
- **Dado** a migração 0009 aplicada **quando** se consulta, para `crm_app`, `crm_auth` e
  `PUBLIC`, `has_table_privilege` (todos os privilégios), `has_any_column_privilege`,
  `has_sequence_privilege` e `has_function_privilege` nas internas **então** tudo é `false`; e
  `INSERT INTO auditoria_auth` como `crm_app` dá 42501.
- **Dado** `auth_auditar` com IP `fulano@exemplo.test` e `10.9.8.7` **quando** grava **então**
  `ip_truncado` = NULL e `10.9.8.0/24`; `portal_cota_consumir` com seguradora desconhecida grava
  NULL e com `bradesco` grava `bradesco`.
- **Dado** linhas de auditoria com 6 e 4 anos **quando** `auth_limpar` roda (crm_auth) **então**
  nada some; **quando** `auditoria_expurgar()` roda (crm_owner) **então** só as de 6 anos somem.
- **Dado** a 0009 aplicada **quando** um login/logout/convite ocorre **então** o evento continua
  gravado em `auditoria_auth` (via `auth_auditar`).
- **Dado** a 0009 **quando** `alembic downgrade 0007` e `upgrade head` **então** ambos passam, o
  downgrade devolve o `GRANT INSERT` original e remove `auditoria_expurgar`, e o upgrade revoga
  de novo.
- **Dado** o filtro de mascaramento lançando exceção **quando** um log passa **então** a
  requisição segue e sai `[log omitido: falha no mascaramento]`.

## Decisões
- **P1. Retenção dos logs de aplicação: 30 dias** (Enzo, portão 1, 2026-12-02). Logs já
  mascarados; a auditoria formal segue nas tabelas por 5 anos.
- **Expurgo das auditorias só pelo operador** (`expurgar-auditoria`), não mais no login nem na
  requisição do corretor. *Decisão do orquestrador, confirmar com o Enzo.*
- **Mensagens de `value_error` mantidas no 422 quando não ecoam a entrada** (o frontend mostra
  "SUSEP obrigatória" etc.). *Decisão do orquestrador, confirmar com o Enzo.*

## Fora do escopo
- Envio para serviço externo de logs/observabilidade, métricas e tracing.
- Rotação/armazenamento físico dos logs no servidor (vai com o deploy).
- Exibir `request_id` no frontend.
- Detecção de nomes próprios em texto livre.

## Triagem da revisão adversarial (l16adv, Codex)
| # | Sev. | Achado | Decisão | Regra / critério |
|---|---|---|---|---|
| 1 | ALTA | DETAIL/SQL do driver no log | Aceito: exceção só com classe, SQLSTATE e frames | 4a; IntegrityError encadeada |
| 2 | ALTA | `repr` de `LoginIn`/`AceitarConviteIn`; segredo em texto livre | Aceito: `repr=False` + chave=valor/Bearer em texto | 4b, 5; args/modelos/falha de repr |
| 3 | ALTA | 500 duplicado e corpo já iniciado | Aceito: ASGI loga uma vez e engole; `debug=False` | 7; middleware, fundo, streaming |
| 4 | ALTA | Acesso com IP e caminho bruto | Aceito: `app.acesso` com rota template; `uvicorn.access` desligado | 7a; uvicorn real, 404, URL codificada |
| 5 | ALTA | alembic/CLI fora da política | Aceito: mesmo handler, `hide_parameters`, stderr sanitizado; PostgreSQL documentado | 4, 8; CLI e alembic com falha |
| 6 | ALTA | Expurgo global por `crm_auth`/requisição | Aceito: `auditoria_expurgar` só do operador (confirmar com o Enzo) | 8; expurgo e ACL de EXECUTE |
| 7 | ALTA | IP e seguradora arbitrários na auditoria | Aceito: `auditoria_ip` e seguradora cadastrada | 9a; IP e seguradora |
| 8 | MÉDIA | Reuso de ID alheio; CORS | Aceito: UUID interno sempre; CORS expõe | 2; ids, concorrência, CORS |
| 9 | MÉDIA | Formatos e ambiguidades de máscara | Aceito: ordem de normalização + contexto de campo | 5; máscaras e negativos |
| 10 | MÉDIA | DEBUG solta payload | Aceito: origens ruidosas sempre ≥ WARNING + filtro | 3; httpx/SQLAlchemy em DEBUG |
| 11 | MÉDIA | 422 com `msg`/`loc` dinâmicos | Aceito: `msg` por código, `loc` estático | 7b; 422 aninhado |
| 12 | MÉDIA | Inventário de ACL incompleto | Aceito: ACL efetiva (PUBLIC, colunas, sequências, funções, dono, membros) | 9; ACL e downgrade |
| 13 | MÉDIA | Retenção de 5 anos não cobre todas as auditorias | Aceito: expurgo por tabela nas quatro | 8; corte com datas controladas |
| 14 | BAIXA | Revisão só estática | Ciente: critérios agora com teste | — |
