# Spec 009 — Login com papel de banco próprio (crm_app não emite sessão nem credencial)

- **Status:** rascunho (rev. 2: aplica a revisão adversária)
- **Issue:** #36
- **Tamanho (/maestro):** crítica (autenticação, permissões, migração de banco)
- **Autor / data:** Claude (executor c36) — 2026-11-30

## Objetivo
Hoje `crm_app` tem EXECUTE em `auth_credencial` e `auth_criar_sessao`. Uma injeção de SQL em
qualquer rota lê `usuario_id`/`credencial_versao` de um gestor, chama `auth_criar_sessao` com um
`token_hash` escolhido e fixa `app.sessao` com esse hash: `app_current_usuario()`/
`auth_exige_gestor()` passam a aceitar o atacante como gestor. A senha nunca é exigida pelo banco.
Objetivo: **nada que rode como `crm_app` cria sessão, convite ou muda papel de usuário.**

## Ameaça e opções
Ameaça principal: **SQLi pela conexão `crm_app`**. Secundária: **RCE no backend** (lê o ambiente).

| | (a) papel `crm_auth` | (b) função valida a senha no banco | (c) as duas |
|---|---|---|---|
| Ideia | 2ª conexão com as funções que criam sessão/credencial; `crm_app` perde EXECUTE | `auth_login(email, senha)` compara o hash no banco | (a) + (b) |
| SQLi via `crm_app` | resolve | resolve só o login (convite continua) | resolve |
| SQLi nas rotas de `crm_auth` | não — mitigado: rotas poucas e parametrizadas | resolve o login | resolve o login |
| RCE no backend | não | parcial (captura senhas em trânsito) | parcial |
| Hash | mantém argon2id | pgcrypto não tem argon2: troca para bcrypt + rehash | idem (b) |
| Extensão | nenhuma | `pgcrypto` (o `crm_owner` não tem CREATE no CI) | idem |
| Senha em claro no SQL | não | sim (risco em log do servidor) | sim |
| Tamanho | médio: 2 migrações de privilégio, 1 engine, rotas trocam dependência | grande | maior |

**Recomendação: (a).** Fecha a ameaça da issue sem trocar o algoritmo nem instalar extensão.

## Regras de negócio (opção a)
1. Papel `crm_auth` (LOGIN, NOSUPERUSER, NOBYPASSRLS, NOCREATEDB, NOCREATEROLE, **NOINHERIT**, sem
   ser membro de `crm_app`/`crm_owner` nem o contrário), criado fora das migrações (é do cluster).
2. `crm_auth` tem EXECUTE só nas funções da tabela abaixo. Nenhum privilégio em tabela, view,
   sequência ou outra função. `USAGE` em `public` vem de `PUBLIC` (padrão do PG16; não concedemos).
3. `crm_app` fica só com `auth_sessao` e `auth_encerrar_sessao` entre as funções `auth_*` de escrita.
4. Engine separado (`AUTH_DATABASE_URL`) com dependência `DbAuthDep`, usado **só** nas rotas
   listadas em "Rotas em crm_auth". Nas rotas de gestor, a conexão `crm_auth` recebe `app.sessao`
   e `app.tenant` por `set_config` parametrizado (como `DbDep` faz), e `auth_exige_gestor()`
   valida a sessão dentro da função SECURITY DEFINER.
5. `DbAuthDep = Annotated[Session, Depends(sessao_db_auth, scope="function")]`: commit antes de
   enviar o cookie, como `DbDep` (evita 401 logo após login/aceite).
6. Engine de auth: `hide_parameters=True`, `pool_size=3`, `max_overflow=0`, `pool_timeout=5`;
   timeout do pool vira **503** com `Retry-After`.
7. **Argon2 nunca roda com conexão presa.** Login: transação 1 (`auth_limpar`, limite,
   `auth_registrar_tentativa`, `auth_credencial`) → commit devolve a conexão → Argon2 no app →
   transação 2 (`auth_criar_sessao`). Aceite: `auth_convite_preview` primeiro (token inválido → 400
   sem Argon2) → commit → Argon2 → `auth_aceitar_convite`.
