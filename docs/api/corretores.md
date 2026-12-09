# Corretores
> resumo: Carteira, responsáveis, dados bancários e interações.

### GET /corretores

Lista as corretoras visíveis ao usuário com filtros de carteira.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `busca` no consulta · texto · máx. caracteres `200` ou nulo · opcional.
- `etapa` no consulta · lista de texto (`prospecto` ou `em_contato` ou `negociando` ou `ativo` ou `inativo` ou `encerrado` ou `perdido`) ou nulo · opcional.
- `responsavel_id` no consulta · texto (uuid) ou nulo · opcional.
- `pagina` no consulta · inteiro · mínimo `1` · máximo `100000` · padrão `1` · opcional.
- `por_pagina` no consulta · inteiro · mínimo `1` · máximo `100` · padrão `50` · opcional.

**Resposta.**
- `200` · `application/json` de [`PaginaCorretores`](#paginacorretores).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/corretores?pagina=1 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"itens": [], "total": 1, "por_etapa": {}}
```

### POST /corretores

Inclui uma corretora na carteira.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- Corpo `application/json` · [`CorretorCriar`](#corretorcriar).

**Resposta.**
- `201` · `application/json` de [`Corretor`](#corretor).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Grava o cadastro com o responsável permitido para o usuário.

**Exemplo fictício de requisição.**

```http
POST /api/corretores HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"tipo": "pf", "nome": "Corretora Exemplo", "documento": "12345678000195"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 201
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111", "tipo": "pf", "nome": "Corretora Exemplo", "nome_fantasia": null, "documento": null, "susep": null, "nascimento": null, "email": null, "telefone": null, "whatsapp": null, "cep": null, "logradouro": null, "numero": null, "complemento": null, "bairro": null, "cidade": null, "uf": null, "etapa": "prospecto", "responsavel": {"id": "11111111-1111-4111-8111-111111111111", "nome": "Corretora Exemplo", "valido": true}, "fim_parceria_em": null, "anonimizado_em": null, "criado_em": "2026-12-01T12:00:00-03:00", "atualizado_em": "2026-12-01T12:00:00-03:00"}
```

### GET /corretores/{corretor_id}

Abre a ficha de uma corretora visível.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `corretor_id` no caminho · texto (uuid) · obrigatório.

**Resposta.**
- `200` · `application/json` de [`Corretor`](#corretor).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/corretores/11111111-1111-4111-8111-111111111111 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111", "tipo": "pf", "nome": "Corretora Exemplo", "nome_fantasia": null, "documento": null, "susep": null, "nascimento": null, "email": null, "telefone": null, "whatsapp": null, "cep": null, "logradouro": null, "numero": null, "complemento": null, "bairro": null, "cidade": null, "uf": null, "etapa": "prospecto", "responsavel": {"id": "11111111-1111-4111-8111-111111111111", "nome": "Corretora Exemplo", "valido": true}, "fim_parceria_em": null, "anonimizado_em": null, "criado_em": "2026-12-01T12:00:00-03:00", "atualizado_em": "2026-12-01T12:00:00-03:00"}
```

### PATCH /corretores/{corretor_id}

Atualiza os campos informados da ficha de uma corretora.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `corretor_id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`CorretorEditar`](#corretoreditar).

**Resposta.**
- `200` · `application/json` de [`Corretor`](#corretor).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Grava as alterações na ficha.

**Exemplo fictício de requisição.**

```http
PATCH /api/corretores/11111111-1111-4111-8111-111111111111 HTTP/1.1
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

{"id": "11111111-1111-4111-8111-111111111111", "tipo": "pf", "nome": "Corretora Exemplo", "nome_fantasia": null, "documento": null, "susep": null, "nascimento": null, "email": null, "telefone": null, "whatsapp": null, "cep": null, "logradouro": null, "numero": null, "complemento": null, "bairro": null, "cidade": null, "uf": null, "etapa": "prospecto", "responsavel": {"id": "11111111-1111-4111-8111-111111111111", "nome": "Corretora Exemplo", "valido": true}, "fim_parceria_em": null, "anonimizado_em": null, "criado_em": "2026-12-01T12:00:00-03:00", "atualizado_em": "2026-12-01T12:00:00-03:00"}
```

### PUT /corretores/{corretor_id}/responsavel

Troca ou remove a pessoa responsável pela carteira da corretora.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `corretor_id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`ResponsavelIn`](#responsavelin).

**Resposta.**
- `200` · `application/json` de [`Corretor`](#corretor).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Atualiza o responsável.

**Exemplo fictício de requisição.**

```http
PUT /api/corretores/11111111-1111-4111-8111-111111111111/responsavel HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"responsavel_id": "11111111-1111-4111-8111-111111111111"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111", "tipo": "pf", "nome": "Corretora Exemplo", "nome_fantasia": null, "documento": null, "susep": null, "nascimento": null, "email": null, "telefone": null, "whatsapp": null, "cep": null, "logradouro": null, "numero": null, "complemento": null, "bairro": null, "cidade": null, "uf": null, "etapa": "prospecto", "responsavel": {"id": "11111111-1111-4111-8111-111111111111", "nome": "Corretora Exemplo", "valido": true}, "fim_parceria_em": null, "anonimizado_em": null, "criado_em": "2026-12-01T12:00:00-03:00", "atualizado_em": "2026-12-01T12:00:00-03:00"}
```

### GET /corretores/{corretor_id}/dados-bancarios

Consulta os dados bancários da corretora.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `corretor_id` no caminho · texto (uuid) · obrigatório.
- Os dados bancários exigem privilégio específico. Na leitura, `204` indica ausência de dados.

**Resposta.**
- `200` · `application/json` de [`DadosBancarios`](#dadosbancarios).
- `204` · sem corpo.

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Registra a leitura em auditoria.

**Exemplo fictício de requisição.**

```http
GET /api/corretores/11111111-1111-4111-8111-111111111111/dados-bancarios HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

null
```

### PUT /corretores/{corretor_id}/dados-bancarios

Atualiza os dados bancários da corretora.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `corretor_id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`DadosBancariosIn`](#dadosbancariosin).
- Os dados bancários exigem privilégio específico. Na leitura, `204` indica ausência de dados.

**Resposta.**
- `200` · `application/json` de [`DadosBancarios`](#dadosbancarios).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Grava a atualização com autoria e auditoria.

**Exemplo fictício de requisição.**

```http
PUT /api/corretores/11111111-1111-4111-8111-111111111111/dados-bancarios HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"titular_tipo": "corretor"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"banco": null, "agencia": null, "conta": null, "tipo_conta": null, "pix": null, "titular_tipo": "corretor", "titular_razao_social": null, "titular_cnpj": null, "atualizado_em": "2026-12-01T12:00:00-03:00", "atualizado_por": {"id": "11111111-1111-4111-8111-111111111111", "nome": "Corretora Exemplo"}}
```

### GET /corretores/{corretor_id}/interacoes

Lista o histórico de interações com a corretora.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `corretor_id` no caminho · texto (uuid) · obrigatório.
- `pagina` no consulta · inteiro · mínimo `1` · máximo `100000` · padrão `1` · opcional.
- `por_pagina` no consulta · inteiro · mínimo `1` · máximo `100` · padrão `50` · opcional.

**Resposta.**
- `200` · `application/json` de [`PaginaInteracoes`](#paginainteracoes).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/corretores/11111111-1111-4111-8111-111111111111/interacoes?pagina=1 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"itens": [], "total": 1}
```

### POST /corretores/{corretor_id}/interacoes

Registra um novo contato ou acompanhamento com a corretora.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `corretor_id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`InteracaoIn`](#interacaoin).

**Resposta.**
- `201` · `application/json` de [`Interacao`](#interacao).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Acrescenta um item ao histórico de interações.

**Exemplo fictício de requisição.**

```http
POST /api/corretores/11111111-1111-4111-8111-111111111111/interacoes HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"tipo": "ligacao", "resumo": "exemplo"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 201
Content-Type: application/json

{"id": 1, "tipo": "ligacao", "em": "2026-12-01T12:00:00-03:00", "resumo": null, "autor": {"id": "11111111-1111-4111-8111-111111111111", "nome": "Corretora Exemplo"}}
```

## Campos dos modelos

Em respostas, “obrigatório” indica um campo definido como sempre presente no contrato. O tipo nulo indica que o campo pode vir com o valor `null`.

#### Corretor

- `id` (texto (uuid); obrigatório).
- `tipo` (texto (`pf` ou `pj`); obrigatório).
- `nome` (texto; obrigatório).
- `nome_fantasia` (texto ou nulo; obrigatório).
- `documento` (texto ou nulo; obrigatório).
- `susep` (texto ou nulo; obrigatório).
- `nascimento` (texto (date) ou nulo; obrigatório).
- `email` (texto ou nulo; obrigatório).
- `telefone` (texto ou nulo; obrigatório).
- `whatsapp` (texto ou nulo; obrigatório).
- `cep` (texto ou nulo; obrigatório).
- `logradouro` (texto ou nulo; obrigatório).
- `numero` (texto ou nulo; obrigatório).
- `complemento` (texto ou nulo; obrigatório).
- `bairro` (texto ou nulo; obrigatório).
- `cidade` (texto ou nulo; obrigatório).
- `uf` (texto ou nulo; obrigatório).
- `grupo_economico` (texto ou nulo; opcional).
- `multicalculo` (texto ou nulo; opcional).
- `ultima_visita` (texto (date) ou nulo; opcional).
- `intervalo_visita_dias` (inteiro ou nulo; opcional).
- `situacao_receita` (texto ou nulo; opcional).
- `etapa` (texto (`prospecto` ou `em_contato` ou `negociando` ou `ativo` ou `inativo` ou `encerrado` ou `perdido`); obrigatório).
- `responsavel` ([`Responsavel`](#responsavel); obrigatório).
- `fim_parceria_em` (texto (date) ou nulo; obrigatório).
- `anonimizado_em` (texto (date-time) ou nulo; obrigatório).
- `criado_em` (texto (date-time); obrigatório).
- `atualizado_em` (texto (date-time); obrigatório).

#### CorretorCriar

- `nome_fantasia` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `susep` (texto · máx. caracteres `30` ou nulo; opcional).
- `nascimento` (texto (date) ou nulo; opcional).
- `email` (texto · máx. caracteres `320` · formato `^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$` ou nulo; opcional).
- `telefone` (texto · mín. caracteres `1` · máx. caracteres `40` ou nulo; opcional).
- `whatsapp` (texto · mín. caracteres `1` · máx. caracteres `40` ou nulo; opcional).
- `cep` (texto · máx. caracteres `10` ou nulo; opcional).
- `logradouro` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `numero` (texto · mín. caracteres `1` · máx. caracteres `40` ou nulo; opcional).
- `complemento` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `bairro` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `cidade` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `uf` (texto · formato `^[A-Za-z]{2}$` ou nulo; opcional).
- `grupo_economico` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `multicalculo` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `ultima_visita` (texto (date) ou nulo; opcional).
- `intervalo_visita_dias` (inteiro · máximo `2147483647.0` · maior que `0.0` ou nulo; opcional).
- `tipo` (texto (`pf` ou `pj`); obrigatório).
- `nome` (texto · mín. caracteres `1` · máx. caracteres `200`; obrigatório).
- `documento` (texto · máx. caracteres `30`; obrigatório).
- `etapa` (texto (`prospecto` ou `em_contato` ou `negociando` ou `ativo` ou `inativo` ou `encerrado` ou `perdido`) · padrão `"prospecto"`; opcional).
- `responsavel_id` (texto (uuid) ou nulo; opcional).

#### CorretorEditar

- `nome_fantasia` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `susep` (texto · máx. caracteres `30` ou nulo; opcional).
- `nascimento` (texto (date) ou nulo; opcional).
- `email` (texto · máx. caracteres `320` · formato `^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$` ou nulo; opcional).
- `telefone` (texto · mín. caracteres `1` · máx. caracteres `40` ou nulo; opcional).
- `whatsapp` (texto · mín. caracteres `1` · máx. caracteres `40` ou nulo; opcional).
- `cep` (texto · máx. caracteres `10` ou nulo; opcional).
- `logradouro` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `numero` (texto · mín. caracteres `1` · máx. caracteres `40` ou nulo; opcional).
- `complemento` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `bairro` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `cidade` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `uf` (texto · formato `^[A-Za-z]{2}$` ou nulo; opcional).
- `grupo_economico` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `multicalculo` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `ultima_visita` (texto (date) ou nulo; opcional).
- `intervalo_visita_dias` (inteiro · máximo `2147483647.0` · maior que `0.0` ou nulo; opcional).
- `tipo` (texto (`pf` ou `pj`) ou nulo; opcional).
- `nome` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `documento` (texto · máx. caracteres `30` ou nulo; opcional).
- `etapa` (texto (`prospecto` ou `em_contato` ou `negociando` ou `ativo` ou `inativo` ou `encerrado` ou `perdido`) ou nulo; opcional).

#### DadosBancarios

- `banco` (texto ou nulo; obrigatório).
- `agencia` (texto ou nulo; obrigatório).
- `conta` (texto ou nulo; obrigatório).
- `tipo_conta` (texto (`corrente` ou `poupanca` ou `pagamento`) ou nulo; obrigatório).
- `pix` (texto ou nulo; obrigatório).
- `titular_tipo` (texto (`corretor` ou `corretora`); obrigatório).
- `titular_razao_social` (texto ou nulo; obrigatório).
- `titular_cnpj` (texto ou nulo; obrigatório).
- `atualizado_em` (texto (date-time); obrigatório).
- `atualizado_por` ([`UsuarioResumo`](#usuarioresumo); obrigatório).

#### DadosBancariosIn

- `banco` (texto · formato `^\d{3}$` ou nulo; opcional).
- `agencia` (texto · mín. caracteres `1` · máx. caracteres `40` ou nulo; opcional).
- `conta` (texto · mín. caracteres `1` · máx. caracteres `40` ou nulo; opcional).
- `tipo_conta` (texto (`corrente` ou `poupanca` ou `pagamento`) ou nulo; opcional).
- `pix` (texto · mín. caracteres `1` · máx. caracteres `140` ou nulo; opcional).
- `titular_tipo` (texto (`corretor` ou `corretora`); obrigatório).
- `titular_razao_social` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `titular_cnpj` (texto · máx. caracteres `30` ou nulo; opcional).

#### Interacao

- `id` (inteiro; obrigatório).
- `tipo` (texto (`ligacao` ou `whatsapp` ou `email` ou `reuniao` ou `visita` ou `outro`); obrigatório).
- `em` (texto (date-time); obrigatório).
- `resumo` (texto ou nulo; obrigatório).
- `autor` ([`UsuarioResumo`](#usuarioresumo); obrigatório).

#### InteracaoIn

- `tipo` (texto (`ligacao` ou `whatsapp` ou `email` ou `reuniao` ou `visita` ou `outro`); obrigatório).
- `em` (texto (date-time) ou nulo; opcional).
- `resumo` (texto · mín. caracteres `1` · máx. caracteres `2000`; obrigatório).

#### PaginaCorretores

- `itens` (lista de [`CorretorResumo`](#corretorresumo); obrigatório).
- `total` (inteiro; obrigatório).
- `por_etapa` (objeto com valores de tipo inteiro; obrigatório).

#### CorretorResumo

- `id` (texto (uuid); obrigatório).
- `tipo` (texto (`pf` ou `pj`); obrigatório).
- `nome` (texto; obrigatório).
- `documento` (texto ou nulo; obrigatório).
- `susep` (texto ou nulo; obrigatório).
- `etapa` (texto (`prospecto` ou `em_contato` ou `negociando` ou `ativo` ou `inativo` ou `encerrado` ou `perdido`); obrigatório).
- `responsavel` ([`Responsavel`](#responsavel); obrigatório).
- `atualizado_em` (texto (date-time); obrigatório).

#### PaginaInteracoes

- `itens` (lista de [`Interacao`](#interacao); obrigatório).
- `total` (inteiro; obrigatório).

#### Responsavel

- `id` (texto (uuid); obrigatório).
- `nome` (texto; obrigatório).
- `valido` (booleano; obrigatório).

#### ResponsavelIn

- `responsavel_id` (texto (uuid); obrigatório).

#### UsuarioResumo

- `id` (texto (uuid); obrigatório).
- `nome` (texto; obrigatório).

## Regras de negócio

A visibilidade da carteira é aplicada no banco. Corretora anonimizada fica bloqueada para edição. Dados bancários têm permissão e auditoria próprias.

Specs do módulo.

- [006 · Carteira corretores](../specs/006-carteira-corretores.md)
