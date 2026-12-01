# Spec 009 — Login com papel de banco próprio (crm_app não emite sessão)

- **Status:** rascunho
- **Issue:** #36
- **Tamanho (/maestro):** crítica (autenticação, permissões, migração de banco)
- **Autor / data:** Claude (executor c36) — 2026-11-30

## Objetivo
Hoje `crm_app` tem EXECUTE em `auth_credencial` e `auth_criar_sessao`. Uma injeção de SQL em
qualquer rota consegue: ler `usuario_id` e `credencial_versao` de um gestor
(`auth_credencial(email)`; o e-mail sai de `usuarios`, legível com `app.tenant` forjado),
chamar `auth_criar_sessao` com um `token_hash` escolhido e depois fixar `app.sessao` com esse hash.
A partir daí `app_current_usuario()`/`auth_exige_gestor()` (0003) aceitam o atacante como gestor:
lê todas as carteiras, dados bancários, gerencia usuários. A senha nunca é exigida pelo banco.
Objetivo: `crm_app` não consegue criar sessão sozinho.

## Ameaça e opções
Ameaça principal: **SQLi (ou abuso de query) pela conexão `crm_app`**. Ameaça secundária: **RCE
no processo do backend** (lê o ambiente e todas as URLs de banco).

| | (a) papel `crm_auth` | (b) função valida a senha no banco | (c) as duas |
|---|---|---|---|
| Ideia | 2ª conexão, papel só com as funções de emissão de sessão; `crm_app` perde EXECUTE nelas | `auth_login(email, senha)` SECURITY DEFINER compara o hash e só então cria a sessão | (a) + (b) |
| SQLi via `crm_app` | resolve | resolve | resolve |
| SQLi no próprio fluxo de login | não (crm_auth ainda emite sessão para qualquer um) — mitigado: 4 chamadas parametrizadas, rota pequena | resolve | resolve |
| RCE no backend | não | parcial: sem a senha não emite, mas o atacante captura as senhas dos próximos logins em claro | parcial |
| Hash atual | mantém argon2id (argon2-cffi) | **pgcrypto não tem argon2**: exige trocar para bcrypt (`crypt()`), rehash no próximo login, convivência de 2 formatos | idem (b) |
| Extensão | nenhuma | `CREATE EXTENSION pgcrypto`: o `crm_owner` não tem CREATE no banco no CI (mesmo motivo que evitou `citext` na 0002) | idem |
| Senha em claro no SQL | não | sim: vai como parâmetro; risco de aparecer em log do servidor (`log_min_duration_statement`, erro com parâmetros) | sim |
| Custo de CPU | no app | bcrypt dentro do Postgres (cada login segura um backend do banco) | idem |
| Tamanho | pequeno: 1 migração de GRANT, 1 engine, 2 rotas | grande: migração de formato de hash, função, ajuste do tempo constante/limite | maior |

**Recomendação: (a).** Fecha a ameaça da issue (SQLi em qualquer rota de `crm_app`) sem trocar o
algoritmo de senha nem instalar extensão. (b) só ganharia contra SQLi no próprio login (rota
mínima e parametrizada) e quase nada contra RCE (o atacante lê as senhas em trânsito), ao custo de
rebaixar argon2id para bcrypt e pôr senha em claro no SQL. (c) herda todos os custos de (b).

## Regras de negócio (opção a)
1. Novo papel de banco `crm_auth` (LOGIN, NOSUPERUSER, NOBYPASSRLS, NOCREATEDB, NOCREATEROLE),
   criado fora das migrações (como `crm_app`/`crm_owner`): papel é do cluster.
2. `crm_auth` tem só `USAGE` no schema `public` e EXECUTE nas funções de emissão de sessão.
   Nenhum privilégio em tabela, sequência ou nas demais funções.
3. `crm_app` perde EXECUTE nas funções movidas. Continua com validação de sessão, logout e as
   funções de gestor (todas exigem sessão válida de gestor desde a 0003).
4. O backend abre um engine separado (`AUTH_DATABASE_URL`) usado **só** em `POST /auth/login`,
   `POST /auth/convite/preview` e `POST /auth/convite/aceitar`. Mesmo guard do `make_app_engine`
   (recusa superusuário, BYPASSRLS, dono do schema) e `hide_parameters=True`. Pool pequeno (2).