8. **Limite no aceite de convite:** mesmo mecanismo do login (`auth_registrar_tentativa` com
   chave derivada do IP e do token). Recomendo 10 falhas por IP em 15 min → 429 com `Retry-After`.
9. Contrato HTTP, cookies, limite do login, tempo constante (hash fictício) e Argon2: sem mudança.

### Divisão das funções
| Função | Antes | Depois |
|---|---|---|
| `auth_limpar()`, `auth_registrar_tentativa(bytea, text)` | crm_app | crm_auth |
| `auth_credencial(text)`, `auth_criar_sessao(...)` | crm_app | crm_auth |
| `auth_convite_preview(bytea)`, `auth_aceitar_convite(...)` | crm_app | crm_auth |
| `auth_convidar`, `auth_reemitir_convite`, `auth_redefinir_acesso` | crm_app | crm_auth (exigem gestor por sessão) |
| `auth_alterar_usuario` (muda papel/ativo) | crm_app | crm_auth (exige gestor por sessão) |
| `auth_sessao(bytea)`, `auth_encerrar_sessao(bytea)` | crm_app | crm_app (endurecidas, ver abaixo) |
| `auth_criar_primeiro_gestor` | só crm_owner (CLI) | sem mudança |

### Rotas em crm_auth (inventário fechado, teste garante)
`POST /auth/login`, `POST /auth/convites/preview`, `POST /auth/convites/aceitar` e as rotas de
`app/usuarios/rotas.py` que convidam, reemitem convite, redefinem acesso ou alteram usuário.
Listagem de usuários e todo o resto seguem em `crm_app`.

## Por que convites também saem de crm_app (ALTA 1 da revisão)
Na rev. 1, SQLi em `crm_app` durante uma requisição de gestor chamava `auth_convidar` com
`token_hash` escolhido e aceitava o convite pela rota pública (`crm_auth`): virava gestor com
conta própria. Gerar o token no banco não resolve: a SQLi lê o retorno da função. Fechamento:
emitir convite, redefinir acesso e mudar papel passam para `crm_auth`; `crm_app` não tem EXECUTE.
**Residual declarado:** (1) SQLi em `crm_app` numa requisição de gestor ainda lê e altera o que o
gestor alcança pelas tabelas durante aquela requisição, mas não cria conta, convite nem sessão;
(2) SQLi nas rotas de `crm_auth` (poucas, só `text()` com parâmetros, teste proíbe SQL
interpolado) ou RCE emitem convite/sessão. Confirmação extra para convite de gestor (ex.:
reautenticar com senha) fica como pergunta 3.

### auth_sessao e auth_encerrar_sessao (MEDIA)
Risco: SQLi que vaza `current_setting('app.sessao')` de um gestor pode, em SQLi posterior, chamar
`auth_sessao(hash)` e manter a sessão viva até o limite absoluto. Na 0006 (`CREATE OR REPLACE`):
`auth_sessao` recusa usuário inativo e `credencial_versao` divergente; `auth_encerrar_sessao` só
apaga a sessão cujo hash é o de `app.sessao`. Residual: dentro do limite absoluto, quem tem o hash
ainda usa a sessão pela conexão `crm_app` (não pelo HTTP: o cookie exige o token, não o hash).

## Subida do app (ALTA 2)
- `lifespan` do FastAPI abre uma conexão em cada engine antes de aceitar tráfego e confere:
  - auth: `AUTH_DATABASE_URL` não vazia; `current_user = 'crm_auth'`; não superusuário, sem
    BYPASSRLS, não dono do schema; `pg_has_role(current_user, 'crm_app', 'MEMBER')` e
    `pg_has_role(current_user, 'crm_owner', 'MEMBER')` falsos.
  - app (guard inverso, em `make_app_engine`): `current_user = 'crm_app'`; não membro de
    `crm_auth` nem `crm_owner`; `DATABASE_URL` ≠ `AUTH_DATABASE_URL`.
