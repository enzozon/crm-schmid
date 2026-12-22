# Base de corretores
> resumo: Pesquisa, exportação, contatos, vínculos e fila de revisão.

### GET /base-corretores/exportar.xlsx

Baixa uma planilha com a base e os filtros aplicados.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `busca` no consulta · texto · máx. caracteres `200` ou nulo · opcional.
- `seguradora` no consulta · texto · máx. caracteres `40` ou nulo · opcional.
- `situacao` no consulta · lista de texto (`cadastrado` ou `filial` ou `em_processo` ou `outra_assessoria` ou `nao_tem_interesse` ou `sem_cadastro` ou `nao_aprovado` ou `produtor`) ou texto (`vazio`) ou nulo · opcional.

**Resposta.**
- `200` · `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` de texto (binary).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/base-corretores/exportar.xlsx HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet

<bytes da planilha XLSX>
```

### POST /base-corretores/receita

Consulta dados cadastrais de um CNPJ em fontes de consulta externa.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- Corpo `application/json` · [`ReceitaEntrada`](#receitaentrada).

**Resposta.**
- `200` · `application/json` de [`ReceitaSaida`](#receitasaida).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · CNPJ não encontrado na fonte.
- `422` · Campo ou combinação de valores fora das regras.
- `503` · Consulta externa indisponível.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
POST /api/base-corretores/receita HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"cnpj": "12345678000195"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"razao_social": null, "nome_fantasia": null, "municipio": null, "bairro": null, "uf": null, "situacao": null}
```

### GET /base-corretores

Pesquisa e filtra a base de corretores visível à conta.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `busca` no consulta · texto · máx. caracteres `200` ou nulo · opcional.
- `seguradora` no consulta · texto · máx. caracteres `40` ou nulo · opcional.
- `situacao` no consulta · lista de texto (`cadastrado` ou `filial` ou `em_processo` ou `outra_assessoria` ou `nao_tem_interesse` ou `sem_cadastro` ou `nao_aprovado` ou `produtor`) ou texto (`vazio`) ou nulo · opcional.
- `pagina` no consulta · inteiro · mínimo `1` · máximo `100000` · padrão `1` · opcional.
- `por_pagina` no consulta · inteiro · mínimo `1` · máximo `200` · padrão `50` · opcional.

