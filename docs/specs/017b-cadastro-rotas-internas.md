# Spec 017b — Cadastro nas seguradoras: rotas internas (F1b)

- **Status:** aprovada (detalha a spec 017, aprovada no PORTÃO 1 em 2026-12-07)
- **Issue:** #117
- **Tamanho (/maestro):** crítica (dados pessoais e bancários, permissões)
- **Autor / data:** orquestrador (Claude) — 2026-12-07
- **Depende de:** 017a (migração 0017, PR #115)

## Objetivo

Rotas internas do CRM (`/api/cadastros/*`, sessão + papel interno) sobre as tabelas e funções da 0017. Não há tela nesta fase; a tela é a F1c. A promoção para a carteira quando o par fica `concluido` (regra 17) fica numa tarefa à parte, a F1b2.

## Regras

- Toda escrita passa pelas funções da 0017 (`cadastro_mudar_status`, `cadastro_registrar_aviso`, `cadastro_salvar_config` e `cadastro_ler_bancarios`). Nenhum `UPDATE` direto pela rota.
- Permissões por papel (D4) vêm do RLS e das funções. A rota responde **403** quando o papel não pode e **404** quando o recurso não existe ou é de outro tenant. Os dois casos têm o mesmo corpo, para não revelar se o recurso existe.
- **Erros das funções:**
  - transição inválida: **409** `{codigo:"transicao_invalida"}`;
  - validação: **422**, só com o nome do campo e nunca com o valor;
  - permissão (`42501` ou `insufficient_privilege`): **403**.
- **Dados bancários e aceites:** `Cache-Control: no-store`. Nunca aparecem em log; reusar o mascaramento de `app/logs.py`.
- **OpenAPI:** atualizar `backend/openapi.json` (`uv run python -m scripts.export_openapi`) e `frontend/src/api/schema.d.ts` (`pnpm gen:api`).

## Contrato

| Método | Rota | Papéis | Retorno |
|---|---|---|---|
| GET | `/api/cadastros/pares?status=&seguradora=&desde=&ate=&q=&pagina=` | todos os internos | `{itens:[{par_id, pedido_id, protocolo, cnpj, razao_social, seguradora, status, atualizado_em, corretor_avisado_em, duplicado}], total}`; `q` busca CNPJ (dígitos), razão social ou protocolo; 50 por página |
| GET | `/api/cadastros/pedidos/{id}` | todos os internos | pedido (sem `token_hash`) + pares + histórico de cada par; `aceite` e `documentos` (metadados) só para gestor/administrativo; para o comercial esses campos vêm `null` |
| GET | `/api/cadastros/pedidos/{id}/bancarios` | gestor, administrativo | dados completos via `cadastro_ler_bancarios` (auditado), `no-store` |
| POST | `/api/cadastros/pares/{id}/status` | gestor, administrativo | `{para, observacao?}` → par atualizado + última entrada do histórico |
| POST | `/api/cadastros/pares/{id}/aviso` | gestor, administrativo | `{em, observacao?}` → par atualizado |
| GET | `/api/cadastros/config` | todos os internos | lista por seguradora: `requisitos`, `versao`, `disparo_automatico`, `envio_real_ativo`; `valores_fixos` só para gestor |
| PUT | `/api/cadastros/config/{seguradora}` | gestor | `{valores_fixos, requisitos}` → nova versão |
| GET | `/api/cadastros/resumo` | todos os internos | contagem por status × seguradora (base da F5) |

Escritas exigem o cabeçalho `X-Requested-With: crm`, como as rotas atuais.

## Critérios de aceite (`backend/tests/test_cadastro_api.py`)

- Lista com filtros e paginação. O comercial vê a lista, mas recebe 403 em `/bancarios`. O administrativo vê `/bancarios`, e a leitura fica registrada em `auditoria_cadastro`.
- Mudança de status válida retorna 200, com o histórico. `pendente` → `concluido` retorna 409. O comercial recebe 403.
- O tenant B não vê o pedido do tenant A: 404, com o mesmo corpo do inexistente.
- O PUT de config pelo administrativo retorna 403. Pelo gestor, a versão sobe.
- Nenhuma resposta 422 e nenhuma linha de log contém e-mail, telefone, conta ou chave PIX dos dados fictícios. Há teste que captura o log.
- `test_openapi` verde, com o snapshot atualizado.

## Fora do escopo

- Telas (F1c).
- Promoção para a carteira (F1b2).
- Rotas públicas (F2b).
- Atribuir responsável ao par, que exige uma função nova e entra na F1c se a tela pedir.
