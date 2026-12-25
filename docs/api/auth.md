# Autenticação
> resumo: Entrada, convites, sessão e segundo fator.

### POST /auth/login

Confere e-mail e senha e indica a próxima etapa da entrada.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
- Corpo `application/json` · [`LoginIn`](#loginin).

**Resposta.**
- `202` · `application/json` de [`EtapaOut`](#etapaout).

**Erros.**
- `403` · Origem ou cabeçalho de proteção da requisição recusado.
- `401` · E-mail ou senha inválidos.
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Tentativas de entrada acima do limite.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Cria o desafio de 10 minutos ou abre a sessão quando a dispensa de 2FA se aplica.

**Exemplo fictício de requisição.**

```http
POST /api/auth/login HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Content-Type: application/json

{"email": "ana@exemplo.com", "senha": "SenhaFicticia-2026!"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 202
Set-Cookie: __Host-crm_2fa=<desafio fictício>; Path=/; Secure; HttpOnly; SameSite=Lax
Content-Type: application/json

{"etapa": "verificar", "expira_em": "2026-12-01T12:00:00-03:00"}
```

### POST /auth/logout

Encerra a sessão atual.

**Acesso.** Sessão ativa de `gestor`, `administrativo`, `comercial` ou `corretor`.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `204` · sem corpo.

**Erros.**
- `403` · Origem ou cabeçalho de proteção da requisição recusado.
- `401` · Sessão ausente, expirada ou prova de identidade recusada.

**Efeitos.** Revoga a sessão e limpa o cookie.

**Exemplo fictício de requisição.**

```http
POST /api/auth/logout HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 204
```

### GET /auth/me

Mostra a identidade, o papel e o estado do acesso atual.

**Acesso.** Sessão ativa de `gestor`, `administrativo`, `comercial` ou `corretor`.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de [`MeOut`](#meout).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.

**Efeitos.** Consulta sujeita aos controles de sessão ou de frequência da rota.

**Exemplo fictício de requisição.**

```http
GET /api/auth/me HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111", "nome": "Corretora Exemplo", "email": "ana@exemplo.com", "papel": "gestor", "mfa_ativo": true, "mfa_pendente": false, "mfa_dispensado": false, "termo_pendente": false, "mfa_carencia_ate": null}
```

### POST /auth/senha

Troca a senha do próprio usuário após confirmar a atual.

**Acesso.** Sessão ativa de `gestor`, `administrativo`, `comercial` ou `corretor`.

**Parâmetros e corpo.**
- Corpo `application/json` · [`TrocarSenhaIn`](#trocarsenhain).

**Resposta.**
- `204` · sem corpo.

**Erros.**
- `403` · Origem ou cabeçalho de proteção da requisição recusado.
- `401` · Sessão ausente, expirada ou senha atual errada.
- `409` · O acesso mudou durante a troca.
- `422` · Campo fora das regras ou senha nova igual à atual.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Grava a senha nova, mantém a sessão atual, encerra as outras e registra na auditoria. O 2FA não muda.

**Exemplo fictício de requisição.**

```http
POST /api/auth/senha HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"senha_atual": "SenhaFicticia-2026!", "senha_nova": "OutraFicticia-2026!"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 204
```

### POST /auth/convites/preview

Consulta o nome associado a um convite válido.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
- Corpo `application/json` · [`ConviteTokenIn`](#convitetokenin).

**Resposta.**
- `200` · `application/json` de [`ConvitePreviewOut`](#convitepreviewout).

**Erros.**
- `403` · Origem ou cabeçalho de proteção da requisição recusado.
- `404` · Convite inválido, expirado ou já utilizado.
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Consulta a validade, com controle de tentativas.

**Exemplo fictício de requisição.**

```http
POST /api/auth/convites/preview HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Content-Type: application/json

{"token": "exemplo_token_ficticio_00000000000000000000"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"nome": "Corretora Exemplo"}
```

### POST /auth/convites/aceitar

Aceita o convite e define uma senha.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
- Corpo `application/json` · [`AceitarConviteIn`](#aceitarconvitein).

**Resposta.**
- `202` · `application/json` de [`EtapaOut`](#etapaout).

**Erros.**
- `403` · Origem ou cabeçalho de proteção da requisição recusado.
- `404` · Convite inválido, expirado ou já utilizado.
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Consome o convite, grava a senha e abre a etapa de cadastro do 2FA ou a sessão quando dispensado.

**Exemplo fictício de requisição.**

```http
POST /api/auth/convites/aceitar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Content-Type: application/json

{"token": "exemplo_token_ficticio_00000000000000000000", "senha": "SenhaFicticia-2026!"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 202
Set-Cookie: __Host-crm_2fa=<desafio fictício>; Path=/; Secure; HttpOnly; SameSite=Lax
Content-Type: application/json

{"etapa": "verificar", "expira_em": "2026-12-01T12:00:00-03:00"}
```

### POST /auth/2fa/cadastro/iniciar

Prepara o cadastro do autenticador e entrega os dados para configurá-lo.

**Acesso.** Desafio válido da etapa de 2FA, para qualquer papel.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de [`CadastroOut`](#cadastroout).

**Erros.**
- `403` · Origem ou cabeçalho de proteção da requisição recusado.
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `409` · O estado atual do recurso impede a operação.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Cria ou recupera o segredo provisório.

**Exemplo fictício de requisição.**

```http
POST /api/auth/2fa/cadastro/iniciar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_2fa=<desafio fictício>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"uri_otpauth": "<URI fictícia do autenticador>", "chave_manual": "<chave fictícia>"}
```

### POST /auth/2fa/cadastro/confirmar

Confirma o primeiro código do autenticador configurado.

**Acesso.** Desafio válido da etapa de 2FA, para qualquer papel.

**Parâmetros e corpo.**
- Corpo `application/json` · [`ConfirmarIn`](#confirmarin).

**Resposta.**
- `200` · `application/json` de [`CodigosOut`](#codigosout).

**Erros.**
- `403` · Origem ou cabeçalho de proteção da requisição recusado.
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Ativa o fator, gera códigos de recuperação e abre ou atualiza a sessão.

**Exemplo fictício de requisição.**

```http
POST /api/auth/2fa/cadastro/confirmar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_2fa=<desafio fictício>
Content-Type: application/json

{"codigo": "123456"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"codigos_recuperacao": ["<código de recuperação fictício>"]}
```

### POST /auth/2fa/verificar

Valida um código do autenticador ou de recuperação para concluir a entrada.

**Acesso.** Desafio válido da etapa de 2FA, para qualquer papel.

**Parâmetros e corpo.**
- Corpo `application/json` · [`VerificarIn`](#verificarin).

**Resposta.**
- `204` · sem corpo.

**Erros.**
- `403` · Origem ou cabeçalho de proteção da requisição recusado.
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Abre a sessão e consome o código se ele for de recuperação.

**Exemplo fictício de requisição.**

```http
POST /api/auth/2fa/verificar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_2fa=<desafio fictício>
Content-Type: application/json

{"tipo": "totp", "codigo": "123456"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 204
```

### POST /auth/2fa/adiar

Adia o cadastro do segundo fator quando permitido.

**Acesso.** Desafio válido da etapa de 2FA, para qualquer papel.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `204` · sem corpo.

**Erros.**
- `403` · Origem ou cabeçalho de proteção da requisição recusado.
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `409` · O estado atual do recurso impede a operação.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Atualiza o estado do desafio e abre a sessão nas condições da dispensa.

**Exemplo fictício de requisição.**

```http
POST /api/auth/2fa/adiar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_2fa=<desafio fictício>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 204
```

### POST /auth/2fa/cancelar

Cancela a tentativa de entrada ou de configuração em andamento.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `204` · sem corpo.

**Erros.**
- `403` · Origem ou cabeçalho de proteção da requisição recusado.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Encerra o desafio quando presente e limpa seu cookie.

**Exemplo fictício de requisição.**

```http
POST /api/auth/2fa/cancelar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 204
```

### POST /auth/2fa/troca/iniciar

Inicia a troca do autenticador após confirmar a senha atual e apresentar um código válido.

**Acesso.** Sessão ativa de `gestor`, `administrativo`, `comercial` ou `corretor`.

**Parâmetros e corpo.**
- Corpo `application/json` · [`TrocaIn`](#trocain).

**Resposta.**
- `202` · `application/json` de [`TrocaOut`](#trocaout).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Abre um desafio de troca a partir de uma sessão com 2FA.

**Exemplo fictício de requisição.**

```http
POST /api/auth/2fa/troca/iniciar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"senha": "SenhaFicticia-2026!", "tipo": "totp", "codigo": "123456"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 202
Set-Cookie: __Host-crm_2fa=<desafio fictício>; Path=/; Secure; HttpOnly; SameSite=Lax
Content-Type: application/json

{"etapa": "trocar", "expira_em": "2026-12-01T12:00:00-03:00"}
```

## Campos dos modelos

Em respostas, “obrigatório” indica um campo definido como sempre presente no contrato. O tipo nulo indica que o campo pode vir com o valor `null`.

#### AceitarConviteIn

- `token` (texto · mín. caracteres `1` · máx. caracteres `200`; obrigatório).
- `senha` (texto · mín. caracteres `12` · máx. caracteres `256`; obrigatório).

#### CadastroOut

- `uri_otpauth` (texto; obrigatório).
- `chave_manual` (texto; obrigatório).

#### CodigosOut

- `codigos_recuperacao` (lista de texto; obrigatório).

#### ConfirmarIn

- `codigo` (texto · mín. caracteres `1` · máx. caracteres `64`; obrigatório).

#### ConvitePreviewOut

- `nome` (texto; obrigatório).

#### ConviteTokenIn

- `token` (texto · mín. caracteres `1` · máx. caracteres `200`; obrigatório).

#### EtapaOut

- `etapa` (texto (`verificar` ou `cadastrar` ou `concluido`); obrigatório).
- `expira_em` (texto (date-time); obrigatório).
- `carencia_ate` (texto (date-time) ou nulo; opcional).

#### LoginIn

- `email` (texto · mín. caracteres `3` · máx. caracteres `320`; obrigatório).
- `senha` (texto · mín. caracteres `12` · máx. caracteres `256`; obrigatório).
- `configurar_2fa` (booleano · padrão `false`; opcional).

#### MeOut

- `id` (texto; obrigatório).
- `nome` (texto; obrigatório).
- `email` (texto; obrigatório).
- `papel` (texto; obrigatório).
- `termo_pendente` (booleano · padrão `false`; opcional).
- `mfa_ativo` (booleano · padrão `false`; opcional).
- `mfa_pendente` (booleano · padrão `false`; opcional).
- `mfa_carencia_ate` (texto (date-time) ou nulo; opcional).
- `mfa_dispensado` (booleano · padrão `false`; opcional).

#### TrocaIn

- `senha` (texto · mín. caracteres `12` · máx. caracteres `256`; obrigatório).
- `tipo` (texto (`totp` ou `recuperacao`); obrigatório).
- `codigo` (texto · mín. caracteres `1` · máx. caracteres `64`; obrigatório).

#### TrocaOut

- `etapa` (texto (`trocar`); obrigatório).
- `expira_em` (texto (date-time); obrigatório).

#### TrocarSenhaIn

- `senha_atual` (texto · mín. caracteres `12` · máx. caracteres `256`; obrigatório).
- `senha_nova` (texto · mín. caracteres `12` · máx. caracteres `256`; obrigatório).

#### VerificarIn

- `tipo` (texto (`totp` ou `recuperacao`); obrigatório).
- `codigo` (texto · mín. caracteres `1` · máx. caracteres `64`; obrigatório).

## Regras de negócio

O convite e o desafio têm validade própria. Os cookies carregam o estado da sessão ou da etapa de segundo fator. A troca exige sessão com 2FA e confirmação da senha.

Specs do módulo.

- [005 · Autenticacao](../specs/005-autenticacao.md)
- [009 · Login papel proprio](../specs/009-login-papel-proprio.md)
- [013 · 2fa](../specs/013-2fa.md)
- [056 · Trocar propria senha](../specs/056-trocar-propria-senha.md)
