# Portal do corretor
> resumo: Termo de acesso e produção da própria corretora.

### GET /portal/termo

Mostra o termo vigente e seu estado de aceite.

**Acesso.** `corretor` com sessão ativa.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de [`TermoOut`](#termoout).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/portal/termo HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"versao": "exemplo", "texto": "exemplo", "aceito": true}
```

### POST /portal/termo/aceite

Registra o aceite da versão informada do termo.

**Acesso.** `corretor` com sessão ativa.

**Parâmetros e corpo.**
- Corpo `application/json` · [`AceiteTermoIn`](#aceitetermoin).

**Resposta.**
- `204` · sem corpo.

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `409` · A versão informada não é a versão vigente.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Grava o aceite vinculado à versão e ao usuário.

**Exemplo fictício de requisição.**

```http
POST /api/portal/termo/aceite HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"versao": "exemplo"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 204
```

### GET /portal/referencias

Lista períodos de produção disponíveis para a corretora.

**Acesso.** `corretor` com sessão ativa e aceite do termo vigente.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de [`ReferenciasPortal`](#referenciasportal).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · Papel sem acesso ou aceite do termo pendente (`termo_pendente`).
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.

**Efeitos.** A consulta registra e consome cota do portal.

**Exemplo fictício de requisição.**

```http
GET /api/portal/referencias HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"seguradoras": []}
```

### GET /portal/producao

Mostra os indicadores de produção da própria corretora.

**Acesso.** `corretor` com sessão ativa e aceite do termo vigente.

**Parâmetros e corpo.**
- `seguradora` no consulta · texto · formato `^[a-z][a-z0-9_]{1,39}$` · obrigatório.
- `referencia` no consulta · texto (date) ou nulo · opcional.
- `periodo` no consulta · texto (`mes` ou `ano`) · padrão `"mes"` · opcional.

**Resposta.**
- `200` · `application/json` de [`ProducaoPortal`](#producaoportal).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · Papel sem acesso ou aceite do termo pendente (`termo_pendente`).
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.

**Efeitos.** A consulta registra e consome cota do portal.

**Exemplo fictício de requisição.**

```http
GET /api/portal/producao?seguradora=bradesco HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"seguradora": "bradesco", "referencia": null, "periodo": "mes", "corretor": null, "kpis": []}
```

### GET /portal/evolucao

Mostra a evolução da produção da própria corretora.

**Acesso.** `corretor` com sessão ativa e aceite do termo vigente.

**Parâmetros e corpo.**
- `seguradora` no consulta · texto · formato `^[a-z][a-z0-9_]{1,39}$` · obrigatório.
- `produto` no consulta · texto (`auto` ou `residencial` ou `demais_re`) ou nulo · opcional.

**Resposta.**
- `200` · `application/json` de [`EvolucaoPortal`](#evolucaoportal).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · Papel sem acesso ou aceite do termo pendente (`termo_pendente`).
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.

**Efeitos.** A consulta registra e consome cota do portal.

**Exemplo fictício de requisição.**

```http
GET /api/portal/evolucao?seguradora=bradesco HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"serie": []}
```

### GET /portal/comparativo

Compara períodos da produção da própria corretora.

**Acesso.** `corretor` com sessão ativa e aceite do termo vigente.

**Parâmetros e corpo.**
- `seguradora` no consulta · texto · formato `^[a-z][a-z0-9_]{1,39}$` · obrigatório.
- `referencia` no consulta · texto (date) · obrigatório.
- `modo` no consulta · texto (`proporcional` ou `ano_cheio`) · padrão `"proporcional"` · opcional.
- `produto` no consulta · texto (`auto` ou `residencial` ou `demais_re`) ou nulo · opcional.

**Resposta.**
- `200` · `application/json` de [`ComparativoPortal`](#comparativoportal).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · Papel sem acesso ou aceite do termo pendente (`termo_pendente`).
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.

**Efeitos.** A consulta registra e consome cota do portal.

**Exemplo fictício de requisição.**

```http
GET /api/portal/comparativo?seguradora=bradesco&referencia=2026-12-01 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"seguradora": "bradesco", "referencia": "2026-12-01", "ano_atual": 1, "ano_anterior": 1, "modo": "proporcional", "produto": "exemplo", "valor_atual": null, "valor_base": null, "variacao_pct": null, "base_estimada": true, "rotulo_base": null}
```

### POST /portal/parcelas/consulta

Consulta as parcelas da própria corretora na competência indicada.

**Acesso.** `corretor` com sessão ativa e aceite do termo vigente.

**Parâmetros e corpo.**
- Corpo `application/json` · [`ConsultaParcelasPortalIn`](#consultaparcelasportalin).

**Resposta.**
- `200` · `application/json` de [`ConsultaParcelasPortalOut`](#consultaparcelasportalout).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · Papel sem acesso ou aceite do termo pendente (`termo_pendente`).
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.

**Efeitos.** A consulta registra e consome cota do portal.

**Exemplo fictício de requisição.**

```http
POST /api/portal/parcelas/consulta HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"seguradora": "bradesco", "competencia": "2026-12-01"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"itens": [], "total": 0, "pagina": 1, "por_pagina": 50}
```

## Campos dos modelos

Em respostas, “obrigatório” indica um campo definido como sempre presente no contrato. O tipo nulo indica que o campo pode vir com o valor `null`.

#### AceiteTermoIn

- `versao` (texto · mín. caracteres `1` · máx. caracteres `100`; obrigatório).

#### ComparativoPortal

- `seguradora` (texto; obrigatório).
- `referencia` (texto (date); obrigatório).
- `ano_atual` (inteiro; obrigatório).
- `ano_anterior` (inteiro; obrigatório).
- `modo` (texto (`proporcional` ou `ano_cheio`); obrigatório).
- `produto` (texto; obrigatório).
- `valor_atual` (número ou nulo; obrigatório).
- `valor_base` (número ou nulo; obrigatório).
- `variacao_pct` (número ou nulo; obrigatório).
- `base_estimada` (booleano; obrigatório).
- `rotulo_base` (texto (`base estimada`) ou nulo; obrigatório).

#### ConsultaParcelasPortalIn

- `seguradora` (texto · formato `^[a-z][a-z0-9_]{1,39}$`; obrigatório).
- `competencia` (texto (date); obrigatório).
- `busca` (texto · mín. caracteres `3` · máx. caracteres `60` ou nulo; opcional).
- `pagina` (inteiro · mínimo `1.0` · máximo `200.0` · padrão `1`; opcional).

#### ConsultaParcelasPortalOut

- `itens` (lista de [`ParcelaPortal`](#parcelaportal); obrigatório).
- `total` (inteiro; obrigatório).
- `pagina` (inteiro; obrigatório).
- `por_pagina` (inteiro; obrigatório).

#### EvolucaoPortal

- `serie` (lista de [`EvolucaoPontoPortal`](#evolucaopontoportal); obrigatório).

#### EvolucaoPontoPortal

- `competencia` (texto (date); obrigatório).
- `auto` (texto; obrigatório).
- `re` (texto; obrigatório).

#### ParcelaPortal

- `apolice` (texto ou nulo; obrigatório).
- `parcela` (texto ou nulo; obrigatório).
- `produto` (texto; obrigatório).
- `premio` (texto; obrigatório).
- `segurado` (texto ou nulo; obrigatório).

#### ProducaoPortal

- `seguradora` (texto; obrigatório).
- `referencia` (texto (date) ou nulo; obrigatório).
- `periodo` (texto (`mes` ou `ano`); obrigatório).
- `corretor` ([`CorretorPortal`](#corretorportal) ou nulo; obrigatório).
- `kpis` (lista de [`KpiProdutoPortal`](#kpiprodutoportal); obrigatório).

#### CorretorPortal

- `nome` (texto; obrigatório).

#### KpiProdutoPortal

- `produto` (texto; obrigatório).
- `realizado` (texto ou nulo; obrigatório).
- `objetivo` (texto ou nulo; obrigatório).
- `pct_real_obj` (texto ou nulo; obrigatório).
- `itens` (inteiro ou nulo; obrigatório).

#### ReferenciasPortal

- `seguradoras` (lista de [`SeguradoraReferencias`](#seguradorareferencias); obrigatório).

#### SeguradoraReferencias

- `codigo` (texto; obrigatório).
- `mapa` (lista de [`RefPortal`](#refportal); obrigatório).
- `premio` (lista de [`CompetenciaPortal`](#competenciaportal); obrigatório).

#### CompetenciaPortal

- `competencia` (texto (date); obrigatório).

#### RefPortal

- `referencia` (texto (date); obrigatório).

#### TermoOut

- `versao` (texto; obrigatório).
- `texto` (texto; obrigatório).
- `aceito` (booleano; obrigatório).

## Regras de negócio

O termo vigente precisa estar aceito antes de consultar produção. As consultas usam a corretora vinculada à sessão e têm limite de frequência por usuário.

Specs do módulo.

- [010 · Portal corretor](../specs/010-portal-corretor.md)
