# Auditoria do robô de produção da Justos

Issue #477. Medição de 22/12/2026 sobre o código `4f7bff9` (banco na revisão 0088). Só leitura: nada foi corrigido, publicado ou gravado. Este documento não traz valores, contagens comerciais nem identificadores.

## Resumo

1. A consulta que o robô lê (`consulting/production`) não tem campo de situação. O cancelamento está em outra consulta da mesma tela, `consulting/policies`, que o robô não lê.
2. Quando uma apólice anual é cancelada, o total de parcelas (`installment.total`) aparece reduzido às parcelas cobradas. O robô calcula "parcela 1 × total", então a emissão cai sozinha, sem registro de ajuste.
3. Por isso, um desconto de cancelamento somado ao cálculo atual descontaria duas vezes. É preciso guardar antes o total original de cada apólice.
4. Fora isso, os números gravados conferem com o portal em todos os meses de 2026, dia a dia.

O item 2 é uma inferência forte, não uma mudança observada ao vivo. A seção 3 traz a prova e o que falta.

## 1. Passo a passo e falhas

O timer `crm-leitura-portais` roda de segunda a sexta às 7h30 e 10h30 e chama `app.cli leitura-portais`. A renda da Justos é a última etapa, na mesma trava do Chrome.

| Etapa | Código | Se falhar |
|---|---|---|
| Trava do Chrome | `cadastros/leitura_portais.py:308` | `chrome_ocupado`: sai com código 1, sem batimento e sem aviso (`except` em L336) |
| Reserva da tentativa | `justos/coleta.py` `_iniciar` | Até 2 tentativas por dia; dia já concluído é pulado |
| Sessão | `cadastros/listas.py` `ler_na_aba`, `_ler` | Vencida: vai ao login uma vez por dia; captcha ou código ficam na tela para uma pessoa |
| Leitura dos meses desde 04/2025 | `justos/coletor.py` `_LER_MES` | 401/403 lidos viram `navegador_sem_login`; queda de rede vira `erro_portal`, sem nova tentativa (L57) |
| Conferência do mês | `coletor.py` `_conferir` | Contagem ou soma diferente do resumo, ou chave repetida: recusa tudo |
| Apuração | `coletor.py` `apurar` | Qualquer recusa em qualquer mês derruba a coleta inteira |
| Gravação e publicação | `justos/coleta.py` `_gravar` | Transação única: ou grava tudo ou nada |
| Aviso | `coleta.py` `rodar` | `justos_login`, `justos_falha`, `justos_corretoras`, `justos_provisorio`; a posição anterior continua valendo |

## 2. O que o portal oferece

### `GET /consulting/production` (lida)

Topo: `data`, `summary`, `meta`. Filtros: `month`, `search`, `partner`, `moved_from`, `moved_to`.

Campos de cada linha: `amount_paid_by_customer`, `commission`, `id`, `installment.current`, `installment.total`, `insured_name`, `iof`, `leg`, `moved_at`, `partner.cpf_cnpj`, `partner.legal_name`, `partner.slug`, `plate`, `policy_origin`, `policy_uuid`, `policy_valid_from`, `signed_premium_base`.

- `leg`: `annual`, `monthly`. `policy_origin`: `new`, `renewal`.
- `summary`: `bilhetes_issued`, `filtered_gross`, `is_provisional`, `month`, `rate`, `signed_premium_base_total`, `statement_gross`.
- Estorno aparece só como `signed_premium_base` negativo. Nos 21 meses lidos, só em mensais; nenhuma linha anual negativa.
- `id` é único por linha e não é usado na checagem de repetição.
- `bilhetes_issued` é igual a "mensais positivas + anuais na parcela 1" em todos os meses, o que confirma a definição de emissão.

### `GET /consulting/policies` (não lida)

Parâmetros: `created_from`, `created_to`, `page`, `per_page`, `statuses[]`, `installments_overdue`. A tela abre com os últimos 30 dias. `policy_uuid` casa com o da produção.

| Campo | Valores | Texto da tela |
|---|---|---|
| `status` | `active`, `suspended`, `inactive` | Ativa, Suspensa, Cancelada |
| `inactivation_reason` | `endorsement`, `non_payment`, `expired`, vazio | Endosso, Inadimplência, Vigência encerrada |
| `payment_status.reason` | `overdue`, `suspended`, `non_payment`, vazio | |
| `operational_status` | `payment_failed`, `pending_driving_test`, vazio | |
| `valid_until` | data | Data de cancelamento |

Outros campos: `uuid`, `partner.*`, `insured.*`, `policy_type`, `valid_from`, `installments_overdue`, `payment_status.is_blocked`, `amount_paid_cents`, `renewed_months`.

`inactive` não basta para dizer "cancelada". A maioria das anuais inativas só chegou ao fim da vigência (365 dias), muitas com motivo vazio, e o contador "canceladas" do portal inclui essas.

### Outros eventos

