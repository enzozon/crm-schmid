# Spec 005 — Autenticação e papéis de usuário

- **Status:** aprovada (2026-11-27)
- **Issue:** #13
- **Tamanho (/maestro):** crítica (autenticação, permissões, dados pessoais)
- **Autor / data:** orquestrador — 2026-11-27
- **Base:** `docs/produto/visao.md` (papéis) e spec 004 (RLS por `app.tenant`).

## Objetivo
Permitir que a equipe interna da Schmid entre no CRM com e-mail e senha. Cada requisição roda no banco com o inquilino e o usuário corretos, para que o RLS valha. Os papéis da descoberta são aplicados nas rotas.

## Regras de negócio
- **Papéis:** `gestor`, `administrativo`, `comercial`. O papel `corretor` fica reservado para o portal (depois do MVP) e não é usado agora.
- **Sem cadastro aberto.**
  - Só o `gestor` convida: informa e-mail, nome e papel.
  - O convite gera um link de uso único que vale **72 h**. O gestor copia o link na tela. **Não há envio de e-mail no MVP.**
  - A pessoa abre o link e define a senha.
- **Primeiro gestor:** criado por comando no servidor (`uv run python -m app.cli criar-gestor --email ... --nome ...`). A senha é pedida no terminal e nunca passa por argumento.
- **Senha:**
  - mínimo de 12 caracteres;
  - hash **argon2id** (`argon2-cffi`, parâmetros padrão);
  - nunca aparece em log nem em resposta.
- **Sessão:**
  - token aleatório de 32 bytes no cookie `crm_sessao` (`HttpOnly`, `Secure` fora de development, `SameSite=Lax`, `Path=/`);
  - o banco guarda só o **SHA-256 do token**;
  - expira após **12 h** sem uso ou **7 dias** no total;
  - o logout apaga a sessão.
- **CSRF:** toda rota que altera dados (`POST`/`PATCH`/`DELETE`) exige o cabeçalho `X-Requested-With: crm` e `Origin` igual ao do frontend configurado. Sem os dois → 403.
- **Limite de tentativas no login:** 5 falhas por e-mail **ou** 20 por IP em 15 min → 429 até a janela passar. Mensagem genérica ("e-mail ou senha inválidos") tanto para e-mail inexistente quanto para senha errada.
- **Desativar usuário:** o gestor desativa (`ativo=false`). Isso apaga as sessões da pessoa na hora, e ela não entra mais. Não existe apagar usuário (auditoria).
- **Auditoria:** login ok/falha, logout, convite criado/aceito, mudança de papel e desativação vão para `auditoria_auth`, com e-mail mascarado (`a***@dominio`).

## Modelo de dados (migração 0002)
Todas as tabelas têm `tenant_id` + RLS da spec 004, exceto `login_tentativas`, que não tem dado de cliente.

- **`usuarios`:** `id uuid`, `tenant_id`, `email citext unique`, `nome`, `papel` (enum `gestor|administrativo|comercial|corretor`), `senha_hash` (nula até aceitar o convite), `ativo bool`, `criado_em`, `atualizado_em`.
- **`sessoes`:** `token_hash bytea pk`, `usuario_id`, `tenant_id`, `criada_em`, `ultimo_uso`, `expira_em`, `ip`, `user_agent` (truncado).
- **`convites`:** `token_hash bytea pk`, `usuario_id`, `tenant_id`, `expira_em`, `usado_em`.
- **`auditoria_auth`:** `id`, `tenant_id`, `usuario_id` (nulo se desconhecido), `evento`, `email_mascarado`, `ip`, `em`.
- **`login_tentativas`:** `email_hash`, `ip`, `em`. Limpeza de linhas com mais de 1 dia.
- **Login e sessão antes de existir tenant:** funções `SECURITY DEFINER` de dono `crm_owner`, com `search_path` fixo, que fazem só o necessário:
  - `auth_usuario_por_email(email)` → `id, tenant_id, papel, senha_hash, ativo`;
  - `auth_sessao(token_hash)` → `usuario_id, tenant_id, papel` (renova `ultimo_uso`; descarta expirada);
  - `auth_convite(token_hash)` → `usuario_id, tenant_id`, se o convite for válido.
  - `crm_app` só tem `EXECUTE` nessas funções; nenhuma outra porta fura o RLS.
- **Por requisição autenticada**, a transação faz `set_config` de `app.tenant`, `app.usuario` e `app.papel` (todos `SET LOCAL`). `app.usuario` e `app.papel` ficam prontos para a regra de carteira do módulo 1.