**Resposta.**
- `200` · `application/json` de [`PaginaBase`](#paginabase).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/base-corretores?pagina=1 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"itens": [], "total": 1, "contagem_situacao": {}}
```

### GET /base-corretores/seguradoras

Lista as seguradoras disponíveis para filtrar ou editar vínculos.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de lista de [`Seguradora`](#seguradora).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/base-corretores/seguradoras HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

[{"codigo": "exemplo", "nome": "Corretora Exemplo", "ordem": null}]
```

### GET /base-corretores/revisao

Lista os itens da fila de revisão.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `tipo` no consulta · texto · máx. caracteres `40` ou nulo · opcional.
- `pagina` no consulta · inteiro · mínimo `1` · máximo `100000` · padrão `1` · opcional.
- `por_pagina` no consulta · inteiro · mínimo `1` · máximo `200` · padrão `50` · opcional.

**Resposta.**
- `200` · `application/json` de [`FilaRevisao`](#filarevisao).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/base-corretores/revisao?pagina=1 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"abas": {}, "itens": [], "total": 1}
```

### POST /base-corretores/revisao/{fila_id}/decisao

Aplica uma decisão a um item da fila.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- `fila_id` no caminho · inteiro · obrigatório.
- Corpo `application/json` · [`DecisaoEntrada`](#decisaoentrada).

**Resposta.**
- `200` · `application/json` de [`DecisaoSaida`](#decisaosaida).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · Item já resolvido, conflito com o estado atual ou corretor anonimizado.
- `422` · Decisão ou dados da decisão inválidos.

**Efeitos.** Registra a decisão e aplica seus efeitos cadastrais.

**Exemplo fictício de requisição.**

```http
POST /api/base-corretores/revisao/1/decisao HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"acao": "aprovar"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"id": 1, "decisao": "exemplo", "pedidos_concluidos": 0, "pedidos_com_robo": 0}
```

### POST /base-corretores/revisao/{fila_id}/desfazer

Desfaz uma decisão ainda reversível da fila.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- `fila_id` no caminho · inteiro · obrigatório.

**Resposta.**
- `200` · `null`.

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · `decisao_final`, `alterado_depois` ou `corretor_anonimizado`.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Restaura o estado armazenado quando a decisão tem até 90 dias.

**Exemplo fictício de requisição.**

```http
POST /api/base-corretores/revisao/1/desfazer HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

null
```

### POST /base-corretores/revisao/pre-aprovados/aprovar

Aprova em lote os itens pré-aprovados da fila.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de [`LoteSaida`](#lotesaida).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.

**Efeitos.** Aplica as decisões e devolve o resultado do lote.

**Exemplo fictício de requisição.**

```http
POST /api/base-corretores/revisao/pre-aprovados/aprovar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"aplicados": 1, "erros": [], "pedidos_concluidos": 0, "pedidos_com_robo": 0}
```

### GET /base-corretores/inativacoes

Lista as solicitações de inativação de corretoras.

**Acesso.** `gestor`, `administrativo` ou `comercial`.

**Parâmetros e corpo.**
- `status` na consulta · texto (`pendente` ou `aprovada` ou `rejeitada`) · opcional · padrão `pendente`.

**Resposta.**
- `200` · `application/json` de lista de [`SolicitacaoInativacao`](#solicitacaoinativacao).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Parâmetros inválidos.

**Efeitos.** Não altera dados.

### POST /base-corretores/inativacoes/{solicitacao_id}/decisao

Aprova ou recusa uma solicitação de inativação. A decisão é final.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- `solicitacao_id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`InativacaoDecisao`](#inativacaodecisao).

**Resposta.**
- `204` · Sem corpo.

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Solicitação inexistente ou de outro tenant.
- `409` · Solicitação já decidida.
- `422` · Recusa sem motivo ou dados inválidos.

**Efeitos.** Grava autor, horário, motivo e etapa anterior. Aprovar muda a etapa da corretora para `inativo`, exceto se ela já estiver `encerrado` ou `perdido`.

**Exemplo fictício de requisição.**

```http
POST /api/base-corretores/inativacoes/00000000-0000-4000-8000-000000000001/decisao HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"decisao": "rejeitada", "motivo": "Voltou a operar"}
```

### GET /base-corretores/{corretor_id}

Abre a ficha com contatos e vínculos de uma corretora visível.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `corretor_id` no caminho · texto (uuid) · obrigatório.

**Resposta.**
- `200` · `application/json` de [`Ficha`](#ficha).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/base-corretores/11111111-1111-4111-8111-111111111111 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111", "situacoes": [], "contatos": [], "ultima_visita": null, "intervalo_visita_dias": null, "proxima_visita": null}
```

### POST /base-corretores/{corretor_id}/contatos

Adiciona um contato à ficha.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `corretor_id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`ContatoCriar`](#contatocriar).

**Resposta.**
- `201` · `application/json` de [`Contato`](#contato).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Cria o contato na corretora.

**Exemplo fictício de requisição.**

```http
POST /api/base-corretores/11111111-1111-4111-8111-111111111111/contatos HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 201
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111", "nome": null, "telefone": null, "email": null, "cargo": null, "principal": true}
```

### PATCH /base-corretores/{corretor_id}/contatos/{contato_id}

Edita um contato da ficha.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `corretor_id` no caminho · texto (uuid) · obrigatório.
- `contato_id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`ContatoEditar`](#contatoeditar).

**Resposta.**
- `200` · `application/json` de [`Contato`](#contato).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Atualiza o contato associado à corretora.

**Exemplo fictício de requisição.**

```http
PATCH /api/base-corretores/11111111-1111-4111-8111-111111111111/contatos/11111111-1111-4111-8111-111111111111 HTTP/1.1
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

{"id": "11111111-1111-4111-8111-111111111111", "nome": null, "telefone": null, "email": null, "cargo": null, "principal": true}
```

### PUT /base-corretores/{corretor_id}/vinculos/{seguradora}

Grava manualmente o vínculo com a seguradora indicada.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `corretor_id` no caminho · texto (uuid) · obrigatório.
- `seguradora` no caminho · texto · mín. caracteres `1` · máx. caracteres `40` · obrigatório.
- Corpo `application/json` · [`VinculoEditar`](#vinculoeditar).

**Resposta.**
- `200` · `application/json` de [`PedidosConcluidos`](#pedidosconcluidos).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Atualiza o vínculo, observando a carteira do comercial. `cadastrado` e `filial` concluem o pedido aberto do corretor naquela seguradora (spec 033); par com robô em andamento continua aberto.

**Exemplo fictício de requisição.**

```http
PUT /api/base-corretores/11111111-1111-4111-8111-111111111111/vinculos/excelsior HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"situacao": "cadastrado"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"pedidos_concluidos": 1, "pedidos_com_robo": 0}
```

## Campos dos modelos

Em respostas, “obrigatório” indica um campo definido como sempre presente no contrato. O tipo nulo indica que o campo pode vir com o valor `null`.

#### Contato

- `id` (texto (uuid); obrigatório).
- `nome` (texto ou nulo; obrigatório).
- `telefone` (texto ou nulo; obrigatório).
- `email` (texto ou nulo; obrigatório).
- `cargo` (texto ou nulo; obrigatório).
- `principal` (booleano; obrigatório).

#### ContatoCriar

- `nome` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `telefone` (texto · máx. caracteres `40` · formato `^\+?[0-9(). -]+$` ou nulo; opcional).
- `email` (texto · máx. caracteres `320` · formato `^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$` ou nulo; opcional).
- `cargo` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `principal` (booleano · padrão `false`; opcional).

#### ContatoEditar

- `nome` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `telefone` (texto · máx. caracteres `40` · formato `^\+?[0-9(). -]+$` ou nulo; opcional).
- `email` (texto · máx. caracteres `320` · formato `^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$` ou nulo; opcional).
- `cargo` (texto · mín. caracteres `1` · máx. caracteres `200` ou nulo; opcional).
- `principal` (booleano · padrão `false`; opcional).

#### DecisaoEntrada

- `acao` (texto (`aprovar` ou `trocar` ou `nova` ou `ignorar`); obrigatório).
- `corretor_id` (texto (uuid) ou nulo; opcional).
- `valor` (texto · máx. caracteres `30` ou nulo; opcional).

#### DecisaoSaida

- `id` (inteiro; obrigatório).
- `decisao` (texto; obrigatório).
- `pedidos_concluidos` (inteiro; obrigatório).
- `pedidos_com_robo` (inteiro; obrigatório).

#### PedidosConcluidos

- `pedidos_concluidos` (inteiro; obrigatório).
- `pedidos_com_robo` (inteiro; obrigatório): continuam abertos.

#### Ficha

- `id` (texto (uuid); obrigatório).
- `situacoes` (lista de [`SituacaoFicha`](#situacaoficha); obrigatório).
- `contatos` (lista de [`Contato`](#contato); obrigatório).
- `ultima_visita` (texto (date) ou nulo; obrigatório).
- `intervalo_visita_dias` (inteiro ou nulo; obrigatório).
- `proxima_visita` (texto (date) ou nulo; obrigatório).

#### FilaRevisao

- `abas` (objeto com valores de tipo inteiro; obrigatório).
- `itens` (lista de [`ItemRevisao`](#itemrevisao); obrigatório).
- `total` (inteiro; obrigatório).

#### InativacaoDecisao

- `decisao` (texto (`aprovada` ou `rejeitada`); obrigatório).
- `motivo` (texto · 1 a 500 caracteres ou nulo; obrigatório na recusa).

#### ItemRevisao

- `id` (inteiro; obrigatório).
- `tipo` (texto; obrigatório).
- `corretor_id` (texto (uuid) ou nulo; obrigatório).
- `corretor_nome` (texto ou nulo; obrigatório).
- `resumo` (texto; obrigatório).
- `candidato` ([`Candidato`](#candidato) ou nulo; obrigatório).
- `pre_aprovado` (booleano; obrigatório).

#### Candidato

- `corretor_id` (texto (uuid); obrigatório).
- `nome` (texto ou nulo; obrigatório).
- `score` (número ou nulo; obrigatório).

#### LoteSaida

- `aplicados` (inteiro; obrigatório).
- `erros` (lista de [`ErroLote`](#errolote); obrigatório).
- `pedidos_concluidos` (inteiro; obrigatório).
- `pedidos_com_robo` (inteiro; obrigatório).

#### ErroLote

- `id` (inteiro; obrigatório).
- `codigo` (texto; obrigatório).

#### PaginaBase

- `itens` (lista de [`CorretoraBase`](#corretorabase); obrigatório).
- `total` (inteiro; obrigatório).
- `contagem_situacao` (objeto com valores de tipo inteiro; obrigatório).

#### CorretoraBase

- `id` (texto (uuid); obrigatório).
- `razao_social` (texto; obrigatório).
- `nome_fantasia` (texto ou nulo; obrigatório).
- `documento` (texto ou nulo; obrigatório).
- `susep` (texto ou nulo; obrigatório).
- `cidade` (texto ou nulo; obrigatório).
- `uf` (texto ou nulo; obrigatório).
- `susep_alerta` (texto (`suspensa` ou `nao_encontrada`) ou nulo; obrigatório).
- `vinculos` (objeto com valores de tipo [`Vinculo`](#vinculo); obrigatório).

#### ReceitaEntrada

- `cnpj` (texto · máx. caracteres `30`; obrigatório).

#### ReceitaSaida

- `razao_social` (texto ou nulo; obrigatório).
- `nome_fantasia` (texto ou nulo; obrigatório).
- `municipio` (texto ou nulo; obrigatório).
- `bairro` (texto ou nulo; obrigatório).
- `uf` (texto ou nulo; obrigatório).
- `situacao` (texto ou nulo; obrigatório).

#### Seguradora

- `codigo` (texto; obrigatório).
- `nome` (texto; obrigatório).
- `ordem` (inteiro ou nulo; obrigatório).

#### SituacaoFicha

- `seguradora` (texto; obrigatório).
- `situacao` (texto (`cadastrado` ou `filial` ou `em_processo` ou `outra_assessoria` ou `nao_tem_interesse` ou `sem_cadastro` ou `nao_aprovado` ou `produtor`) ou nulo; obrigatório).
- `fonte` (texto ou nulo; obrigatório).

#### SolicitacaoInativacao

- `id` e `corretor_id` (texto (uuid); obrigatórios).
- `corretor_nome`, `etapa` e `motivo` (texto; obrigatórios).
- `seguradoras` (lista de texto; obrigatório).
- `data_pedido` (texto (date); obrigatório).
- `status` (texto (`pendente` ou `aprovada` ou `rejeitada`); obrigatório).
- `criado_por_nome`, `decidido_por_nome` e `motivo_decisao` (texto ou nulo; obrigatórios).
- `decidido_em` (texto (date-time) ou nulo; obrigatório).

#### Vinculo

- `estado` (texto (`confirmado` ou `nao_achado_portal` ou `so_planilha` ou `outra_assessoria` ou `sem_cadastro`); obrigatório).
- `fonte` (texto ou nulo; opcional).
- `texto_planilha` (texto ou nulo; opcional).
- `situacao` (texto (`cadastrado` ou `filial` ou `em_processo` ou `outra_assessoria` ou `nao_tem_interesse` ou `sem_cadastro` ou `nao_aprovado` ou `produtor`) ou nulo; opcional).

#### VinculoEditar

- `situacao` (texto (`cadastrado` ou `filial` ou `em_processo` ou `outra_assessoria` ou `nao_tem_interesse` ou `sem_cadastro` ou `nao_aprovado` ou `produtor`) ou nulo; obrigatório).

## Regras de negócio

O comercial opera nos registros da própria carteira quando a operação exige vínculo de carteira. As decisões da fila exigem gestor, e o desfazimento depende do estado salvo e da ausência de alterações posteriores.

Specs do módulo.

- [011 · Base corretores](../specs/011-base-corretores.md)
- [011b · Fila revisao lgpd](../specs/011b-fila-revisao-lgpd.md)
