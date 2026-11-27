# Spec 002 — Esqueleto do backend

- **Status:** implementada
- **Issue:** #11
- **Tamanho (/maestro):** pequena
- **Autor / data:** Codex — 2026-11-27

## Objetivo
Estabelecer a base FastAPI para o CRM e versionar seu contrato OpenAPI.

## Regras de negócio
A rota de saúde informa que o processo HTTP está respondendo.

## Modelo de dados
Nenhuma tabela ou migração.

## Contrato da API
| Método | Rota | Permissão | Request (schema) | Response (schema) | Erros |
|---|---|---|---|---|---|
| GET | /health | Sem autenticação | — | 200, HealthOut com status ok | — |
| GET | /openapi.json | Sem autenticação | — | 200, contrato OpenAPI | — |

## Telas
Nenhuma.

## Casos de borda
- Sem variáveis de ambiente, `APP_ENV` assume `development` e `DATABASE_URL` fica indefinida.
- Um contrato versionado desatualizado causa falha nos testes.

## Permissões
As rotas do esqueleto são acessíveis sem autenticação.

## Dados pessoais envolvidos
Nenhum.

## Fonte de dados
O FastAPI gera o contrato OpenAPI a partir das rotas e dos modelos da aplicação.

## Critérios de aceite
- **Dado** o backend em execução **quando** `GET /health` é chamado **então** retorna 200 e `{"status":"ok"}`.
- **Dado** o contrato versionado **quando** os testes rodam **então** seu conteúdo coincide com o OpenAPI gerado pela aplicação.

## Fora do escopo
- Conexão com banco e Alembic (issue #12).
- Regras de negócio do CRM.
