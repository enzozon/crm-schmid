# Spec 050 — Produção MAPFRE em homologação

- **Status** — primeira etapa de homologação
- **Tamanho** — crítica
- **Autor / data** — Codex, 2026-12-22

## Objetivo

Receber os agregados do bot de produção MAPFRE pelo CRM e disponibilizar a posição oficial da competência. Uma coleta parcial continua visível como tentativa e preserva o último total completo.

## Regras de negócio

1. O pacote representa o escopo **Todos** do operador, do primeiro dia da competência até a data final solicitada. Cada importação é uma posição acumulada, com totais diários por data de emissão e prêmio líquido em centavos.
2. Uma posição completa exige conciliação de todos os documentos da exportação. A quantidade de propostas, as linhas verificadas, as emissões do período, as apólices distintas e o total em centavos precisam fechar. O pacote parcial pode registrar um subtotal em conferência.
3. O identificador de execução é único por assessoria. Reenviar a mesma execução com o mesmo pacote retorna a posição existente. Reusar o identificador para conteúdo diferente retorna conflito.
4. A consulta oficial escolhe uma única coleta completa por competência. Ganha o maior corte e, entre coletas com o mesmo corte, a mais recente pelo horário da coleta. O CRM não soma posições. Um reprocessamento com corte menor ou horário mais antigo no mesmo corte preserva a posição oficial mais abrangente ou mais nova.
5. A última tentativa é consultada separadamente da posição oficial. Uma competência com somente tentativas parciais tem a posição oficial vazia.
6. O contrato é para agregados. O bot confere os kits e o CSV localmente antes de classificar a coleta.

## Modelo de dados

A migração 0085 cria `producao_mapfre_coletas`. Cada execução guarda a assessoria, a competência, os horários, o gestor que importou e o pacote agregado. O banco usa chave primária por assessoria e execução. As consultas da posição oficial e da última tentativa têm índices próprios. O downgrade exige confirmação quando há dados.

## Contrato da API

| Método e rota | Permissão | Comportamento |
| --- | --- | --- |
| POST /producao/mapfre/coletas | Gestor | Registra ou retorna uma execução idempotente |
| GET /producao/mapfre?competencia=AAAA-MM-01 | Gestor e administrativo | Retorna posição oficial e última tentativa |

Os papéis e o tenant são obtidos da sessão existente. A RLS também aplica a separação quando o banco é acessado por `crm_app`.

## Tela

Produção → MAPFRE permite escolher a competência e consultar o último total completo. A tentativa parcial aparece como aviso. O gestor pode importar um pacote JSON na tela.

## Casos de borda e aceite

- Reenviar duas vezes em paralelo a mesma execução confirma ambas sem criar posição duplicada.
- Uma conferência mais recente com documentos faltando mantém o último total oficial.
- Uma posição completa mais antiga ou com corte menor não regride a oficial.
- Uma posição completa válida com zero emitidas registra produção zero.
- Outra assessoria não enxerga a coleta.
- Payload fora do mês, contagens inconsistentes ou totais em ponto flutuante são rejeitados.

## Fonte de dados

Agregados do bot de produção MAPFRE. O CSV identifica as emitidas e os PDFs dos kits confirmam data de emissão e prêmio líquido. Os exemplos e testes usam dados fictícios. Os dados importados dispensam números de apólice, nomes, arquivos originais e credenciais da MAPFRE.

## Etapas seguintes

Adaptador do pacote no bot, serviço de entrega autenticado, integração no dashboard geral e agenda recorrente em ambiente de homologação. O robô de cadastro MAPFRE tem um fluxo próprio.

[Contrato da API](../api/producao-mapfre.md)
