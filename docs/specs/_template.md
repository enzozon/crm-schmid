# Spec NNN — <título>

- **Status:** rascunho | aprovada | implementada
- **Issue:** #<n>
- **Tamanho (/maestro):** pequena | média | crítica
- **Autor / data:** <quem> — <AAAA-MM-DD>

## Objetivo
<O problema que resolve e para quem. Uma ou duas frases.>

## Regras de negócio
1. <regra>
2. <regra>

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| | | | | |

Migração: <nova tabela / alteração / backfill>; reversível? <sim/não, como>

## Contrato da API
| Método | Rota | Permissão | Request (schema) | Response (schema) | Erros |
|---|---|---|---|---|---|
| | | | | | |

## Telas
- <tela>: <o que mostra, ações, estados vazio/carregando/erro>

## Casos de borda
- <caso> → <comportamento esperado>

## Permissões
- Quem pode ler / criar / editar / apagar; política de RLS aplicada.

## Dados pessoais envolvidos
- <campos pessoais (LGPD)>, finalidade, quem acessa, retenção, mascaramento em logs.
- Dados reais nunca entram no repositório, em fixtures ou em prompts.

## Fonte de dados
- <seguradora / arquivo / API externa>, formato, frequência, exemplo anonimizado em `tests/fixtures/`.
- (N/A se não houver.)

## Critérios de aceite
- **Dado** <contexto> **quando** <ação> **então** <resultado>.
- **Dado** … **quando** … **então** …

## Fora do escopo
- <o que não será feito agora>
