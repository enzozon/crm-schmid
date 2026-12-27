# Spec 052 — Cancelamentos da Justos na produção e nas Metas

- **Status:** regras decididas pelo dono em 23/12/2026; implementada, aguarda ok para o merge
- **Issue:** #474, #489, #557, #491 (valor pago, migração 0101; continua as specs [045](045-renda-justos.md), [046](046-justos-coleta-automatica.md) e [051](051-justos-por-corretora.md))
- **Tamanho (/maestro):** crítica (dinheiro, migração, RLS)
- **Autor / data:** Claude — 2026-12-23

## Objetivo
Mostrar emitida, cancelada e líquida da Justos por mês e ano, e descontar das Metas a apólice cancelada que já tinha contado.

## Regras de negócio
1. **Emitida** = parcela 1 × número **original** de parcelas, no mês da emissão. Mensal = primeira cobrança.
2. **Cancelada** = emitida guardada − o que o extrato comprova que foi pago (#491, decisão do dono em 23/12). Vale para apólice inativa com fim antes do fim do contrato (menos de 355 dias de vigência). **Líquida** = emitida − cancelada.
   - **Pago** = soma das linhas da apólice em todos os extratos, com os estornos. Cada linha positiva é uma parcela paga, também em mês provisório: a parcela em atraso não aparece no extrato ([auditoria](../auditorias/justos-robo-producao.md), seção 3).
   - **Comprovado** só com uma cobrança para cada parcela que o portal mostra, da 1 à última. Falta de parcela, linhas com totais de parcelas diferentes, parcela com valor zero, cobrança repetida sem estorno, linhas da parcela somando mais que a maior cobrança dela (cobrada duas vezes com estorno só parcial), estorno sem a cobrança, mais estornos que cobranças com dois deles iguais (valor e instante: pode ser o mesmo, repetido) ou mês ilegível deixam a apólice a conferir, sem descontar nada, até o extrato provar. Se pagou mais que a emitida, o cancelado é zero.
   - **À vista, ou cancelada sem redução de parcelas** (#557, decisão do dono em 24/12): sai o que o extrato prova que voltou, e só isso. Pagou 1.000 e recebeu 600 de volta, desconta 600. A parcela devolvida e cobrada de novo não voltou. O desconto nunca passa do estorno, do valor pago nem da emitida, e se o pago ainda cobre a emitida é zero. Sem estorno, ou sem o pagamento comprovado de todas as parcelas, fica a conferir, sem desconto. Parcela devolvida com a apólice ativa não desconta. O estorno que já estava no extrato quando esta regra entrou no ar desconta na primeira coleta com ela, no mês corrente, se a apólice contou.
   - **Mês ilegível** (spec 046, regra 15) é o mês com defeito que não seja só de comissão. Do mês da emissão em diante, ele tira a prova mesmo sem linha da apólice ali, porque o estorno pode ter se perdido na leitura. Linha da própria apólice em mês ilegível anterior também não prova. Enquanto ele durar, o registro da apólice de mês fechado fica como está (spec 046, regra 15): nada novo desconta, o que já descontou continua e o motivo "a conferir" só é gravado quando o portal corrige, se ainda faltar prova. Defeito só na comissão não mexe no prêmio, e o desconto segue.
   - **Desconto já feito em mês fechado** não muda pela troca da regra nem por falta de prova. O estorno que aparecer depois entra no mês em que a coleta o vê. O cancelado nunca passa da emitida, e o estorno só desconta quando o pago deixa de cobri-la.
   - **Limite:** se a primeira comparação com a regra nova já encontra um estorno no extrato, não dá para saber se ele veio antes ou depois do fechamento. O desconto do mês fechado fica como está e a apólice segue a conferir, sem prazo. Nem esse estorno nem outro que apareça depois desconta sozinho.
   - **Desconto de mês aberto que perde a prova** (#557, decisão do dono em 24/12): enquanto o mês do desconto não fecha, a devolução entra nele, no mesmo dia do desconto, mesmo depois da virada. Vale para a anual que segue cancelada e para a mensal cujo estorno some do extrato ou que foi cobrada de novo. Se a prova volta, o desconto entra no dia dessa coleta.
   - **Parte em mês fechado e parte em mês aberto** (#557): a parte de mês aberto volta no mês dela, e a de mês fechado fica descontada, com a apólice a conferir. Quando a prova volta, só entra o que passa do que já está descontado.
   - **Some só parte da prova** (#557): a parte sem prova volta no dia em que tinha saído, com o mês dele aberto. Exemplo: duas parcelas de 50 devolvidas e 100 descontados em dezembro; em 02/01 um dos estornos some, dezembro fica com 50 e janeiro não muda. Vale também com redução de parcelas. A queda por parcela paga nova é fato novo e entra no dia da coleta, mesmo se as duas coisas vêm juntas. Com o mês fechado nada volta: o desconto fica inteiro, a conferir.
   - **Em que dia volta** (#557): em cada dia, de cada estorno conta só o menor valor que ele teve daquele dia até hoje. O estorno que some e volta passa a ser do dia em que voltou; o que cresce tem a diferença no dia em que cresceu. Nenhum dia devolve o que outro já devolveu, e o total devolvido nunca passa do que estava descontado. O estorno que some e volta com o mês já fechado continua daquele mês.
   - **Estorno instável** (#557): a apólice com mais de um estorno, em que algum sumiu e voltou, pode sair com o valor errado se o extrato dela muda com o mês aberto. A regra olha a que tem desconto em mês fechado e, mesmo sem ele, a que tem desconto e teve coleta com mês ilegível da emissão em diante. O cálculo segue igual, mas o mês não fecha (spec 046, regra 13) e sai um aviso por conjunto de meses. Uma pessoa confere no portal, despublica, lança o valor à mão e publica de novo; o mês lançado à mão não segura mais. Isso só funciona depois da virada do mês: antes, a leitura não tem outro mês para publicar e a publicação é recusada (409). **Custo:** com o mês lançado à mão, o cancelamento posterior de qualquer venda dele não desconta mais sozinho das Metas (regra 6). Volta também é o valor da parcela que caiu e depois subiu, mesmo com outro número, e a troca: uma parcela cai na mesma coleta em que outra sobe. Não conta como sumiço a coleta em que a apólice não tem nenhuma linha, nem a que tem mês ilegível da emissão em diante. Exceção: tendo havido coleta com esse mês ilegível, o estorno que cai com o mês aberto já segura, mesmo sem voltar, porque o cálculo pode errar o dia da queda. O valor que sobe e depois cai uma vez não é volta. Um estorno só, estorno que entra e fica, e reativação simples não seguram. Falha de um dia do portal com extrato que só cresce também não.
   - **Reativada depois do mês lançado à mão** (#557): a reativação devolve o desconto que o CRM guardou, que pode ser diferente do valor lançado. Por isso, se a apólice teve mês com estorno instável lançado à mão, o mês em que ela é reativada também não fecha, com o mesmo aviso e a mesma saída. Depois que esse mês também é lançado à mão, a coleta seguinte fecha. Uma vez zerado o desconto, outra reativação mais tarde não segura por causa daquele mês. O aviso manda devolver o que foi lançado à mão, não o que o CRM guardou. Vale também com o desconto já zerado no CRM, quando não há o que devolver: o dia vem das provas, na primeira coleta que volta a ver a apólice ativa. Nesse caso só conta o mês lançado à mão dentro do mesmo cancelamento, e não seguram a reativação vista em mês já fechado nem a coleta sem prova, sem a lista ou com mês ilegível da emissão em diante; se uma coleta boa mostra depois a apólice ativa, é ela que segura. Se nenhuma coleta boa vê a apólice ativa até o mês da reativação fechar, ele fecha sem trava, e quem prende, com aviso, é o mês seguinte.
   - **Reativada e cancelada de novo** (#557): a reativação já devolveu o desconto anterior. Uma perda de prova depois disso só mexe no que saiu desde a última vez que o desconto zerou. A conta é por dia: reativada e cancelada de novo no mesmo dia, sem o saldo do dia zerar, é como se não tivesse sido reativada.
   - **Como se separa:** a coleta compara o extrato de hoje com o arquivo de prova (spec 053) da última coleta que explica o desconto guardado. O estorno que mudou só de data não sumiu; o que mudou de valor na mesma parcela perde só a diferença. Sem o arquivo que explica o desconto não dá para separar, e a queda entra no dia da coleta; a parte já presa em mês fechado não se mexe. Se só falta o arquivo do dia do desconto, vale o que a coleta seguinte mostrava. Arquivo que existe mas não abre vale como ausente.
   - **À vista já cancelada na primeira vista** (#557): se o extrato prova o estorno e a venda contou nas Metas, desconta pela regra da à vista, sobre a emitida que contou. Só com o mês da venda aberto. Depois que ele fecha o desconto já feito não aumenta, e a apólice que não tinha desconto segue a conferir.
   - **Desconto antigo nos dois meses:** se a regra anterior descontou a mesma apólice em mês fechado e também em mês aberto, a parte do mês aberto fica como está. Recalcular só ela poderia apagar um estorno verdadeiro.
3. Atraso, suspensão, fim natural e mensal não renovada não descontam. Mensal desconta só se a primeira cobrança for devolvida.
4. **O portal encolhe o número de parcelas ao cancelar.** Por isso o original é guardado na primeira vez que a apólice aparece vigente, e a emitida passa a usar o guardado, nunca o encolhido. É isso que impede o desconto em dobro.
5. **A conferir, sem estimar valor:** já cancelada na primeira vista (original desconhecido), salvo a à vista com estorno provado e o mês da venda aberto (regra 2), à vista cancelada e cancelada sem redução de parcelas quando o extrato não prova o estorno (regra 2), cancelada com pagamento sem prova (regra 2), parcelas mudaram sem cancelamento, primeira cobrança mensal devolvida e cobrada de novo, apólice fora da lista ou do extrato.
6. **Metas:** o cancelamento entra no mês em que a coleta o vê (na mensal devolvida, no dia do estorno, salvo se o mês do estorno já fechou). Desconta se a emissão é do mesmo mês ou se já contou para o mesmo titular. Emissão de mês aberto conta quando a posição gravada a leva para o mês: apólice no extrato e mês sem lançamento manual nem de outro titular. Emissão de mês fechado conta se estava em mês publicado; a apólice ausente da última leitura conferida publicada nesse mês não conta. Vale a leitura que está publicada no mês: a que foi só guardada, do mesmo titular com a automática suspensa ou de outro, não muda se a apólice contou; quando ela é publicada no mês, conta o que está nela (#505). Mês fechado não muda.
7. Mês publicado antes desta versão também conta como publicado. Se ele fechou por uma coleta sem conferência, feita depois do cancelamento, o valor da anual já estava encolhido e não desconta de novo; a mensal o portal nunca encolhe, e desconta.
8. Apólice reativada devolve o desconto no dia em que a coleta a vê ativa, mesmo com o mês do desconto ainda aberto.
9. **Falha não derruba a coleta.** Sem o segredo, com o segredo trocado ou com erro, a emissão volta a ser a que o portal mostra, os descontos de emissões de meses fechados continuam e sai aviso. A mensal devolvida em mês aberto continua descontando, lida do próprio extrato. Enquanto a conferência não volta, o mês não fecha (spec 045, regra 7): é isso que impede desconto ou crédito em dobro. Sem a lista de apólices, valem os originais guardados e os cancelamentos novos esperam a próxima coleta.
10. **A publicação do editor fecha um mês por vez, o mais antigo** (#505). O desconto é calculado na coleta: se o editor libera um mês depois dela e publica essa mesma leitura, o mês seguinte ainda está sem o desconto. Ele espera a próxima coleta, que recalcula e fecha; publicar a mesma leitura de novo não o fecha. Vale para a leitura que conferiu as apólices; a coleta automática segue fechando todos os meses pendentes, até o primeiro com mensal a conferir (spec 046, regra 15).
11. **Mês preso avisa no Telegram** (#505). Se a coleta conclui do primeiro dia útil em diante e o mês passado não fecha, sai um aviso por mês preso, só com o mês, sem repetir a cada coleta. Com a conferência em falha vale o aviso da regra 9.
12. **Anual ativa sem nenhuma linha no extrato é pendência** (#491), com contagem própria (`anuais_sem_linha`), separada da anual sem a parcela 1. Não soma nada à produção nem às Metas. Suspensa, encerrada ou cancelada não conta. Sem a lista de apólices, ou com mês ilegível, fica a contagem da última coleta que leu tudo.

## Modelo de dados (migração 0090, reversível)
| Tabela | Conteúdo |
|---|---|
| justos_apolices | código (HMAC), anual ou mensal, emissão, parcelas originais, emitido, primeira vista, última conferência, motivo a conferir |
| justos_apolices_movimentos | variação do cancelado por apólice e dia; a reativação entra com sinal contrário |
| justos_renda_importacoes.com_apolices | se a posição usa a emitida original |
| justos_apolices.nunca_contou (0091) | fora do extrato na última leitura conferida publicada no mês da emissão; só a publicação muda (0093) |
| justos_apolices.corretora (0096) | CNPJ de 14 dígitos, `pf` ou vazio. Emissão de mês aberto usa a última corretora lida; de mês fechado mantém a que já tinha e só preenche se estiver vazia (#499) |
| justos_apolices.diferenca_regra (0101) | quanto o desconto de mês fechado feito pela regra anterior (parcela 1 × quantidade) difere da regra 2; vazio até a primeira comparação com a regra nova, e enquanto houver estorno que ela não sabe datar (regra 2, limite) |
| justos_fechamentos.importacao_id (0093) | a leitura que fechou o último mês |
| justos_coleta_config.anuais_sem_linha (0101) | anuais ativas sem nenhuma linha no extrato (regra 12); vazio se a lista nunca foi lida |
| justos_coleta_config.apolices_falha | código do motivo da última coleta sem conferência |

No pacote v1, `premium_cents` é a emitida e `adjustment_cents` o desconto. Com apólice guardada a descida recusa, salvo `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`: o portal não informa mais o original das canceladas.

## Contrato da API
| Método | Rota | Permissão | Response |
|---|---|---|---|
| GET | /justos/cancelamentos?ano= | gestor, administrativo, comercial, com acesso às Metas | emitida, cancelada, líquida e quantas a conferir, por mês e no ano |

Só o editor de Metas e o titular da posição vigente recebem valores; os demais recebem a lista vazia. `/justos/coleta` ganha `apolices_falha` e `pendencias.anuais_sem_linha`.

Por corretora, os valores saem em `/justos/corretoras` (spec [054](054-justos-tela-por-corretora.md), #499), com a mesma conta desta rota.

## Tela
Visão geral da Justos: tabela com emitida, cancelada e líquida do mês e do ano, a contagem a conferir e o aviso de falha ao editor.

## Permissões e dados pessoais
- RLS por tenant. `crm_app` só lê; grava a coleta, como `crm_owner`.
- A apólice é guardada só como HMAC-SHA256 com o segredo `JUSTOS_APOLICE_SEGREDO` (mínimo de 32 caracteres). Nome, CPF, placa, número e uuid não vão para banco, log ou aviso.
- **O segredo não pode ser trocado nem perdido:** com outro valor as apólices guardadas não são reconhecidas e o original das já canceladas não volta.

## Fonte de dados
Lista de apólices do portal (`consulting/policies`), lida na mesma aba e sessão da coleta, uma página por vez: identificador, tipo, situação, início e fim. O resto não sai da página.

## Critérios de aceite
- **Dado** uma anual de 10 parcelas publicada em mês fechado **quando** ela é cancelada com 3 cobradas **então** o mês fechado não muda e o mês corrente desconta 7 parcelas, uma vez só, mesmo repetindo a coleta.
- **Dado** uma anual de 10 × 100 cancelada com parcelas pagas de 100, 150 e 150 **então** desconta 600; com 100, 80 e 80, desconta 740; sem a linha da terceira, nada, e fica a conferir.
- **Dado** um desconto de mês fechado feito pela regra anterior **quando** a coleta roda com a regra nova **então** nada muda, e um estorno posterior desconta só o valor dele.
- **Dado** emitida de 1.000 com 700 descontados em mês fechado **quando** o pago cai de 460 para 100 **então** o cancelado é 1.000, não 1.060; **quando** cai de 1.200 para 1.100 **então** segue 700.
- **Dado** um desconto de mês fechado feito pela regra anterior e um estorno já no extrato na primeira coleta com a regra nova **então** o desconto não muda e a apólice fica a conferir em toda coleta.
- **Dado** um desconto de dezembro que perde a prova em 02/01, com dezembro ainda aberto **então** o valor volta em dezembro e janeiro não muda; com dezembro fechado, nada muda.
- **Dado** duas parcelas de 50 devolvidas e 100 descontados em dezembro **quando** um estorno some em 02/01, com dezembro aberto **então** dezembro fica com 50 e janeiro não muda; com dezembro fechado, nada muda e a apólice fica a conferir.
- **Dado** 100 descontados em 30/12, devolvidos na reativação de 31/12 e descontados de novo em 02/01 **quando** um dos dois estornos de 50 some em 03/01 **então** janeiro fica com 50 e dezembro não muda.
- **Dado** 100 descontados em 31/12, um estorno de 50 que some em 02/01 e volta em 03/01, com dezembro aberto **quando** o outro some **então** dezembro fica com 0 e janeiro com 50.
- **Dado** um estorno de 20 em 31/12 que vira 50 em 02/01, junto com outro de 50 **quando** o primeiro some com dezembro aberto **então** dezembro fica com 0 e janeiro com 50.
- **Dado** a mesma perda junto com uma parcela paga nova **então** a perda volta em dezembro e a parcela paga entra no dia da coleta.
- **Dado** uma mensal devolvida em 30/12 **quando** o estorno some em 02/01, com dezembro aberto **então** o valor volta em dezembro.
- **Dado** 30 descontados em janeiro, já fechado, e 40 em fevereiro, aberto **quando** os dois estornos somem **então** fevereiro volta a zero e janeiro não muda.
- **Dado** uma à vista de 100 vendida e já cancelada na primeira coleta que a vê, com estorno de 60 e o mês da venda aberto **então** desconta 60, uma vez só; com o mês fechado, sem estorno ou se a venda não contou, nada.
- **Dado** uma apólice que nunca contou em mês publicado **quando** é cancelada em outro mês **então** aparece na cancelada e não desconta das Metas.
- **Dado** dezembro e janeiro pendentes e uma anual de 100 cancelada com 3 de 10 parcelas **quando** o editor libera dezembro e publica a última leitura **então** só dezembro fecha, e a coleta seguinte leva o total a 30.
- **Dado** uma anual ativa na lista e sem nenhuma linha no extrato **então** aparece como pendência e nada soma.
- **Dado** uma apólice vista, ausente na leitura que fechou o mês e de volta cancelada **então** nada desconta das Metas (#489), e a tela mostra a cancelada com a emitida dela, no mês da emissão.
- **Dado** uma apólice à vista de 1.000, cancelada, com estorno de 600 **então** desconta 600, uma vez só; sem o estorno, nada, e fica a conferir.
- **Dado** uma apólice à vista cancelada sem estorno, ou parcelada já encolhida na primeira vista **então** fica a conferir, sem desconto.
- **Dado** atraso, suspensão, fim natural ou mensal não renovada **então** nada desconta.
- **Dado** a coleta sem o segredo **então** ela termina, avisa e não desconta duas vezes.
- **Dado** dois tenants **então** um não vê o outro; comercial que não é o titular não vê valores.
- **Dado** a coleta inteira **então** nenhum identificador de apólice aparece em banco, log ou aviso. A migração sobe e desce.

## Fora do escopo
- Valor das que estão a conferir e mudança em mês fechado.
