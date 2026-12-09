# Disponibilidade
> resumo: Sinal de que o processo HTTP responde.

### GET /health

Confirma que a aplicação conseguiu responder à requisição. A rota dispensa consulta ao banco.

**Acesso.** Sem sessão do CRM.

**Parâmetros e corpo.**
A rota dispensa parâmetros e corpo.

**Resposta.**
- `200` · `application/json` de [`HealthOut`](#healthout).

**Efeitos.** Operação de consulta.

**Exemplo fictício de requisição.**

```http
GET /api/health HTTP/1.1
Host: crm.tschmid.com.br
```

**Exemplo fictício de resposta.**

```http
HTTP/1.1 200
Content-Type: application/json

{"status": "ok"}
```

## Campos dos modelos

Em respostas, “obrigatório” indica um campo definido como sempre presente no contrato. O tipo nulo indica que o campo pode vir com o valor `null`.

#### HealthOut

- `status` (texto; obrigatório).

## Regras de negócio

A rota retorna o estado do processo HTTP. A implementação responde diretamente com `status: ok`.

Specs do módulo.

- [002 · Backend esqueleto](../specs/002-backend-esqueleto.md)
