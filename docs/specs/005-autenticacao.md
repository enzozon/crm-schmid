# Spec 005 — Autenticação e papéis de usuário

- **Status:** aprovada (2026-11-27). Revisada após a revisão adversária do Codex: ver "Decisões da revisão adversária".
- **Issue:** #13
- **Tamanho (/maestro):** crítica (autenticação, permissões, dados pessoais)
- **Autor / data:** orquestrador — 2026-11-27
- **Base:** `docs/produto/visao.md` (papéis) e spec 004 (RLS por `app.tenant`).

## Objetivo
Permitir que a equipe interna da Schmid entre no CRM com e-mail e senha. Cada requisição roda no banco com o inquilino e o usuário corretos, para que o RLS valha. Os papéis da descoberta são aplicados nas rotas.

## Regras de negócio
- **Papéis:** `gestor`, `administrativo` e `comercial`.
  - O enum também tem `corretor`, reservado para o portal. A API **recusa** atribuí-lo (422).
- **Identidade:** o e-mail é **global** (o CRM atende só a Schmid, confirmado na descoberta).
  - O e-mail é canonizado com `lower(trim(email))` em toda parte: cadastro, login e limite de tentativas.
- **Sem cadastro aberto.** Estados do usuário: `pendente` (sem senha), `ativo` e `inativo`.
  - **Convite:** só o `gestor` convida, informando e-mail, nome e papel.
    - Cria um usuário `pendente` e um convite com token aleatório de **32 bytes**, válido por **72 h** pelo relógio do banco.
    - O gestor copia o link na tela. **Não há envio de e-mail no MVP.**
  - **Reemitir convite** (só para usuário `pendente`): gera um novo token e invalida o anterior.
  - **E-mail que já existe** (`ativo` ou `inativo`) → 409.
  - **Redefinir acesso** (gestor, para usuário `ativo`), que substitui a recuperação de senha:
    - apaga a senha e revoga todas as sessões;
    - o usuário volta a `pendente` e recebe um convite novo.
  - **Usuário `inativo`:** não aceita convite nem pode ser redefinido; precisa ser reativado antes, com `PATCH ativo=true`.
- **Primeiro gestor:** comando `uv run python -m app.cli criar-gestor --email ... --nome ...`. A senha é pedida no terminal (`getpass`).
  - É **atômico e único**: usa `pg_advisory_xact_lock` e recusa rodar se já existir qualquer gestor.
  - Cria o inquilino Schmid se ainda não existir (tabela `inquilinos`).
- **Senha:**
  - entre 12 e 256 caracteres, sem trim;
  - hash **argon2id** (`argon2-cffi`, parâmetros padrão);
  - nunca aparece em log, resposta, erro de validação 422 nem trace.
- **Login, sem diferença observável entre os casos:** e-mail inexistente, usuário pendente ou inativo e senha errada dão **a mesma resposta (401)**.
  - O tempo também é o mesmo: quando não há hash utilizável, o servidor verifica a senha contra um hash fictício.
- **Sessão:**
  - token aleatório de 32 bytes, **novo a cada login ou aceite**; o token anterior presente no cookie é revogado;
  - o banco guarda só o **SHA-256 do token**;
  - expira após **12 h** sem uso ou **7 dias** no total, pelo relógio do banco;
  - a renovação nunca ultrapassa o prazo absoluto e nunca recua `ultimo_uso`.
  - **Cookie:** `__Host-crm_sessao` fora de development, `crm_sessao` em development. Atributos `HttpOnly`, `Secure` (fora de development), `SameSite=Lax`, `Path=/`, sem `Domain`.
  - **Logout:** apaga a sessão e limpa o cookie com os mesmos atributos.
- **Toda requisição autenticada:** a transação da requisição relê o usuário, o papel e o estado **na mesma transação** em que roda a regra de negócio. Usuário inativo ou sessão expirada → 401.
  - Mudança de papel, desativação ou redefinição **revogam todas as sessões** do usuário.
- **CSRF:** vale para todo método não seguro (`POST`, `PUT`, `PATCH`, `DELETE`), **inclusive login e aceite**. Exige:
  - `Origin` **exatamente** igual a `FRONTEND_ORIGIN`; ausente ou `null` → 403;
  - cabeçalho `X-Requested-With: crm`.
  - CORS com credenciais só para `FRONTEND_ORIGIN`.