5. Nada muda no contrato HTTP, nos cookies, no limite de tentativas, no tempo constante
   (hash fictício) nem no Argon2.

### Divisão das funções
| Função | Antes | Depois |
|---|---|---|
| `auth_limpar()` | crm_app | crm_auth |
| `auth_registrar_tentativa(bytea, text)` | crm_app | crm_auth |
| `auth_credencial(text)` | crm_app | crm_auth |
| `auth_criar_sessao(uuid, integer, bytea, bytea, text, text, bytea)` | crm_app | crm_auth |
| `auth_convite_preview(bytea)` | crm_app | crm_auth |
| `auth_aceitar_convite(bytea, text, bytea, text, text, bytea)` | crm_app | crm_auth |
| `auth_sessao(bytea)`, `auth_encerrar_sessao(bytea)` | crm_app | crm_app (não criam sessão) |
| `auth_convidar`, `auth_reemitir_convite`, `auth_redefinir_acesso`, `auth_alterar_usuario` | crm_app | crm_app (exigem gestor por sessão) |
| `auth_criar_primeiro_gestor` | só crm_owner (CLI) | sem mudança |

## Impacto nos fluxos
- **Login:** troca a dependência `DbDep` por `DbAuthDep` na rota; o resto do código fica igual.
  Commit da tentativa antes do Argon2 continua na mesma conexão (`crm_auth`).
- **Convite (preview e aceite):** passam para `crm_auth`. O aceite cria sessão, então precisa sair
  de `crm_app`. Efeito: SQLi em `crm_app` durante uma requisição de gestor ainda pode chamar
  `auth_redefinir_acesso`/`auth_reemitir_convite` com hash escolhido, mas **não** consegue aceitar
  o convite (falta EXECUTE). Dano residual: derrubar o acesso de um usuário (DoS), auditado.
- **Redefinição de acesso:** é convite reemitido; mesmo caso acima.
- **Logout:** sem mudança (`auth_encerrar_sessao` só apaga).
- **Troca de papel / desativação:** sem mudança. `auth_alterar_usuario` incrementa
  `credencial_versao` e revoga sessões; o login em curso continua recusado pela versão.
- **Validação por requisição (`usuario_atual`):** sem mudança, `crm_app`.

## Modelo de dados
Sem tabela nova. Migração **0005** só mexe em privilégios:
- **Sobe:** `REVOKE EXECUTE ... FROM crm_app` e `GRANT EXECUTE ... TO crm_auth` nas 6 funções da
  tabela; `GRANT USAGE ON SCHEMA public TO crm_auth`. Se o papel `crm_auth` não existir, a
  migração falha com mensagem clara (checa `pg_roles` antes) apontando o comando de criação.
- **Desce:** o inverso (devolve EXECUTE a `crm_app`, revoga de `crm_auth`, revoga USAGE). Não
  apaga o papel (é do cluster). Reversível: sim.
- Os privilégios padrão (`ALTER DEFAULT PRIVILEGES` da 0001) concedem só a `crm_app`; `crm_auth`
  não ganha nada em tabelas futuras. Teste garante.

## Segredos e ambiente (só nomes)
- `AUTH_DATABASE_URL` (nova): `postgresql://crm_auth:...@.../<banco>`. Local: gerada pelo `wt-db`
  no `mise.local.toml` do worktree; senha em `~/.config/secrets/crm-schmid.env` como as demais.
- `wt-db` (repositório agentes-hub) precisa emitir `AUTH_DATABASE_URL`: PR separado, fora deste repo.
- Local: o usuário cria o papel uma vez no cluster (comando com `sudo -u postgres psql`, mostrado
  na implementação; o agente não roda sudo).
- `Settings` ganha `auth_database_url`; o app falha na subida se estiver vazia.

## CI e staging (#15)
- `ci.yml`: no passo "papéis e extensão" cria `crm_auth` (senha fixa de teste, como as outras) e
  exporta `AUTH_DATABASE_URL`. A sequência sobe/desce/sobe cobre a 0005.