| Evento | Como aparece |
|---|---|
| Endosso | Motivo `endorsement`; na maioria sem apólice sucessora, isto é, endosso de cancelamento. Alguns mudam o valor da parcela sem encerrar a apólice |
| Substituição | Sem ligação explícita; só por inferência (apólice nova do mesmo veículo logo após o endosso) |
| Recusa | Em propostas (`rejection_reasons`) e renovações; não chega à produção |
| Reativação | Sem evento próprio; só o `status` voltando a `active`. Nenhum caso observado |
| Atraso | `overdue` e `suspended`; não é cancelamento |

`GET /consulting/policies/:uuid/bilhetes` traz `VALID` e `INVALIDATED` ("Substituído"), sem valor devolvido. Existem ainda `dashboard`, `commission`, `proposals`, `renewals`, `cotacoes` e `brokerages/:id`.

## 3. O total de parcelas muda no cancelamento

`coletor.py:246` usa `emissao.parcela[1]`, o total que o portal informa **hoje**, também nas linhas antigas.

- Ativas e encerradas no fim natural têm quase sempre total 1, 4 ou 10.
- Canceladas antes do fim têm total de 1 a 9, quase sempre igual ao número de parcelas cobradas. Exceções têm uma parcela a mais.
- Nas anuais emitidas em 2026 e canceladas, o valor contado é igual ao já cobrado, centavo a centavo.
- Duas suspensas também mostram o total igual às cobradas mais uma.

Falta observar uma apólice antes e depois do cancelamento, porque o banco só guarda totais por dia.

Consequências:

- em mês aberto, o prêmio "emitido" diminui sem ajuste nem aviso;
- em mês fechado, o valor publicado fica bruto e a posição nova fica menor;
- o total original não pode mais ser recuperado pelo portal depois do cancelamento;
- o detalhe por corretora de mês fechado será congelado já reduzido (`justos/corretoras.py` `_para_mes_fechado`).

## 4. Critério proposto

Definições: `p1` é o prêmio da parcela 1; `N0`, o maior total de parcelas já visto para a apólice; `N`, o total atual.

| Medida | Anual | Mensal |
|---|---|---|
| Emitida | `p1 × N0`, no mês da parcela 1 | primeira cobrança, no mês dela |
| Cancelada | `p1 × (N0 − N)`, se `status = inactive` e `valid_until < valid_from + 1 ano` | primeira cobrança, só se devolvida por linha negativa |
| Líquida | emitida − cancelada | emitida − cancelada |

- O mês do cancelamento é o da primeira detecção. `valid_until` pode ser retroativo.
- `expired`, fim natural, `suspended`, `overdue` e parcela ausente não descontam.
- Mensal que deixa de renovar não desconta. Devolução de cobrança posterior só reduz comissão.
- `N0` desconhecido (já cancelada na primeira leitura): mostrar só a líquida e marcar "a conferir".
- À vista cancelada: o portal dá a data, não o valor devolvido. Marcar "a conferir", sem descontar.
- Guardar o cancelado como saldo por apólice. Leitura repetida não soma de novo; volta a `active` zera o saldo.
- Endosso com sucessora do mesmo veículo: tratar como substituição e exibir à parte.
- Guardar `N0` exige uma chave por apólice. Proposta: HMAC do `policy_uuid` com segredo do servidor, `p1`, `N0`, situação e saldo. Isso muda a regra de privacidade da spec 046 e precisa de aprovação.

## 5. Conferência com o portal

- Emissões, prêmio, movimentação e comissão recalculados por código independente: iguais ao banco nos 12 meses de 2026, e iguais dia a dia em prêmio e quantidade.
- Soma das linhas igual ao resumo do portal em todos os meses.
- Total por corretora, pelo filtro `partner` do portal: quantidade de linhas e prêmio iguais em todas as corretoras e em todos os meses de 2026. A comissão difere em até 2 centavos por corretora, por arredondamento. No mês provisório, a comissão por linha vem vazia e não pôde ser comparada. O detalhe gravado pelo robô ainda não existe; foi conferida a soma das linhas, não a saída de `detalhar`.
- Diferença de regra: a produção das Metas usa o prêmio cheio na emissão; a movimentação do portal soma parcelas. Não são comparáveis.

## 6. Achados