- **Limite de tentativas no login:**
  - chaves: `HMAC-SHA256(AUTH_SECRET, email canônico)` e o IP;
  - o IP vem de `X-Forwarded-For` **só** se `TRUSTED_PROXY` estiver configurado; senão, do socket;
  - limites em 15 min: **5 falhas por e-mail+IP**, **20 por e-mail** e **30 por IP** → 429 com `Retry-After`;
  - a contagem é atômica no banco e acontece **antes** do Argon2. A tentativa bloqueada não roda o Argon2;
  - o teto por e-mail (20) limita bloqueios provocados por terceiros sem liberar força bruta. O gestor pode liberar com "redefinir acesso".
- **Último gestor:** mudanças de papel ou estado de gestores são serializadas por inquilino (`pg_advisory_xact_lock`). Depois de cada alteração deve existir ao menos 1 gestor `ativo` com senha; senão → 409.
- **Auditoria (`auditoria_auth`):** registra eventos com inquilino conhecido.
  - Eventos: login ok, logout, convite criado/reemitido/aceito, redefinição, mudança de papel e (des)ativação.
  - O e-mail é mascarado (`a***@d***.com`), e o IP é truncado (/24 ou /48).
  - Falhas de login com e-mail desconhecido ficam só em `login_tentativas` (sem inquilino, chave HMAC, retenção de 1 dia).

## Modelo de dados (migração 0002)
- **`inquilinos`:** `id uuid pk`, `nome`. Sem RLS: não tem dado de cliente; `crm_app` só lê.
- **`usuarios`:**
  - colunas: `id uuid`, `tenant_id → inquilinos`, `email citext unique`, `nome`, `papel` (enum), `senha_hash` (nula se pendente), `ativo bool`, `criado_em`, `atualizado_em`;
  - `unique (tenant_id, id)` para as FKs compostas.
- **`sessoes`:** `token_hash bytea pk`, `tenant_id`, `usuario_id`, `criada_em`, `ultimo_uso`, `expira_em_absoluto`, `ip_truncado`, `user_agent` (até 200 caracteres).
  - FK composta `(tenant_id, usuario_id) → usuarios (tenant_id, id)`.
- **`convites`:** `token_hash bytea pk`, `tenant_id`, `usuario_id`, `expira_em`, `usado_em`. FK composta.
- **`auditoria_auth`:** `id`, `tenant_id`, `usuario_id` (FK composta, pode ser nulo), `evento`, `email_mascarado`, `ip_truncado`, `em`.
- **`login_tentativas`:** `chave_email bytea`, `ip`, `em`. Sem RLS e sem acesso de `crm_app`.
- **RLS (spec 004):** `usuarios`, `sessoes`, `convites` e `auditoria_auth` têm `ENABLE` + `FORCE`, com a política padrão por `app_current_tenant()`.
- **Privilégios de `crm_app`** (a 0002 **revoga** o DML padrão dessas tabelas e concede só isto):
  - `usuarios`: `SELECT (id, tenant_id, email, nome, papel, ativo, criado_em, atualizado_em)` e `UPDATE (nome, papel, ativo, atualizado_em)`. **Sem** acesso a `senha_hash`, **sem** `INSERT`/`DELETE`;
  - `auditoria_auth`: só `INSERT`;
  - `sessoes`, `convites` e `login_tentativas`: **nenhum** acesso direto;
  - todo o resto passa pelas funções abaixo.
