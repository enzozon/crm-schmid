# Cadastros em seguradoras
> resumo: Acompanhamento de pedidos, documentos e operações do robô.

### GET /cadastros/pares

Lista pares de corretora e seguradora com seus estados.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `status` no consulta · texto (`pendente` ou `solicitado` ou `documentacao_incompleta` ou `em_analise` ou `pronto_para_envio` ou `enviado` ou `envio_indeterminado` ou `concluido` ou `recusado` ou `cancelado`) ou nulo · opcional.
- `seguradora` no consulta · texto · máx. caracteres `100` ou nulo · opcional.
- `desde` no consulta · texto (date) ou nulo · opcional.
- `ate` no consulta · texto (date) ou nulo · opcional.
- `q` no consulta · texto · máx. caracteres `200` ou nulo · opcional.
- `pagina` no consulta · inteiro · mínimo `1` · máximo `2147483647` · padrão `1` · opcional.

**Resposta.**
- `200` · `application/json` de [`ListaPares`](#listapares).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/pares?pagina=1 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"itens": [], "total": 1}
```

### GET /cadastros/acompanhamento

Lista as linhas da matriz com os pares por seguradora, os totais por
seguradora e estado e as opções de filtro por comercial.

**Acesso.** `gestor`, `administrativo` e `comercial`. O comercial vê a própria carteira.

**Filtros.** Aceita os filtros de `/cadastros/pares`, além de `dias_parado`
(inteiro de 1 a 3650) e `comercial` (UUID). A página contém até 50 linhas.

**Resposta.** `200` com `itens`, `total`, `seguradoras`,
`totais_por_seguradora` e `comerciais`. Cada item tem `pedido_id`,
`razao_social`, `cnpj` (completo, só dígitos), `comercial`, `pares` e `sem_producao`.
Em cada par, `robo` é `null` quando ainda não houve execução. Caso contrário, contém
`situacao` (pendente, rodando, previa_pronta, revisao_manual, erro ou enviado) e `motivo`
(código curto ou `null`). Bloqueio, cadastro já existente, envio indeterminado, cancelamento
e aborto aparecem como `revisao_manual`.

O booleano `sem_producao` segue o critério do cartão “Sem produção”.
A corretora vinculada deve ter parceria vigente, cadastro concluído
e nenhuma apólice em importações ativas cuja competência intersecte os
últimos 30 dias. O filtro de seguradora também restringe os cadastros concluídos elegíveis.

**Erros.** `401`, `403` ou `422`.

### GET /cadastros/pedidos/{id}

Mostra os detalhes do pedido dentro do escopo da conta.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.

**Resposta.**
- `200` · `application/json` de [`Pedido`](#pedido).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/pedidos/11111111-1111-4111-8111-111111111111 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111", "protocolo": "exemplo", "cnpj": "12345678000195", "razao_social": "Corretora Exemplo", "susep": null, "cep": null, "logradouro": null, "numero": null, "complemento": null, "bairro": null, "cidade": null, "uf": null, "contato_nome": null, "email": null, "telefone": null, "whatsapp": null, "multicalculo": [], "foco": [], "producao_ano": null, "simples": null, "aliquota_iss": null, "inscricao_municipal": null, "origem": "portal", "duplicado_de": null, "autopreenchimento_falhou": true, "requisitos_versao": {}, "corretor_id": null, "responsavel_id": null, "token_expira_em": null, "token_revogado_em": null, "criado_em": "2026-12-01T12:00:00-03:00", "pares": [], "aceite": null, "documentos": null}
```

### GET /cadastros/pedidos/{id}/bancarios

Consulta os dados bancários associados ao pedido.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.

**Resposta.**
- `200` · `application/json` de [`Bancarios`](#bancarios).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Audita a leitura dos dados bancários.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/pedidos/11111111-1111-4111-8111-111111111111/bancarios HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"banco_codigo": null, "agencia": null, "conta": null, "digito": null, "pix_tipo": null, "pix_chave": null}
```

### PATCH /cadastros/pedidos/{id}

Completa ou corrige endereço, contato e dados fiscais do pedido (importado ou do portal). CNPJ e razão social ficam travados.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`EditarPedido`](#editarpedido). Campo ausente não muda; `null` ou texto vazio apaga.

**Resposta.**
- `200` · `application/json` de [`PedidoEditado`](#pedidoeditado).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · `robo_em_execucao`: há execução do robô pendente ou rodando num par do pedido.
- `422` · Campo fora das regras do portal (`{"campo": "<nome>"}`, nunca o valor) ou campo travado.

**Efeitos.** Atualiza o pedido e grava `editar_pedido` em `auditoria_cadastro` só com os nomes dos campos alterados. Invalida a prévia pronta do robô (o hash dos dados muda).

**Exemplo fictício de requisição.**

```http
PATCH /api/cadastros/pedidos/11111111-1111-4111-8111-111111111111 HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"cep": "01001000", "numero": "100", "uf": "SP"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"campos_alterados": ["cep", "numero", "uf"]}
```

### PUT /cadastros/pedidos/{id}/complemento

Grava sócios, perguntas e dados da Receita. Chave ausente não muda o que está gravado.

**Acesso.** Gestor e administrativo.

**Corpo.** `socios`, `retem_inss` e `outra_corretora` andam juntos: veio um, os outros são obrigatórios. Sem os três, dá para responder só as perguntas da spec 039, com os campos e regras de [`CompletarPerguntas`](publico.md#completarperguntas), em parte ou tudo.

**Resposta.** `200` · `{"campos_alterados": ["<nome>"]}`, os mesmos nomes gravados na auditoria, sem valores.

**Erros.** `403`, `404`, `409` (robô em andamento) e `422` com o nome do campo, como `socios.1.cpf`.

### PUT /cadastros/pedidos/{id}/bancarios

Substitui os dados bancários do pedido: conta completa (banco, agência, conta e dígito) ou PIX completo (tipo e chave), como no portal.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`Bancario`](#bancario). Campo omitido grava vazio.

**Resposta.**
- `200` · `application/json` de [`PedidoEditado`](#pedidoeditado).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · `robo_em_execucao`: há execução do robô pendente ou rodando num par do pedido.
- `422` · `{"campo": "bancario" | "pix_tipo" | "pix_chave" | ...}`, nunca o valor.

**Efeitos.** Grava os bancários e `editar_bancarios` em `auditoria_cadastro` só com os nomes dos campos alterados. Invalida a prévia pronta do robô.

**Exemplo fictício de requisição.**

```http
PUT /api/cadastros/pedidos/11111111-1111-4111-8111-111111111111/bancarios HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"banco_codigo": "000", "agencia": "0000", "conta": "00000", "digito": "0"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"campos_alterados": ["agencia", "banco_codigo", "conta", "digito"]}
```

### GET /cadastros/pedidos/{id}/bancarios/mascarados

Mostra os bancários atuais mascarados (banco e tipo de PIX em claro; o resto só com os 2 últimos caracteres) para o modal de edição.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.

**Resposta.**
- `200` · `application/json` de [`Bancarios`](#bancarios) mascarado, ou `null` sem dados bancários.

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta; não é auditada porque não expõe o dado.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/pedidos/11111111-1111-4111-8111-111111111111/bancarios/mascarados HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"banco_codigo": "000", "agencia": "•••00", "conta": "•••00", "digito": "•••", "pix_tipo": null, "pix_chave": null}
```