- Qualquer falha → o processo não sobe (erro sem a URL no texto). O listener `connect` continua
  como segunda barreira.

## Modelo de dados — migração em 2 passos (deploy e rollback)
Sem tabela nova.
- **0005 (aditiva):** exige `crm_auth` existente (helper `exige_papel(conn, nome)`, mensagem
  clara, nada aplicado); `GRANT EXECUTE` a `crm_auth` nas funções da tabela. `crm_app` mantém
  tudo. App antigo e novo funcionam.
- **0006 (restritiva):** `REVOKE EXECUTE ... FROM crm_app` nas funções movidas; endurece
  `auth_sessao`/`auth_encerrar_sessao`;
  `ALTER DEFAULT PRIVILEGES FOR ROLE crm_owner REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC` (global:
  a forma `IN SCHEMA` não revoga o padrão global do Postgres); `REVOKE EXECUTE ... FROM PUBLIC`
  em toda função de `public` que ainda o tenha (inventário: `interacoes_antes_inserir()` da 0003,
  `app_current_tenant()` da 0001 e o que o teste achar), com `GRANT` explícito a `crm_app` onde a
  RLS/os gatilhos precisam. Funções SECURITY DEFINER: todo objeto qualificado com `public.`.
- **Deploy:** 0005 → app novo → 0006. **Rollback:** desce 0006 → app antigo → desce 0005. Em cada
  passo login e convites funcionam (sem janela de indisponibilidade).
- **Descida:** inverso exato (inclusive o default privilege e os REVOKE FROM PUBLIC). Não apaga o
  papel. Não mexe em `USAGE` do schema (vem de `PUBLIC`). Teste compara a ACL das funções
  (`proacl`/`has_function_privilege`) com o estado da 0004.

## Segredos e ambiente (só nomes) — mesmo pacote de entrega
- `AUTH_DATABASE_URL` (nova) em `Settings.auth_database_url`.
- **Antes do merge desta PR**, no mesmo pacote: PR no agentes-hub para o `wt-db` gerar
  `AUTH_DATABASE_URL` no `mise.local.toml` (e `GRANT CONNECT` a `crm_auth` se o banco tiver
  `REVOKE CONNECT FROM PUBLIC`; e `REVOKE TEMP ON DATABASE ... FROM PUBLIC` nos bancos novos).
  Sem isso, `alembic upgrade head`, backend e testes quebram nos worktrees.
- O que o Enzo roda uma vez (o agente não roda sudo):
  `sudo -u postgres psql -c "CREATE ROLE crm_auth LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT"`
  e `sudo -u postgres psql -c "\password crm_auth"`; depois grava a senha em
  `~/.config/secrets/crm-schmid.env` (o agente não lê nem escreve esse arquivo).

## CI e staging (#15)
- `ci.yml`, passo "papéis e extensão": `CREATE ROLE crm_auth LOGIN NOSUPERUSER NOBYPASSRLS
  NOCREATEDB NOCREATEROLE NOINHERIT` (senha fixa de teste), `REVOKE TEMP ON DATABASE ... FROM
  PUBLIC`, exporta `AUTH_DATABASE_URL`. Antes de criar o papel, um passo roda a 0005 e confere a
  falha clara (papel inexistente). A sequência sobe/desce/sobe cobre 0005 e 0006.