- **Funções `SECURITY DEFINER`** (dono `crm_owner`):
  - `SET search_path = pg_catalog, public, pg_temp` e objetos qualificados com `public.`;
  - `REVOKE EXECUTE ... FROM PUBLIC` na mesma migração e `GRANT EXECUTE` só para `crm_app`;
  - políticas extras `TO crm_owner` (só nas tabelas de autenticação) permitem a busca **antes** de existir inquilino. `crm_owner` já é dono e só é usado por migrações e por essas funções;
  - funções:
    - `auth_registrar_tentativa(chave_email, ip)`: grava e devolve se está bloqueado e o `retry_after`, de forma atômica;
    - `auth_credencial(email)`: devolve `usuario_id, tenant_id, senha_hash, credencial_versao` **só** para usuário `ativo` com senha; caso contrário, nada;
    - `auth_criar_sessao(usuario_id, credencial_versao, token_hash, token_anterior_hash, ip, ua)`: recusa se a versão mudou, revoga a anterior, limpa as tentativas daquele e-mail e devolve os prazos;
    - `auth_sessao(token_hash)`: valida pelos prazos (`now()`), renova `ultimo_uso` com `greatest`, sem passar do absoluto, e devolve `usuario_id, tenant_id`;
    - `auth_encerrar_sessao(token_hash)`;
    - `auth_convite_preview(token_hash)`: devolve **só o nome** se o convite for válido;
    - `auth_aceitar_convite(token_hash, senha_hash, token_sessao_hash, ip, ua)`: numa transação, com `FOR UPDATE` no convite **e** no usuário, revalida a validade e o estado `pendente`, grava a senha, consome o convite e cria a sessão;
    - `auth_convidar(...)`, `auth_reemitir_convite(...)`, `auth_redefinir_acesso(...)` e `auth_alterar_usuario(...)`: conferem **dentro da função** que quem chama é gestor ativo do mesmo inquilino (`app.usuario`), aplicam as regras de estado e do último gestor (com lock) e revogam sessões quando preciso.
- **Por requisição autenticada:** uma única transação faz `set_config` de `app.tenant`, `app.usuario` e `app.papel` (`SET LOCAL`), relê o usuário e roda a regra.

## Contrato da API
| Rota | Quem | Resposta |
|---|---|---|
| `POST /auth/login` `{email, senha}` | público (CSRF) | 204 + cookie · 401 genérico · 429 + `Retry-After` |
| `POST /auth/logout` | logado | 204, apaga sessão e cookie |
| `GET /auth/me` | logado | `{id, nome, email, papel}` |
| `POST /auth/convites/preview` `{token}` | público (CSRF) | `{nome}` · 404 |
| `POST /auth/convites/aceitar` `{token, senha}` | público (CSRF) | 204 + cookie · 404 · 422 senha fraca |
| `GET /usuarios` | gestor | lista `{id, nome, email, papel, ativo, pendente}` |
| `POST /usuarios/convites` `{email, nome, papel}` | gestor | 201 `{usuario_id, link, expira_em}` · 409 · 422 papel inválido |
| `POST /usuarios/{id}/convite` | gestor | 201 `{link, expira_em}` (reemissão, só para pendente) · 409 |
| `POST /usuarios/{id}/redefinir-acesso` | gestor | 201 `{link, expira_em}` · 409 se inativo ou último gestor |
| `PATCH /usuarios/{id}` `{nome?, papel?, ativo?}` | gestor | 200 · 409 último gestor · 422 papel inválido |

- O link do convite usa **fragmento**: `<FRONTEND_ORIGIN>/convite#t=<token>`. O token nunca vai em path ou query.
  - As respostas com link e as rotas `/auth/convites/*` têm `Cache-Control: no-store` e `Referrer-Policy: no-referrer`.
- Negado por padrão: toda rota fora de `/auth/login`, `/auth/convites/*` e `/health` exige sessão.
  - Sem sessão → **401**. Papel sem permissão → **403**.
  - Dependências: `usuario_atual` e `exige_papel(*papeis)`, que reutilizam a mesma transação da requisição.
- Erros de validação (422) **não** devolvem o valor enviado (o campo `input` é removido), e logs de requisição não registram corpo nem cookies.
- O OpenAPI (`backend/openapi.json`) é regenerado.
- Configuração nova (via `mise.local.toml` ou ambiente; nunca versionada): `AUTH_SECRET`, `FRONTEND_ORIGIN` e `TRUSTED_PROXY` (opcional).

## Telas (frontend, visual 02 Grafite Pro)
- **Login (`/entrar`):** e-mail, senha e botão "Entrar"; erro genérico; estado de carregando; 429 com tempo de espera.
- **Aceitar convite (`/convite#t=...`):**
  - lê o token do fragmento, guarda em memória e limpa o fragmento da URL (`history.replaceState`);
  - mostra o nome; senha e confirmação, com a regra de 12+ caracteres visível;
  - convite inválido → mensagem pedindo um novo convite ao gestor.
- **Usuários (`/usuarios`, só gestor):**
  - tabela com nome, e-mail, papel e estado (pendente/ativo/inativo);
  - "Convidar" abre um `<dialog>`; ao criar, mostra o link com "Copiar";
  - "Reemitir convite" e "Redefinir acesso" com confirmação; trocar papel; (des)ativar com confirmação.
