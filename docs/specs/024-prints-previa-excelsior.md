# Spec 024 — Prints da prévia do robô Excelsior

- **Status:** implementada
- **Issue:** #272
- **Tamanho (/maestro):** média (dados da corretora em imagem; migração simples)
- **Autor / data:** Claude — 2026-12-11

## Objetivo
Na etapa "preparar", o robô da Excelsior tira prints da página da seguradora já preenchida. O
gestor confere os prints no painel do pedido, junto da tabela "Como será enviado", antes de
clicar em "Confirmar envio".

## Regras de negócio
1. Um PNG por etapa, depois de preencher e antes de avançar: `documento` (antes do Tab que
   consulta o CNPJ), `empresa` (antes de "Próximo"), `fiscal_bancario`; mais `final`, parado
   antes de "Finalizar". A captura cobre a página inteira (#370).
2. As travas continuam: o preparar nunca clica em "Finalizar" nem em "Confirmar envio".
3. Nova tentativa (falha transitória) apaga os prints da anterior. Na falha final (revisão
   manual, desde 12/12) ficam os prints já tirados mais `falha`, a tela no momento da falha; o
   painel mostra as miniaturas com o porquê (frase por motivo e `diagnostico.explicacao_pt`).
   Bloqueio, erro e "já cadastrado" apagam os prints parciais na hora.
4. (Substituída pela spec 031, seção "Prints sem máscara", #370.) Só o gestor vê os prints: o administrativo vê a prévia mascarada, e um print não tem como ser
   mascarado.
5. O print só sai da última preparação do par, com a prévia pronta e não expirada, ou em revisão
   manual concluída há menos de 24 h (migração 0051).
6. Retenção: 24 h, igual à prévia. A rota recusa assim que `expira_em` passa; o worker (a cada
   minuto e ao subir) e o expurgo (`app.cadastros.expurgo`) apagam as pastas com mais de 24 h.
   A execução expurgada (12 meses) já não tem prints em disco.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| robo_execucoes | prints | text[] | sim | nomes das etapas, na ordem; 1 a 10 itens `[a-z0-9_]`; RLS da tabela (só `crm_owner`) |

Migração 0048: coluna nova e função `cadastro_ler_prints(uuid)` (SECURITY DEFINER, EXECUTE só
para `crm_app`). Reversível: o downgrade apaga a função e a coluna.

Os PNG ficam em disco: `$CRM_RAIZ/robo-prints/<execução>/<n>.png` (padrão
`~/.local/state/crm`, o mesmo de `uploads`), pasta 0700 e arquivo 0600.

## Contrato da API
| Método | Rota | Permissão | Request (schema) | Response (schema) | Erros |
|---|---|---|---|---|---|
| GET | /cadastros/pares/{id}/previa | gestor, administrativo | — | `ExecucaoRobo` com `prints` (só gestor) | 401, 403, 404 |
| GET | /robos/execucoes/{id}/prints/{n} | gestor | id uuid, n 1..10 | `image/png`, `Cache-Control: no-store` | 401, 403, 404, 422 |

## Telas
- Painel do robô no pedido, com "Prévia pronta": miniaturas por etapa acima da tabela; o clique
  abre o print grande num modal (Esc fecha; alt "Etapa N"). Carregadas com fetch autenticado e
  blob URL, revogadas ao sair. Print que falhar mostra "print indisponível".

## Casos de borda
- Outro tenant ou execução inexistente → 404.
- `n` fora de 1..10 ou id que não é uuid → 422; `n` além da lista ou arquivo ausente → 404.
- Prévia expirada ou nova preparação do mesmo par → 404 para os prints antigos.
- Falha ao gravar um PNG (disco) → aviso no log, sem parar a preparação; o print fica fora da lista.
- Execuções anteriores a esta spec → `prints` nulo, painel sem miniaturas.

## Permissões
- Ler: só gestor, no tenant da sessão (`cadastro_ler_prints`). Ninguém grava pela API: só o worker
  (`crm_owner`).

## Dados pessoais envolvidos
- Os prints mostram dados da corretora (CNPJ, contato, banco, PIX) sem máscara; acesso só do
  gestor, retenção de 24 h, nunca no banco nem no log (o log leva só o id da execução).
- Testes usam a página falsa local e PNGs fictícios; nada é commitado.

## Fonte de dados
- Página da Excelsior aberta pelo robô (em testes, `tests/fixtures/excelsior_falsa`).

## Critérios de aceite
- **Dado** uma preparação bem-sucedida **quando** o robô termina **então** `prints` tem
  `documento, empresa, fiscal_bancario, final` e há um PNG para cada.
- **Dado** a prévia pronta **quando** o gestor abre o painel **então** vê as miniaturas e amplia
  cada uma; o administrativo não vê miniaturas.
- **Dado** a prévia expirada **quando** se pede um print **então** a API responde 404.

## Fora do escopo
- Print da página inteira (full page), marcação dos campos no print, prints do "finalizar".