- Staging (#15): papel `crm_auth`, segredo `AUTH_DATABASE_URL`, `REVOKE TEMP`, +3 conexões por
  worker no limite do Postgres (pool 3, overflow 0), ordem de deploy/rollback em 2 passos.

## Casos de borda
- `AUTH_DATABASE_URL` vazia, como `crm_app`/`crm_owner`, ou com herança → não sobe.
- `DATABASE_URL` como `crm_auth` → não sobe.
- Rajada de logins ou de aceites → limite barra antes do Argon2; pool esgotado → 503 em 5 s, sem
  conexão `idle in transaction` durante Argon2.
- Token de convite inválido em massa → 400 sem Argon2; após o limite, 429.
- Gestor rebaixado entre as duas transações do login → `auth_criar_sessao` recusa pela versão (401).

## Permissões
- `crm_app`: sem EXECUTE nas 10 funções movidas; mantém `auth_sessao`/`auth_encerrar_sessao`.
- `crm_auth`: EXECUTE só nas 10 funções; nenhuma tabela/view/sequência; RLS inalterada.
- `PUBLIC`: sem EXECUTE em nenhuma função de `public`, inclusive futuras; sem TEMP no banco.
- Escopo do inventário: só funções de `public` que **não** pertencem a extensões (sem
  `pg_depend` com `deptype = 'e'`). As funções do pgvector ficam como a extensão as instala e
  não são revogadas: são SECURITY INVOKER (rodam com o papel de quem chama, sujeito a RLS e
  aos GRANTs de tabela) e não dão acesso a dados; revogá-las quebraria a extensão.

## Dados pessoais envolvidos
- E-mail e hash de senha só dentro das funções SECURITY DEFINER; `crm_auth` recebe o hash para o
  Argon2 no app. `hide_parameters=True` nos dois engines. Testes só com dados fictícios.

## Fonte de dados
- N/A.

## Critérios de aceite
- **Dado** `crm_app` **quando** chama qualquer das 10 funções movidas **então** `42501`.
- **Dado** `crm_app` com `app.tenant`/`app.sessao` de gestor **quando** tenta credencial → sessão,
  ou `auth_convidar` → aceite **então** falha e nenhuma conta/sessão/convite é criada.
- **Dado** `crm_auth` **quando** faz SELECT/INSERT em qualquer tabela, view ou sequência, ou chama
  `auth_sessao`/`auth_encerrar_sessao` **então** `42501`. Teste de allowlist: o conjunto de
  `pg_proc` executáveis e de `pg_class` acessíveis por `crm_auth` é exatamente o esperado
  (cobre 0001–0004 e funções internas `auth_*`).
- **Dado** qualquer função em `public` **então** `PUBLIC` não tem EXECUTE; função criada depois da
  0006 por `crm_owner` também não.
- **Dado** `AUTH_DATABASE_URL` vazia, como `crm_app`, como `crm_owner`, ou papel com herança
  **quando** o app sobe **então** falha no `lifespan`. Idem `DATABASE_URL` como `crm_auth`.
- **Dado** o engine de auth **então** `hide_parameters` é verdadeiro e `max_overflow == 0`.
- **Dado** o app **então** só as rotas do inventário usam `DbAuthDep` (teste lista as rotas).
- **Dado** os módulos de auth/usuários **então** nenhum SQL montado por f-string/concatenação.
- **Dado** login válido **então** 204 com cookie e `GET /auth/me` imediato funciona (sem corrida);
  testes atuais de `test_auth_api.py` verdes.
- **Dado** 5 falhas por e-mail+IP (20/e-mail, 30/IP) **então** 429 sem Argon2 (testes atuais).
- **Dado** Argon2 em curso **então** nenhuma conexão de auth fica `idle in transaction`.
- **Dado** token de convite inválido **então** 400 sem Argon2; 10 falhas/IP → 429.
- **Dado** convite válido **então** preview e aceite iguais a hoje; `test_auth_db.py` adaptado
  (`test_aceite_concorrente_com_reemissao` passa a usar `crm_auth` nos dois lados).
- **Dado** sessão de usuário desativado ou com versão trocada **quando** `auth_sessao` **então** NULL.
- **Dado** `auth_encerrar_sessao(h)` com `h` ≠ `app.sessao` **então** nada é apagado.
- **Dado** 0005 e 0006 **quando** sobem, descem e sobem **então** ACL das funções e default
  privileges voltam exatamente ao estado da 0004.
- **Dado** papel inexistente **então** `exige_papel` falha com mensagem clara (pytest com nome
  fictício; passo do `ci.yml` com a 0005 real antes do `CREATE ROLE`).
- **Dado** pool de auth esgotado **então** 503 com `Retry-After`.

## Riscos
- Residual: SQLi nas rotas de `crm_auth` ou RCE emitem sessão/convite; SQLi em `crm_app` numa
  requisição de gestor age como o gestor naquela requisição (sem conta/sessão nova).
- Mais rotas em `crm_auth` (as de gestão de usuários): superfície maior para o papel forte;
  aceito porque todas exigem sessão de gestor validada no banco.
- Divergência de ambiente se `wt-db`/staging não forem ajustados: a 0005 falha cedo, e a PR do
  `wt-db` entra antes desta.
- Pool pequeno: rajada legítima dá 503 rápido em vez de travar; o limite de tentativas protege.

## Perguntas para o Enzo
1. Aceita (a), sabendo que não protege contra RCE nem SQLi nas rotas de `crm_auth`? **Recomendo
   sim**; (b) troca argon2id por bcrypt, exige pgcrypto e não cobre convites.
2. Convite, redefinição de acesso e troca de papel também saem de `crm_app` (fecha a escalada por
   convite)? **Recomendo sim**; deixar em `crm_app` mantém o caminho para virar gestor.
3. Convite de **gestor** pede confirmação extra (gestor redigita a senha)? **Recomendo não agora**:
   com o item 2, SQLi em `crm_app` já não convida; registrar como melhoria.
4. Você roda os dois comandos `sudo -u postgres psql` acima e grava a senha no secrets, e eu abro
   a PR do `wt-db` no agentes-hub **antes** do merge desta? **Recomendo sim** (mesmo pacote).
5. Migração em 2 passos (0005 aditiva, 0006 restritiva) em vez de uma só? **Recomendo sim**:
   deploy e rollback sem janela de login quebrado.
6. Limite do aceite de convite em 10 falhas/IP em 15 min? **Recomendo sim**.
7. Registrar (b) como melhoria futura, só se o hash migrar? **Recomendo registrar e não fazer.**

## Fora do escopo
- Opção (b)/(c), troca de algoritmo de hash, pgcrypto, confirmação extra para convite de gestor.
- O código do `wt-db` (agentes-hub) e o provisionamento do staging (#15): aqui só o que precisam.
- Reduzir o INSERT de `crm_app` em `auditoria_auth` (achado à parte).

## Desvios na implementação (c36)
- **Limite do aceite de convite**: os limiares de `auth_registrar_tentativa` (5/20/30) não dão "10 falhas por IP em 15 min". Nova função `auth_limite_convite(chave bytea, falhou boolean)` (0005, SECURITY DEFINER, advisory lock), que conta só falhas em `login_tentativas` com `ip = 'convite'` e chave HMAC do IP. A lista de crm_auth passa a ter 11 funções.
- **Token de convite inválido continua 404** (não 400), para não mudar o contrato HTTP nem o frontend. O OpenAPI ganhou só 429/503 documentados.
- **auth_sessao e "credencial_versao divergente"**: `sessoes` não guarda versão. A 0006 exige usuário ativo com `senha_hash` não nula; versão divergente já é coberta porque toda troca de versão (papel, ativo, redefinição) apaga as sessões na mesma transação.
- **Inventário de PUBLIC (0006)**: além das auth_*, PUBLIC executava `app_current_tenant`, `cpf_valido`, `cnpj_valido`, `producao_chave`, `producao_total_confere` e o gatilho `interacoes_antes_inserir`. A 0006 revoga de PUBLIC as seis, concede as cinco não-gatilho a crm_app e recusa migrar se o banco divergir do inventário.
- **Default privilege global** (`ALTER DEFAULT PRIVILEGES FOR ROLE crm_owner REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC`, sem `IN SCHEMA`): a forma por schema não revoga o padrão do Postgres.
- **Testes locais**: sem o papel crm_auth no cluster, os testes que fazem login ou usam crm_auth são pulados fora do CI (`exige_crm_auth`); no CI (`CI` definido) a falha de conexão derruba o teste.
