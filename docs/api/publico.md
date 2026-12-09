# Portal público
> resumo: Consultas e pedidos de cadastro sem sessão do CRM.

### GET /publico/cnpj/{cnpj}

Busca dados públicos para preencher o formulário pelo CNPJ.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
- `cnpj` no caminho · texto · formato `^\d{14}$` · obrigatório.
- Cabeçalho `X-Turnstile-Token` (texto obrigatório) com a ação `cnpj`.

**Resposta.**
- `200` · `application/json` de [`CnpjSaida`](#cnpjsaida).

**Erros.**
- `403` · Verificação Turnstile recusada.
- `422` · CNPJ inválido.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Consulta temporariamente ocupada ou verificação indisponível.

**Efeitos.** Consome cota de consulta e pode usar dados em cache.

**Exemplo fictício de requisição.**

```http
GET /api/publico/cnpj/12345678000195 HTTP/1.1
Host: hero-api.tschmid.com.br
X-Turnstile-Token: <token da verificação>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"receita": "ok", "razao_social": "Corretora Exemplo", "susep": "ausente", "endereco": null, "susep_codigo": null, "susep_situacao": null}
```

### GET /publico/cep/{cep}

Busca o endereço correspondente a um CEP.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
- `cep` no caminho · texto · formato `^[0-9]{8}$` · obrigatório.

**Resposta.**
- `200` · `application/json` de [`CepSaida`](#cepsaida).

**Erros.**
- `404` · CEP não encontrado.
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Consulta temporariamente ocupada.

**Efeitos.** Consome a cota da rota.

**Exemplo fictício de requisição.**

```http
GET /api/publico/cep/00000000 HTTP/1.1
Host: hero-api.tschmid.com.br
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"cep": "00000000", "logradouro": "exemplo", "bairro": "exemplo", "cidade": "exemplo", "uf": "SP"}
```

### GET /publico/requisitos

Lista as seguradoras habilitadas e os requisitos vigentes de cadastro.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
- `seguradoras` no consulta · texto · máx. caracteres `400` · formato `^[a-z0-9_,-]*$` ou nulo · opcional.

**Resposta.**
- `200` · `application/json` de lista de [`Requisito`](#requisito).

**Erros.**
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Consome a cota da rota.

**Exemplo fictício de requisição.**

```http
GET /api/publico/requisitos HTTP/1.1
Host: hero-api.tschmid.com.br
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

[{"seguradora": "excelsior", "nome": "Corretora Exemplo", "requisitos": {}, "versao": 1}]
```

### POST /publico/eventos

Registra uma etapa de uso do formulário público.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
- Cabeçalho `Origin` (texto obrigatório) com a origem do portal.
- Corpo `application/json` · [`Evento`](#evento).

**Resposta.**
- `204` · sem corpo.

**Erros.**
- `403` · Origem recusada.
- `413` · Corpo ou arquivo acima do tamanho aceito.
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Incrementa uma contagem diária agregada por tipo e origem, sem gravar IP ou dados pessoais.

**Exemplo fictício de requisição.**

```http
POST /api/publico/eventos HTTP/1.1
Host: hero-api.tschmid.com.br
Origin: https://hero.tschmid.com.br
Content-Type: application/json

{"tipo": "abriu_landing", "utm_source": "direto"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 204
```

### POST /publico/pedidos

Protocola um pedido de cadastro nas seguradoras selecionadas.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
- Cabeçalho `Origin` (texto obrigatório) com a origem do portal.
- Corpo `application/json` · [`PedidoEntrada`](#pedidoentrada).
- Cabeçalho `X-Turnstile-Token` (texto obrigatório) com a ação `pedido`.

Os exemplos usam uma configuração ilustrativa da seguradora. Consulte os requisitos vigentes e calcule o hash com o texto e o nome exibidos no formulário.

**Resposta.**
- `201` · `application/json` de [`PedidoCriado`](#pedidocriado).

**Erros.**
- `403` · Origem recusada ou verificação Turnstile recusada.
- `413` · Corpo ou arquivo acima do tamanho aceito.
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Grava o pedido e os aceites, devolve o token de complementação uma vez e guarda somente o hash.

**Exemplo fictício de requisição.**

```http
POST /api/publico/pedidos HTTP/1.1
Host: hero-api.tschmid.com.br
Origin: https://hero.tschmid.com.br
X-Turnstile-Token: <token da verificação>
Content-Type: application/json

{"cnpj": "12345678000195", "razao_social": "Corretora Exemplo", "email": "ana@exemplo.com", "seguradoras": ["excelsior"], "bancario": {"banco_codigo": "000", "agencia": "0001", "conta": "000000", "digito": "0", "pix_tipo": "email", "pix_chave": "financeiro@exemplo.com"}, "aceite": {"termo_versao": "2026-12-08", "itens": ["termo", "ia_anthropic", "envio_seguradoras", "exclusao_12_meses"], "texto_sha256": "5a9ee4ff3d10951e260f9cf594978652f315252c6887379508420875d3351261", "seguradoras_ciencia": ["excelsior"]}}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 201
Content-Type: application/json

{"protocolo": "exemplo", "token": "exemplo_token_ficticio_00000000000000000000"}
```

### POST /publico/completar/ler

Confere a validade do token e mostra os documentos exigidos.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
- Cabeçalho `Origin` (texto obrigatório) com a origem do portal.
- Corpo `application/json` · [`CompletarLer`](#completarler).
- O token vai no campo `token` do JSON.

**Resposta.**
- `200` · `application/json` de [`CompletarValido`](#completarvalido).

**Erros.**
- `403` · Origem recusada.
- `413` · Corpo ou arquivo acima do tamanho aceito.
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Consome a cota da rota.

**Exemplo fictício de requisição.**

```http
POST /api/publico/completar/ler HTTP/1.1
Host: hero-api.tschmid.com.br
Origin: https://hero.tschmid.com.br
Content-Type: application/json

{"token": "exemplo_token_ficticio_00000000000000000000"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"expira_em": "2026-12-31", "documentos": []}
```

### POST /publico/completar

Inclui seguradoras adicionais em um pedido existente.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
- Cabeçalho `Origin` (texto obrigatório) com a origem do portal.
- Corpo `application/json` · [`CompletarEntrada`](#completarentrada).
- Cabeçalho `X-Turnstile-Token` (texto obrigatório) com a ação `completar`.

Os exemplos usam uma configuração ilustrativa da seguradora. Consulte os requisitos vigentes e calcule o hash com o texto e o nome exibidos no formulário.

**Resposta.**
- `204` · sem corpo.

**Erros.**
- `403` · Origem recusada ou verificação Turnstile recusada.
- `413` · Corpo ou arquivo acima do tamanho aceito.
- `422` · Campo ou combinação de valores fora das regras.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Registra os novos pares e seus aceites.

**Exemplo fictício de requisição.**

```http
POST /api/publico/completar HTTP/1.1
Host: hero-api.tschmid.com.br
Origin: https://hero.tschmid.com.br
X-Turnstile-Token: <token da verificação>
Content-Type: application/json

{"token": "exemplo_token_ficticio_00000000000000000000", "seguradoras": ["excelsior"], "aceite": {"termo_versao": "2026-12-08", "itens": ["termo", "ia_anthropic", "envio_seguradoras", "exclusao_12_meses"], "texto_sha256": "5a9ee4ff3d10951e260f9cf594978652f315252c6887379508420875d3351261", "seguradoras_ciencia": ["excelsior"]}}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 204
```

### POST /publico/documentos

Recebe um documento exigido para um pedido.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
- Cabeçalho `Origin` (texto obrigatório) com a origem do portal.
- `tipo` no consulta · texto · formato `^[a-z0-9_]{1,60}$` · obrigatório.
- `extensao` no consulta · texto · formato `^(pdf|jpg|jpeg|png)$` · obrigatório.
- Envie os bytes como corpo, com `Content-Length` (inteiro em bytes) e `X-Completar-Token` (texto). Formatos aceitos são PDF, JPEG e PNG. Limite de 10 MiB e 120 segundos.
- Cabeçalho `X-Turnstile-Token` (texto obrigatório) com a ação `documento`.

**Resposta.**
- `201` · `application/json` de [`DocumentoEnviado`](#documentoenviado).

**Erros.**
- `403` · Origem recusada ou verificação Turnstile recusada.
- `408` · O upload excedeu 120 segundos.
- `413` · Tamanho ausente, inválido ou acima de 10 MiB.
- `422` · Tipo, extensão, token ou conteúdo do arquivo inválido.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Armazena o arquivo com tipo verificado e registra o documento no pedido.

**Exemplo fictício de requisição.**

```http
POST /api/publico/documentos?tipo=cartao_cnpj&extensao=pdf HTTP/1.1
Host: hero-api.tschmid.com.br
Origin: https://hero.tschmid.com.br
X-Turnstile-Token: <token da verificação>
X-Completar-Token: exemplo_token_ficticio_00000000000000000000
Content-Type: application/pdf
Content-Length: <tamanho em bytes>

<bytes de documento fictício>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 201
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111"}
```

## Campos dos modelos

Em respostas, “obrigatório” indica um campo definido como sempre presente no contrato. O tipo nulo indica que o campo pode vir com o valor `null`.

#### CepSaida

- `cep` (texto · formato `^[0-9]{8}$`; obrigatório).
- `logradouro` (texto · máx. caracteres `120`; obrigatório).
- `bairro` (texto · máx. caracteres `120`; obrigatório).
- `cidade` (texto · mín. caracteres `1` · máx. caracteres `120`; obrigatório).
- `uf` (texto · formato `^[A-Z]{2}$`; obrigatório).

#### CnpjSaida

- `receita` (texto (`ok` ou `ausente` ou `falha`); obrigatório).
- `razao_social` (texto ou nulo; opcional).
- `endereco` ([`Endereco`](#endereco) ou nulo; opcional).
- `susep` (texto (`ok` ou `ausente` ou `falha`); obrigatório).
- `susep_codigo` (texto ou nulo; opcional).
- `susep_situacao` (texto ou nulo; opcional).

#### CompletarEntrada

- `token` (texto · formato `^[A-Za-z0-9_-]{43}$`; obrigatório).
- `seguradoras` (lista de texto · formato `^[a-z0-9_-]{1,40}$` · mín. itens `1` · máx. itens `30`; obrigatório).
- `aceite` ([`Aceite-Input`](#aceite-input); obrigatório).

#### Aceite-Input

- `termo_versao` (texto · mín. caracteres `1` · máx. caracteres `40`; obrigatório).
- `itens` (lista de texto · máx. caracteres `40` · máx. itens `10`; obrigatório).
- `texto_sha256` (texto · formato `^[0-9a-f]{64}$`; obrigatório).
- `seguradoras_ciencia` (lista de texto · formato `^[a-z0-9_-]{1,40}$` · máx. itens `30`; obrigatório).

#### CompletarLer

- `token` (texto · formato `^[A-Za-z0-9_-]{43}$`; obrigatório).

#### CompletarValido

- `expira_em` (texto; obrigatório).
- `documentos` (lista de [`DocumentoExigido`](#documentoexigido); obrigatório).

#### DocumentoEnviado

- `id` (texto; obrigatório).

#### DocumentoExigido

- `tipo` (texto; obrigatório).
- `max` (inteiro; obrigatório).

#### Endereco

- `cep` (texto ou nulo; obrigatório).
- `logradouro` (texto ou nulo; obrigatório).
- `numero` (texto ou nulo; obrigatório).
- `complemento` (texto ou nulo; obrigatório).
- `bairro` (texto ou nulo; obrigatório).
- `municipio` (texto ou nulo; obrigatório).
- `uf` (texto ou nulo; obrigatório).

#### Evento

- `tipo` (texto (`abriu_landing` ou `comecou_cadastro` ou `enviou_cadastro`); obrigatório).
- `utm_source` (texto ou nulo; opcional).

#### PedidoCriado

- `protocolo` (texto; obrigatório).
- `token` (texto; obrigatório).

#### PedidoEntrada

- `cnpj` (texto · formato `^\d{14}$`; obrigatório).
- `razao_social` (texto · mín. caracteres `1` · máx. caracteres `200`; obrigatório).
- `susep` (texto · máx. caracteres `200` ou nulo; opcional).
- `cep` (texto · máx. caracteres `200` ou nulo; opcional).
- `logradouro` (texto · máx. caracteres `200` ou nulo; opcional).
- `numero` (texto · máx. caracteres `200` ou nulo; opcional).
- `complemento` (texto · máx. caracteres `200` ou nulo; opcional).
- `bairro` (texto · máx. caracteres `200` ou nulo; opcional).
- `cidade` (texto · máx. caracteres `200` ou nulo; opcional).
- `uf` (texto · máx. caracteres `200` ou nulo; opcional).
- `contato_nome` (texto · máx. caracteres `200` ou nulo; opcional).
- `email` (texto · máx. caracteres `200` ou nulo; opcional).
- `telefone` (texto · máx. caracteres `200` ou nulo; opcional).
- `whatsapp` (texto · máx. caracteres `200` ou nulo; opcional).
- `inscricao_municipal` (texto · máx. caracteres `200` ou nulo; opcional).
- `multicalculo` (lista de texto · máx. caracteres `100` · máx. itens `20` · padrão `[]`; opcional).
- `foco` (lista de texto · máx. caracteres `100` · máx. itens `20` · padrão `[]`; opcional).
- `producao_ano` (número · mínimo `0.0` ou nulo; opcional).
- `simples` (booleano ou nulo; opcional).
- `aliquota_iss` (número · mínimo `0.01` · máximo `5.0` ou nulo; opcional).
- `autopreenchimento_falhou` (booleano · padrão `false`; opcional).
- `seguradoras` (lista de texto · formato `^[a-z0-9_-]{1,40}$` · mín. itens `1` · máx. itens `30`; obrigatório).
- `bancario` ([`Bancario`](#bancario); obrigatório).
- `aceite` ([`Aceite-Input`](#aceite-input); obrigatório).

#### Bancario

- `banco_codigo` (texto · máx. caracteres `10` ou nulo; opcional).
- `agencia` (texto · máx. caracteres `20` ou nulo; opcional).
- `conta` (texto · máx. caracteres `30` ou nulo; opcional).
- `digito` (texto · máx. caracteres `5` ou nulo; opcional).
- `pix_tipo` (texto · máx. caracteres `20` ou nulo; opcional).
- `pix_chave` (texto · máx. caracteres `100` ou nulo; opcional).

#### Requisito

- `seguradora` (texto; obrigatório).
- `nome` (texto; obrigatório).
- `requisitos` (objeto; obrigatório).
- `versao` (inteiro; obrigatório).

## Regras de negócio

Os requisitos são os da configuração vigente de cada seguradora. O token de complementação dá acesso ao pedido específico. As ações de CNPJ, criação, complementação e envio de documento exigem Turnstile.

Specs do módulo.

- [017e · Ingresso publico](../specs/017e-ingresso-publico.md)
- [017f · Cadastro publico](../specs/017f-cadastro-publico.md)
- [017g · Upload documentos](../specs/017g-upload-documentos.md)
