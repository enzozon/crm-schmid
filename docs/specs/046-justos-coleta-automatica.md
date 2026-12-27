# Spec 046 — Coleta automática da renda Justos

- **Status:** aprovada pelo dono em 22/12/2026
- **Issue:** #434 (complementa a [spec 045](045-renda-justos.md))
- **Tamanho (/maestro):** crítica (dinheiro)
- **Autor / data:** Claude — 2026-12-22

## Objetivo
Trazer a produção da Justos para as Metas todo dia útil, sem arquivo enviado à mão. O dono definiu em 22/12/2026: prêmio cheio na emissão para as Metas e valor do portal para a comissão.

## Regras de negócio
1. **Apólice anual conta uma vez.** Prêmio cheio = prêmio líquido da parcela 1 × número de parcelas, na data em que a parcela 1 aparece no extrato (`moved_at`, fuso de São Paulo). Parcelas 2 em diante não entram nas Metas.
2. **Apólice mensal conta uma vez**, pelo prêmio do primeiro mês em que aparece no extrato. As cobranças dos meses seguintes não entram nas Metas.
3. **Renovação anual conta** como emissão nova, igual às demais.
4. **Comissão** = total do extrato mensal do portal (`statement_gross`), com todas as parcelas. O mês corrente é provisório até o portal fechar. Nunca é calculada por percentual.
5. Valor negativo nas apólices mensais (estorno) reduz a comissão, porque já vem no extrato, e não reduz as Metas.
6. **Conferência antes de aceitar:** a soma das linhas precisa bater com o resumo do portal em cada mês, até 1 centavo por linha, e o número de linhas com o total informado. Divergência em mês aberto recusa a coleta inteira e avisa; em mês fechado vale a regra 15. No mês provisório o portal deixa a comissão vazia em todas as linhas: nesse caso conferem o prêmio e o número de linhas, e a comissão é a do resumo. Comissão vazia em mês fechado, ou em só parte das linhas, recusa.
7. Apólice anual de 2026 sem a parcela 1 no extrato não entra nas Metas. A coleta mostra a quantidade como pendência e não bloqueia o resto.
8. O histórico é lido desde o primeiro mês do portal (04/2025), só para saber o que já foi emitido antes. As Metas recebem de janeiro/2026 em diante.
9. **Titular escolhido uma vez** pelo editor de Metas. Sem titular, a coleta não grava.
10. **Primeira publicação é do editor.** Depois dela, cada coleta conferida atualiza sozinha os meses abertos já publicados para o mesmo titular. Mês novo entra sozinho se o anterior estava publicado. Despublicar suspende a atualização automática até nova publicação.
11. Valem as regras da spec 045: mês fechado não muda, uma publicação por competência, manual e publicação não convivem, comissão só para quem edita Metas.
12. **Uma fonte por vez.** Com a coleta automática ligada, a importação do JSON do bot externo é recusada com o motivo.
13. **Fechamento do mês (#488).** Vale a regra 7 da spec 045: o mês anterior fecha na primeira coleta conferida do primeiro dia útil, na mesma transação que publica. Não fecham o mês: mensal a conferir por causa de mês antigo ilegível (regra 15), estorno instável (spec 052, regra 2), coleta com falha (o aviso do Telegram diz qual mês segue aberto), atualização automática suspensa (fecha quando o editor publicar a leitura) e, com apólices já guardadas (spec 052), coleta ou arquivo importado que não as conferiu: fechar assim descontaria ou creditaria em dobro quando o segredo voltasse. Mês pulado por lançamento manual ou por outro titular fecha como está e aparece em `meses_pulados`, salvo se a leitura publicada do outro titular não conferiu as apólices.
14. **Estorno de apólice anual (#490).** Cada linha negativa precisa de uma cobrança própria: mesma apólice, mesmo número de parcela (o total de parcelas pode ter mudado), mesmo valor, ainda não devolvida, e nunca posterior, nem no mês do extrato nem no instante do movimento. Instantes iguais valem, porque o portal repete a data da emissão. O estorno pode vir no mesmo mês ou em qualquer mês seguinte. Reduz a comissão, que já vem no extrato, e nunca conta como venda. A emissão continua inteira nas Metas, e a apólice aparece na pendência "a conferir". Só desconta se a apólice for cancelada (spec 052, regra 2).
    - Devolução sem cobrança demonstrável não vale como estorno: fica na pendência "devoluções sem a cobrança correspondente". Mês ilegível não prova que a cobrança existiu.
    - Na parcela 1, que decide a venda, seguem recusados a repetição positiva e o estorno anterior à cobrança. A devolução só de parte, ou mais de uma, não recusa mais (#557): conta na pendência acima, e a spec 052 diz o que desconta. A parcela 1 só com a devolução também recusa, salvo se um mês anterior não foi lido inteiro: aí fica a conferir.
    - Na mesma parcela e no mesmo mês, linha repetida que não seja uma cobrança e a devolução dela, inteira ou em parte, recusa.
15. **Defeito em mês já fechado não impede o atual (#490).** Linha repetida, soma que não bate, página faltando, formato novo (também a resposta 200 que não é JSON válido), valor acima do limite ou apólice incoerente em mês fechado fica no próprio mês, que vira pendência e um aviso só, com o motivo. Enquanto houver defeito antigo:
    - todos os meses fechados mantêm os números do banco (os oficiais ou, sem publicação, os da posição vigente do portal), também na divisão por corretora e nas emitidas da spec 052. Sem números guardados, a coleta recusa;
    - as anuais entram no mês aberto normalmente. A mensal só entra se o CRM já a tinha visto nascer naquele mês: ela pode ter começado no que faltou ler. Conhecida desse mês, conta mesmo que uma linha dela apareça no mês ilegível. A desconhecida fica a conferir, fora das Metas, também quando aparece no mês ilegível. Sem o segredo das apólices não há como separar, e a coleta recusa; com o segredo e nenhuma apólice reconhecida, só as mensais ficam a conferir. Se, além disso, já há apólices guardadas, é sinal de segredo trocado: com alguma venda lida (uma anual, por exemplo) a coleta segue e o mês não fecha; quando só restam mensais a conferir, ela recusa, sem gravar nem fechar o mês;
    - a mensal a conferir fica registrada pela competência em que seria venda (a que o CRM já tinha contado em outro mês aberto, pela mais antiga das duas). Não conta enquanto não houver prova. Com o mês aberto, sai quando passa a contar ou quando um mês lido inteiro mostra que a apólice é mais antiga. A tela e um aviso por conjunto de meses dizem que o mês tem venda em conferência;
    - **a mensal a conferir segura o fechamento (#556, decisão do dono em 24/12/2026).** O mês dela e os seguintes não fecham, nem pela coleta nem pela publicação do editor; os anteriores a ela fecham. Os números dos meses abertos continuam atualizando. A coleta seguinte que ler o mês antigo inteiro inclui a venda, se for do mês, e fecha normalmente. Mês ilegível sem mensal a conferir em mês a fechar não segura nada. Não há botão para liberar: a tela da Justos diz que o fechamento está parado, em que meses e por qual mês antigo;
    - registro de mês que fechou sem a mensal, antes da #556, continua: o mês não muda, e a apólice não se registra em outro mês nem segura outro fechamento;
    - apólice que aparece como anual e mensal põe em defeito todos os meses em que tem linha; se um deles estiver aberto, a coleta recusa;
    - os registros por apólice que sustentam os meses fechados (spec 052) também ficam como estão, e apólice nova de mês fechado espera o portal corrigir. O cancelamento comprovado ainda desconta no mês aberto, sobre o valor guardado. Única exceção no registro: a `diferenca_regra` ainda vazia (spec 052, regra 2) é gravada na primeira comparação com prova, mesmo sem nada novo a descontar, para o estorno que vier depois descontar. A emitida, a situação e o mês fechado não mudam;
    - cancelamento de apólice do mês ilegível, e de mensal anterior a ele, espera o portal corrigir.

    Defeito que toca o mês aberto segue recusando tudo, assim como sessão vencida e portal fora do ar.

Desde a [spec 052](052-justos-cancelamentos.md), o número de parcelas da emissão é o original guardado, não o que o portal mostra depois de cancelar, e o cancelamento de apólice que já contou desconta das Metas.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| justos_renda_importacoes | origem | text | não | `arquivo` ou `portal`; backfill `arquivo` |
| justos_renda_importacoes | segura_desde (0111) | date | sim | primeiro mês aberto que não fecha com esta leitura (regra 15); só a coleta grava |
| justos_coleta_config | tenant_id, titular_id, ligada, publicar_automatico | uuid, uuid, bool, bool | não | uma por tenant; RLS por tenant; escrita só do editor |

O pacote v1 da spec 045 é reaproveitado, montado no servidor. Migração reversível, numerada na hora da implementação (depois da 0083).

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| GET | /justos/coleta | editor de Metas | — | configuração, última coleta, pendências | 403 |
| PUT | /justos/coleta | editor de Metas | titular, ligada | configuração | 403, 422 |

A coleta roda no servidor, junto da leitura dos portais (spec 043), com a mesma trava do Chrome e o mesmo limite de um login por dia.

## Telas
- **Produção → Justos:** titular, coleta ligada ou desligada, hora da última coleta, pendências e motivo da falha. O envio de arquivo some quando a coleta está ligada.

## Casos de borda
- Sessão vencida → um login por clique, como nos outros portais; captcha, código ou senha recusada → para e avisa.
- Queda de rede → espera 30 segundos e repete o mês que caiu, uma vez por leitura, na mesma tentativa do dia e sem novo login; se cair de novo, a coleta falha (#490). Resposta inteira que não é JSON válido não é queda: não repete e vale como formato novo.
- Bloqueio por excesso de consultas (429) → motivo próprio, sem repetir na hora; a próxima rodada do dia ainda pode tentar (#490).
- Chrome dos robôs ocupado por mais de 10 minutos → a rodada sai sem ler, registra o batimento em falha e avisa uma vez por dia; não gasta tentativa (#490).
- Portal fora do ar, página faltando ou formato novo → nada é gravado; continua a última posição.
- Mesma coleta repetida → não cria versão nova.
- Virada do mês → cada coleta conferida ainda atualiza o mês anterior; a primeira do primeiro dia útil atualiza e fecha (regra 13).
- Coleta do primeiro dia útil falhou, ou o servidor estava desligado → o mês segue aberto e fecha na próxima coleta conferida.
- Coleta iniciada antes da meia-noite (São Paulo) → vale o dia em que começou.
- Apólice com parcela 1 repetida ou sem prêmio, linha repetida no mesmo mês (salvo o estorno da regra 14) ou emissão com data futura → recusa a coleta e avisa, salvo se tudo estiver em mês fechado (regra 15).
- Mensal com mais de uma cobrança no primeiro mês → conta a primeira e aparece como pendência.

## Permissões
- Configurar: editor de Metas. Ver: titular e editor, com a comissão só para o editor.

## Dados pessoais envolvidos
- O extrato traz nome do segurado e placa. O coletor lê só os campos de valor, parcela, data e identificador da apólice; nome e placa são descartados na memória, nunca gravados, impressos ou enviados.
- O identificador da apólice fica só na memória da coleta. O banco recebe somas por dia e por mês e, desde a [spec 052](052-justos-cancelamentos.md), um código irreversível (HMAC) por apólice.
- Desde a [spec 053](053-conferencia-de-dados.md) (#506), as linhas usadas em cada coleta aceita ficam guardadas por 5 anos fora do banco, como arquivo de prova: apólice e corretora só por HMAC, parcela, data e valores. Nome, placa, CPF e o identificador da apólice em claro continuam fora. Falha ao guardar a prova não derruba a coleta.

## Fonte de dados
- Portal de assessorias da Justos, consulta `production` por mês, 100 linhas por página, pela sessão já aberta no Chrome dos robôs. Token lido dentro da página e nunca registrado.
- Validado em 22/12/2026, só leitura: em 126 de 127 apólices anuais com todas as parcelas pagas, parcela 1 × número de parcelas deu a soma das parcelas. A exceção é uma apólice de 10 parcelas cujas 3 últimas subiram de valor; as Metas ficam com o prêmio da emissão.
- Da parcela 2 em diante, `moved_at` repete a data da emissão. Só a parcela 1 e as mensais têm a data dentro do mês do extrato.
- Exemplos fictícios em `backend/tests/test_justos_coletor.py`.

## Critérios de aceite
- **Dado** uma anual em 10 parcelas **quando** a parcela 1 aparece **então** as Metas somam 10 vezes a parcela naquele dia, e nada nos meses seguintes.
- **Dado** uma mensal com 5 cobranças **quando** a coleta roda **então** só a primeira conta nas Metas e as 5 contam na comissão de cada mês.
- **Dado** soma diferente do resumo do portal **quando** a coleta termina **então** nada é gravado e sai aviso só com contagens.
- **Dado** um mês fechado **quando** a coleta traz valor diferente **então** realizado e comissão do mês não mudam.
- **Dado** um mês antigo ilegível e uma mensal que ninguém conhece no mês a fechar **quando** a coleta do primeiro dia útil roda **então** o mês não fecha e a tela diz por quê; **quando** o portal corrige **então** a coleta seguinte inclui a venda e fecha.
- **Dado** um comercial titular **quando** abre a tela **então** não vê a comissão, na API nem na tela.
- **Dado** dois tenants **quando** um coleta **então** o outro não vê nada.
- Registro e log sem nome, placa, documento, token ou identificador de apólice.

## Entrega
1. Coletor em modo de conferência, sem gravar: compara com o portal mês a mês.
2. Configuração, gravação e tela, com publicação manual.
3. Atualização automática dos meses abertos, depois do ok do dono sobre os números.

## Fora do escopo
- Produção da Justos por corretora ([spec 051](051-justos-por-corretora.md)), alteração de meses já fechados e envio de mensagens.
