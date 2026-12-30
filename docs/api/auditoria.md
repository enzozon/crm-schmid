# Auditoria
> resumo: Consulta aos eventos de autenticação e acesso.

### GET /auditoria

Lista eventos de auditoria de autenticação com filtros por período, evento e usuário.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- `de` no consulta · texto (date-time) ou texto (date) ou nulo · opcional.
- `ate` no consulta · texto (date-time) ou texto (date) ou nulo · opcional.
- `evento` no consulta · texto ou nulo · opcional.
- `usuario_id` no consulta · texto (uuid) ou nulo · opcional.
- `pagina` no consulta · inteiro · mínimo `1` · máximo `42949673` · padrão `1` · opcional.

**Resposta.**
- `200` · `application/json` de [`PaginaAuditoria`](#paginaauditoria).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/auditoria?pagina=1 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"itens": [], "pagina": 1, "tem_proxima": true}
```

### GET /auditoria/pottencial

Lista aberturas da ficha da Pottencial em pedidos de cadastro, com filtros por período e usuário.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- `de` no consulta · texto (date-time) ou texto (date) ou nulo · opcional.
- `ate` no consulta · texto (date-time) ou texto (date) ou nulo · opcional.
- `usuario_id` no consulta · texto (uuid) ou nulo · opcional.
- `pagina` no consulta · inteiro · mínimo `1` · máximo `42949673` · padrão `1` · opcional.

**Resposta.**
- `200` · `application/json` de [`PaginaAberturasPottencial`](#paginaaberturaspottencial).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/auditoria/pottencial?pagina=1 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"itens": [{"id": 42, "em": "2026-12-30T14:20:00Z", "usuario_id": "00000000-0000-4000-8000-000000000001", "usuario_nome": "Pessoa Fictícia", "pedido_id": "00000000-0000-4000-8000-000000000002", "razao_social": "Corretora Fictícia Ltda"}], "pagina": 1, "tem_proxima": false}
```

## Campos dos modelos

Em respostas, “obrigatório” indica um campo definido como sempre presente no contrato. O tipo nulo indica que o campo pode vir com o valor `null`.

#### PaginaAuditoria

- `itens` (lista de [`AuditoriaItem`](#auditoriaitem); obrigatório).
- `pagina` (inteiro; obrigatório).
- `tem_proxima` (booleano; obrigatório).

#### AuditoriaItem

- `em` (texto (date-time); obrigatório).
- `evento` (texto; obrigatório).
- `ator_usuario_id` (texto (uuid) ou nulo; obrigatório).
- `ator_email_mascarado` (texto ou nulo; obrigatório).
- `usuario_id` (texto (uuid) ou nulo; obrigatório).
- `email_mascarado` (texto ou nulo; obrigatório).
- `ip_truncado` (texto ou nulo; obrigatório).

#### PaginaAberturasPottencial

- `itens` (lista de [`AberturaPottencialItem`](#aberturapottencialitem); obrigatório).
- `pagina` (inteiro; obrigatório).
- `tem_proxima` (booleano; obrigatório).

#### AberturaPottencialItem

- `id` (inteiro; obrigatório).
- `em` (texto (date-time); obrigatório).
- `usuario_id` (texto (uuid) ou nulo; obrigatório).
- `usuario_nome` (texto ou nulo; obrigatório).
- `pedido_id` (texto (uuid) ou nulo; obrigatório).
- `razao_social` (texto ou nulo; obrigatório).

## Regras de negócio

A consulta é restrita ao gestor e retorna 50 registros por página (mais recentes primeiro). Datas sem horário são interpretadas em America/Sao_Paulo. Em `GET /auditoria/pottencial`, usuário removido vem com `usuario_nome` nulo e pedido removido, com `razao_social` nula; o identificador do registro histórico pode permanecer.

Specs do módulo.

- [012 · Logs e auditoria](../specs/012-logs-e-auditoria.md)