- **Navegação:** rotas internas sem sessão redirecionam para `/entrar`; menu do usuário com "Sair". Toda chamada de alteração envia `X-Requested-With: crm` e `credentials: 'include'`.
- **Acessibilidade:** seguir `docs/design/revisao-skills.md`: `<dialog>` nativo, foco visível, rótulos e erros ligados ao campo.

## Casos de borda
- Dois aceites simultâneos do mesmo convite → só um cria sessão; o outro dá 404.
- Aceite concorrente com reemissão, redefinição ou desativação → vence o que pegar o lock primeiro. O outro revalida e falha (404 ou 409).
- Dois gestores se desativam ao mesmo tempo, sendo os dois últimos → um deles recebe 409.
- Login concorrente com desativação → a sessão criada é recusada na próxima requisição, porque o estado é relido na transação.
- Cookie com token inexistente, adulterado ou expirado → 401, sem diferenciar o motivo.
- `criar-gestor` rodado duas vezes ou em paralelo → a segunda execução recusa.

## Permissões
- **`gestor`:** `/usuarios/*`, incluindo `administrativo` e `comercial`.
- **`administrativo` e `comercial`:** só `/auth/*`.
- O RLS e os privilégios de coluna descritos no modelo valem mesmo se uma rota for esquecida: `crm_app` não lê hash, não cria usuário e não mexe em sessões fora das funções.

## Dados pessoais envolvidos
- Nome e e-mail dos usuários internos; IP truncado e user agent nas sessões e na auditoria.
- Logs: e-mail mascarado; nunca senha, token, cookie, hash ou corpo de requisição.
- Retenção:
  - `auditoria_auth` por 5 anos;
  - `login_tentativas` por 1 dia;
  - sessões e convites expirados são apagados por uma limpeza (função `auth_limpar()`, chamada no login).
- Testes só com dados fictícios (`@exemplo.test`).

## Fonte de dados
- N/A.

## Critérios de aceite
- **Dado** um gestor criado pelo CLI **quando** faz login correto **então** recebe 204 e cookie `HttpOnly`; `GET /auth/me` devolve o papel `gestor`. Rodar o CLI de novo recusa.
- **Dado** senha errada, e-mail inexistente, usuário pendente ou inativo **então** a resposta é 401 idêntica; **e** a 6ª falha do mesmo e-mail+IP em 15 min dá 429 com `Retry-After`, sem rodar o Argon2.
- **Dado** um gestor **quando** convida um comercial **então** recebe um link com `#t=`. O preview devolve só o nome. O aceite define a senha e já loga; reaceitar o mesmo token dá 404.
- **Dado** dois aceites simultâneos do mesmo token **então** exatamente um cria sessão.
- **Dado** um comercial logado **quando** chama `GET /usuarios` **então** 403; sem cookie → 401.
- **Dado** uma requisição autenticada **então**, na transação, `app.tenant`, `app.usuario` e `app.papel` são os do usuário. Um usuário do inquilino A não lê `usuarios` de B (teste com dois inquilinos criados como `crm_owner`).
- **Dado** `crm_app` **então** `SELECT senha_hash FROM usuarios`, `SELECT * FROM sessoes`, `INSERT INTO usuarios` e `EXECUTE` por um papel sem grant falham por permissão.
- **Dado** um `POST` sem `X-Requested-With`, com `Origin` diferente, ausente ou `null` (inclusive `/auth/login`) **então** 403.
- **Dado** um usuário desativado, rebaixado ou redefinido pelo gestor **então** as sessões abertas dele passam a dar 401.
- **Dado** o último gestor ativo **quando** se desativa ou se rebaixa **então** 409, também em chamadas concorrentes.
- **Dado** `PATCH papel=corretor` **então** 422.
- **Dado** um 422 de login com senha curta **então** a resposta e os logs não contêm a senha.
- **Frontend:** login, aceitar convite (o fragmento some da URL) e usuários funcionam contra a API local. O vitest cobre o redirecionamento sem sessão, os erros dos formulários e o envio do cabeçalho CSRF.

## Fora do escopo
- 2FA (issue própria logo depois do MVP), login com Google, recuperação de senha por e-mail (substituída por "redefinir acesso"), portal do corretor.
- Regra de carteira do comercial: vem no módulo 1, usando `app.usuario` e `app.papel`.