### GET /cadastros/cep/{cep}

Consulta o endereço do CEP para autopreencher o modal de edição; reaproveita a consulta do portal.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `cep` no caminho · texto · 8 dígitos · obrigatório.

**Resposta.**
- `200` · `application/json` de [`CepSaida`](#cepsaida).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · `cep_nao_encontrado`.
- `422` · Campo ou combinação de valores fora das regras.
- `503` · Serviço de CEP fora do ar; tente de novo.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/cep/01001000 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"cep": "01001000", "logradouro": "Praça Fictícia", "bairro": "Centro", "cidade": "São Paulo", "uf": "SP"}
```

### POST /cadastros/pares/{id}/status

Move um par para a etapa solicitada quando a transição é permitida.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`AlterarStatus`](#alterarstatus).

**Resposta.**
- `200` · `application/json` de [`StatusAlterado`](#statusalterado).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · A transição solicitada não é válida para o estado atual. Corpo de tipo [`TransicaoInvalida`](#transicaoinvalida).
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Atualiza o estado e acrescenta histórico.

**Exemplo fictício de requisição.**

```http
POST /api/cadastros/pares/11111111-1111-4111-8111-111111111111/status HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"para": "em_analise"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"par": {"id": "11111111-1111-4111-8111-111111111111", "pedido_id": "11111111-1111-4111-8111-111111111111", "seguradora": "excelsior", "cnpj": "12345678000195", "status": "em_analise", "responsavel_id": null, "protocolo_seguradora": null, "corretor_avisado_em": null, "corretor_avisado_obs": null, "criado_em": "2026-12-01T12:00:00-03:00", "atualizado_em": "2026-12-01T12:00:00-03:00"}, "historico": {"id": 1, "par_id": "11111111-1111-4111-8111-111111111111", "de": null, "para": "em_analise", "usuario_id": null, "origem": "interno", "observacao": null, "criado_em": "2026-12-01T12:00:00-03:00"}}
```

### POST /cadastros/pares/{id}/aviso

Registra que o aviso foi feito.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`RegistrarAviso`](#registraraviso).

**Resposta.**
- `200` · `application/json` de [`Par`](#par).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Grava o aviso no acompanhamento do par.

**Exemplo fictício de requisição.**

```http
POST /api/cadastros/pares/11111111-1111-4111-8111-111111111111/aviso HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"em": "2026-12-01T12:00:00-03:00"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111", "pedido_id": "11111111-1111-4111-8111-111111111111", "seguradora": "excelsior", "cnpj": "12345678000195", "status": "pendente", "responsavel_id": null, "protocolo_seguradora": null, "corretor_avisado_em": null, "corretor_avisado_obs": null, "criado_em": "2026-12-01T12:00:00-03:00", "atualizado_em": "2026-12-01T12:00:00-03:00"}
```

### GET /cadastros/config

Lista as configurações de cadastro por seguradora, com projeção conforme o papel.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de lista de [`ConfigGestor`](#configgestor) ou [`Config`](#config).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/config HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

[{"seguradora": "excelsior", "requisitos": {}, "versao": 1, "disparo_automatico": true, "envio_real_ativo": true, "valores_fixos": {}}]
```

### PUT /cadastros/config/{seguradora}