| # | Gravidade | Achado | Onde | Muda dinheiro |
|---|---|---|---|---|
| 1 | Crítica | Total de parcelas atual usado como se fosse o da emissão | `justos/coletor.py:246` | Sim |
| 2 | Alta | Situação da apólice não é lida; cancelamento invisível | `justos/coletor.py:35` | Sim |
| 3 | Alta | Anuais ativas sem parcela 1, e anuais ativas sem linha nenhuma, ficam fora; o segundo grupo nem vira pendência | `justos/coletor.py:240` | Sim |
| 4 | Alta | Mês fecha sem a última leitura quando o dia 1 cai em fim de semana, ou se o notebook estiver desligado em feriado | `deploy` (timer), `metas/motor.py:46` | Sim |
| 5 | Média | Estorno anual repetindo apólice e parcela, ou parcela 1 em outro mês, recusa a coleta inteira | `justos/coletor.py:202`, `:238` | Indireto |
| 6 | Média | Defeito em um mês antigo impede atualizar o atual | `justos/coletor.py` `apurar` | Indireto |
| 7 | Média | Falha de rede sem nova tentativa; bloqueio por excesso de consultas aparece como "fora do ar" | `justos/coletor.py:57` | Não |
| 8 | Média | `chrome_ocupado` não bate batimento nem avisa | `cadastros/leitura_portais.py:336` | Não |
| 9 | Média | `adjustment_cents` fixo em zero, com tela que fala em ajustes (textos na #476) | `justos/coletor.py:267`, `:277` | Não |
| 10 | Média | Detalhe por corretora de mês fechado congela o valor já reduzido | `justos/corretoras.py:118` | Sim, por corretora |
| 11 | Baixa | Primeira cobrança mensal devolvida continua contada | `justos/coletor.py:248` | Sim |
| 12 | Baixa | Bilhetes mensais válidos sem linha de produção: conferir com a Justos | portal | Comissão |
| 13 | Baixa | Parcela que muda de valor por endosso não altera a emissão | `justos/coletor.py:246` | Regra a decidir |
| 14 | Baixa | Comercial vê a data da posição, mas não que a coleta falhou | `JustosVisaoGeral.tsx` | Não |
| 15 | Baixa | `docs/portais/justos.md` não descreve produção nem apólices | `docs/portais/justos.md` | Não |

## 7. Falhas provadas com dados fictícios

Script temporário, fora do commit, sem banco, chamando `extrato` e `apurar`:

| Caso | Resultado |
|---|---|
| Estorno anual, mesma parcela, mesmo mês | recusa tudo: `linha_repetida` |
| Estorno anual da parcela 1 em outro mês | recusa tudo: `parcela_1_repetida` |
| Linha repetida em 2025 | impede o mês atual: `linha_repetida` |
| Total de parcelas passa de 10 para 2 | emissão cai para um quinto, ajuste zero, nenhum aviso |
| Primeira cobrança mensal devolvida, no mesmo mês ou no seguinte | continua contada inteira |
| Anual que só aparece da parcela 2 em diante | fora da produção, uma pendência |
| Mesma apólice anual e mensal | recusa tudo: `apolice_anual_e_mensal` |
| Data vazia em mês antigo | recusa tudo: `formato_novo` |

Dia 1 em fim de semana nos próximos dois anos: 01/05 e 01/08/2027; 01/01, 01/04, 01/07 e 01/10/2028. Em 01/01/2027, sexta e feriado, o timer roda, mas depende do notebook ligado.

## 8. Privacidade

- Nome e placa vêm na resposta, mas o JavaScript do robô não os devolve ao Python. CPF de corretora pessoa física vira `pf`.
- O token é lido na página e não sai dela. `policy_uuid` fica só em memória, com `repr=False`.
- Consulta agregada ao banco: nenhum padrão de UUID, placa ou CPF no conteúdo gravado.
- Logs e avisos têm só contagens e códigos. O código da coleta da Justos não tira prints.
- O CNPJ da corretora é gravado, como previsto na spec.

## 9. Tela

- "Ajustes e cancelamentos" e "Prêmio emitido, já com os ajustes" sugerem um desconto que não existe. As colunas Produção e Prêmio emitido são sempre iguais. A #476 já trata os textos.
- Horário da última coleta e falha estão visíveis para o editor de Metas. O comercial vê só a data da posição.
- O total do ano usa a posição mais recente, não a publicada, e pode cair sem explicação (achado 1).

## 10. Não verificado

- Coleta automática de 23/12 às 7h30: ainda não ocorreu.
- Mudança do total de parcelas observada ao vivo.
- Reativação: nenhum caso nos dados.
- Motivo das apólices ativas sem produção: só a Justos responde.
- Logs antigos do serviço: o journal não tem registros da unidade; o histórico veio do banco.

## 11. Ordem sugerida

1. Guardar por apólice `p1`, `N0` e situação, lendo `consulting/policies`. Cada cancelamento anterior a isso perde o total original.
2. Calcular emitida, cancelada e líquida pela seção 4, com teste de desconto duplo.
3. Cobrir o fechamento em fim de semana e feriado.
4. Transformar anual ativa sem produção em pendência visível.
5. Aceitar estorno anual e isolar defeito de mês antigo já fechado.
6. Nova tentativa espaçada na rede, motivo próprio para bloqueio e aviso de `chrome_ocupado`.
7. Textos da tela e documentação do portal.

## 12. Situação em 23/12/2026

Os números foram recalculados por um segundo script independente, escrito sem ver o primeiro: iguais nas quatro medidas dos 12 meses e linha a linha nas anuais canceladas. A única diferença foi de escopo: o segundo também lista anuais canceladas sem nenhuma linha no extrato, que não entram na produção.

| Achado | Onde está |
|---|---|
| 1, 2, 9, 10 e 11 | #474 (emitida, cancelada e líquida; spec 052) |
| 4 | #488 (última leitura até o primeiro dia útil) |
| 5, 6, 7 e 8 | #490 |
| 3 e 13 | #491 |
| 12 | pergunta à Justos |
| 14 | #475 (tela por corretora) |
| 15 | este documento, seção 2 |
