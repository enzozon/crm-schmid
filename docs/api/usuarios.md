# Usuários
> resumo: Administração de acessos e convites do CRM.

**Conta histórica do legado.** E-mail `@legado.invalid` identifica a conta histórica inativa criada só pela CLI `metas-conta-historica` (spec 021d). Reativar, alterar papel ou nome, convidar (interno ou corretor, com o domínio comparado normalizado: NFKC, minúsculas, sem ponto final), reemitir convite, redefinir acesso e zerar o 2FA dessa conta recebem `422` com `detail = {"codigo": "conta_historica"}`, mesmo para gestor e sem `DOMINIO_EMAIL_INTERNO`. Nenhuma rota troca e-mail.

### GET /usuarios/responsaveis

Lista quem pode receber carteiras: usuário ativo, não pendente, não-sistema e com código comercial ativo (spec 021a), seja qual for o papel. Na transição, o papel `comercial` ainda sem vínculo de metas também entra.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de lista de [`ResponsavelOut`](#responsavelout).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/usuarios/responsaveis HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

[{"id": "11111111-1111-4111-8111-111111111111", "nome": "Corretora Exemplo"}]
```

### GET /usuarios

Lista usuários do tenant e seus papéis e situações.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de lista de [`UsuarioOut`](#usuarioout).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/usuarios HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

[{"id": "11111111-1111-4111-8111-111111111111", "nome": "Corretora Exemplo", "email": "ana@exemplo.com", "papel": "exemplo", "ativo": true, "pendente": true}]
```

### POST /usuarios/convites

Convida uma pessoa para um papel interno.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- Corpo `application/json` · [`ConviteIn`](#convitein).

**Resposta.**
- `201` · `application/json` de [`ConviteCriadoOut`](#convitecriadoout).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Cria o acesso pendente e devolve o link.

**Exemplo fictício de requisição.**

```http
POST /api/usuarios/convites HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"email": "ana@exemplo.com", "nome": "Corretora Exemplo", "papel": "gestor"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 201
Content-Type: application/json

{"link": "https://exemplo.com/convite/exemplo_token_ficticio_00000000000000000000", "expira_em": "2026-12-01T12:00:00-03:00", "usuario_id": "11111111-1111-4111-8111-111111111111"}
```

### POST /usuarios/convites-corretor

Convida uma pessoa vinculada à corretora indicada.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- Corpo `application/json` · [`ConviteCorretorIn`](#convitecorretorin).

**Resposta.**
- `201` · `application/json` de [`ConviteCriadoOut`](#convitecriadoout).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Vincula o acesso de corretor e devolve o link.

**Exemplo fictício de requisição.**

```http
POST /api/usuarios/convites-corretor HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"email": "ana@exemplo.com", "nome": "Corretora Exemplo", "corretor_id": "11111111-1111-4111-8111-111111111111"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 201
Content-Type: application/json

{"link": "https://exemplo.com/convite/exemplo_token_ficticio_00000000000000000000", "expira_em": "2026-12-01T12:00:00-03:00", "usuario_id": "11111111-1111-4111-8111-111111111111"}
```

### POST /usuarios/{usuario_id}/convite

Gera outro link de convite para um acesso pendente.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- `usuario_id` no caminho · texto (uuid) · obrigatório.

**Resposta.**
- `201` · `application/json` de [`ConviteOut`](#conviteout).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O estado atual do recurso impede a operação.
- `422` · Domínio do e-mail incompatível com a regra de convites internos.

**Efeitos.** Substitui o convite anterior.

**Exemplo fictício de requisição.**

```http
POST /api/usuarios/11111111-1111-4111-8111-111111111111/convite HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 201
Content-Type: application/json

{"link": "https://exemplo.com/convite/exemplo_token_ficticio_00000000000000000000", "expira_em": "2026-12-01T12:00:00-03:00"}
```

### POST /usuarios/{usuario_id}/redefinir-acesso

Gera um link de redefinição para um acesso existente.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- `usuario_id` no caminho · texto (uuid) · obrigatório.

**Resposta.**
- `201` · `application/json` de [`ConviteOut`](#conviteout).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Revoga sessões e substitui o link de acesso.

**Exemplo fictício de requisição.**

```http
POST /api/usuarios/11111111-1111-4111-8111-111111111111/redefinir-acesso HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 201
Content-Type: application/json

{"link": "https://exemplo.com/convite/exemplo_token_ficticio_00000000000000000000", "expira_em": "2026-12-01T12:00:00-03:00"}
```

### POST /usuarios/{usuario_id}/2fa/resetar

Remove o segundo fator de outra pessoa após validar a senha e um novo código do gestor.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- `usuario_id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`Reset2faIn`](#reset2fain).

**Resposta.**
- `200` · `application/json` de [`ConviteOut`](#conviteout).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Revoga o fator e as sessões do usuário e registra a ação.

**Exemplo fictício de requisição.**

```http
POST /api/usuarios/11111111-1111-4111-8111-111111111111/2fa/resetar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"senha": "SenhaFicticia-2026!", "codigo_totp": "123456"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"link": "https://exemplo.com/convite/exemplo_token_ficticio_00000000000000000000", "expira_em": "2026-12-01T12:00:00-03:00"}
```

### PATCH /usuarios/{usuario_id}

Altera os dados de acesso informados para a pessoa.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- `usuario_id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`UsuarioPatch`](#usuariopatch).

**Resposta.**
- `200` · `application/json` de [`UsuarioOut`](#usuarioout).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Atualiza o usuário e aplica as regras de revogação de acesso. Campos fora do contrato, como `editor_metas_ponto` ou `codigo_comercial`, recebem `422`: só a CLI do operador os concede.

**Exemplo fictício de requisição.**

```http
PATCH /api/usuarios/11111111-1111-4111-8111-111111111111 HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111", "nome": "Corretora Exemplo", "email": "ana@exemplo.com", "papel": "exemplo", "ativo": true, "pendente": true}
```

## Campos dos modelos

Em respostas, “obrigatório” indica um campo definido como sempre presente no contrato. O tipo nulo indica que o campo pode vir com o valor `null`.

#### ConviteCorretorIn

- `email` (texto · máx. caracteres `320` · formato `^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$`; obrigatório).
- `nome` (texto · mín. caracteres `1` · máx. caracteres `200`; obrigatório).
- `corretor_id` (texto (uuid); obrigatório).

#### ConviteCriadoOut

- `link` (texto; obrigatório).
- `expira_em` (texto (date-time); obrigatório).
- `usuario_id` (texto (uuid); obrigatório).

#### ConviteIn

- `email` (texto · máx. caracteres `320` · formato `^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$`; obrigatório).
- `nome` (texto · mín. caracteres `1` · máx. caracteres `200`; obrigatório).
- `papel` (texto (`gestor` ou `administrativo` ou `comercial`); obrigatório).

#### ConviteOut

- `link` (texto; obrigatório).
- `expira_em` (texto (date-time); obrigatório).

#### Reset2faIn

- `senha` (texto · mín. caracteres `12` · máx. caracteres `256`; obrigatório).
- `codigo_totp` (texto · mín. caracteres `1` · máx. caracteres `64`; obrigatório).

#### ResponsavelOut

- `id` (texto (uuid); obrigatório).
- `nome` (texto; obrigatório).

#### UsuarioOut

- `id` (texto (uuid); obrigatório).
- `nome` (texto; obrigatório).
- `email` (texto; obrigatório).
- `papel` (texto; obrigatório).
- `ativo` (booleano; obrigatório).
- `pendente` (booleano; obrigatório).
- `corretor_id` (texto (uuid) ou nulo; opcional).
- `corretor_nome` (texto ou nulo; opcional).

#### UsuarioPatch

- `nome` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `papel` (texto (`gestor` ou `administrativo` ou `comercial`) ou nulo; opcional).
- `ativo` (booleano ou nulo; opcional).

## Regras de negócio

O convite interno aceita os papéis internos. O acesso de corretor nasce vinculado à corretora pela rota de convite específica. A gestão de acessos é reservada ao gestor.

Specs do módulo.

- [005 · Autenticacao](../specs/005-autenticacao.md)
- [009 · Login papel proprio](../specs/009-login-papel-proprio.md)
- [013 · 2fa](../specs/013-2fa.md)
