# Spec 058 — Conferência do Bradesco pelas linhas guardadas

- **Status:** implementada (API; sem tela e sem trava nas Metas)
- **Issue:** #528
- **Tamanho (/maestro):** crítica (números de dinheiro)
- **Autor / data:** Claude (t062c) — 2026-12-24

## Objetivo
Dar ao gestor um segundo cálculo dos números do Bradesco, refeito das linhas guardadas no banco, para ver se produção, Prêmio Aceito e Metas batem entre si. Segue as situações da spec 053.

**Limite da prova:** vai do banco às Metas. **Não** prova que o arquivo original foi lido certo: o banco já traz o resultado da leitura, e o original não é guardado.

## Regras de negócio
1. Entram só as importações **ativas** do Bradesco (BI, Mapa e Prêmio Aceito). Prévia, descartada e substituída ficam fora.
2. O cálculo tem SQL próprio e não usa os importadores, as consultas da tela nem o robô. Dinheiro em `Decimal`.
3. O que cada medida compara:

| Medida | `refeito` | `publicado` | `guardado` (terceira ponta) |
|---|---|---|---|
| `producao` (período × produto; BI e Mapa) | soma de `producao_corretor.realizado` | `producao_grupo.realizado` | `resumo.soma`, só em ano/total |
| `metas` (mês × segmento; só BI) | `producao_grupo` do mês | `metas_acumulados` | `metas_leituras_coleta` |
| `premio_aceito` | soma de `premio_aceito_parcelas`, com ou sem corretora vinculada | soma de `premio_aceito_corretor` | `resumo.soma` |
| `premio_aceito_parcelas` (quantidade) | parcelas contadas | soma de `premio_aceito_corretor.parcelas` | `resumo.parcelas` |
| `comissao`, `cancelamento` | — | — | — (o arquivo não traz: sempre `sem_prova`, `fora_do_arquivo`) |

4. `diferenca` = refeito − publicado; `diferenca_guardado` = publicado − guardado. As duas vêm sempre que as pontas existem, inclusive dentro da folga.
5. **Folga:** 1 centavo por linha somada, no máximo R$ 0,99; zero para quantidade. A importação não exige igualdade exata (aceita o maior entre R$ 1,00 e 0,1% do total), por isso a folga não é zero. Onde os dois lados são cópia ou soma exata do que já está no banco (Metas, Prêmio Aceito por corretora, total do ano × resumo), é uma linha só: 1 centavo no total.
6. **Situações:**
   - `confere`: as três pontas existem e batem.
   - `diverge`: passou da folga. Motivos: `diferente` (refeito × publicado), `guardado_diferente` (só a terceira ponta difere), `arredondamento_possivel` e `dentro_da_tolerancia_da_importacao` (passou da folga, mas a importação aceitaria). Os dois últimos só existem em `producao`.
   - `arredondamento_possivel`: nenhum realizado do arquivo (corretoras e grupo) tem centavos e a diferença, em módulo, é no máximo 0,5 × (linhas somadas + 1). Tem prioridade sobre `diferente` e `dentro_da_tolerancia_da_importacao`, mas não sobre `guardado_diferente`. Continua `diverge`, com a diferença à vista e a mesma folga: diz que o arredondamento explica o valor, não que foi ele.
   - `parcial`: as duas pontas que existem batem e a terceira não existe: `resumo_nao_cobre` (mês e segmentos), `resumo_ausente` (resumo antigo, sem a soma) ou `metas_em_conferencia` (a leitura das Metas está em modo conferência e não vai para o acumulado).
   - Em modo conferência nada foi publicado: `publicado` vem nulo, o valor lido vem em `guardado`, e a divergência sai como `guardado_diferente`, sem as diferenças calculadas.
   - `sem_prova`: `sem_dado`, `fora_do_arquivo`, `sem_acesso_metas`, `leitura_ausente`, `acumulado_ausente`, ou o motivo com que a leitura das Metas ficou pendente ou foi ignorada (migração 0044, mais `falha`; motivo desconhecido vira `leitura_pendente`). `manual_existente` também vale quando o comercial regrava à mão, depois da leitura, o acumulado do mesmo dia.

## Limites conhecidos
- **Segmento preenchido pela importação:** no BI de 9 colunas, o segmento que falta no grupo é preenchido com a soma das corretoras (`completar_segmentos`). O banco não marca essas linhas, então nelas `producao` compara a soma com ela mesma e bate sempre.
- **Corretora fora da lista ou linha de total:** o banco guarda só as linhas lidas, sem registro do que ficou fora. Não dá para provar que a diferença é legítima, então ela sai como `diverge`, com o valor à vista.
- **Folga em listas longas:** o teto de R$ 0,99 faz R$ 1,00 alterado sempre divergir. Em troca, uma lista com muitas linhas pode sair `diverge` só por arredondamento; a diferença fica visível e, em arquivo sem centavos, o motivo é `arredondamento_possivel`.

## Modelo de dados
Nenhuma tabela nova. Migração 0105: função `producao_parcelas_conferir()` (SECURITY DEFINER, `search_path` fixo, STABLE), que devolve `importacao_id`, soma e quantidade de parcelas das importações ativas. `crm_app` segue sem SELECT em `premio_aceito_parcelas`. Reversível: a descida remove só a função.

## Contrato da API
| Método | Rota | Permissão | Request (schema) | Response (schema) | Erros |
|---|---|---|---|---|---|
| GET | `/producao/bradesco/conferencia` | gestor | — | `ImportacaoConferida[]` | 401, 403 |

Calculado na hora, sem gravar.

## Telas
- Nenhuma nesta entrega.

## Casos de borda
- Importação ativa sem linhas → medidas em `sem_prova`, nunca `confere`.
- Gestor que não edita Metas → medida `metas` em `sem_prova`, `sem_acesso_metas`, sem revelar se a leitura existe.
- Leitura das Metas pendente → `sem_prova` com o motivo; não é divergência.

## Permissões
- Só gestor, no próprio tenant, sob a RLS de quem pergunta. A função repete a verificação de papel e tenant.

## Dados pessoais envolvidos
- Nenhum na resposta, no erro ou no log: só identificador da importação, códigos e totais. Nunca nome de corretora ou segurado, documento, apólice ou nome do arquivo.

## Fonte de dados
- Tabelas da Produção (spec 007) e das Metas (spec 021e).

## Critérios de aceite
- **Dado** R$ 1,00 alterado em qualquer das tabelas comparadas **quando** a rota é chamada **então** a medida sai `diverge`.
- **Dado** uma importação substituída **então** ela não aparece.
- **Dado** administrativo ou comercial **então** 403; **dado** outro tenant **então** nada aparece.

## Fora do escopo
- Tela, trava nas Metas, arquivo de prova sem nomes, quantidade de itens do BI e do Mapa.