- Staging (#15): provisionar o papel `crm_auth` e o segredo `AUTH_DATABASE_URL` no gerenciador de
  segredos do host; +2 conexões no limite do Postgres. Registrar no checklist da #15.

## Casos de borda
- `AUTH_DATABASE_URL` apontando para `crm_app` ou `crm_owner` → o app recusa subir (dono pelo
  guard; `crm_app` por checagem de `current_user = 'crm_auth'` no connect do engine de auth).
- Pool de auth esgotado (rajada de logins) → requisição espera o timeout do pool; o limite de
  tentativas continua barrando antes do Argon2.
- Migração aplicada com app antigo rodando (deploy) → login quebra até o app novo subir:
  aplicar a 0005 e o app no mesmo deploy (staging documenta a ordem).

## Permissões
- `crm_app`: sem EXECUTE em `auth_credencial`, `auth_criar_sessao`, `auth_aceitar_convite`,
  `auth_registrar_tentativa`, `auth_limpar`, `auth_convite_preview`.
- `crm_auth`: só essas 6 funções; nenhuma tabela; RLS inalterada.

## Dados pessoais envolvidos
- E-mail (login) e hash de senha continuam só dentro das funções SECURITY DEFINER; `crm_auth`
  recebe o hash (como `crm_app` hoje) para o Argon2 no app. Sem log de e-mail/senha; testes só
  com dados fictícios.

## Fonte de dados
- N/A.

## Critérios de aceite
- **Dado** conexão como `crm_app` **quando** chama `auth_criar_sessao`, `auth_credencial`,
  `auth_aceitar_convite`, `auth_registrar_tentativa`, `auth_limpar` ou `auth_convite_preview`
  **então** recebe `42501 insufficient_privilege`.
- **Dado** conexão como `crm_app` com `app.tenant` forjado **quando** tenta montar sessão de
  gestor (credencial → criar sessão → `app.sessao`) **então** falha e `app_current_usuario()` é NULL.
- **Dado** conexão como `crm_auth` **quando** faz SELECT/INSERT em `usuarios`, `sessoes`,
  `convites` ou tabelas da Carteira/Produção, ou chama `auth_sessao`/`auth_convidar`/
  `auth_alterar_usuario` **então** recebe `42501`.
- **Dado** usuário ativo com senha certa **quando** faz `POST /auth/login` **então** 204 com cookie
  e `GET /auth/me` funciona (testes atuais de `test_auth_api.py` verdes sem mudança de contrato).
- **Dado** 5 falhas por e-mail+IP (e 20/e-mail, 30/IP) **quando** tenta de novo **então** 429 com
  `Retry-After`, sem rodar Argon2 (testes atuais do limite verdes).
- **Dado** convite válido **quando** preview e aceite **então** fluxo igual ao de hoje.
- **Dado** gestor rebaixado no meio do login **então** 401 (versão de credencial), como hoje.
- **Dado** a 0005 **quando** sobe, desce e sobe **então** os privilégios voltam exatamente ao
  estado da 0004 na descida (teste consulta `has_function_privilege`).
- **Dado** papel `crm_auth` inexistente **quando** roda a 0005 **então** erro claro, nada aplicado.

## Riscos
- Residual de (a): SQLi no próprio login ou RCE ainda emitem sessão. Mitigação: rota mínima,
  só `text()` com parâmetros, teste que proíbe montagem de SQL por string nas rotas de auth.
- Divergência entre ambientes se o papel não for criado (local/staging): a 0005 falha cedo.
- Duas URLs de banco no mesmo processo: o engine de auth não pode vazar para outras rotas
  (dependência própria; teste que lista rotas que usam `DbAuthDep`).

## Perguntas para o Enzo
1. Aceita (a) sabendo que não protege contra RCE nem SQLi no próprio login? **Recomendo sim**;
   (b) exigiria trocar argon2id por bcrypt e instalar pgcrypto.
2. Quem cria o papel `crm_auth` local: você roda o comando `sudo -u postgres psql` uma vez e eu
   ajusto o `wt-db` (agentes-hub) para gerar `AUTH_DATABASE_URL`? **Recomendo sim**, PR separado.
3. `auth_convite_preview` vai para `crm_auth` (coerência: todo fluxo sem sessão usa `crm_auth`) ou
   fica em `crm_app` (é só leitura do nome)? **Recomendo `crm_auth`**.
4. Registrar (b) como melhoria futura, só se um dia o hash migrar? **Recomendo registrar e não fazer agora.**

## Fora do escopo
- Opção (b)/(c), troca de algoritmo de hash, pgcrypto.
- Mudança no `wt-db` (agentes-hub) e provisionamento do staging (#15): só documentados aqui.
- Reduzir o INSERT de `crm_app` em `auditoria_auth` (achado à parte, abrir issue se quiser).
