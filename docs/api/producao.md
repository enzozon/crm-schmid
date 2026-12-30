# Produção
> resumo: Importação, coleta, comparação de fontes e indicadores da produção Bradesco.

### POST /producao/importacoes

Envia um arquivo de produção para conferência.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- Corpo `multipart/form-data` · [`Body_carregar_producao_importacoes_post`](#body_carregar_producao_importacoes_post).
- A importação aceita até 20 MiB por arquivo. Quando fornecida, a referência deve cair no primeiro dia do mês.

**Resposta.**
- `201` · `application/json` de [`PreviaImportacao`](#previaimportacao).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `413` · Arquivo maior que 20 MiB.
- `415` · Formato de arquivo não aceito.
- `422` · Campo ou combinação de valores fora das regras.
- `500` · Falha ao processar a operação.

**Efeitos.** Grava o lote em prévia, antes da publicação.

**Exemplo fictício de requisição.**

```http
POST /api/producao/importacoes HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: multipart/form-data; boundary=exemplo

--exemplo
Content-Disposition: form-data; name="arquivo"; filename="producao-ficticia.xlsx"
Content-Type: application/octet-stream

<bytes da planilha fictícia>
--exemplo--
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 201
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111", "fonte": "mapa_pdf", "referencia": null, "arquivo_nome": "exemplo", "arquivo_bytes": 1, "contagens": {"corretoras": 1, "linhas": 1, "parcelas": 1}, "soma": 1, "total_confere": "nao_aplicavel", "estrutura_completa": true, "substitui": null, "expira_em": "2026-12-01T12:00:00-03:00", "nao_vinculados": [], "duplicatas": 1, "avisos": []}
```

### POST /producao/regioes/mapa

Registra uma abertura do Google Maps e diz se a tela pode abri-lo (spec 049).

**Acesso.** `gestor`, `administrativo` e `comercial`.

**Parâmetros e corpo.** Nenhum.

**Resposta.**
- `200` · `application/json` com `pode_abrir`, `motivo` e `chave`. `Cache-Control: no-store`.
- `motivo` é `limite` (300 aberturas no dia), `sem_chave`, `indisponivel` (contador sem resposta) ou nulo.
- `chave` só vem preenchida quando `pode_abrir` é verdadeiro.

**Erros.**
- `401` · Sessão ausente ou expirada.
- `403` · Papel sem acesso à produção.

**Efeitos.** Soma 1 ao contador do dia quando pode abrir. O dia acompanha a cota do Google, que reinicia à meia-noite do Pacífico.

**Exemplo fictício de resposta.**

```json
{"pode_abrir": false, "motivo": "limite", "chave": null}
```

### GET /producao/importacoes

Lista o histórico de lotes de produção enviados.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `fonte` no consulta · texto (`mapa_pdf` ou `bi_xlsx` ou `premio_aceito_xls` ou `api_bradesco`) ou nulo · opcional.
- `pagina` no consulta · inteiro · mínimo `1` · máximo `100000` · padrão `1` · opcional.
- A importação aceita até 20 MiB por arquivo. Quando fornecida, a referência deve cair no primeiro dia do mês.

**Resposta.**
- `200` · `application/json` de [`ListaImportacoes`](#listaimportacoes).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.
- `500` · Falha ao processar a operação.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/producao/importacoes?pagina=1 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"itens": [], "total": 0, "pagina": 1, "por_pagina": 50}
```

### POST /producao/importacoes/{id}/confirmar

Publica um lote previamente conferido.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`ConfirmarImportacaoRequest`](#confirmarimportacaorequest).

**Resposta.**
- `200` · `application/json` de [`ImportacaoItem`](#importacaoitem).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.
- `500` · Falha ao processar a operação.

**Efeitos.** Grava a publicação e aplica os vínculos informados no lote.

**Exemplo fictício de requisição.**

```http
POST /api/producao/importacoes/11111111-1111-4111-8111-111111111111/confirmar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"substitui_esperado": "11111111-1111-4111-8111-111111111111", "vinculos": [{"linha_origem": 1, "corretor_id": "11111111-1111-4111-8111-111111111111"}]}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111", "fonte": "mapa_pdf", "referencia": null, "situacao": "previa", "arquivo_nome": null, "arquivo_bytes": null, "importado_por_nome": null, "importado_em": "2026-12-01T12:00:00-03:00", "confirmado_em": null, "forcar_motivo": null, "resumo": {}}
```

### DELETE /producao/importacoes/{id}

Descarta um lote ainda em prévia.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.

**Resposta.**
- `204` · sem corpo.

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.
- `500` · Falha ao processar a operação.

**Efeitos.** Exclui a prévia descartável.

**Exemplo fictício de requisição.**

```http
DELETE /api/producao/importacoes/11111111-1111-4111-8111-111111111111 HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 204
```

### GET /producao/vinculos

Lista o vínculo entre registros de origem e corretoras do CRM.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de lista de [`VinculoProducao`](#vinculoproducao).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/producao/vinculos HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

[{"chave_origem": "exemplo", "corretor_id": "11111111-1111-4111-8111-111111111111", "corretor_nome": "exemplo", "criado_em": "2026-12-01T12:00:00-03:00"}]
```

### PUT /producao/vinculos

Altera a associação entre um documento de origem e uma corretora.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- Corpo `application/json` · [`SalvarVinculoRequest`](#salvarvinculorequest).

**Resposta.**
- `200` · `application/json` de [`SalvarVinculoResponse`](#salvarvinculoresponse).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Grava o vínculo e devolve o resultado do reprocessamento.

**Exemplo fictício de requisição.**

```http
PUT /api/producao/vinculos HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"chave_origem": "exemplo", "corretor_id": "11111111-1111-4111-8111-111111111111", "importacoes": ["11111111-1111-4111-8111-111111111111"]}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"vinculo": {"chave_origem": "exemplo", "corretor_id": "11111111-1111-4111-8111-111111111111", "corretor_nome": "exemplo", "criado_em": "2026-12-01T12:00:00-03:00"}, "linhas_alteradas": 1}
```

### POST /producao/vinculos/reprocessar

Reprocessa as linhas de produção referentes a um documento.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- Corpo `application/json` · [`DocumentoRequest`](#documentorequest).

**Resposta.**
- `200` · `application/json` de [`ReprocessarResponse`](#reprocessarresponse).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Tenta associar novamente as linhas ao cadastro.

**Exemplo fictício de requisição.**

```http
POST /api/producao/vinculos/reprocessar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"documento": "12345678000195"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"linhas_alteradas": 1}
```

### GET /producao/nao-vinculados

Identifica os registros de produção sem corretora vinculada.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `referencia` no consulta · texto (date) ou nulo · opcional.
- `competencia_pa` no consulta · texto (date) ou nulo · opcional.

**Resposta.**
- `200` · `application/json` de lista de [`NaoVinculadoItem`](#naovinculadoitem).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/producao/nao-vinculados HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

[{"chave_origem": "exemplo", "linha_origem": 1, "nome_origem": "exemplo", "documento": null, "realizado_ano": null, "premio_pa": null}]
```

### GET /producao/ramos-internos

Lista o catálogo interno de ramos e seus produtos.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de lista de [`RamoInternoItem`](#ramointernoitem).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/producao/ramos-internos HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

[{"codigo": 1, "produto": "auto"}]
```

### PUT /producao/ramos-internos

Define o catálogo interno de ramos.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- Corpo `application/json` · lista de [`RamoInternoItem`](#ramointernoitem).

**Resposta.**
- `200` · `application/json` de lista de [`RamoInternoItem`](#ramointernoitem).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Substitui a lista de ramos do catálogo.

**Exemplo fictício de requisição.**

```http
PUT /api/producao/ramos-internos HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

[{"codigo": 1, "produto": "auto"}]
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

[{"codigo": 1, "produto": "auto"}]
```

### POST /producao/coletas

Pede uma coleta de produção ao robô Bradesco.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `201` · `application/json` de [`ColetaBradesco`](#coletabradesco).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `409` · Já existe coleta pendente ou em execução. O corpo contém essa coleta. Corpo de tipo [`ColetaBradesco`](#coletabradesco).

**Efeitos.** Cria uma execução na fila quando não há outra ativa.

**Exemplo fictício de requisição.**

```http
POST /api/producao/coletas HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 201
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111", "situacao": "pendente", "pedido_por_nome": null, "criado_em": null, "iniciado_em": null, "concluido_em": null, "resumo": null}
```

### GET /producao/coletas/ultima

Mostra a última execução da coleta Bradesco.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de [`ColetaBradesco`](#coletabradesco) ou nulo.

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/producao/coletas/ultima HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

null
```

### GET /producao/bradesco/fontes

Compara a produção mensal do Bradesco entre a Consulta Expressa, o Mapa e o Prêmio Aceito, com totais por fonte e diferenças por corretora.

**Acesso.** Apenas `gestor`, no tenant da sessão.

**Parâmetros e corpo.**
- Consulta `mes` (texto no formato `AAAA-MM-01`, opcional). Aceita o mês atual e meses anteriores. Quando omitido, usa o mês anterior no fuso de São Paulo.
- A rota dispensa corpo.

**Resposta.**
- `200` · `application/json` de [`FontesBradesco`](#fontesbradesco), inclusive para um mês sem dados em nenhuma fonte.

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · A sessão não tem o papel `gestor`.
- `422` · `mes` está fora do formato, identifica uma data inválida ou é futuro.

**Efeitos.** Operação de consulta. Calcula a comparação a cada requisição.

A Consulta usa a leitura vigente do mês. `meses` reúne os meses com pelo menos uma fonte, do mais recente ao mais antigo. O Mapa usa o corte mais recente do mês entre Mapa PDF e BI XLSX. Os valores monetários são decimais serializados como texto no JSON.

A diferença é o valor da fonte menos o valor da Consulta. As comparações exigem uma leitura inteira da Consulta até o fim do mês e um corte da fonte na mesma data. Para o Prêmio Aceito, a competência disponível equivale a um corte no fim do mês. Os motivos gerais, por ordem de avaliação, são `sem_consulta` quando não houve leitura, `sem_fonte` quando falta o corte ou a competência e `periodo_diferente` quando a leitura é parcial ou as datas não cobrem o mesmo mês até o fim. Se o período for comparável, o motivo geral é `null`. A diferença por corretora é `null` quando a comparação não é possível, quando a corretora está fora ou quando falta o valor de um dos lados.

A API ordena `corretoras` por `|Mapa − Consulta|` do maior ao menor, usando zero para valores ausentes apenas para calcular a ordem. Em mês sem leitura da Consulta, usa o valor do Mapa em ordem decrescente. As corretoras com `fora: true` ficam no fim. Empates em cada grupo são ordenados pelo nome sem distinção entre maiúsculas e minúsculas.

**Exemplo fictício de requisição.**

```http
GET /api/producao/bradesco/fontes?mes=2025-01-01 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{
  "mes": "2025-01-01",
  "meses": [{"mes": "2025-01-01", "consulta": "sem_leitura"}],
  "consulta": {
    "situacao": "sem_leitura", "lida_em": null, "lida_de": null, "lida_ate": null,
    "total": null, "soma_crua": null, "frota": null, "endosso": null,
    "corretoras_fora": null, "frotas_sem_item_0": null
  },
  "mapa": {"origem": "mapa_pdf", "corte": "2025-01-31", "total": "125.00"},
  "premio_aceito": {"competencia": null, "total": null},
  "sem_diferenca_mapa": "sem_consulta",
  "sem_diferenca_premio_aceito": "sem_consulta",
  "corretoras": [{
    "nome": "Corretora Exemplo", "fora": false, "consulta": null, "mapa": "125.00",
    "premio_aceito": null, "dif_mapa": null, "dif_premio_aceito": null
  }]
}
```

### GET /producao/referencias

Mostra as referências e competências disponíveis para consulta.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de [`ReferenciasProducao`](#referenciasproducao).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/producao/referencias HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"mapa": [], "bi": [], "premio": [], "atual": null}
```

### GET /producao/visao-geral

Mostra os totais e indicadores consolidados de produção.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `referencia` no consulta · texto (date) ou nulo · opcional.
- `competencia_pa` no consulta · texto (date) ou nulo · opcional.
- `periodo` no consulta · texto (`mes` ou `ano`) · padrão `"mes"` · opcional.
- `produto` no consulta · texto (`auto` ou `residencial` ou `demais_re`) ou nulo · opcional.
- `busca` no consulta · texto · máx. caracteres `200` ou nulo · opcional.

**Resposta.**
- `200` · `application/json` de [`VisaoGeralProducao`](#visaogeralproducao).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/producao/visao-geral HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"referencia": null, "atualizado_ate": null, "periodo": "mes", "competencia_pa": null, "escopo": "grupo", "tem_pel": true, "tem_pa": true, "kpis": {"realizado": null, "objetivo": null, "pct_real_obj": null, "itens": null, "ticket_medio": null, "corretoras_ativas": 1, "corretoras_total": 1, "corretoras_negativas": 1, "premio_aceito": null, "premio_aceito_variacao_pct": null, "premio_aceito_anterior_competencia": null, "total_competencias_pa": 1, "total_parcelas_pa": 1}, "ranking": [], "mix": [], "pareto": {"n80": 1, "total_positivas": 1, "pontos": []}, "heatmap": [], "treemap": [], "insights": [], "alertas": []}
```

### GET /producao/evolucao

Mostra a evolução da produção ao longo das referências.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `produto` no consulta · texto (`auto` ou `residencial` ou `demais_re`) ou nulo · opcional.
- `corretor_id` no consulta · texto (uuid) ou nulo · opcional.

**Resposta.**
- `200` · `application/json` de [`EvolucaoProducao`](#evolucaoproducao).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/producao/evolucao HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"serie": []}
```

### GET /producao/corretoras

Lista a produção por corretora com filtros.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `referencia` no consulta · texto (date) ou nulo · opcional.
- `competencia_pa` no consulta · texto (date) ou nulo · opcional.
- `periodo` no consulta · texto (`mes` ou `ano`) · padrão `"mes"` · opcional.
- `produto` no consulta · texto (`auto` ou `residencial` ou `demais_re`) ou nulo · opcional.
- `busca` no consulta · texto · máx. caracteres `200` ou nulo · opcional.
- `ordem` no consulta · texto · máx. caracteres `40` · padrão `"total:desc"` · opcional.

**Resposta.**
- `200` · `application/json` de [`ListaCorretorasProducao`](#listacorretorasproducao).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/producao/corretoras HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"itens": [], "total": 1, "referencia": null, "periodo": "mes", "competencia_pa": null, "tem_pel": true, "tem_pa": true, "usa_pct_grupo_bi": true}
```

### GET /producao/corretoras.csv

Exporta a produção por corretora em CSV.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `referencia` no consulta · texto (date) ou nulo · opcional.
- `competencia_pa` no consulta · texto (date) ou nulo · opcional.
- `periodo` no consulta · texto (`mes` ou `ano`) · padrão `"mes"` · opcional.
- `produto` no consulta · texto (`auto` ou `residencial` ou `demais_re`) ou nulo · opcional.
- `busca` no consulta · texto · máx. caracteres `200` ou nulo · opcional.
- `ordem` no consulta · texto · máx. caracteres `40` · padrão `"total:desc"` · opcional.

**Resposta.**
- `200` · `text/csv` de texto.

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/producao/corretoras.csv HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: text/csv

Período;2026-12;Competência PA;2026-12-01
```

### GET /producao/corretoras/{corretor_id}

Abre os indicadores de produção de uma corretora.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `corretor_id` no caminho · texto (uuid) · obrigatório.
- `referencia` no consulta · texto (date) ou nulo · opcional.
- `periodo` no consulta · texto (`mes` ou `ano`) · padrão `"mes"` · opcional.
- `competencia_pa` no consulta · texto (date) ou nulo · opcional.

**Resposta.**
- `200` · `application/json` de [`FichaCorretoraProducao`](#fichacorretoraproducao).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/producao/corretoras/11111111-1111-4111-8111-111111111111 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"corretor_id": "11111111-1111-4111-8111-111111111111", "nome": "Corretora Exemplo", "documento": null, "posicao_ranking": null, "total_ranking": null, "referencia": null, "fonte_pel": null, "tem_pel": true, "tem_pa": true, "kpis": {"realizado_mes": null, "realizado_ano": null, "itens_mes": null, "itens_ano": null, "pct_real_obj_mes": null, "pct_real_obj_ano": null, "premio_aceito_atual": null, "competencia_pa_atual": null, "premio_aceito_acumulado": null, "total_competencias_pa": 1}, "por_produto": []}
```

### POST /producao/corretoras/{corretor_id}/parcelas/consulta

Consulta parcelas de uma corretora para a competência indicada.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `corretor_id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`ConsultaParcelasRequest`](#consultaparcelasrequest).

**Resposta.**
- `200` · `application/json` de [`ConsultaParcelasResponse`](#consultaparcelasresponse).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
POST /api/producao/corretoras/11111111-1111-4111-8111-111111111111/parcelas/consulta HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"competencia": "2026-12-01"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"itens": [], "total": 0, "pagina": 1, "por_pagina": 50, "resumo": {"parcelas": 1, "apolices": 1, "premio_total": 1}}
```

### GET /producao/comparativo

Compara a produção entre períodos.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `referencia` no consulta · texto (date) ou nulo · opcional.
- `produto` no consulta · texto (`auto` ou `residencial` ou `demais_re`) ou nulo · opcional.
- `busca` no consulta · texto · máx. caracteres `200` ou nulo · opcional.
- `modo` no consulta · texto (`proporcional` ou `ano_cheio`) · padrão `"proporcional"` · opcional.

**Resposta.**
- `200` · `application/json` de [`ComparativoProducao`](#comparativoproducao).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/producao/comparativo HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"referencia": "2026-12-01", "ano_anterior": 1, "ano_atual": 1, "modo": "proporcional", "permite_ano_cheio": true, "usa_crescimento_oficial": true, "base_fonte": null, "base_referencia": null, "fator_estimativa": null, "nota_metodo": "exemplo", "escopo": "grupo", "contagens": {"cresceu": 1, "caiu": 1, "nova": 1, "parou": 1, "indisponivel": 1}, "kpis": {"realizado_atual": 1, "realizado_atual_fonte": "grupo", "realizado_base": null, "variacao_pct": null, "variacao_fonte": null, "variacao_estimada": true, "comparaveis_atual": 1, "comparaveis_base": null, "comparaveis_variacao_pct": null, "comparaveis_qtd": 1, "realizado_ano_anterior_cheio": null, "pct_atingido_ano_anterior": null, "realizado_mes_atual": null, "variacao_mes_pct": null, "itens_atual": null, "itens_base": null, "variacao_itens_pct": null, "pct_real_obj_atual": null, "pct_real_obj_mes": null, "pct_real_obj_anterior": null}, "por_produto": [], "altas_quedas": [], "linhas": []}
```

### GET /producao/comparativo.csv

Exporta o comparativo em CSV.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `referencia` no consulta · texto (date) ou nulo · opcional.
- `produto` no consulta · texto (`auto` ou `residencial` ou `demais_re`) ou nulo · opcional.
- `busca` no consulta · texto · máx. caracteres `200` ou nulo · opcional.
- `modo` no consulta · texto (`proporcional` ou `ano_cheio`) · padrão `"proporcional"` · opcional.

**Resposta.**
- `200` · `text/csv` de texto.

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `409` · O estado atual do recurso impede a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/producao/comparativo.csv HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: text/csv

Referência;2026-12-01;Modo;acumulado
```

## Campos dos modelos

Em respostas, “obrigatório” indica um campo definido como sempre presente no contrato. O tipo nulo indica que o campo pode vir com o valor `null`.

#### Body_carregar_producao_importacoes_post

- `arquivo` (texto (arquivo binário); obrigatório).
- `referencia` (texto (date) ou nulo; opcional).

#### ColetaBradesco

- `id` (texto (uuid); obrigatório).
- `situacao` (texto (`pendente` ou `rodando` ou `concluida` ou `parcial` ou `precisa_login` ou `manutencao` ou `erro`); obrigatório).
- `pedido_por_nome` (texto ou nulo; obrigatório).
- `criado_em` (texto (date-time) ou nulo; obrigatório).
- `iniciado_em` (texto (date-time) ou nulo; obrigatório).
- `concluido_em` (texto (date-time) ou nulo; obrigatório).
- `resumo` (objeto com valores de tipo [`ResumoFonteColeta`](#resumofontecoleta) ou lista de [`ResumoFonteColeta`](#resumofontecoleta) ou nulo; obrigatório).

#### ComparativoProducao

- `referencia` (texto (date); obrigatório).
- `ano_anterior` (inteiro; obrigatório).
- `ano_atual` (inteiro; obrigatório).
- `modo` (texto (`proporcional` ou `ano_cheio`); obrigatório).
- `permite_ano_cheio` (booleano; obrigatório).
- `usa_crescimento_oficial` (booleano; obrigatório).
- `base_fonte` (texto (`crescimento_oficial` ou `corte_equivalente` ou `estimativa` ou `ultima_oficial` ou `ano_cheio`) ou nulo; obrigatório).
- `base_referencia` (texto (date) ou nulo; obrigatório).
- `fator_estimativa` (número ou nulo; obrigatório).
- `nota_metodo` (texto; obrigatório).
- `escopo` (texto (`grupo` ou `carteira`); obrigatório).
- `contagens` ([`ComparativoProducaoContagens`](#comparativoproducaocontagens); obrigatório).
- `kpis` ([`ComparativoKpis`](#comparativokpis); obrigatório).
- `por_produto` (lista de [`ComparativoProdutoItem`](#comparativoprodutoitem); obrigatório).
- `altas_quedas` (lista de [`ComparativoVariacaoItem`](#comparativovariacaoitem); obrigatório).
- `linhas` (lista de [`LinhaComparativo`](#linhacomparativo); obrigatório).

#### ComparativoKpis

- `realizado_atual` (número; obrigatório).
- `realizado_atual_fonte` (texto (`grupo` ou `corretoras`); obrigatório).
- `realizado_base` (número ou nulo; obrigatório).
- `variacao_pct` (número ou nulo; obrigatório).
- `variacao_fonte` (texto (`grupo` ou `comparaveis`) ou nulo; obrigatório).
- `variacao_estimada` (booleano; obrigatório).
- `comparaveis_atual` (número; obrigatório).
- `comparaveis_base` (número ou nulo; obrigatório).
- `comparaveis_variacao_pct` (número ou nulo; obrigatório).
- `comparaveis_qtd` (inteiro; obrigatório).
- `realizado_ano_anterior_cheio` (número ou nulo; obrigatório).
- `pct_atingido_ano_anterior` (número ou nulo; obrigatório).
- `realizado_mes_atual` (número ou nulo; obrigatório).
- `variacao_mes_pct` (número ou nulo; obrigatório).
- `itens_atual` (inteiro ou nulo; obrigatório).
- `itens_base` (inteiro ou nulo; obrigatório).
- `variacao_itens_pct` (número ou nulo; obrigatório).
- `pct_real_obj_atual` (número ou nulo; obrigatório).
- `pct_real_obj_mes` (número ou nulo; obrigatório).
- `pct_real_obj_anterior` (número ou nulo; obrigatório).

#### ComparativoProducaoContagens

- `cresceu` (inteiro; obrigatório).
- `caiu` (inteiro; obrigatório).
- `nova` (inteiro; obrigatório).
- `parou` (inteiro; obrigatório).
- `indisponivel` (inteiro; obrigatório).

#### ComparativoProdutoItem

- `produto` (texto (`auto` ou `residencial` ou `demais_re`); obrigatório).
- `valor_base` (número ou nulo; obrigatório).
- `valor_atual` (número; obrigatório).
- `variacao_pct` (número ou nulo; obrigatório).
- `fonte` (texto (`grupo` ou `comparaveis`) · padrão `"comparaveis"`; opcional).

#### ComparativoVariacaoItem

- `corretor_id` (texto (uuid) ou nulo; obrigatório).
- `nome` (texto; obrigatório).
- `valor_base` (número ou nulo; obrigatório).
- `valor_atual` (número; obrigatório).
- `diferenca` (número; obrigatório).
- `variacao_pct` (número ou nulo; obrigatório).
- `base_estimada` (booleano; obrigatório).

#### ConfirmarImportacaoRequest

- `referencia` (texto (date) ou nulo; opcional).
- `substitui_esperado` (texto (uuid) ou nulo; obrigatório).
- `vinculos` (lista de [`VinculoOcorrencia`](#vinculoocorrencia); obrigatório).
- `forcar_motivo` (texto · máx. caracteres `1000` ou nulo; opcional).

#### ConsultaParcelasRequest

- `competencia` (texto (date); obrigatório).
- `busca` (texto · máx. caracteres `200` ou nulo; opcional).
- `pagina` (inteiro · mínimo `1.0` · máximo `100000.0` · padrão `1`; opcional).

#### ConsultaParcelasResponse

- `itens` (lista de [`ParcelaAceita`](#parcelaaceita); obrigatório).
- `total` (inteiro; obrigatório).
- `pagina` (inteiro; obrigatório).
- `por_pagina` (inteiro; obrigatório).
- `resumo` ([`ConsultaParcelasResponseResumo`](#consultaparcelasresponseresumo); obrigatório).

#### ConsultaParcelasResponseResumo

- `parcelas` (inteiro; obrigatório).
- `apolices` (inteiro; obrigatório).
- `premio_total` (número; obrigatório).

#### DocumentoRequest

- `documento` (texto · formato `^(?:[0-9]{11}|[0-9]{14})$`; obrigatório).

#### EvolucaoProducao

- `serie` (lista de [`EvolucaoPonto`](#evolucaoponto); obrigatório).

#### EvolucaoPonto

- `competencia` (texto (date); obrigatório).
- `auto` (número; obrigatório).
- `re` (número; obrigatório).

#### FichaCorretoraProducao

- `corretor_id` (texto (uuid); obrigatório).
- `nome` (texto; obrigatório).
- `documento` (texto ou nulo; obrigatório).
- `posicao_ranking` (inteiro ou nulo; obrigatório).
- `total_ranking` (inteiro ou nulo; obrigatório).
- `referencia` (texto (date) ou nulo; obrigatório).
- `fonte_pel` (texto (`mapa_pdf` ou `bi_xlsx` ou `premio_aceito_xls` ou `api_bradesco`) ou nulo; obrigatório).
- `tem_pel` (booleano; obrigatório).
- `tem_pa` (booleano; obrigatório).
- `kpis` ([`FichaCorretoraKpis`](#fichacorretorakpis); obrigatório).
- `por_produto` (lista de [`FichaProdutoLinha`](#fichaprodutolinha); obrigatório).

#### FichaCorretoraKpis

- `realizado_mes` (número ou nulo; obrigatório).
- `realizado_ano` (número ou nulo; obrigatório).
- `itens_mes` (inteiro ou nulo; obrigatório).
- `itens_ano` (inteiro ou nulo; obrigatório).
- `pct_real_obj_mes` (número ou nulo; obrigatório).
- `pct_real_obj_ano` (número ou nulo; obrigatório).
- `premio_aceito_atual` (número ou nulo; obrigatório).
- `competencia_pa_atual` (texto (date) ou nulo; obrigatório).
- `premio_aceito_acumulado` (número ou nulo; obrigatório).
- `total_competencias_pa` (inteiro; obrigatório).

#### FichaProdutoLinha

- `fonte_mes` (texto (`mapa_pdf` ou `bi_xlsx` ou `premio_aceito_xls` ou `api_bradesco`) ou nulo; obrigatório).
- `fonte_ano` (texto (`mapa_pdf` ou `bi_xlsx` ou `premio_aceito_xls` ou `api_bradesco`) ou nulo; obrigatório).
- `produto` (texto (`auto` ou `residencial` ou `demais_re`); obrigatório).
- `mes` (número ou nulo; obrigatório).
- `ano` (número ou nulo; obrigatório).
- `fonte` (texto (`mapa_pdf` ou `bi_xlsx` ou `premio_aceito_xls` ou `api_bradesco`) ou nulo; obrigatório).

#### FontesBradesco

- `mes` (texto (date); obrigatório).
- `meses` (lista de [`MesFontesBradesco`](#mesfontesbradesco); obrigatório).
- `consulta` ([`ConsultaFonteBradesco`](#consultafontebradesco); obrigatório).
- `mapa` ([`MapaFonteBradesco`](#mapafontebradesco); obrigatório).
- `premio_aceito` ([`PremioAceitoFonteBradesco`](#premioaceitofontebradesco); obrigatório).
- `sem_diferenca_mapa` (texto (`sem_consulta` ou `sem_fonte` ou `periodo_diferente`) ou nulo; obrigatório).
- `sem_diferenca_premio_aceito` (texto (`sem_consulta` ou `sem_fonte` ou `periodo_diferente`) ou nulo; obrigatório).
- `corretoras` (lista de [`CorretoraFontesBradesco`](#corretorafontesbradesco); obrigatório).

#### MesFontesBradesco

- `mes` (texto (date); obrigatório).
- `consulta` (texto (`inteiro` ou `parcial` ou `sem_leitura`); obrigatório).

#### ConsultaFonteBradesco

- `situacao` (texto (`inteiro` ou `parcial` ou `sem_leitura`); obrigatório).
- `lida_em` (texto (date-time) ou nulo; obrigatório).
- `lida_de` (texto (date) ou nulo; obrigatório).
- `lida_ate` (texto (date) ou nulo; obrigatório).
- `total` (texto (decimal) ou nulo; obrigatório).
- `soma_crua` (texto (decimal) ou nulo; obrigatório).
- `frota` (texto (decimal) ou nulo; obrigatório).
- `endosso` (texto (decimal) ou nulo; obrigatório).
- `corretoras_fora` (texto (decimal) ou nulo; obrigatório).
- `frotas_sem_item_0` (inteiro ou nulo; obrigatório).

#### MapaFonteBradesco

- `origem` (texto (`mapa_pdf` ou `bi_xlsx`) ou nulo; obrigatório).
- `corte` (texto (date) ou nulo; obrigatório).
- `total` (texto (decimal) ou nulo; obrigatório).

#### PremioAceitoFonteBradesco

- `competencia` (texto (date) ou nulo; obrigatório).
- `total` (texto (decimal) ou nulo; obrigatório).

#### CorretoraFontesBradesco

- `nome` (texto; obrigatório).
- `fora` (booleano; obrigatório).
- `consulta` (texto (decimal) ou nulo; obrigatório).
- `mapa` (texto (decimal) ou nulo; obrigatório).
- `premio_aceito` (texto (decimal) ou nulo; obrigatório).
- `dif_mapa` (texto (decimal) ou nulo; obrigatório).
- `dif_premio_aceito` (texto (decimal) ou nulo; obrigatório).

#### ImportacaoItem

- `id` (texto (uuid); obrigatório).
- `fonte` (texto (`mapa_pdf` ou `bi_xlsx` ou `premio_aceito_xls` ou `api_bradesco`); obrigatório).
- `referencia` (texto (date) ou nulo; obrigatório).
- `situacao` (texto (`previa` ou `ativo` ou `substituido` ou `descartado`); obrigatório).
- `arquivo_nome` (texto ou nulo; obrigatório).
- `arquivo_bytes` (inteiro ou nulo; obrigatório).
- `importado_por_nome` (texto ou nulo; obrigatório).
- `importado_em` (texto (date-time); obrigatório).
- `confirmado_em` (texto (date-time) ou nulo; obrigatório).
- `forcar_motivo` (texto ou nulo; obrigatório).
- `resumo` ([`ImportacaoResumo`](#importacaoresumo); obrigatório).

#### ImportacaoResumo

- `corretoras` (inteiro ou nulo; opcional).
- `linhas` (inteiro ou nulo; opcional).
- `parcelas` (inteiro ou nulo; opcional).
- `soma` (número ou nulo; opcional).
- `total_confere` (texto (`nao_aplicavel`) ou lista de [`TotalConfereItem`](#totalconfereitem) ou nulo; opcional).
- `avisos` (lista de texto ou nulo; opcional).
- `automatico` (booleano ou nulo; opcional).

#### LinhaComparativo

- `corretor_id` (texto (uuid) ou nulo; obrigatório).
- `chave_origem` (texto; obrigatório).
- `nome` (texto; obrigatório).
- `vinculado` (booleano; obrigatório).
- `valor_anterior_cheio` (número ou nulo; obrigatório).
- `valor_base` (número ou nulo; obrigatório).
- `valor_atual` (número; obrigatório).
- `diferenca` (número ou nulo; obrigatório).
- `variacao_pct` (número ou nulo; obrigatório).
- `itens_atual` (inteiro ou nulo; obrigatório).
- `base_estimada` (booleano; obrigatório).
- `base_indisponivel` (booleano; obrigatório).
- `status` (texto (`cresceu` ou `caiu` ou `nova` ou `parou` ou `indisponivel`) ou nulo; obrigatório).

#### ListaCorretorasProducao

- `itens` (lista de [`LinhaCorretora`](#linhacorretora); obrigatório).
- `total` (inteiro; obrigatório).
- `referencia` (texto (date) ou nulo; obrigatório).
- `periodo` (texto (`mes` ou `ano`); obrigatório).
- `competencia_pa` (texto (date) ou nulo; obrigatório).
- `tem_pel` (booleano; obrigatório).
- `tem_pa` (booleano; obrigatório).
- `usa_pct_grupo_bi` (booleano; obrigatório).

#### LinhaCorretora

- `corretor_id` (texto (uuid) ou nulo; obrigatório).
- `chave_origem` (texto; obrigatório).
- `nome` (texto; obrigatório).
- `documento_mascarado` (texto ou nulo; obrigatório).
- `vinculado` (booleano; obrigatório).
- `tem_pel` (booleano; obrigatório).
- `auto` (número ou nulo; obrigatório).
- `residencial` (número ou nulo; obrigatório).
- `demais_re` (número ou nulo; obrigatório).
- `total` (número ou nulo; obrigatório).
- `itens` (inteiro ou nulo; obrigatório).
- `pct_real_obj` (número ou nulo; obrigatório).
- `pct_obj_grupo_bi` (número ou nulo; obrigatório).
- `fonte_pel` (texto (`mapa_pdf` ou `bi_xlsx` ou `premio_aceito_xls` ou `api_bradesco`) ou nulo; obrigatório).
- `premio_aceito` (número ou nulo; obrigatório).
- `sparkline` (lista de número; obrigatório).
- `status` (texto (`normal` ou `negativa` ou `fora_pel` ou `nao_vinculada`); obrigatório).
- `fontes` (objeto com valores de tipo texto (`mapa_pdf` ou `bi_xlsx` ou `premio_aceito_xls` ou `api_bradesco`); obrigatório).

#### ListaImportacoes

- `itens` (lista de [`ImportacaoItem`](#importacaoitem); obrigatório).
- `total` (inteiro; obrigatório).
- `pagina` (inteiro; obrigatório).
- `por_pagina` (inteiro; obrigatório).

#### NaoVinculadoItem

- `chave_origem` (texto; obrigatório).
- `linha_origem` (inteiro; obrigatório).
- `nome_origem` (texto; obrigatório).
- `documento` (texto ou nulo; obrigatório).
- `realizado_ano` (número ou nulo; obrigatório).
- `premio_pa` (número ou nulo; obrigatório).

#### ParcelaAceita

- `id` (inteiro; obrigatório).
- `apolice` (texto ou nulo; obrigatório).
- `item` (texto ou nulo; obrigatório).
- `endosso` (texto ou nulo; obrigatório).
- `ramo` (texto ou nulo; obrigatório).
- `ramo_interno` (texto ou nulo; obrigatório).
- `parcela` (texto ou nulo; obrigatório).
- `segurado_nome` (texto ou nulo; obrigatório).
- `premio` (número; obrigatório).

#### PreviaImportacao

- `id` (texto (uuid); obrigatório).
- `fonte` (texto (`mapa_pdf` ou `bi_xlsx` ou `premio_aceito_xls` ou `api_bradesco`); obrigatório).
- `referencia` (texto (date) ou nulo; obrigatório).
- `arquivo_nome` (texto; obrigatório).
- `arquivo_bytes` (inteiro; obrigatório).
- `contagens` ([`PreviaImportacaoContagens`](#previaimportacaocontagens); obrigatório).
- `soma` (número; obrigatório).
- `total_confere` (texto (`nao_aplicavel`) ou lista de [`TotalConfereItem`](#totalconfereitem); obrigatório).
- `estrutura_completa` (booleano; obrigatório).
- `substitui` ([`SnapshotSubstituidoInfo`](#snapshotsubstituidoinfo) ou nulo; obrigatório).
- `expira_em` (texto (date-time); obrigatório).
- `nao_vinculados` (lista de [`NaoVinculadoPrevia`](#naovinculadoprevia); obrigatório).
- `duplicatas` (inteiro; obrigatório).
- `avisos` (lista de texto; obrigatório).

#### NaoVinculadoPrevia

- `linha_origem` (inteiro; obrigatório).
- `chave_origem` (texto; obrigatório).
- `nome_origem` (texto; obrigatório).
- `documento` (texto ou nulo; obrigatório).
- `motivo` (texto; obrigatório).
- `candidatos` (lista de [`CandidatoVinculo`](#candidatovinculo); obrigatório).

#### CandidatoVinculo

- `corretor_id` (texto (uuid); obrigatório).
- `nome` (texto; obrigatório).

#### PreviaImportacaoContagens

- `corretoras` (inteiro; obrigatório).
- `linhas` (inteiro; obrigatório).
- `parcelas` (inteiro; obrigatório).

#### RamoInternoItem

- `codigo` (inteiro; obrigatório).
- `produto` (texto (`auto` ou `residencial` ou `demais_re`) ou texto (`re_sem_classificacao`); obrigatório).

#### ReferenciasProducao

- `mapa` (lista de [`ReferenciaItem`](#referenciaitem); obrigatório).
- `bi` (lista de [`ReferenciaItem`](#referenciaitem); obrigatório).
- `premio` (lista de [`CompetenciaItem`](#competenciaitem); obrigatório).
- `atual` ([`ReferenciaItem`](#referenciaitem) ou nulo; obrigatório).

#### CompetenciaItem

- `competencia` (texto (date); obrigatório).
- `importado_em` (texto (date-time); obrigatório).

#### ReferenciaItem

- `referencia` (texto (date); obrigatório).
- `fonte` (texto (`mapa_pdf` ou `bi_xlsx` ou `premio_aceito_xls` ou `api_bradesco`); obrigatório).
- `importado_em` (texto (date-time); obrigatório).

#### ReprocessarResponse

- `linhas_alteradas` (inteiro; obrigatório).

#### ResumoFonteColeta

- `fonte` (texto (`mapa_pdf` ou `bi_xlsx` ou `premio_aceito_xls` ou `api_bradesco`) ou nulo; opcional).
- `referencia` (texto (date) ou nulo; opcional).
- `situacao` (texto (`publicada` ou `previa` ou `sem_novidade` ou `erro`); obrigatório).
- `corretoras` (inteiro · mínimo `0.0` ou nulo; opcional).
- `linhas` (inteiro · mínimo `0.0` ou nulo; opcional).
- `parcelas` (inteiro · mínimo `0.0` ou nulo; opcional).
- `pendencias` (inteiro · mínimo `0.0` ou nulo; opcional).

#### SalvarVinculoRequest

- `chave_origem` (texto; obrigatório).
- `corretor_id` (texto (uuid); obrigatório).
- `importacoes` (lista de texto (uuid); obrigatório).
- `confirmar_linhas` (inteiro ou nulo; opcional).

#### SalvarVinculoResponse

- `vinculo` ([`VinculoProducao`](#vinculoproducao); obrigatório).
- `linhas_alteradas` (inteiro; obrigatório).

#### SnapshotSubstituidoInfo

- `id` (texto (uuid); obrigatório).
- `referencia` (texto (date); obrigatório).
- `importado_em` (texto (date-time); obrigatório).
- `arquivo_nome` (texto ou nulo; obrigatório).

#### TotalConfereItem

- `periodo` (texto (`mes` ou `ano`); obrigatório).
- `produto` (texto (`auto` ou `residencial` ou `demais_re`) ou texto (`total`); obrigatório).
- `soma_corretores` (número; obrigatório).
- `total_grupo` (número; obrigatório).
- `confere` (booleano; obrigatório).

#### VinculoOcorrencia

- `linha_origem` (inteiro · mínimo `1.0`; obrigatório).
- `corretor_id` (texto (uuid); obrigatório).

#### VinculoProducao

- `chave_origem` (texto; obrigatório).
- `corretor_id` (texto (uuid); obrigatório).
- `corretor_nome` (texto; obrigatório).
- `criado_em` (texto (date-time); obrigatório).

#### VisaoGeralProducao

- `referencia` (texto (date) ou nulo; obrigatório).
- `atualizado_ate` (texto (date) ou nulo; obrigatório).
- `periodo` (texto (`mes` ou `ano`); obrigatório).
- `competencia_pa` (texto (date) ou nulo; obrigatório).
- `escopo` (texto (`grupo` ou `carteira`); obrigatório).
- `tem_pel` (booleano; obrigatório).
- `tem_pa` (booleano; obrigatório).
- `kpis` ([`VisaoGeralKpis`](#visaogeralkpis); obrigatório).
- `ranking` (lista de [`RankingCorretoraItem`](#rankingcorretoraitem); obrigatório).
- `mix` (lista de [`MixProdutoItem`](#mixprodutoitem); obrigatório).
- `pareto` ([`ParetoDados`](#paretodados); obrigatório).
- `heatmap` (lista de [`HeatmapLinha`](#heatmaplinha); obrigatório).
- `treemap` (lista de [`TreemapProdutoGrupo`](#treemapprodutogrupo); obrigatório).
- `insights` (lista de [`InsightProducao`](#insightproducao); obrigatório).
- `alertas` (lista de [`AlertaProducao`](#alertaproducao); obrigatório).

#### AlertaProducao

- `corretor_id` (texto (uuid) ou nulo; obrigatório).
- `chave_origem` (texto; obrigatório).
- `nome` (texto; obrigatório).
- `tipo` (texto (`producao_negativa` ou `queda_premio_aceito`); obrigatório).
- `valor` (número; obrigatório).
- `detalhe` (texto; obrigatório).
- `severidade` (texto (`bad` ou `warn`); obrigatório).

#### HeatmapLinha

- `corretor_id` (texto (uuid) ou nulo; obrigatório).
- `nome` (texto; obrigatório).
- `auto` (número ou nulo; obrigatório).
- `residencial` (número ou nulo; obrigatório).
- `demais_re` (número ou nulo; obrigatório).

#### InsightProducao

- `codigo` (texto; obrigatório).
- `icone` (texto; obrigatório).
- `texto` (texto; obrigatório).

#### MixProdutoItem

- `produto` (texto (`auto` ou `residencial` ou `demais_re`); obrigatório).
- `valor` (número; obrigatório).
- `pct` (número; obrigatório).
- `fonte` (texto (`mapa_pdf` ou `bi_xlsx` ou `premio_aceito_xls` ou `api_bradesco`) ou nulo; obrigatório).

#### ParetoDados

- `n80` (inteiro; obrigatório).
- `total_positivas` (inteiro; obrigatório).
- `pontos` (lista de [`ParetoPonto`](#paretoponto); obrigatório).

#### ParetoPonto

- `ordem` (inteiro; obrigatório).
- `corretor_id` (texto (uuid) ou nulo; obrigatório).
- `nome` (texto; obrigatório).
- `acumulado_pct` (número; obrigatório).

#### RankingCorretoraItem

- `corretor_id` (texto (uuid) ou nulo; obrigatório).
- `chave_origem` (texto; obrigatório).
- `nome` (texto; obrigatório).
- `vinculado` (booleano; obrigatório).
- `auto` (número; obrigatório).
- `residencial` (número; obrigatório).
- `demais_re` (número; obrigatório).
- `total` (número; obrigatório).
- `itens` (inteiro ou nulo; obrigatório).
- `fonte` (texto (`mapa_pdf` ou `bi_xlsx` ou `premio_aceito_xls` ou `api_bradesco`) ou nulo; obrigatório).

#### TreemapProdutoGrupo

- `produto` (texto (`auto` ou `residencial` ou `demais_re`); obrigatório).
- `total` (número; obrigatório).
- `itens` (lista de [`TreemapCorretoraItem`](#treemapcorretoraitem); obrigatório).

#### TreemapCorretoraItem

- `corretor_id` (texto (uuid) ou nulo; obrigatório).
- `nome` (texto; obrigatório).
- `valor` (número; obrigatório).

#### VisaoGeralKpis

- `realizado` ([`ValorComFonte`](#valorcomfonte) ou nulo; obrigatório).
- `objetivo` ([`ValorComFonte`](#valorcomfonte) ou nulo; obrigatório).
- `pct_real_obj` ([`ValorComFonte`](#valorcomfonte) ou nulo; obrigatório).
- `itens` ([`ValorComFonte`](#valorcomfonte) ou nulo; obrigatório).
- `ticket_medio` (número ou nulo; obrigatório).
- `corretoras_ativas` (inteiro; obrigatório).
- `corretoras_total` (inteiro; obrigatório).
- `corretoras_negativas` (inteiro; obrigatório).
- `premio_aceito` (número ou nulo; obrigatório).
- `premio_aceito_variacao_pct` (número ou nulo; obrigatório).
- `premio_aceito_anterior_competencia` (texto (date) ou nulo; obrigatório).
- `total_competencias_pa` (inteiro; obrigatório).
- `total_parcelas_pa` (inteiro; obrigatório).

#### ValorComFonte

- `valor` (número; obrigatório).
- `fonte` (texto (`mapa_pdf` ou `bi_xlsx` ou `premio_aceito_xls` ou `api_bradesco`) ou nulo; obrigatório).

## Regras de negócio

O lote passa pela prévia antes da publicação. A competência mensal é representada pelo primeiro dia do mês. As visões respeitam o escopo do papel, e a coleta é enfileirada por tenant.

Specs do módulo.

- [007 · Producao bradesco](../specs/007-producao-bradesco.md)
- [016 · Coleta bradesco](../specs/016-coleta-bradesco.md)
- [067 · Bradesco Consulta Expressa](../specs/067-bradesco-consulta-expressa.md)
