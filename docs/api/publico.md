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

{"cnpj": "12345678000195", "razao_social": "Corretora Exemplo", "email": "ana@exemplo.com", "seguradoras": ["excelsior"], "bancario": {"banco_codigo": "000", "agencia": "0001", "conta": "000000", "digito": "0"}, "aceite": {"termo_versao": "2026-12-08", "itens": ["termo", "ia_anthropic", "envio_seguradoras", "exclusao_12_meses"], "texto_sha256": "5a9ee4ff3d10951e260f9cf594978652f315252c6887379508420875d3351261", "seguradoras_ciencia": ["excelsior"]}}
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

{"expira_em": "2026-12-31", "documentos": [], "socios": 1, "faltam_dados": false, "socios_susep": [1], "perguntas": ["producao_zurich"]}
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

### POST /publico/completar/perguntas

Responde as perguntas da spec 039 que estão em aberto no pedido, sem reabrir os sócios.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
- Cabeçalho `Origin` (texto obrigatório) com a origem do portal.
- Corpo `application/json` · [`CompletarPerguntas`](#completarperguntas). Todas as que `POST /publico/completar/ler` devolve em `perguntas` são obrigatórias; resposta já gravada não é trocada.
- Cabeçalho `X-Turnstile-Token` (texto obrigatório) com a ação `completar`.

**Resposta.**
- `204` · sem corpo.

**Erros.**
- `403` · Origem recusada ou verificação Turnstile recusada.
- `413` · Corpo ou arquivo acima do tamanho aceito.
- `422` · `{"detail": {"campo": "<nome>"}}`: `token`, `ja_preenchido` (nada em aberto) ou o campo inválido, como `ranking_seguradoras.0.percentual`.
- `429` · Limite de requisições ou tentativas atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Grava as respostas e uma linha no histórico de cada par.

**Exemplo fictício de requisição.**

```http
POST /api/publico/completar/perguntas HTTP/1.1
Host: hero-api.tschmid.com.br
Origin: https://hero.tschmid.com.br
X-Turnstile-Token: <token da verificação>
Content-Type: application/json

{"token": "exemplo_token_ficticio_00000000000000000000", "relacao_youse": false, "producao_zurich": 0, "ranking_seguradoras": [{"seguradora": "Seguradora Exemplo", "percentual": 100}], "patrimonio_liquido": 10000}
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

### POST /publico/rascunhos

Cria o rascunho do cadastro depois do aviso LGPD aceito, com o contato da etapa 1.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
- Cabeçalho `Origin` (texto obrigatório) com a origem do portal.
- Corpo `application/json` · [`RascunhoCriar`](#rascunhocriar). `dados` aceita só as chaves de [`DadosRascunho`](#dadosrascunho); exige `cnpj`, `contato_nome`, `email` e ao menos um entre `telefone` e `whatsapp`.
- Cabeçalho `X-Turnstile-Token` (texto obrigatório) com a ação `rascunho`.

**Resposta.**
- `201` · `application/json` de [`RascunhoCriado`](#rascunhocriado).

**Erros.**
- `403` · Origem recusada ou verificação Turnstile recusada.
- `413` · Corpo acima do tamanho aceito.
- `422` · `{"campo": ...}` com o nome do campo, nunca o valor.
- `429` · Limite de requisições atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Grava o rascunho e devolve o token uma única vez; o banco guarda só o SHA-256. Válido por 24 horas desde a última gravação. Versão ou hash do aviso diferente do texto canônico do servidor dá `422` com `{"campo": "aviso"}`.

**Exemplo fictício de requisição.**

```http
POST /api/publico/rascunhos HTTP/1.1
Host: hero-api.tschmid.com.br
Origin: https://hero.tschmid.com.br
X-Turnstile-Token: <token da verificação>
Content-Type: application/json

{"aviso_versao": "2026-12-11", "aviso_hash": "<sha-256 do texto exibido>", "dados": {"cnpj": "12345678000195", "razao_social": "Corretora Exemplo", "contato_nome": "Ana Exemplo", "email": "ana@exemplo.com", "telefone": "(27) 90000-0000"}}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 201
Content-Type: application/json

{"token": "exemplo_token_ficticio_00000000000000000000"}
```

### POST /publico/rascunhos/salvar

Grava a etapa concluída (1 a 4) no rascunho do token.

**Acesso.** Sem sessão do CRM. Sem Turnstile: o token do rascunho autentica a sessão.

**Parâmetros e corpo.**
- Cabeçalho `Origin` (texto obrigatório) com a origem do portal.
- Corpo `application/json` · [`RascunhoSalvar`](#rascunhosalvar).

**Resposta.**
- `204` · sem corpo.

**Erros.**
- `403` · Origem recusada.
- `413` · Corpo acima do tamanho aceito.
- `422` · `{"campo": ...}` com o nome do campo, nunca o valor.
- `429` · Limite de requisições atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Mescla as chaves enviadas; o contato vai para as colunas próprias. O CNPJ não muda (`422` `cnpj`). A etapa concluída nunca regride. Renova a validade de 24 horas. Chave bancária (`banco_codigo`, `agencia`, `conta`, `digito`, `pix_tipo`, `pix_chave`, `pagamento`) dá `422` com o nome da chave; token vencido ou desconhecido dá `422` `token`.

**Exemplo fictício de requisição.**

```http
POST /api/publico/rascunhos/salvar HTTP/1.1
Host: hero-api.tschmid.com.br
Origin: https://hero.tschmid.com.br
Content-Type: application/json

{"token": "exemplo_token_ficticio_00000000000000000000", "etapa": 2, "dados": {"seguradoras": ["excelsior"]}}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 204
```

### POST /publico/rascunhos/ler

Lê o rascunho do token (recarregar a página ou abrir o link "continuar").

**Acesso.** Sem sessão do CRM. Sem Turnstile: o token do rascunho autentica a sessão.

**Parâmetros e corpo.**
- Cabeçalho `Origin` (texto obrigatório) com a origem do portal.
- Corpo `application/json` · [`RascunhoToken`](#rascunhotoken).

**Resposta.**
- `200` · `application/json` de [`RascunhoLido`](#rascunholido).

**Erros.**
- `403` · Origem recusada.
- `413` · Corpo acima do tamanho aceito.
- `422` · `{"campo": ...}` com o nome do campo, nunca o valor.
- `429` · Limite de requisições atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Nenhum. Única resposta pública com dado, e só para quem tem o token.

**Exemplo fictício de requisição.**

```http
POST /api/publico/rascunhos/ler HTTP/1.1
Host: hero-api.tschmid.com.br
Origin: https://hero.tschmid.com.br
Content-Type: application/json

{"token": "exemplo_token_ficticio_00000000000000000000"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"etapa_concluida": 2, "contato": {"cnpj": "12345678000195", "razao_social": "Corretora Exemplo", "contato_nome": "Ana Exemplo", "email": "ana@exemplo.com", "telefone": "(27) 90000-0000", "whatsapp": null}, "dados": {"seguradoras": ["excelsior"]}, "expira_em": "2026-12-11T12:00:00Z"}
```

### POST /publico/rascunhos/descartar

Apaga o rascunho do token ("Apagar meus dados salvos").

**Acesso.** Sem sessão do CRM. Sem Turnstile: o token do rascunho autentica a sessão.

**Parâmetros e corpo.**
- Cabeçalho `Origin` (texto obrigatório) com a origem do portal.
- Corpo `application/json` · [`RascunhoDescartar`](#rascunhodescartar).

**Resposta.**
- `204` · sem corpo, também quando o token não existe.

**Erros.**
- `403` · Origem recusada.
- `413` · Corpo acima do tamanho aceito.
- `429` · Limite de requisições atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Apaga o rascunho e o histórico do lead.

**Exemplo fictício de requisição.**

```http
POST /api/publico/rascunhos/descartar HTTP/1.1
Host: hero-api.tschmid.com.br
Origin: https://hero.tschmid.com.br
Content-Type: application/json

{"token": "exemplo_token_ficticio_00000000000000000000"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 204
```

### POST /publico/funil

Conta a entrada, a conclusão ou a saída de uma etapa do formulário.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
- Cabeçalho `Origin` (texto obrigatório) com a origem do portal.
- Corpo `application/json` ou `text/plain` (JSON no corpo, para `navigator.sendBeacon`) · [`FunilEvento`](#funilevento).

**Resposta.**
- `204` · sem corpo.

**Erros.**
- `403` · Origem recusada.
- `413` · Corpo acima do tamanho aceito.
- `422` · `{"campo": ...}` com o nome do campo, nunca o valor.
- `429` · Limite de requisições atingido. Respeite `Retry-After`.
- `503` · Serviço temporariamente indisponível.

**Efeitos.** Soma 1 na contagem diária por etapa e ação, sem IP, token ou valor digitado. `campo` fora da lista vira `outro`. Só `concluiu` leva `segundos` (até 3600).

**Exemplo fictício de requisição.**

```http
POST /api/publico/funil HTTP/1.1
Host: hero-api.tschmid.com.br
Origin: https://hero.tschmid.com.br
Content-Type: application/json

{"etapa": 2, "acao": "concluiu", "segundos": 45}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 204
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
- `socios` (inteiro; obrigatório), `faltam_dados` (booleano; obrigatório) e `socios_susep` (lista de inteiro; obrigatório).
- `perguntas` (lista de texto; obrigatório): nomes das perguntas da spec 039 em aberto, nunca as respostas.

#### CompletarPerguntas

- `token` (texto · formato `^[A-Za-z0-9_-]{43}$`; obrigatório).
- `relacao_youse` (booleano ou nulo; opcional); com `true`, `relacao_youse_tipo`, `relacao_youse_nome` e `relacao_youse_area` (texto · máx. caracteres `200`).
- `producao_zurich`, `patrimonio_liquido` (número ≥ 0 ou nulo; opcionais): produção anual na Zurich e patrimônio líquido.
- `linha_negocio_zurich` (uma das 15 linhas de negócio do portal da Zurich ou nulo; opcional): Afinidades, Associações, D&O, E&O, Engineering Lines, Linhas Financeiras, Responsabilidade Civil, Vida, Transporte (Marine), Frota, Automóvel, Outros, Previdência, Patrimonial, Garantia (Surety). Outro valor é recusado.
- `pep` (booleano ou nulo; opcional): "você ou algum sócio se enquadra como PEP (pessoa politicamente exposta)?". Nulo = não respondida.
- `regime_tributario` ("Simples Nacional", "Lucro Presumido" ou "Lucro Real"; ou nulo; opcional): Simples Nacional liga `simples` no pedido, os outros desligam (e apagam a alíquota de ISS); `simples` sozinho vale Simples Nacional.
- `ranking_seguradoras` (lista de até 10 `{seguradora, percentual}` ou nulo; opcional): sem repetir e somando 100; lista vazia = ainda não tem ranking.

O pedido do portal e o complemento aceitam os mesmos campos, sempre opcionais.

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

- `banco_codigo` (texto · mín. caracteres `1` · máx. caracteres `10`; obrigatório).
- `agencia` (texto · mín. caracteres `1` · máx. caracteres `20`; obrigatório).
- `conta` (texto · mín. caracteres `1` · máx. caracteres `30`; obrigatório).
- `digito` (texto · mín. caracteres `1` · máx. caracteres `5`; obrigatório).

#### DadosRascunho

Chaves aceitas no rascunho; texto vazio vale `null`. Chaves bancárias e documentos nunca entram.

- `cnpj` (texto · formato `^\d{14}$`), `razao_social`, `contato_nome`, `email`, `telefone`, `whatsapp` (contato).
- `susep`, `cep`, `logradouro`, `numero`, `complemento`, `bairro`, `cidade`, `uf`, `inscricao_municipal` (texto · máx. caracteres `200`).
- `multicalculo`, `foco` (lista de texto · máx. itens `30`), `seguradoras` (lista de códigos · máx. itens `30`).
- `producao_ano` (número ≥ 0), `aliquota_iss` (número de 0 a 5), `simples`, `autopreenchimento_falhou` (booleano).

#### RascunhoCriar

- `aviso_versao` (texto · máx. caracteres `40`; obrigatório).
- `aviso_hash` (texto · formato `^[0-9a-f]{64}$`; obrigatório): SHA-256 do texto do aviso exibido.
- `dados` (objeto [`DadosRascunho`](#dadosrascunho); obrigatório).

#### RascunhoCriado

- `token` (texto; obrigatório).

#### RascunhoSalvar

- `token` (texto · formato `^[A-Za-z0-9_-]{43}$`; obrigatório).
- `etapa` (inteiro de 1 a 4; obrigatório).
- `dados` (objeto [`DadosRascunho`](#dadosrascunho); obrigatório).

#### RascunhoToken

- `token` (texto · formato `^[A-Za-z0-9_-]{43}$`; obrigatório).

#### RascunhoDescartar

- `token` (texto · máx. caracteres `200`; obrigatório).

#### RascunhoLido

- `etapa_concluida` (inteiro; obrigatório).
- `contato` (objeto com `cnpj`, `razao_social`, `contato_nome`, `email`, `telefone`, `whatsapp`; obrigatório).
- `dados` (objeto; obrigatório).
- `expira_em` (data e hora; obrigatório).

#### FunilEvento

- `etapa` (inteiro de 1 a 5; obrigatório).
- `acao` (texto (`entrou` ou `concluiu` ou `saiu`); obrigatório).
- `campo` (texto ou nulo; opcional): nome do último campo tocado antes de sair.
- `segundos` (inteiro de 0 a 3600 ou nulo; opcional): só com `concluiu`.

#### Requisito

- `seguradora` (texto; obrigatório).
- `nome` (texto; obrigatório).
- `requisitos` (objeto; obrigatório).
- `versao` (inteiro; obrigatório).

## Regras de negócio

Os requisitos são os da configuração vigente de cada seguradora. O token de complementação dá acesso ao pedido específico. As ações de CNPJ, criação, complementação, envio de documento e criação do rascunho exigem Turnstile. O pedido aceita `rascunho_token` opcional: com o token de um rascunho vigente do mesmo CNPJ, o lead é vinculado ao pedido e os dados do rascunho são apagados; token inválido é ignorado e não falha o pedido.

Specs do módulo.

- [017e · Ingresso publico](../specs/017e-ingresso-publico.md)
- [017f · Cadastro publico](../specs/017f-cadastro-publico.md)
- [017g · Upload documentos](../specs/017g-upload-documentos.md)
- [020 · Funil do cadastro parcial](../specs/020-funil-cadastro-parcial.md)
