# Painel do gestor
> resumo: Indicadores de acesso ao CRM e atividade de usuários.

### GET /painel/resumo

Resume a atividade de acesso no período escolhido.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- `dias` no consulta · inteiro (`7` ou `30`) · mínimo `7` · máximo `30` · padrão `30` · opcional.
- A função de consulta aceita os períodos de 7 e 30 dias.

**Resposta.**
- `200` · `application/json` de [`PainelResumo`](#painelresumo).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/painel/resumo?dias=30 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"acessos": 1, "usuarios_ativos": 1, "convites_pendentes": 1, "convites_criados": 1, "eventos_seguranca": 1}
```

### GET /painel/acessos-por-dia

Conta os acessos por dia no período escolhido.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
- `dias` no consulta · inteiro (`7` ou `30`) · mínimo `7` · máximo `30` · padrão `30` · opcional.
- A função de consulta aceita os períodos de 7 e 30 dias.

**Resposta.**
- `200` · `application/json` de lista de [`PainelAcessosDia`](#painelacessosdia).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.
- `422` · Campo ou combinação de valores fora das regras.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/painel/acessos-por-dia?dias=30 HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

[{"dia": "2026-12-01", "acessos": 1}]
```

### GET /painel/ultimo-acesso

Mostra o último acesso de cada usuário listado pelo painel.

**Acesso.** `gestor`.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de lista de [`PainelUltimoAcessoItem`](#painelultimoacessoitem).

**Erros.**
- `401` · Sessão ausente, expirada ou prova de identidade recusada.
- `403` · O papel, o escopo ou a verificação exigida não permite a operação.

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/painel/ultimo-acesso HTTP/1.1
Host: crm.tschmid.com.br
Cookie: __Host-crm_sessao=<sessão fictícia>
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

[{"usuario_id": "11111111-1111-4111-8111-111111111111", "email": "ana@exemplo.com", "nome": "Corretora Exemplo", "papel": "exemplo", "ultimo_acesso_em": null}]
```

## Campos dos modelos

Em respostas, “obrigatório” indica um campo definido como sempre presente no contrato. O tipo nulo indica que o campo pode vir com o valor `null`.

#### PainelAcessosDia

- `dia` (texto (date); obrigatório).
- `acessos` (inteiro; obrigatório).

#### PainelResumo

- `acessos` (inteiro; obrigatório).
- `usuarios_ativos` (inteiro; obrigatório).
- `convites_pendentes` (inteiro; obrigatório).
- `convites_criados` (inteiro; obrigatório).
- `eventos_seguranca` (inteiro; obrigatório).

#### PainelUltimoAcessoItem

- `usuario_id` (texto (uuid); obrigatório).
- `email` (texto; obrigatório).
- `nome` (texto; obrigatório).
- `papel` (texto; obrigatório).
- `ultimo_acesso_em` (texto (date-time) ou nulo; obrigatório).

## Regras de negócio

O banco confere a permissão do gestor. Os indicadores usam janelas de 7 ou 30 dias.

Specs do módulo.

- [015 · Painel gestor](../specs/015-painel-gestor.md)
