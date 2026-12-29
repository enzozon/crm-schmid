# Spec 067 — Produção do Bradesco pela Consulta Expressa Assessoria

- **Status:** rascunho (parte 1 implementada)
- **Issue:** #660
- **Tamanho (/maestro):** crítica (dinheiro, dados pessoais, migração, integração externa)
- **Autor / data:** claude2 (t150c) — 2026-12-29

## Objetivo
Guardar a produção emitida do Bradesco por corretora a partir da Consulta Expressa Assessoria (Seguros Emitidos, opção TODOS). O portal só mostra 180 dias: o que não for guardado se perde, um dia por dia.

## Regras de negócio
1. Produção = soma do **Líquido** das linhas que contam, em `Decimal`.
2. Sai, nesta ordem (cada linha num só motivo): corretora da lista de códigos fora (configuração, nunca nome no código; zeros à esquerda ignorados); endosso diferente de zero; itens de frota.
3. **Frota** = mesma corretora, Cia, Ramo, Apólice e Endosso com item 0: conta só o item 0, que já é a soma. Dois ou mais itens sem item 0 (o portal às vezes lista só os itens): contam todos, porque o item 0 seria a soma deles, e o resumo diz quantas frotas são. Linha única conta, qualquer que seja o item.
4. O resumo traz soma crua, frota, endosso, corretoras fora e produção; produção = crua − as três.
5. A página é recusada inteira em: cabeçalho diferente; tabela sem corretora ou corretora sem tabela; número de colunas errado; Líquido, Total, data, item ou endosso inválidos; nenhum bloco; linha repetida (corretora, Cia, Ramo, Apólice, Item, Endosso); valor fora da tabela de dados; página cortada. Bloco "Não existem" é válido e vazio.
6. O nome do segurado é descartado na leitura: não é devolvido, guardado nem logado.

## Modelo de dados (proposto, parte 2)
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| `bradesco_consulta_leituras` | id, mes (dia 1º), lida_em, lida_ate, resumo, substituida_em | uuid, date, timestamptz, date, jsonb, timestamptz | só `substituida_em` | índice único parcial (tenant, mes) onde `substituida_em` é nulo |
| `bradesco_consulta_linhas` | leitura_id, corretor_codigo, corretor_nome, cia, ramo, apolice, item, endosso, emissao, liquido, total, fora | …, numeric(14,2), text | só `fora` | único (tenant, leitura_id, corretor_codigo, cia, ramo, apolice, item, endosso) |

As duas com `tenant_id`, `ENABLE` e `FORCE` RLS, teste de isolamento. Gestor lê; só o robô (`crm_robo`) insere e marca `substituida_em`; ninguém apaga. `mes` é o da Data de Emissão. Sem coluna de segurado. Migração reversível; a descida recusa com dados.

## Coleta (parte 3)
- Mensal, **desligada ao nascer**; o gestor liga depois do ensaio.
- Relê os meses cujo dia 1º ainda está dentro dos 180 dias, inclusive o corrente. A primeira coleta pega tudo o que a janela alcança.
- Mês que já não cabe inteiro na janela **nunca é substituído**: vale a última leitura. O mais antigo da primeira coleta fica marcado como parcial.
- Releitura substitui o mês e mantém o anterior no histórico. Página recusada não grava nada. Data de Emissão fora do período pedido: recusa.
- A página salva tem dado pessoal: ler e apagar; nunca vai para o repositório nem para log.

## Comparação (parte 4)
| Fonte | O que mede | Diferença esperada |
|---|---|---|
| Consulta Expressa | emissão, por corretora | sem endosso |
| Mapa de Produção | produção do portal | inclui endosso e negativos |
| Prêmio Aceito | parcelas pagas | outra data e outro valor: não bate mês a mês |

Mostrar as três lado a lado, sem somar. A fonte exibida e as Metas **só mudam depois de o Enzo ver os números**.

## Contrato da API
Definido na parte 4; só gestor, leitura.

## Telas
Parte 4; imagem aprovada antes.

## Permissões
Só gestor, no próprio tenant.

## Dados pessoais envolvidos
- A página traz nome do segurado (descartado) e número de apólice (guardado para achar repetição). Erros trazem só bloco, linha e coluna. Testes só com dados fictícios.

## Limites conhecidos
- Só 180 dias para trás: mês perdido não se recupera.
- Ensaio com as páginas de 03/07 a 28/12/2026, sem gravar: os seis meses bateram ao centavo com a conferência feita à parte.
- Cancelamento e endosso não abatem a produção.
- A coluna Prestação não é lida.

## Partes
| # | Entrega |
|---|---|
| 1 | Leitor puro e testes |
| 2 | Migração, RLS e gravação |
| 3 | Coleta mensal, desligada, e ensaio local sem gravar |
| 4 | Comparação para o Enzo; depois, se aprovado, tela, fonte exibida e Metas |

## Critérios de aceite
- **Dado** uma página válida **então** produção = soma crua − frota − endosso − corretoras fora.
- **Dado** qualquer caso da regra 5 **então** a página é recusada, sem linhas parciais.

## Fora do escopo
Comissão; troca automática da fonte exibida.
