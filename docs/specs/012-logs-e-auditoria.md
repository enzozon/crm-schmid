# Spec 012 — Logs estruturados com mascaramento e auditoria só por função

- **Status:** rascunho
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
2. Middleware gera `request_id` (UUID4) por requisição, guarda em `contextvars` e devolve no
   cabeçalho `X-Request-ID`. `X-Request-ID` recebido só é aceito se casar `^[A-Za-z0-9-]{8,64}$`;
   senão é descartado e um novo é gerado.
3. Nível por ambiente: `development` = `DEBUG`; `test` = `INFO`; `production` = `INFO`, com
   `httpx`/`httpcore`/`sqlalchemy.engine` em `WARNING`. Override só por `LOG_LEVEL`.
4. Um único filtro de mascaramento no handler do logging raiz cobre também `uvicorn`,
   `uvicorn.access`, `uvicorn.error`, `httpx` e `sqlalchemy` (propagam para a raiz ou recebem o
   mesmo handler). Ele age sobre `msg`, `args`, campos `extra` e o texto da exceção formatada.
5. O que é mascarado:
   - CPF (com ou sem pontuação) → `***.***.***-NN`; CNPJ → `**.***.***/****-NN`.
   - E-mail → mesmo formato de `auth_mascarar_email` (`a***@g***.com`).
   - Telefone BR (10–11 dígitos, com ou sem DDD/pontuação) → `(**) *****-NNNN`.
   - Cabeçalhos/chaves `authorization`, `cookie`, `set-cookie`, `token`, `access_token`,
     `refresh_token`, `client_secret`, `senha`, `password`, `segredo` → `[omitido]`
     (em dict/lista por chave, sem diferenciar maiúsculas; em texto, `Bearer <x>` → `Bearer [omitido]`).
   - Query string de qualquer URL (`?…`) é removida (generaliza `sem_query_string`); CNPJ/CPF
     no caminho da URL (ex.: Bradesco) também é mascarado pelo padrão acima.
   - Nome de segurado/cliente: não há detecção por regex. Regra: nunca logar nomes; campos
     `extra` com chave `nome`, `nome_segurado`, `segurado`, `cliente` viram `[omitido]`.
6. Falha do filtro nunca derruba a requisição nem descarta o log: em erro, a mensagem vira
   `[log omitido: falha no mascaramento]` com o `request_id`.
7. Erro não tratado → 500 `{"detail": "Erro interno", "request_id": "<id>"}`, sem stack, tipo
   ou mensagem da exceção; a stack vai só para o log (mascarada). 422 continua via
   `validacao_sem_eco`, agora com `request_id` no log.
8. Retenção dos logs de aplicação e das tabelas de auditoria documentada em
   `docs/produto/lgpd.md` (novo): auditorias 5 anos (já aplicado por `auth_limpar` e na 0007);
   logs de aplicação conforme a pergunta P1.
9. Auditoria (#42): `crm_app` e `crm_auth` não têm INSERT/UPDATE/DELETE/TRUNCATE em nenhuma
   tabela `auditoria_*` nem nas suas sequências; a escrita é só pelas funções `SECURITY DEFINER`
   existentes, que já validam sessão/tenant antes de gravar. Não se cria função nova sem
   chamador (se um dia o app precisar auditar fora das funções, cria-se `app_auditar_*` com
   `app_current_tenant()` e sessão validadas).

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| auditoria_auth | — | — | — | sem mudança de coluna; só `REVOKE INSERT ... FROM crm_app` |

Migração: `0009_auditoria_so_funcao` com `down_revision = "0007"`. O número 0008 está
reservado ao branch da base de corretores (ainda não mesclado); se ele entrar antes,
esta migração é rebaseada para `down_revision = "0008"` (renumerar não é preciso).
- Upgrade: confere que nenhum papel além de `crm_owner` tem DML em `auditoria_*` exceto o
  INSERT conhecido de `crm_app` em `auditoria_auth` (diverge → falha, como o inventário da
  0006); depois `REVOKE INSERT ON auditoria_auth FROM crm_app`.
- Downgrade: `GRANT INSERT ON auditoria_auth TO crm_app` (estado da 0007). Reversível.

## Contrato da API
| Método | Rota | Permissão | Request (schema) | Response (schema) | Erros |
|---|---|---|---|---|---|
| * | todas | inalterada | cabeçalho opcional `X-Request-ID` | + cabeçalho `X-Request-ID` | 500 = `{detail, request_id}` |

## Telas
- N/A (só backend). O frontend pode exibir o `request_id` do 500 numa issue futura.

## Casos de borda
- Log com `%` args contendo CPF (`logger.info("cpf %s", cpf)`) → mascarado após formatar.
- Exceção cuja mensagem contém e-mail/CPF (ex.: `IntegrityError` com valor) → texto da
  exceção e stack mascarados no log; resposta 500 genérica.
- 11 dígitos que não são CPF válido (ex.: telefone, número de apólice) → mascarar como
  telefone se casar o padrão; apólice/proposta não é mascarada (não é dado pessoal).
- Log fora de requisição (CLI, lifespan) → `request_id: null`.
- `X-Request-ID` com 10 KB ou caracteres de controle → descartado, novo id gerado.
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
- **Dado** uma requisição `GET /corretores?busca=12345678909` **quando** logada pelo
  `uvicorn.access` **então** a linha JSON tem `rota` sem query e sem o CPF.
- **Dado** um log do `httpx` com URL `.../cnpj/11222333000181?token=tok-ficticio` **quando**
  capturado **então** não contém `11222333000181` completo nem `tok-ficticio`.
- **Dado** uma requisição sem `X-Request-ID` **quando** respondida **então** o cabeçalho volta
  com UUID e o mesmo valor está em todos os logs dela; com `X-Request-ID` inválido, é trocado.
- **Dado** `APP_ENV=production` **quando** a app sobe **então** a raiz está em `INFO` e
  `httpx`/`sqlalchemy.engine` em `WARNING`; `LOG_LEVEL=DEBUG` sobrepõe.
- **Dado** a migração 0009 aplicada **quando** se consulta `has_table_privilege` para `crm_app`
  e `crm_auth` em cada tabela `auditoria_*` (INSERT/UPDATE/DELETE/TRUNCATE) e `has_sequence_privilege`
  nas sequências **então** tudo é `false`; e `INSERT INTO auditoria_auth` como `crm_app` dá 42501.
- **Dado** a 0009 aplicada **quando** um login/logout/convite ocorre **então** o evento continua
  gravado em `auditoria_auth` (via `auth_auditar`).
- **Dado** a 0009 **quando** `alembic downgrade 0007` e `upgrade head` **então** ambos passam e o
  downgrade devolve o `GRANT INSERT` original.
- **Dado** o filtro de mascaramento lançando exceção **quando** um log passa **então** a
  requisição segue e sai `[log omitido: falha no mascaramento]`.

## Perguntas para o Enzo (regra de negócio)
- **P1. Retenção dos logs de aplicação.** Recomendação: 30 dias (suficiente para suporte;
  logs já mascarados; auditoria formal segue nas tabelas por 5 anos). Alternativa: 90 dias.

## Fora do escopo
- Envio para serviço externo de logs/observabilidade, métricas e tracing.
- Rotação/armazenamento físico dos logs no servidor (vai com o deploy).
- Exibir `request_id` no frontend.
- Detecção de nomes próprios em texto livre.