## Decisões da revisão adversária (Codex, 27/11/2026)
- **Aceitos:**
  - privilégios mínimos por coluna e escrita só pelas funções;
  - `SECURITY DEFINER` endurecido (`search_path`, `REVOKE PUBLIC`) e busca antes do inquilino via política `TO crm_owner`;
  - locks no aceite e no último gestor;
  - estado relido por requisição e revogação de sessões ao mudar papel;
  - token de convite no fragmento e preview só com o nome;
  - FKs compostas; `corretor` recusado;
  - tempo uniforme com hash fictício;
  - limite atômico com HMAC e IP de proxy confiável;
  - CSRF em todo método não seguro;
  - rotação de sessão e cookie `__Host-`;
  - estados e transições do convite;
  - CLI atômico;
  - auditoria sem inquilino fora da tabela com RLS;
  - prazos pelo relógio do banco;
  - 422 sem eco do valor.
- **Ajustados:**
  - "papel dedicado NOLOGIN para as funções" virou funções com dono `crm_owner` e política explícita `TO crm_owner`. Criar papel exige `CREATEROLE`, que o `crm_owner` não tem, e o `crm_owner` já é o dono do schema.
  - "componente de autenticação com credencial própria" ficou fora: `auth_credencial` devolve o hash só de usuário ativo, e o Argon2 roda no app.

## Notas de implementação (backend)
- **E-mail sem `citext`:** `email text unique` com `CHECK (email = lower(btrim(email)))`. Criar a extensão exigiria `CREATE` no banco, que o `crm_owner` não tem no CI. A canonização `lower(trim)` vale no app e nas funções.
- **`usuarios.pendente`:** coluna gerada (`senha_hash IS NULL`) com `SELECT` para `crm_app`, para `GET /usuarios` mostrar o estado sem expor `senha_hash`.
- **Assinaturas:** `auth_criar_sessao` recebe também `chave_email` (para limpar as tentativas; o banco não conhece o `AUTH_SECRET`); `auth_aceitar_convite` recebe o `token_anterior_hash` opcional (rotação); as funções de gestor recebem o IP truncado para a auditoria.
- **CLI (bootstrap só do operador):** `criar-gestor` conecta com `MIGRATION_DATABASE_URL` (`crm_owner`); `crm_app` não tem `EXECUTE` em `auth_criar_primeiro_gestor`. A função usa `pg_advisory_xact_lock` e recusa (`CR409`) se já existir qualquer gestor.
- **Sem escrita direta em `usuarios`:** `crm_app` só tem `SELECT` de colunas; toda alteração passa por `auth_alterar_usuario` (último gestor, revogação de sessões, auditoria).
- **Versão da credencial:** `usuarios.credencial_versao` sobe em mudança de papel, (des)ativação, redefinição e aceite. `auth_credencial` devolve a versão; `auth_criar_sessao(usuario_id, versao, ...)` trava o usuário (`FOR UPDATE`) e não cria sessão se a versão mudou (login → 401 genérico).
- **Retenção da auditoria:** `auth_limpar()` apaga `auditoria_auth` com mais de 5 anos.
- **Funções internas** (`auth_auditar`, `auth_exige_gestor`, `auth_exige_gestor_restante`, `auth_novo_convite`, `auth_mascarar_email`) não têm `EXECUTE` para `crm_app`.
- **Erros:** as funções levantam `CR404`/`CR409`/`CR422` e `42501`; `app.auth.deps.erros_de_negocio` traduz em 404/409/422/403.
- **Locks:** ordem única (a) advisory de gestores do inquilino → (b) linha de `usuarios` → (c) linhas de `sessoes`; convites só com (b) já travado. `auth_encerrar_sessao` trava o usuário (`FOR KEY SHARE`) antes de apagar a sessão. Em `app/auth/deps.py`, o toque da sessão (`auth_sessao`) confirma numa transação própria antes do resto da requisição, então nenhuma requisição segura (c) enquanto pede (a) ou (b).
- **Limite de tentativas:** a tentativa bloqueada não é gravada (não estende o bloqueio); `Retry-After` = segundos até a tentativa mais antiga da janela sair dela (aproximação conservadora).
- `Cache-Control: no-store` e `Referrer-Policy: no-referrer` vão em todas as respostas da API, não só nas de convite.
- O login também valida a senha (12–256) e responde 422 sem eco para senha curta, conforme o critério de aceite.