## Contrato da API
| Rota | Quem | Resposta |
|---|---|---|
| `POST /auth/login` `{email, senha}` | público | 204 + cookie · 401 genérico · 429 |
| `POST /auth/logout` | logado | 204, apaga sessão e cookie |
| `GET /auth/me` | logado | `{id, nome, email, papel}` |
| `GET /auth/convites/{token}` | público | `{nome, email}` se válido · 404 |
| `POST /auth/convites/{token}/aceitar` `{senha}` | público | 204 + cookie (já entra) · 404 · 422 senha fraca |
| `GET /usuarios` | gestor | lista `{id, nome, email, papel, ativo}` |
| `POST /usuarios/convites` `{email, nome, papel}` | gestor | 201 `{usuario_id, link, expira_em}` · 409 e-mail já existe |
| `PATCH /usuarios/{id}` `{papel?, ativo?}` | gestor | 200 · 409 se for o último gestor ativo |

- Sem sessão → **401**. Papel sem permissão → **403**.
- Dependências FastAPI reutilizáveis: `usuario_atual` e `exige_papel(*papeis)`. Ambas abrem `tenant_session` com o contexto do usuário.
- O OpenAPI (`backend/openapi.json`) é regenerado.

## Telas (frontend, visual 02 Grafite Pro)
- **Login (`/entrar`):**
  - e-mail, senha e botão "Entrar";
  - erro genérico; estado de carregando;
  - mensagem de 429 com tempo de espera.
- **Aceitar convite (`/convite/:token`):**
  - mostra nome e e-mail;
  - senha e confirmação, com a regra de 12+ caracteres visível;
  - convite inválido ou expirado → mensagem e orientação para pedir outro ao gestor.
- **Usuários (`/usuarios`, só gestor):**
  - tabela com nome, e-mail, papel, ativo;
  - "Convidar" abre um `<dialog>` e, ao criar, mostra o link com botão "Copiar";
  - trocar papel; desativar com confirmação.
- **Navegação:**
  - rotas internas sem sessão redirecionam para `/entrar`;
  - menu do usuário com "Sair".
- **Acessibilidade:** seguir `docs/design/revisao-skills.md`: `<dialog>` nativo, foco visível, rótulos e erros ligados ao campo.

## Casos de borda
- Convite expirado ou já usado → 404. Convidar de novo um e-mail pendente gera um novo link e invalida o anterior.
- Usuário desativado com sessão aberta → a próxima requisição dá 401.
- Gestor tenta rebaixar ou desativar a si mesmo sendo o último gestor ativo → 409.
- Cookie com token inexistente ou adulterado → 401, sem diferenciar o motivo.
- Senha com espaços e acentos → aceita (sem trim); limite máximo de 256 caracteres.

## Permissões
- **`gestor`:** tudo em `/usuarios`.
- **`administrativo` e `comercial`:** só `/auth/*`.
- **RLS:** `usuarios`, `sessoes`, `convites` e `auditoria_auth` por `tenant_id`. `crm_app` não lê `senha_hash` nem `token_hash` diretamente fora das funções `auth_*`: privilégio de coluna revogado.

## Dados pessoais envolvidos
- Nome e e-mail dos usuários internos; IP e user agent nas sessões e na auditoria.
- Logs: e-mail mascarado; nunca senha, token, cookie ou hash.
- Retenção:
  - auditoria por 5 anos (alinhado à visão);
  - `login_tentativas` por 1 dia;
  - sessões expiradas apagadas.
- Testes só com dados fictícios (`@exemplo.test`).

## Fonte de dados
- N/A.

## Critérios de aceite
- **Dado** um gestor criado pelo CLI **quando** faz login correto **então** recebe 204 e o cookie `HttpOnly`; `GET /auth/me` devolve o papel `gestor`.
- **Dado** senha errada ou e-mail inexistente **então** 401 com a mesma mensagem; **e** na 6ª falha do mesmo e-mail em 15 min → 429.
- **Dado** um gestor **quando** convida um comercial **então** recebe um link; o comercial aceita, define a senha e já fica logado.
- **Dado** um comercial logado **quando** chama `GET /usuarios` **então** 403; sem cookie → 401.
- **Dado** uma requisição autenticada **então**, dentro da transação, `current_setting('app.tenant')` é o tenant do usuário (teste com `rls_probe`: o usuário de A não vê B).
- **Dado** um `POST` sem `X-Requested-With` ou com `Origin` diferente **então** 403.
- **Dado** um usuário desativado pelo gestor **então** a sessão aberta dele passa a dar 401.
- **Dado** os logs de um login com falha **então** não contêm a senha nem o e-mail completo.
- **Dado** `crm_app` **quando** tenta `SELECT senha_hash FROM usuarios` **então** recebe erro de permissão.
- **Frontend:** login, aceitar convite e usuários funcionam contra a API local. Os testes (vitest) cobrem o redirecionamento sem sessão e os erros do formulário.

## Fora do escopo
- 2FA (issue própria logo depois do MVP), login com Google, recuperação de senha por e-mail (o gestor gera um novo convite), portal do corretor.
- Regra de carteira do comercial (vem no módulo 1, usando `app.usuario`/`app.papel`).