Atualiza as regras e a disponibilidade do cadastro para uma seguradora.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- `seguradora` no caminho · texto · máx. caracteres `100` · obrigatório.
- Corpo `application/json` · [`SalvarConfig`](#salvarconfig).

**Resposta.**
- `200` · `application/json` de [`NovaVersao`](#novaversao).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Grava a configuração vigente.

**Exemplo fictício de requisição.**

```http
PUT /api/cadastros/config/excelsior HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"valores_fixos": {}, "requisitos": {}}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"versao": 1}
```

### GET /cadastros/dashboard

Mostra o funil e os gargalos do cadastro.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `de` no consulta · texto ou nulo · opcional.
- `ate` no consulta · texto ou nulo · opcional.
- `seguradora` no consulta · texto ou nulo · opcional.
- `origem` no consulta · texto · padrão `"todos"` · opcional.
- `dias_parado` no consulta · texto · padrão `"30"` · opcional.

**Resposta.**
- `200` · `application/json` de [`DashboardCadastro`](#dashboardcadastro).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/dashboard HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"filtros": {"de": "2026-12-01", "ate": "2026-12-01", "seguradora": null, "origem": "portal"}, "funil_portal": {"totais": {}, "taxas": {"inicio_sobre_landing": null, "envio_sobre_inicio": null, "envio_sobre_landing": null}, "por_utm": [], "por_dia": []}, "pedidos": {"total": 1, "novos": 1, "duplicados": 1}, "por_status_seguradora": [], "tempo_ate_envio": {"geral": {"amostra": 1, "media_horas": null, "mediana_horas": null, "p90_horas": null}, "por_seguradora": []}, "tempo_por_etapa": [], "parados": {"total": 1, "itens": []}, "corretoras_sem_producao": {"total": 1}, "motivos_recusa": [], "pendencias_documento": null, "custo_ia": null}
```

### GET /cadastros/resumo

Conta os pares por estado dentro do escopo do usuário.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de lista de [`TotalStatus`](#totalstatus).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/resumo HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

[{"seguradora": "excelsior", "status": "pendente", "total": 1}]
```

### GET /cadastros/pedidos/{id}/extracoes

Consulta as extrações feitas a partir dos documentos do pedido.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.

**Resposta.**
- `200` · `application/json` de lista de [`ExtracaoIA`](#extracaoia).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Audita a leitura.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/pedidos/11111111-1111-4111-8111-111111111111/extracoes HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

[{"id": "11111111-1111-4111-8111-111111111111", "documento_id": "11111111-1111-4111-8111-111111111111", "tipo": "exemplo", "situacao": "processando", "motivo": null, "modelo": "exemplo", "campos": [], "divergencias": [], "revisado_por_nome": null, "revisado_em": null, "criado_em": "2026-12-01T12:00:00-03:00"}]
```

### POST /cadastros/extracoes/{id}/revisar

Marca uma extração como revisada.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.

**Resposta.**
- `200` · `application/json` de [`ExtracaoIA`](#extracaoia).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Atualiza o registro de revisão da extração.

**Exemplo fictício de requisição.**

```http
POST /api/cadastros/extracoes/11111111-1111-4111-8111-111111111111/revisar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111", "documento_id": "11111111-1111-4111-8111-111111111111", "tipo": "exemplo", "situacao": "processando", "motivo": null, "modelo": "exemplo", "campos": [], "divergencias": [], "revisado_por_nome": null, "revisado_em": null, "criado_em": "2026-12-01T12:00:00-03:00"}
```

### POST /cadastros/pares/{id}/robo

Solicita ao robô a preparação do cadastro de um par.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.

**Resposta.**
- `201` · `application/json` de [`RoboDisparado`](#robodisparado).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O estado atual do recurso impede a operação. Corpo de tipo [`RoboRecusado`](#roborecusado).
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Enfileira a preparação para o worker. Na Youse, quando há execução em `faltam_documentos`, reenfileira a mesma finalização para anexar só os documentos pendentes.

**Exemplo fictício de requisição.**

```http
POST /api/cadastros/pares/11111111-1111-4111-8111-111111111111/robo HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 201
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111"}
```

### POST /cadastros/pares/{id}/robo/cancelar

Tira da fila a execução do robô que ainda não começou, em qualquer etapa e seguradora.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.

**Resposta.**
- `200` · `application/json` de [`RoboCancelado`](#robocancelado).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · `robo_em_execucao`: o robô já começou, e nada muda. `sem_execucao_pendente`: não há execução na fila. Corpo de tipo [`CancelamentoRecusado`](#cancelamentorecusado).
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** A execução fica no histórico como `cancelada`, com o motivo `cancelada_pela_equipe`, e o status do par não muda. Grava o histórico do par e a auditoria `cancelar_robo`. Nada volta à fila sozinho: o preparo exige novo disparo, e o envio exige nova confirmação do gestor. Na Youse, quando o cadastro já foi criado, a execução volta a `faltam_documentos`, e o novo disparo só anexa os documentos pendentes; se havia uma falha antes do disparo, o motivo e a hora dela voltam, e ela segue contando. O cancelamento em si não conta como falha do robô.

**Exemplo fictício de requisição.**

```http
POST /api/cadastros/pares/11111111-1111-4111-8111-111111111111/robo/cancelar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"id": "11111111-1111-4111-8111-111111111111", "situacao": "cancelada"}
```

### GET /cadastros/pares/{id}/previa

Mostra a prévia preparada pelo robô.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.

**Resposta.**
- `200` · `application/json` de [`ExecucaoRobo`](#execucaorobo) ou nulo.

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Audita a leitura e mascara dados bancários e de contato para o administrativo.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/pares/11111111-1111-4111-8111-111111111111/previa HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

null
```

### POST /cadastros/pares/{id}/ja-cadastrado/descartar

Descarta a marca "já cadastrado" que estiver errada.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`DescartarJaCadastrado`](#descartarjacadastrado).

**Resposta.**
- `204` · Sem corpo.

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · Não há marca ativa ou há execução pendente ou rodando. Corpo de tipo [`DescarteRecusado`](#descarterecusado).
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** A conferência e o acompanhamento deixam de ver as marcas ativas do par. Uma execução ou sondagem posterior volta a marcar. O status, a fila, a execução e a sondagem não mudam. A auditoria registra quem, quando e qual marca, sem o motivo.

**Exemplo fictício de requisição.**

```http
POST /api/cadastros/pares/11111111-1111-4111-8111-111111111111/ja-cadastrado/descartar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"motivo": "Conferido no portal: não há cadastro"}
```

### POST /cadastros/pares/{id}/robo/confirmar

Autoriza o envio do cadastro com base na prévia que o gestor conferiu.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`ConfirmarEnvio`](#confirmarenvio).

**Resposta.**
- `202` · `application/json` de [`EnvioConfirmado`](#envioconfirmado).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O envio foi recusado pelas regras da prévia ou da fila. O corpo informa o código em `detail`. Corpo de tipo [`EnvioRecusado`](#enviorecusado).
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Enfileira o envio e vincula a aprovação à impressão digital da prévia.

**Exemplo fictício de requisição.**

```http
POST /api/cadastros/pares/11111111-1111-4111-8111-111111111111/robo/confirmar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"execucao_previa_id": "11111111-1111-4111-8111-111111111111", "previa_hash": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 202
Content-Type: application/json

{"execucao_id": "11111111-1111-4111-8111-111111111111"}
```

### GET /cadastros/pares/{id}/finalizacao

Consulta o resultado ou progresso da finalização do robô.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.

**Resposta.**
- `200` · `application/json` de [`Finalizacao`](#finalizacao) ou nulo.

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/pares/11111111-1111-4111-8111-111111111111/finalizacao HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

null
```

### POST /cadastros/pares/{id}/reconciliar

Informa o que o gestor verificou na seguradora após um envio indeterminado ou com documentos pendentes (`faltam_documentos`, caso em que só `enviado` é aceito).

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.
- Corpo `application/json` · [`Reconciliar`](#reconciliar).

**Resposta.**
- `200` · `application/json` de [`StatusAlterado`](#statusalterado).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O estado do par não permite a conciliação. Corpo de tipo [`TransicaoInvalida`](#transicaoinvalida).
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Atualiza o estado e registra o histórico da conciliação.

**Exemplo fictício de requisição.**

```http
POST /api/cadastros/pares/11111111-1111-4111-8111-111111111111/reconciliar HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"para": "enviado", "observacao": "exemplo"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"par": {"id": "11111111-1111-4111-8111-111111111111", "pedido_id": "11111111-1111-4111-8111-111111111111", "seguradora": "excelsior", "cnpj": "12345678000195", "status": "enviado", "responsavel_id": null, "protocolo_seguradora": null, "corretor_avisado_em": null, "corretor_avisado_obs": null, "criado_em": "2026-12-01T12:00:00-03:00", "atualizado_em": "2026-12-01T12:00:00-03:00"}, "historico": {"id": 1, "par_id": "11111111-1111-4111-8111-111111111111", "de": null, "para": "pendente", "usuario_id": null, "origem": "interno", "observacao": null, "criado_em": "2026-12-01T12:00:00-03:00"}}
```

### PUT /cadastros/config/{seguradora}/robo

Liga ou desliga o envio real do robô para a seguradora.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- `seguradora` no caminho · texto · máx. caracteres `100` · obrigatório.
- Corpo `application/json` · [`AlterarRobo`](#alterarrobo).

**Resposta.**
- `200` · `application/json` de [`RoboAtivacao`](#roboativacao).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `409` · O envio real aguarda homologação da Zurich ou da Youse (`homologacao_zurich_pendente` ou `homologacao_youse_pendente`). Corpo de tipo [`AtivacaoRecusada`](#ativacaorecusada).
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Grava a configuração e, ao desligar, cancela execuções enfileiradas sem intenção de clique.

**Exemplo fictício de requisição.**

```http
PUT /api/cadastros/config/excelsior/robo HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"envio_real_ativo": true}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"seguradora": "excelsior", "versao": 1, "envio_real_ativo": true, "execucoes_canceladas": 1}
```

### GET /cadastros/robo/envios

Lista os cadastros feitos pelo robô (execuções de envio confirmadas pelo gestor), mais recentes primeiro, em páginas de 50, com os contadores do período.

**Acesso.** `gestor` e `administrativo`, dentro do escopo da conta; o `comercial` recebe `403`.

**Parâmetros e corpo.**
- `situacao` no consulta · texto (`pendente` ou `rodando` ou `enviado` ou `envio_indeterminado` ou `abortada` ou `cancelada` ou `ja_cadastrado` ou `revisao_manual` ou `faltam_documentos`) · opcional.
- `de` no consulta · texto (date) · opcional; dia de criação no fuso de São Paulo.
- `ate` no consulta · texto (date) · opcional.
- `cursor` no consulta · texto · máx. caracteres `100` · opcional; o `proximo` da página anterior.

**Resposta.**
- `200` · `application/json` de [`EnviosRobo`](#enviosrobo). Os contadores respeitam o período, mas não a situação nem o cursor.

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras, ou cursor inválido.

**Efeitos.** Operação de consulta. Não devolve prévia, hash nem dados bancários.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/robo/envios?situacao=envio_indeterminado HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"itens": [{"id": "00000000-0000-4000-8000-000000000001", "par_id": "00000000-0000-4000-8000-000000000002", "pedido_id": "00000000-0000-4000-8000-000000000003", "razao_social": "Corretora Ficticia Ltda", "cnpj": "12345678000195", "seguradora": "excelsior", "situacao": "envio_indeterminado", "motivo": "sem_protocolo", "aprovada_em": "2026-12-10T12:00:00Z", "aprovada_por_nome": "Gestor Fictício", "intencao_clique_em": "2026-12-10T12:01:00Z", "protocolo_seguradora": null, "reconciliada_em": null, "criado_em": "2026-12-10T12:00:00Z", "concluido_em": "2026-12-10T12:02:00Z"}], "proximo": null, "contadores": {"na_fila": 0, "enviando": 0, "concluidos": 0, "indeterminados": 1, "em_revisao": 0}}
```

### GET /cadastros/robo/canario

Consulta a saúde do teste de funcionamento do robô e sua execução mais recente.

**Acesso.** `gestor`, `administrativo` e `comercial`, dentro do escopo da conta.

**Parâmetros e corpo.**
- `seguradora` no consulta · texto · máx. caracteres `100` · padrão `"excelsior"` · opcional.

**Resposta.**
- `200` · `application/json` de [`Canario`](#canario).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/robo/canario HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"seguradora": "excelsior", "saudavel": true, "ultima_execucao": null}
```

### POST /cadastros/documentos/{id}/link

Emite um link temporário para um documento do pedido.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `id` no caminho · texto (uuid) · obrigatório.

**Resposta.**
- `200` · `application/json` de [`LinkDocumento`](#linkdocumento).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Gera uma autorização de cinco minutos, de uso único e vinculada ao usuário e à sessão.

**Exemplo fictício de requisição.**

```http
POST /api/cadastros/documentos/11111111-1111-4111-8111-111111111111/link HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"caminho": "/cadastros/documentos/baixar/exemplo_token_ficticio_00000000000000000000", "expira_em_segundos": 300}
```

### GET /cadastros/documentos/baixar/{token}

Baixa um documento como anexo com um link válido.

**Acesso.** `gestor` e `administrativo`.

**Parâmetros e corpo.**
- `token` no caminho · texto · máx. caracteres `100` · obrigatório.
- O token é de uso único, emitido pela rota de link. O anexo inclui `X-Content-Type-Options: nosniff`.

**Resposta.**
- `200` · anexo binário.

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `404` · Registro, convite ou recurso inexistente ou indisponível para esta conta.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Consome o link e registra a leitura em auditoria antes de servir o anexo.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/documentos/baixar/exemplo_token_ficticio_00000000000000000000 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/pdf
Content-Disposition: attachment
X-Content-Type-Options: nosniff

<bytes do documento fictício>
```

## Campos dos modelos

Em respostas, “obrigatório” indica um campo definido como sempre presente no contrato. O tipo nulo indica que o campo pode vir com o valor `null`.

#### AlterarRobo

- `envio_real_ativo` (booleano; obrigatório).

#### AtivacaoRecusada

- `detail` (texto (`homologacao_zurich_pendente` ou `homologacao_youse_pendente`); obrigatório).

#### AlterarStatus

- `para` (texto (`pendente` ou `solicitado` ou `documentacao_incompleta` ou `em_analise` ou `pronto_para_envio` ou `enviado` ou `envio_indeterminado` ou `concluido` ou `recusado` ou `cancelado`); obrigatório).
- `observacao` (texto · máx. caracteres `2000` · formato `^[^\u0000]*$` ou nulo; opcional).
- `motivo_recusa` (texto (`documentacao_incompleta` ou `restricao_cadastral` ou `susep_irregular` ou `fora_do_perfil` ou `ja_cadastrada` ou `outro`) ou nulo; opcional).
- `motivo_recusa_texto` (texto · máx. caracteres `200` · formato `^[^\u0000]*$` ou nulo; opcional).

#### Bancarios

- `banco_codigo` (texto ou nulo; obrigatório).
- `agencia` (texto ou nulo; obrigatório).
- `conta` (texto ou nulo; obrigatório).
- `digito` (texto ou nulo; obrigatório).
- `pix_tipo` (texto ou nulo; obrigatório).
- `pix_chave` (texto ou nulo; obrigatório).

#### Bancario

- `banco_codigo`, `agencia`, `conta`, `digito`, `pix_tipo`, `pix_chave` (texto ou nulo; opcionais; máx. 10, 20, 30, 5, 20 e 100 caracteres).

#### CepSaida

- `cep`, `logradouro`, `bairro`, `cidade`, `uf` (texto).

#### Canario

- `seguradora` (texto; obrigatório).
- `saudavel` (booleano; obrigatório).
- `ultima_execucao` ([`CanarioExecucao`](#canarioexecucao) ou nulo; obrigatório).

#### CanarioExecucao

- `situacao` (texto (`ok` ou `falha`); obrigatório).
- `etapa1_ok` (booleano; obrigatório).
- `fixtures_ok` (booleano; obrigatório).
- `seletores_falhos` (lista de texto; obrigatório).
- `executado_em` (texto (date-time); obrigatório).

#### Config

- `seguradora` (texto; obrigatório).
- `requisitos` (objeto; obrigatório).
- `versao` (inteiro; obrigatório).
- `disparo_automatico` (booleano; obrigatório).
- `envio_real_ativo` (booleano; obrigatório).

#### ConfigGestor

- `seguradora` (texto; obrigatório).
- `requisitos` (objeto; obrigatório).
- `versao` (inteiro; obrigatório).
- `disparo_automatico` (booleano; obrigatório).
- `envio_real_ativo` (booleano; obrigatório).
- `valores_fixos` (objeto; obrigatório).

#### ConfirmarEnvio

- `execucao_previa_id` (texto (uuid); obrigatório).
- `previa_hash` (texto · formato `^[0-9a-f]{64}$`; obrigatório).

#### DashboardCadastro

- `filtros` ([`FiltrosDashboard`](#filtrosdashboard); obrigatório).
- `funil_portal` ([`FunilPortal`](#funilportal); obrigatório).
- `pedidos` ([`TotalPedidos`](#totalpedidos); obrigatório).
- `por_status_seguradora` (lista de [`TotalStatusSeguradora`](#totalstatusseguradora); obrigatório).
- `tempo_ate_envio` ([`TempoAteEnvio`](#tempoateenvio); obrigatório).
- `tempo_por_etapa` (lista de [`TempoEtapa`](#tempoetapa); obrigatório).
- `parados` ([`Parados`](#parados); obrigatório).
- `corretoras_sem_producao` ([`CorretorasSemProducao`](#corretorassemproducao); obrigatório).
- `motivos_recusa` (lista de [`TotalMotivoRecusa`](#totalmotivorecusa); obrigatório).
- `pendencias_documento` (lista de [`PendenciaDocumento`](#pendenciadocumento) ou nulo; obrigatório).
- `custo_ia` ([`CustoIa`](#custoia) ou nulo; obrigatório).

#### CorretorasSemProducao

- `dias_limite` (inteiro (`30`) · padrão `30`; opcional).
- `total` (inteiro; obrigatório).

#### CustoIa

- `mes_atual` ([`CustoIaMes`](#custoiames); obrigatório).
- `periodo` ([`ConsumoIaPeriodo`](#consumoiaperiodo); obrigatório).

#### ConsumoIaPeriodo

- `custo_total` (número; obrigatório).
- `tokens_total` (inteiro; obrigatório).
- `extracoes` (inteiro; obrigatório).
- `por_dia_modelo` (lista de [`ConsumoIaDiaModelo`](#consumoiadiamodelo); obrigatório).

#### ConsumoIaDiaModelo

- `custo_total` (número; obrigatório).
- `tokens_total` (inteiro; obrigatório).
- `extracoes` (inteiro; obrigatório).
- `dia` (texto (date); obrigatório).
- `modelo` (texto; obrigatório).

#### CustoIaMes

- `custo` (número; obrigatório).
- `teto_mensal` (número; obrigatório).
- `percentual` (número ou nulo; obrigatório).
- `extracoes` (inteiro; obrigatório).
- `pedidos_sem_ia_por_teto` (inteiro; obrigatório).

#### DescartarJaCadastrado

- `motivo` (texto; obrigatório). De 5 a 300 caracteres, sem contar os espaços das pontas.

#### DescarteRecusado

- `detail` (texto (`sem_marca_ja_cadastrado` ou `execucao_em_andamento`); obrigatório).

#### EditarPedido

- `cep`, `logradouro`, `numero`, `complemento`, `bairro`, `cidade`, `uf`, `contato_nome`, `email`, `telefone`, `whatsapp`, `susep`, `inscricao_municipal` (texto · máx. 200 caracteres ou nulo; opcionais).
- `simples` (booleano ou nulo; opcional).
- `aliquota_iss` (número entre `0.01` e `5` ou nulo; opcional; só com `simples` = sim).

#### EnvioConfirmado

- `execucao_id` (texto (uuid); obrigatório).

#### EnvioRecusado

- `detail` (texto (`hash_divergente` ou `previa_expirada` ou `envio_real_desligado` ou `canario_falhou` ou `sem_aceite_seguradora` ou `execucao_em_andamento` ou `transicao_invalida` ou `robo_pausado` ou `homologacao_zurich_pendente`); obrigatório).

#### ContadoresEnvios

- `na_fila` (inteiro; obrigatório). Situação `pendente`.
- `enviando` (inteiro; obrigatório). Situação `rodando`.
- `concluidos` (inteiro; obrigatório). `enviado` com protocolo.
- `indeterminados` (inteiro; obrigatório). `envio_indeterminado` ainda sem reconciliar.
- `em_revisao` (inteiro; obrigatório). `ja_cadastrado`, `revisao_manual`, `abortada` ou `faltam_documentos` sem reconciliação.

#### EnvioRobo

- Os campos de [`Finalizacao`](#finalizacao), mais:
- `par_id` (texto (uuid); obrigatório).
- `pedido_id` (texto (uuid); obrigatório).
- `razao_social` (texto; obrigatório).
- `cnpj` (texto; obrigatório).
- `seguradora` (texto; obrigatório).

#### EnviosRobo

- `itens` (lista de [`EnvioRobo`](#enviorobo); obrigatório).
- `proximo` (texto ou nulo; obrigatório).
- `contadores` ([`ContadoresEnvios`](#contadoresenvios); obrigatório).

#### ExecucaoRobo

- `id` (texto (uuid); obrigatório).
- `etapa` (texto (`preparar` ou `finalizar`); obrigatório).
- `situacao` (texto (`pendente` ou `rodando` ou `previa_pronta` ou `ja_cadastrado` ou `revisao_manual` ou `bloqueado` ou `erro` ou `cancelada`); obrigatório).
- `motivo` (texto ou nulo; obrigatório).
- `previa` (lista de [`CampoPrevia`](#campoprevia) ou nulo; obrigatório).
- `previa_sha256` (texto ou nulo; obrigatório).
- `config_versao` (inteiro ou nulo; obrigatório).
- `expira_em` (texto (date-time) ou nulo; obrigatório).
- `expirada` (booleano; obrigatório).
- `invalidada` (booleano; obrigatório).
- `pedido_por_nome` (texto ou nulo; obrigatório).
- `criado_em` (texto (date-time); obrigatório).
- `concluido_em` (texto (date-time) ou nulo; obrigatório).
- `prints` (lista de texto ou nulo; opcional). Etapas fotografadas pelo robô, só para o `gestor` com a prévia pronta e válida; o print n (a partir de 1) sai em `GET /robos/execucoes/{id}/prints/{n}`.

#### CampoPrevia

- `etapa` (inteiro; obrigatório).
- `campo` (texto; obrigatório).
- `valor` (texto ou booleano ou lista de texto; obrigatório).

#### ExtracaoIA

- `id` (texto (uuid); obrigatório).
- `documento_id` (texto (uuid); obrigatório).
- `tipo` (texto; obrigatório).
- `situacao` (texto (`processando` ou `concluida` ou `revisao_manual` ou `erro`); obrigatório).
- `motivo` (texto (`teto` ou `esquema` ou `recusa` ou `api` ou `arquivo`) ou nulo; obrigatório).
- `modelo` (texto; obrigatório).
- `campos` (lista de [`CampoIA`](#campoia); obrigatório).
- `divergencias` (lista de [`DivergenciaIA`](#divergenciaia); obrigatório).
- `revisado_por_nome` (texto ou nulo; obrigatório).
- `revisado_em` (texto (date-time) ou nulo; obrigatório).
- `criado_em` (texto (date-time); obrigatório).

#### CampoIA

- `campo` (texto; obrigatório).
- `valor` (texto; obrigatório).
- `confianca` (número; obrigatório).
- `trecho` (texto; obrigatório).
- `verificado` (booleano · padrão `false`; opcional).

#### DivergenciaIA

- `campo` (texto; obrigatório).
- `motivo` (texto (`diferente` ou `antiga` ou `vencido` ou `ilegivel`); obrigatório).

#### FiltrosDashboard

- `de` (texto (date); obrigatório).
- `ate` (texto (date); obrigatório).
- `seguradora` (texto ou nulo; obrigatório).
- `origem` (texto (`portal` ou `importado` ou `todos`); obrigatório).
- `dias_parado` (inteiro (`30`) · padrão `30`; opcional).

#### Finalizacao

- `id` (texto (uuid); obrigatório).
- `situacao` (texto (`pendente` ou `rodando` ou `enviado` ou `envio_indeterminado` ou `abortada` ou `cancelada` ou `ja_cadastrado` ou `revisao_manual` ou `faltam_documentos`); obrigatório).
- `motivo` (texto ou nulo; obrigatório).
- `aprovada_em` (texto (date-time); obrigatório).
- `aprovada_por_nome` (texto ou nulo; obrigatório).
- `intencao_clique_em` (texto (date-time) ou nulo; obrigatório).
- `protocolo_seguradora` (texto ou nulo; obrigatório).
- `reconciliada_em` (texto (date-time) ou nulo; obrigatório).
- `criado_em` (texto (date-time); obrigatório).
- `concluido_em` (texto (date-time) ou nulo; obrigatório).

#### FunilPortal

- `totais` ([`TotaisFunil`](#totaisfunil); obrigatório).
- `taxas` ([`TaxasFunil`](#taxasfunil); obrigatório).
- `por_utm` (lista de [`TotalUtm`](#totalutm); obrigatório).
- `por_dia` (lista de [`FunilDia`](#funildia); obrigatório).

#### FunilDia

- `abriu_landing` (inteiro · padrão `0`; opcional).
- `comecou_cadastro` (inteiro · padrão `0`; opcional).
- `enviou_cadastro` (inteiro · padrão `0`; opcional).
- `dia` (texto (date); obrigatório).

#### LinkDocumento

- `caminho` (texto; obrigatório).
- `expira_em_segundos` (inteiro; obrigatório).

#### ListaPares

- `itens` (lista de [`ItemPar`](#itempar); obrigatório).
- `total` (inteiro; obrigatório).

#### ItemPar

- `par_id` (texto (uuid); obrigatório).
- `pedido_id` (texto (uuid); obrigatório).
- `protocolo` (texto; obrigatório).
- `cnpj` (texto; obrigatório).
- `razao_social` (texto; obrigatório).
- `seguradora` (texto; obrigatório).
- `status` (texto (`pendente` ou `solicitado` ou `documentacao_incompleta` ou `em_analise` ou `pronto_para_envio` ou `enviado` ou `envio_indeterminado` ou `concluido` ou `recusado` ou `cancelado`); obrigatório).
- `atualizado_em` (texto (date-time); obrigatório).
- `corretor_avisado_em` (texto (date-time) ou nulo; obrigatório).
- `duplicado` (booleano; obrigatório).

#### NovaVersao

- `versao` (inteiro; obrigatório).

#### Par

- `id` (texto (uuid); obrigatório).
- `pedido_id` (texto (uuid); obrigatório).
- `seguradora` (texto; obrigatório).
- `cnpj` (texto; obrigatório).
- `status` (texto (`pendente` ou `solicitado` ou `documentacao_incompleta` ou `em_analise` ou `pronto_para_envio` ou `enviado` ou `envio_indeterminado` ou `concluido` ou `recusado` ou `cancelado`); obrigatório).
- `responsavel_id` (texto (uuid) ou nulo; obrigatório).
- `protocolo_seguradora` (texto ou nulo; obrigatório).
- `corretor_avisado_em` (texto (date-time) ou nulo; obrigatório).
- `corretor_avisado_obs` (texto ou nulo; obrigatório).
- `criado_em` (texto (date-time); obrigatório).
- `atualizado_em` (texto (date-time); obrigatório).

#### Parados

- `dias_limite` (inteiro (`30`) · padrão `30`; opcional).
- `total` (inteiro; obrigatório).
- `itens` (lista de [`Parado`](#parado); obrigatório).

#### Parado

- `seguradora` (texto; obrigatório).
- `status` (texto (`pendente` ou `solicitado` ou `documentacao_incompleta` ou `em_analise` ou `pronto_para_envio` ou `enviado` ou `envio_indeterminado` ou `concluido` ou `recusado` ou `cancelado`); obrigatório).
- `total` (inteiro; obrigatório).
- `mais_antigo_em` (texto (date-time); obrigatório).

#### Pedido

- `id` (texto (uuid); obrigatório).
- `protocolo` (texto; obrigatório).
- `cnpj` (texto; obrigatório).
- `razao_social` (texto; obrigatório).
- `susep` (texto ou nulo; obrigatório).
- `cep` (texto ou nulo; obrigatório).
- `logradouro` (texto ou nulo; obrigatório).
- `numero` (texto ou nulo; obrigatório).
- `complemento` (texto ou nulo; obrigatório).
- `bairro` (texto ou nulo; obrigatório).
- `cidade` (texto ou nulo; obrigatório).
- `uf` (texto ou nulo; obrigatório).
- `contato_nome` (texto ou nulo; obrigatório).
- `email` (texto ou nulo; obrigatório).
- `telefone` (texto ou nulo; obrigatório).
- `whatsapp` (texto ou nulo; obrigatório).
- `multicalculo` (lista de texto; obrigatório).
- `foco` (lista de texto; obrigatório).
- `producao_ano` (texto ou nulo; obrigatório).
- `simples` (booleano ou nulo; obrigatório).
- `aliquota_iss` (texto ou nulo; obrigatório).
- `inscricao_municipal` (texto ou nulo; obrigatório).
- `origem` (texto (`portal` ou `importado`); obrigatório).
- `duplicado_de` (texto (uuid) ou nulo; obrigatório).
- `autopreenchimento_falhou` (booleano; obrigatório).
- `requisitos_versao` (objeto; obrigatório).
- `corretor_id` (texto (uuid) ou nulo; obrigatório).
- `responsavel_id` (texto (uuid) ou nulo; obrigatório).
- `token_expira_em` (texto (date-time) ou nulo; obrigatório).
- `token_revogado_em` (texto (date-time) ou nulo; obrigatório).
- `criado_em` (texto (date-time); obrigatório).
- `pares` (lista de [`ParDetalhado`](#pardetalhado); obrigatório).
- `aceite` ([`Aceite-Output`](#aceite-output) ou nulo; obrigatório).
- `documentos` (lista de [`Documento`](#documento) ou nulo; obrigatório).
- `relacao_youse` (booleano ou nulo), `relacao_youse_tipo`, `relacao_youse_nome`, `relacao_youse_area` (texto ou nulo), `producao_zurich`, `patrimonio_liquido` (texto ou nulo), `linha_negocio_zurich` (uma das 15 linhas de negócio da Zurich ou nulo), `pep` (booleano ou nulo), `regime_tributario` (Simples Nacional, Lucro Presumido, Lucro Real ou nulo) e `ranking_seguradoras` (lista de `{seguradora, percentual}` ou nulo): perguntas da spec 039. Nulo = não respondida; ranking vazio = ainda não tem.

#### Aceite-Output

- `id` (texto (uuid); obrigatório).
- `termo_versao` (texto; obrigatório).
- `itens` (lista de texto; obrigatório).
- `texto_sha256` (texto; obrigatório).
- `seguradoras_ciencia` (lista de texto; obrigatório).
- `aceito_em` (texto (date-time); obrigatório).

#### Documento

- `id` (texto (uuid); obrigatório).
- `tipo` (texto; obrigatório).
- `mime` (texto; obrigatório).
- `tamanho` (inteiro; obrigatório).
- `sha256` (texto; obrigatório).
- `situacao` (texto (`quarentena` ou `ok` ou `recusado`); obrigatório).
- `excluir_em` (texto (date-time) ou nulo; obrigatório).
- `criado_em` (texto (date-time); obrigatório).

#### ParDetalhado

- `id` (texto (uuid); obrigatório).
- `pedido_id` (texto (uuid); obrigatório).
- `seguradora` (texto; obrigatório).
- `cnpj` (texto; obrigatório).
- `status` (texto (`pendente` ou `solicitado` ou `documentacao_incompleta` ou `em_analise` ou `pronto_para_envio` ou `enviado` ou `envio_indeterminado` ou `concluido` ou `recusado` ou `cancelado`); obrigatório).
- `responsavel_id` (texto (uuid) ou nulo; obrigatório).
- `protocolo_seguradora` (texto ou nulo; obrigatório).
- `corretor_avisado_em` (texto (date-time) ou nulo; obrigatório).
- `corretor_avisado_obs` (texto ou nulo; obrigatório).
- `criado_em` (texto (date-time); obrigatório).
- `atualizado_em` (texto (date-time); obrigatório).
- `historico` (lista de [`Historico`](#historico); obrigatório).

#### Historico

- `id` (inteiro; obrigatório).
- `par_id` (texto (uuid); obrigatório).
- `de` (texto (`pendente` ou `solicitado` ou `documentacao_incompleta` ou `em_analise` ou `pronto_para_envio` ou `enviado` ou `envio_indeterminado` ou `concluido` ou `recusado` ou `cancelado`) ou nulo; obrigatório).
- `para` (texto (`pendente` ou `solicitado` ou `documentacao_incompleta` ou `em_analise` ou `pronto_para_envio` ou `enviado` ou `envio_indeterminado` ou `concluido` ou `recusado` ou `cancelado`); obrigatório).
- `usuario_id` (texto (uuid) ou nulo; obrigatório).
- `origem` (texto (`interno` ou `portal` ou `robo` ou `importacao`); obrigatório).
- `observacao` (texto ou nulo; obrigatório).
- `criado_em` (texto (date-time); obrigatório).

#### PedidoEditado

- `campos_alterados` (lista de texto; obrigatório). Só os nomes, nunca os valores.

#### PendenciaDocumento

- `seguradora` (texto; obrigatório).
- `pares_doc_incompleta` (inteiro; obrigatório).
- `docs_recusados` (inteiro; obrigatório).
- `docs_quarentena` (inteiro; obrigatório).

#### Reconciliar

- `para` (texto (`enviado` ou `pronto_para_envio`); obrigatório).
- `observacao` (texto · mín. caracteres `5` · máx. caracteres `2000` · formato `^[^\u0000]*\S[^\u0000]*$`; obrigatório).
- `protocolo_seguradora` (texto · máx. caracteres `100` · formato `^[^\u0000]*$` ou nulo; opcional).

#### RegistrarAviso

- `em` (texto (date-time); obrigatório).
- `observacao` (texto · máx. caracteres `2000` · formato `^[^\u0000]*$` ou nulo; opcional).

#### RoboAtivacao

- `seguradora` (texto; obrigatório).
- `versao` (inteiro; obrigatório).
- `envio_real_ativo` (booleano; obrigatório).
- `execucoes_canceladas` (inteiro; obrigatório).

#### RoboCancelado

- `id` (texto (uuid); obrigatório).
- `situacao` (texto (`cancelada` ou `faltam_documentos`); obrigatório). `faltam_documentos`: o cadastro já existe na Youse e o novo disparo só anexa.

#### CancelamentoRecusado

- `detail` (texto (`robo_em_execucao` ou `sem_execucao_pendente`); obrigatório).

#### RoboDisparado

- `id` (texto (uuid); obrigatório).

#### RoboRecusado

- `detail` (texto (`robo_indisponivel` ou `status_invalido` ou `sem_aceite` ou `ja_na_fila` ou `robo_pausado` ou `robo_parado`); obrigatório).

#### SalvarConfig

- `valores_fixos` (objeto; obrigatório).
- `requisitos` (objeto; obrigatório).

#### StatusAlterado

- `par` ([`Par`](#par); obrigatório).
- `historico` ([`Historico`](#historico); obrigatório).

#### TaxasFunil

- `inicio_sobre_landing` (número ou nulo; obrigatório).
- `envio_sobre_inicio` (número ou nulo; obrigatório).
- `envio_sobre_landing` (número ou nulo; obrigatório).

#### TempoAteEnvio

- `geral` ([`DuracaoEnvio`](#duracaoenvio); obrigatório).
- `por_seguradora` (lista de [`DuracaoEnvioSeguradora`](#duracaoenvioseguradora); obrigatório).

#### DuracaoEnvio

- `amostra` (inteiro; obrigatório).
- `media_horas` (número ou nulo; obrigatório).
- `mediana_horas` (número ou nulo; obrigatório).
- `p90_horas` (número ou nulo; obrigatório).

#### DuracaoEnvioSeguradora

- `amostra` (inteiro; obrigatório).
- `media_horas` (número ou nulo; obrigatório).
- `mediana_horas` (número ou nulo; obrigatório).
- `p90_horas` (número ou nulo; obrigatório).
- `seguradora` (texto; obrigatório).

#### TempoEtapa

- `amostra` (inteiro; obrigatório).
- `media_horas` (número ou nulo; obrigatório).
- `mediana_horas` (número ou nulo; obrigatório).
- `etapa` (texto (`pendente` ou `solicitado` ou `documentacao_incompleta` ou `em_analise` ou `pronto_para_envio` ou `enviado` ou `envio_indeterminado` ou `concluido` ou `recusado` ou `cancelado`); obrigatório).

#### TotaisFunil

- `abriu_landing` (inteiro · padrão `0`; opcional).
- `comecou_cadastro` (inteiro · padrão `0`; opcional).
- `enviou_cadastro` (inteiro · padrão `0`; opcional).

#### TotalMotivoRecusa

- `seguradora` (texto; obrigatório).
- `motivo` (texto (`documentacao_incompleta` ou `restricao_cadastral` ou `susep_irregular` ou `fora_do_perfil` ou `ja_cadastrada` ou `outro`) ou texto (`nao_informado`); obrigatório).
- `total` (inteiro; obrigatório).

#### TotalPedidos

- `total` (inteiro; obrigatório).
- `novos` (inteiro; obrigatório).
- `duplicados` (inteiro; obrigatório).

#### TotalStatus

- `seguradora` (texto; obrigatório).
- `status` (texto (`pendente` ou `solicitado` ou `documentacao_incompleta` ou `em_analise` ou `pronto_para_envio` ou `enviado` ou `envio_indeterminado` ou `concluido` ou `recusado` ou `cancelado`); obrigatório).
- `total` (inteiro; obrigatório).

#### TotalStatusSeguradora

- `seguradora` (texto; obrigatório).
- `status` (texto (`pendente` ou `solicitado` ou `documentacao_incompleta` ou `em_analise` ou `pronto_para_envio` ou `enviado` ou `envio_indeterminado` ou `concluido` ou `recusado` ou `cancelado`); obrigatório).
- `total` (inteiro; obrigatório).

#### TotalUtm

- `tipo` (texto (`abriu_landing` ou `comecou_cadastro` ou `enviou_cadastro`); obrigatório).
- `utm_source` (texto; obrigatório).
- `total` (inteiro; obrigatório).

#### TransicaoInvalida

- `codigo` (texto (`transicao_invalida`) · padrão `"transicao_invalida"`; opcional).

## Regras de negócio

O par é a combinação de corretora e seguradora. Mudanças de estado seguem as transições permitidas. A preparação do robô e a aprovação para envio são etapas distintas, com autorização para o gestor aprovar a prévia.

Specs do módulo.

- [017b · Cadastro rotas internas](../specs/017b-cadastro-rotas-internas.md)
- [017c · Cadastro carteira](../specs/017c-cadastro-carteira.md)
- [017g · Upload documentos](../specs/017g-upload-documentos.md)
- [017h · Extracao documentos](../specs/017h-extracao-documentos.md)
- [017i · Robo excelsior preparar](../specs/017i-robo-excelsior-preparar.md)
- [017j · Robo excelsior finalizar](../specs/017j-robo-excelsior-finalizar.md)
- [017k · Dashboard cadastro](../specs/017k-dashboard-cadastro.md)
- [017m · Editar pedido](../specs/017m-editar-pedido.md)

### GET /cadastros/acompanhamento

Lista os pares visíveis ao usuário com totais por seguradora e os comerciais disponíveis para filtro. Aceita os filtros da lista de pares, a página e o identificador do comercial.

## Funil do cadastro (spec 020)

Aba Funil de Cadastros: contagens anônimas por etapa do formulário público e leads dos rascunhos salvos depois do aviso LGPD. Nenhuma resposta traz dado bancário. Spec: [020 · Funil do cadastro parcial](../specs/020-funil-cadastro-parcial.md).

### GET /cadastros/funil

Mostra o funil por etapa no período e o estoque atual de leads.

**Acesso.** Sessão de `gestor` ou `administrativo`; `comercial` recebe `403`. Leitura pela RLS do tenant.

**Parâmetros e corpo.**
- Query `de` e `ate` (data `AAAA-MM-DD`; opcionais): padrão dos últimos 30 dias, no máximo 366 dias.

**Resposta.**
- `200` · `application/json` de `FunilEtapas`: `etapas` (5 itens com `entrou`, `concluiu`, `saiu` = máx(0, entrou − concluiu), `taxa_conclusao` até 100, `segundos_medio`, `faixas` de tempo e os 5 `ultimos_campos` antes de sair) e `leads` (`total` e `por_status`, sem filtro de período).

**Erros.**
- `401` · Sessão ausente ou expirada.
- `403` · Papel sem acesso.
- `422` · `{"detail": {"campo": "periodo"}}`.

**Efeitos.** Nenhum.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/funil?de=2026-11-01&ate=2026-11-30 HTTP/1.1
Host: crm.tschmid.com.br
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"etapas": [{"etapa": 1, "entrou": 10, "concluiu": 7, "saiu": 3, "taxa_conclusao": 70.0, "segundos_medio": 140.0, "faixas": [4, 0, 3, 0, 0], "ultimos_campos": [{"campo": "email", "total": 2}]}], "leads": {"total": 3, "por_status": {"a_ligar": 2, "liguei": 1}}}
```

### GET /cadastros/leads

Lista os leads, 50 por página, do mais recente para o mais antigo.

**Acesso.** Sessão de `gestor` ou `administrativo`; `comercial` recebe `403`. Leitura pela RLS do tenant.

**Parâmetros e corpo.**
- Query `status` (`a_ligar`, `liguei`, `retomou`, `nao_quer`, `sem_resposta`), `responsavel_id` (UUID), `q` (CNPJ ou razão social) e `pagina` (a partir de 1); todos opcionais.

**Resposta.**
- `200` · `application/json` de `ListaLeads`: `itens` (contato, `etapa_concluida`, `status`, `responsavel`, `tentativas` do mesmo CNPJ, `convertido`, `retomado_em`, `expira_em_dias`) e `total`.

**Erros.**
- `401` · Sessão ausente ou expirada.
- `403` · Papel sem acesso.
- `422` · Filtro inválido.

**Efeitos.** Nenhum.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/leads?status=a_ligar HTTP/1.1
Host: crm.tschmid.com.br
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"itens": [{"id": "00000000-0000-4000-8000-000000000001", "cnpj": "12345678000195", "razao_social": "Corretora Exemplo", "contato_nome": "Ana Exemplo", "telefone": "(27) 90000-0000", "whatsapp": null, "email": "ana@exemplo.com", "etapa_concluida": 2, "status": "a_ligar", "responsavel": null, "tentativas": 1, "convertido": false, "retomado_em": "2026-12-10T12:00:00Z", "expira_em_dias": 90}], "total": 1}
```

### GET /cadastros/leads/{id}

Mostra a ficha do lead: contato, dados salvos, observação, pedido e histórico.

**Acesso.** Sessão de `gestor` ou `administrativo`; `comercial` recebe `403`. Leitura pela RLS do tenant.

**Parâmetros e corpo.**
- Caminho `id` (UUID obrigatório).

**Resposta.**
- `200` · `application/json` de `Lead` (campos da lista, `observacao`, `dados`, `pedido_id` e `historico` com `tipo`, `autor` (nulo = portal), `de`, `para`, `criado_em`).

**Erros.**
- `401` · Sessão ausente ou expirada.
- `403` · Papel sem acesso.
- `404` · Lead inexistente ou de outro tenant.

**Efeitos.** Nenhum. O token do link nunca aparece.

**Exemplo fictício de requisição.**

```http
GET /api/cadastros/leads/00000000-0000-4000-8000-000000000001 HTTP/1.1
Host: crm.tschmid.com.br
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"id": "00000000-0000-4000-8000-000000000001", "cnpj": "12345678000195", "status": "liguei", "observacao": "Retornar à tarde", "dados": {"seguradoras": ["excelsior"]}, "pedido_id": null, "historico": [{"tipo": "status", "autor": {"id": "00000000-0000-4000-8000-000000000001", "nome": "Gestora"}, "de": "a_ligar", "para": "liguei", "criado_em": "2026-12-10T12:00:00Z"}]}
```

### PATCH /cadastros/leads/{id}

Muda status, responsável ou observação do lead.

**Acesso.** Sessão de `gestor` ou `administrativo`; `comercial` recebe `403`. Leitura pela RLS do tenant.

**Parâmetros e corpo.**
- Caminho `id` (UUID obrigatório).
- Corpo `application/json` com ao menos uma das chaves `status`, `responsavel_id` (gestor ou administrativo ativo do tenant) e `observacao` (até 1000 caracteres). Chave ausente não muda; `null` em `responsavel_id` ou `observacao` limpa.

**Resposta.**
- `200` · `application/json` de `Lead`.

**Erros.**
- `401` · Sessão ausente ou expirada.
- `403` · Papel sem acesso.
- `404` · Lead inexistente ou de outro tenant.
- `422` · `{"detail": {"campo": "responsavel_id"}}` ou outro campo.

**Efeitos.** Grava cada mudança no histórico do lead, com o autor.

**Exemplo fictício de requisição.**

```http
PATCH /api/cadastros/leads/00000000-0000-4000-8000-000000000001 HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Content-Type: application/json

{"status": "liguei", "observacao": "Retornar à tarde"}
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"id": "00000000-0000-4000-8000-000000000001", "status": "liguei", "observacao": "Retornar à tarde"}
```

### POST /cadastros/leads/{id}/link

Gera o link "continuar cadastro" do lead, válido por 7 dias.

**Acesso.** Sessão de `gestor` ou `administrativo`; `comercial` recebe `403`. Leitura pela RLS do tenant.

**Parâmetros e corpo.**
- Caminho `id` (UUID obrigatório).

**Resposta.**
- `201` · `application/json` com `link` e `expira_em`. É o único momento em que o token aparece.

**Erros.**
- `401` · Sessão ausente ou expirada.
- `403` · Papel sem acesso.
- `404` · Lead inexistente ou de outro tenant.
- `422` · `{"detail": {"campo": "lead"}}`: lead convertido ou sem retomada há mais de 90 dias.
- `503` · Origem do portal não configurada.

**Efeitos.** Troca o token do lead: o link ou a sessão anterior deixa de valer. O histórico registra quem gerou, sem o token.

**Exemplo fictício de requisição.**

```http
POST /api/cadastros/leads/00000000-0000-4000-8000-000000000001/link HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 201
Content-Type: application/json

{"link": "https://hero.tschmid.com.br/cadastro/continuar#exemplo_token_ficticio_00000000000000000000", "expira_em": "2026-12-17T12:00:00Z"}
```
