# Spec 060 — Coleta automática da produção da Ezze

- **Status:** rascunho
- **Issue:** #589
- **Tamanho (/maestro):** crítica (dados pessoais, dinheiro, migração, integração externa)
- **Autor / data:** Claude (executor) — 2026-12-25

## Objetivo
Trazer para o CRM a produção da Ezze (apólices, endossos e parcelas, por corretora da assessoria), lida do portal sem trabalho manual, para o gestor. Hoje ela não aparece.

**Fonte.** Prova de 25/12/2026, só leitura: lista por corretora e período de emissão, detalhe da apólice, endossos, parcelas e corretoras da apólice. Caminhos sem prefixo são de `backend/app/`.

## Regras de negócio

### O que coletar (mínimo pela LGPD)
| Nível | Chamada do portal | Guarda |
|---|---|---|
| Lista | `Apolice/obter-apolices-por-corretor-ramo` | número da apólice, produto, ramo, data de emissão |
| Apólice | `Apolice/obter-detalhe-apolice` | `ValorTotal` (só informação), `DescricaoStatus`, vigência (início e fim), emissão, forma de pagamento |
| Endosso | `Endosso/listar-endossos` | número, tipo, emissão, `ValorTotal`, situação da parcela |
| Parcela | `Endosso/listar-todas-parcelas-endossos` | endosso, número, vencimento, valor, status |
| Corretora | `Corretor/obter-corretores-apolice` | código de cada corretora, marca de líder e % de comissão |

1. **Não se guarda** nome, CPF, CNPJ, endereço ou contato do segurado, nem a proposta: nenhum uso foi demonstrado. O leitor monta o resultado campo a campo (lista fechada); resposta crua do portal não vai para disco, log ou aviso.
2. A corretora é ligada por `vinculos_seguradora.codigo_na_seguradora`, com o mesmo código que a leitura de corretoras gera (`cadastros/listas.py`, `_linha`, inclusive o `pf-…`). Sem vínculo, a linha entra com o código e fica marcada "sem corretora"; não cria corretora.
3. Apólice que aparece em mais de uma corretora conta uma vez, na líder: a corretora com `CorretorLider` verdadeiro na chamada de corretoras da apólice. Nenhuma ou mais de uma líder, valor diferente de "true"/"false", ou código fora da lista de corretoras da assessoria: líder "a conferir" (segue "a conferir" até haver prova do percentual).

### Valor (fonte: resposta da Ezze em 28/12/2026)
- O valor da apólice é a **soma do `ValorTotal` dos endossos** (`valor_endossos`). O `ValorTotal` do detalhe não é o valor da apólice: fica só como informação (`valor_detalhe_informativo`) e não gera divergência.
- **IOF e líquido (calculados na consulta, sem mudar o que é gravado):** o `ValorTotal` do portal inclui IOF de 7,38% em todos os ramos, menos **rural** e **garantia**. O líquido é `valor ÷ 1,0738`, arredondado ao centavo **por endosso** (meio para longe do zero, também no negativo); rural e garantia ficam iguais ao valor. Ramo desconhecido é tratado como com IOF.
- **Ramo de transporte** (`RCTR-C`, `RC-DC` e os demais ramos de transporte): fica **fora da produção** e das contagens de divergentes, a conferir e fora da lista, mostrado à parte por mês (`transporte`, sem líquido). Nada lido é apagado.
- **Ramo de pessoas e habitacional** (vida, acidentes, prestamista e habitacional): também fica à parte por mês, em grupo próprio (`a_parte`), fora da produção e sem calcular líquido.
- O endosso "Restituição" **desconta** e deixa de ser "a conferir": o portal o manda com valor positivo, e o leitor troca o sinal dele e das parcelas (endosso que já vier negativo fica como veio). O gravador recusa pacote com Restituição positiva; pacote antigo que ainda traz a marca continua aceito. "Cancelamento" só foi visto com valor zero: não muda de sinal e continua "a conferir".
- Cada endosso entra no mês da **sua** emissão, não no da emissão da apólice.
- O detalhe traz uma linha por endosso. As linhas têm de ser iguais nos campos guardados, menos emissão e início da vigência (vale o menor). Outra diferença ou lista vazia: `formato_novo`.

### Volume, ritmo e horário
4. **Exceção (carga histórica):** `ezze-gravar --historico` grava pacote antigo com período de qualquer tamanho (início ≤ fim ≤ dia da coleta); as demais conferências não mudam. Só à mão, com arquivo: junto de `--rodada` é recusado. Os pacotes entram na ordem de coleta, e antes de qualquer coleta mais nova no CRM (`pacote_antigo`).
   Cada rodada faz **uma lista por corretora** (o número vem de `obter-corretores-assessoria`, inativas incluídas), com o período do dia 1º do mês anterior até hoje, sem escolher ramo, com todas as páginas (15 por página). A tela pode mostrar menos páginas do que a resposta anuncia, e a escondida tem apólice (provado em 26/12): nesse caso o período é dividido ao meio até a tela mostrar tudo. Lista cortada num dia só, ou metades que perdem apólice já mostrada: `paginacao_incompleta`.
5. **Apólice nova** recebe as quatro chamadas de apólice.
6. **A lista não mostra alteração** (só apólice, produto, ramo, segurado e data). Por isso cada apólice conhecida e ainda vigente, ou vencida há menos de 60 dias, tem `listar-endossos` refeito **uma vez por semana**, em rodízio de um quinto por dia útil. Entra também toda apólice cujo prazo de 7 dias corridos, contado da última conferência, venceria antes da rodada seguinte: é o que recupera teto, feriado e falha. O teto da regra 7 não muda. Mudou o conjunto de endossos ou a situação: refaz detalhe e parcelas.
7. Uma chamada por vez, com 2 s de intervalo. Erro 429 ou 5xx: para a rodada. Passo (lista, parte dela ou apólice) em que o portal não responde, ou a tela não aparece no prazo, é refeito inteiro desde a tela remontada: até 3 tentativas seguidas do mesmo passo e 20 repetições na rodada; a consulta perdida conta no teto e o resumo diz quantas foram (`repetidas`). Nada mais é repetido. Teto de 1.500 chamadas por rodada; o que sobrar entra na próxima. A primeira carga segue o mesmo teto. Se o teto chegar no meio de uma divisão (regra 4), o pacote sai com `listas_cortadas`: faltam apólices na lista, então o gravador não marca nenhuma como sumida, não tira corretora de `listada_em` e não acusa `portal_vazio`.
8. **Horário:** dias úteis, 12:30, depois das leituras das 07:30 e 10:30 e entre as coletas do Bradesco (09:00 e 14:00).
9. **Aba:** usa `trava_chrome` em blocos de no máximo 5 minutos (os outros esperam até 10) e solta entre eles. Ao retomar, confere a sessão. Ao terminar cada bloco, devolve a aba à tela em que estava, para a leitura de listas (`ler_ezze`).
10. **O coletor não faz login.** Usa a sessão aberta (a leitura das 07:30 é quem pode entrar, spec 043). Sessão caída ou captcha: para, registra e avisa; espera a leitura das 07:30 (decisão do Enzo).

### "Não existe registro"
11. HTTP 400 **com** a mensagem "Não existe registro" na consulta de lista é corretora sem apólice no período: zero linhas, sem erro.
12. HTTP 400 **com** a mensagem "Não existem parcelas para serem listadas." na consulta de parcelas é endosso sem parcela: lista vazia. O valor continua o `ValorTotal` do endosso; diferente de zero, sai "diverge" (regra 16). Qualquer outro 400, corpo ilegível, 401/403 ou 5xx é falha na hora; tempo esgotado só é falha depois das tentativas da regra 7. Nunca vira zero.
13. Se todas as corretoras voltarem vazias num período em que o CRM já tem apólice, a rodada é recusada (`portal_vazio`).

### Conferência antes de gravar
14. **Não foi encontrado total no portal** para conferir a soma. O widget `CorretorWidget/obter-premio` não apareceu no login da prova. Enquanto não houver, a tela diz "sem total do portal para conferir".
15. A rodada só é gravada se: todas as corretoras responderam (lista ou vazio); cada lista trouxe todas as páginas, ou partes que cobrem o período sem buraco nem sobreposição (salvo `listas_cortadas`), sem apólice repetida entre páginas (o portal conta linhas por endosso e mostra cada apólice uma vez: página vazia só é aceita no fim, depois de uma com apólice); toda apólice nova tem as quatro respostas; valores e datas são legíveis. Falhou um item: não grava nada da rodada e avisa. O teto da regra 7 é o único corte aceito, e a rodada fica marcada "incompleta".
16. Soma das parcelas diferente do `ValorTotal` do endosso é registrada como "diverge" e mostrada. Não recusa a rodada até a parte 1 provar a relação entre os dois.
17. **Mês aberto:** mês corrente e, até o 5º dia útil, o anterior. **Mês fechado:** os demais. Mudança vinda depois do fechamento é gravada, mas o número fechado não muda: a diferença aparece à parte, como ajuste. Atual é a versão mais recente de cada apólice inteira, e cada endosso conta no mês da sua emissão. Fechado é a última versão de cada apólice até a coleta que fecha o mês: a última `ok` que cobre o mês inteiro, feita depois do último dia dele e até o 5º dia útil seguinte (São Paulo); sem ela, a primeira `ok` posterior que também o cobre inteiro, marcada "fechado depois do prazo". `incompleta` e `falha` não fecham; sem coleta que feche, fechado e ajuste são nulos. Endosso antigo trazido pelo rodízio entra no atual e no ajuste. O ajuste compara números, não linhas, e a corretora é a da versão atual, também no fechado. O ramo do fechado é o da coleta que fechou o mês.
18. **Nada é sobrescrito.** Cada mudança é uma linha nova com a coleta que a viu; vale a mais recente. Apólice que sumiu da lista não é apagada: fica marcada e vai para conferência.
19. Os números da Ezze **não entram em Metas** nem em comissão sem o sim do Enzo.

## Processos, papel do banco e reserva
- **Leitor** (`app.ezze.leitura`): fala com o Chrome e não recebe credencial de banco (spec 057, regra 1). Grava um pacote JSON (pasta 0700, apagado em 30 dias), também quando falha, com o código do motivo. Só passa leitura para os hosts da Ezze (`GET`, `obter-*`, `listar-*` e `consultar-ramo`, a lista de ramos que a página pede ao montar a tela), em qualquer aba do Chrome enquanto o bloco dura; janela aberta pela aba ou service worker encerra com `formato_novo`. A janela aberta pela aba fica sem rede antes de ser fechada, porque o que ela grava ao fechar não passa pela guarda; se não confirmar o bloqueio em 15 s (script travado), fica aberta. SIGTERM e SIGINT devolvem a aba e geram o pacote com `interrompida`. A apólice a refazer que não está em `listadas` e foi achada na procura sai em `refazer_encontradas`: `{"<número>": "<código>"}`, com o código (o do vínculo, regra 2) da corretora onde foi achada, para o gravador atualizar `listada_em`. O código nunca é nulo; sem nenhuma, o campo é `{}`. Ela entra ali mesmo que o teto corte antes de abri-la; o pacote de falha não traz o campo.
- Limite conhecido do leitor: janela que trava dentro do próprio `pagehide` não é coberta; não resolvido.
- **Agenda** (parte 5): o fim do leitor, com ou sem erro, dispara o `crm-ezze-gravar` (`ezze-gravar --rodada`). Ele grava só o pacote mais novo que a marca `rodada`, tocada antes do leitor e usada uma vez; sem pacote novo é `sem_pacote`. A falha da rodada vira uma linha `falha` em `ezze_coletas`, sem apólice, que o /robos mostra. Ensaio e gravação à mão não avisam.
- **Gravador** (`app.ezze.gravar`): não abre navegador; confere o pacote de novo, grava numa transação, avisa e escreve o arquivo de apólices conhecidas que o leitor usa na rodada seguinte (0600): `{"apolices": {"<número>": {"emissao": "AAAA-MM-DD", "listada_em": "<código>"}}, "refazer": ["<número>"]}`. `listada_em` é o código (o do vínculo, regra 2) de uma corretora que listou a apólice, não o da líder, que pode ser nulo. A apólice a refazer e fora do período é procurada primeiro nessa corretora e, só se faltar, em todas. O pacote de falha não grava nada, mas refaz esse arquivo, porque a rodada perdida também gasta o prazo. Roda como `crm_owner`; a troca para papel estreito segue a spec 057.
- Reserva: não há hoje importação manual da Ezze. O gravador aceita um pacote antigo por comando.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| `ezze_coletas` | id, sha256, coletada_em, periodo_ini, periodo_fim, situacao, falha, contagens | uuid, text, timestamptz, date, jsonb | falha sim | sha256 único por tenant |
| `ezze_apolices` | numero, coleta_id, produto, ramo, emissao, vigencia_ini, vigencia_fim, status, forma_pagamento, valor_total_centavos, valor_detalhe_informativo_centavos, corretor_codigo, corretor_id, comissao_pct, comissoes, na_lista | text, date, bigint, numeric, jsonb | corretor_id sim; corretor_codigo e comissao_pct sem líder; valor_detalhe_informativo_centavos | PK (tenant, numero, coleta_id); FK corretor |
| `ezze_endossos` | numero_apolice, endosso, coleta_id, tipo, emissao, valor_total_centavos, situacao_parcela | text, date, bigint | situação sim | PK (tenant, apólice, endosso, coleta_id) |
| `ezze_parcelas` | numero_apolice, endosso, parcela, coleta_id, vencimento, valor_centavos, status | text, int, date, bigint | não | PK (tenant, apólice, endosso, parcela, coleta_id) |

`comissoes` é uma lista com um item por corretora da apólice, só com `codigo` (o do vínculo; nulo se ela não é da assessoria), `lider` (nulo se o portal mandou outro valor) e `pct` (texto decimal). Mudança em qualquer um é versão nova; a ordem não conta. `corretor_codigo` e `comissao_pct` são os da líder.

Fração de centavo em `valor_detalhe_informativo_centavos` não recusa a rodada: fica nulo e é contada no resultado (`detalhe_com_fracao`). Em endosso e parcela, recusa (regra 15).

Todas com `tenant_id`, `ENABLE` e `FORCE` RLS. Valores negativos são aceitos (estorno).

Migração: nova, no próximo número livre na hora de implementar; inclui `ezze` no canário e os novos motivos de aviso. Reversível; a descida recusa com dados, salvo `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`.

## Contrato da API
| Método | Rota | Permissão | Request (schema) | Response (schema) | Erros |
|---|---|---|---|---|---|
| GET | `/producao/ezze` | gestor | ano | totais por mês e por corretora, ajustes, data e situação da coleta | 403 |
| GET | `/producao/ezze/apolices` | gestor | mês, corretora, página | apólices com endossos e parcelas | 403 |

## Dois portais: Cotador Auto e Portal do Corretor (#664)
Parte das apólices de 2026 só existe no Cotador Auto, e o gravador só aceita o pacote do Portal. Regras aprovadas pelo Enzo:

1. **Casar por número de apólice.** Nos dois: vale o valor do Cotador, que já é líquido (sem IOF e sem juros). Só em um: vale o que ele diz. A origem fica marcada: `cotador`, `portal` ou `os_dois`.
2. **Conta emitida.** Cancelada no Cotador não soma, nem quando o Portal a tem. Outra situação também não soma e é contada em "situação a conferir".
3. **Apólices fora:** lista explícita (`--fora NUM=motivo`), guardada com o motivo e contada. A exclusão continua valendo nas gravações seguintes, sem repetir o parâmetro.
4. **Boleto longo:** só do Portal, forma "FICHA DE COMPENSAÇÃO" e mais de 5 parcelas num mesmo endosso: o valor inclui juros. Não há fator para tirá-los: fica "a conferir", em linha própria do mês, **fora do total**.

Como a junção conta:
- A apólice que está no Cotador entra inteira, uma vez, no mês da emissão do Cotador e na produção, qualquer que seja o ramo no Portal. Os endossos do Portal deixam de somar no líquido; o "Valor no portal (com IOF)" deles vai para o mesmo mês, e é zero na apólice que só está no Cotador.
- Corretora: a do Portal (ligada pelo código); sem ela, a do Cotador. O código do Cotador **não é** o do Portal: a ligação é pelo nome normalizado, igual ao do cadastro, à razão social ou ao apelido já aprovado da Ezze. Nenhum ou mais de um corretor: fica sem vínculo, com o código, e é contada.
- Corretora fixada (`--corretora-do-cotador NUM=motivo`): na apólice que está nos dois vale a do Cotador, mesmo sem vínculo (nunca volta para a do Portal); guardada como o `--fora`, vale nas gravações seguintes, e número que não está nos dois é contado como não encontrado. O ensaio conta também, nas apólices dos dois portais, valor, mês (o do primeiro endosso) e corretora (só com vínculo dos dois lados) diferentes, sem número nem nome.
- Em `diferencas_os_dois.valor`, o ensaio compara apenas líquidos conhecidos nos dois portais. Ramo sem cálculo de líquido no Portal e boleto longo contam uma vez por apólice em `diferencas_os_dois.nao_comparaveis.apolices`. As comparações de mês e corretora continuam independentes do valor.
- Mês fechado (regra 17): vale o que o CRM sabia na coleta que fechou o mês. Cotador ou exclusão gravados depois aparecem como ajuste.

**Comando:** `ezze-cotador-gravar <propostas.json> --tenant <id> [--fora NUM=motivo]... [--corretora-do-cotador NUM=motivo]... [--dry-run]`. O arquivo é `{numero_proposta: {apolice, codigo, nome, emissao, situacao, valor, endosso}}`, com `emissao` em `AAAA-MM-DD` e `valor` em texto decimal. Uma transação, com a mesma trava por tenant do `ezze-gravar`. Só entra versão nova do que mudou: o mesmo arquivo de novo não grava nada. Linha com endosso (`endosso` vem do robô como verdadeiro/falso e verdadeiro não entra; texto e número seguem aceitos, entrando vazio ou zero) ou sem apólice não entra e é contada. Mesmo número em duas propostas: vale a emitida; duas emitidas recusam o arquivo. A saída, também no ensaio, traz contagens e o total por origem, sem nome nem número de apólice.

**Modelo** (migração 0130; RLS forçada, `crm_app` só lê e só o gestor do tenant, nada é apagado; a descida recusa com dados, salvo `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`):

| Tabela | Campos | Observação |
|---|---|---|
| `ezze_cotador_leituras` | id, gravada_em, contagens | uma por gravação que mudou algo |
| `ezze_cotador_apolices` | numero, leitura_id, emissao, situacao, valor_centavos, corretor_codigo, corretor_id | vale a versão da leitura mais recente; nome e número da proposta não são guardados |
| `ezze_fora` | numero, leitura_id, motivo | vale a mais recente |
| `ezze_corretora_cotador` | numero, leitura_id, motivo | vale a mais recente |

**Rotas afetadas:** `GET /producao/ezze` e `GET /producao/ezze/apolices` passam a usar a junção. O mês ganha a linha `boleto_a_conferir` e as contagens `apolices_fora`, `canceladas_cotador` e `situacao_cotador_a_conferir`; a apólice ganha `origem`, `grupo`, `cotador` e `fora_motivo`, e os campos que só o Portal tem ficam nulos na que só está no Cotador.

## Telas
- **Produção → Ezze:** mês e ano, por corretora, com a data dos dados e o aviso "sem total do portal". Vazio: "nenhuma coleta ainda". Erro: último dado mantido, com o motivo. Os rótulos de valor são **"Líquido"** e **"Valor no portal (com IOF)"**; transporte e pessoas/habitacional aparecem à parte no mês, fora da produção. Não soma com outras seguradoras (spec 050).

## Avisos, rotina e canário
| Situação | Código | Aviso |
|---|---|---|
| Sessão caída ou captcha | `navegador_sem_login`, `captcha_no_portal` | entrar no portal; um por dia |
| Portal mudou (campo, rota ou formato) | `formato_novo` (`total_indisponivel` não existe enquanto não houver total no portal) | coleta parada até ajuste |
| Outra falha | código do motivo | um por dia |
| Voltou | `voltou` | uma vez, depois de falha |

- Os avisos usam o canal de `robos/avisos.py`, só com código e contagens.
- **/robos:** linha "Coleta de produção · Ezze" (`robos/rotinas.py`), dia útil: em dia, atrasada ou com erro.
- **Canário:** não implementado (parte 5). A própria coleta diária confere os campos de cada resposta, não grava nada se algum mudou (`formato_novo`) e avisa no mesmo dia.

## Casos de borda
- Corretora nova na assessoria → entra na rodada seguinte.
- Corretora sai da assessoria → as apólices guardadas continuam.
- Trava ocupada por mais de 10 min → `chrome_ocupado`; retoma do ponto em que parou, na mesma rodada; se não der, não grava.
- Virada de mês → o período inclui sempre o mês anterior.

## Permissões
- Leitura: só gestor (números da assessoria inteira), na API e na RLS. Escrita: só o gravador. Ninguém apaga nem altera pela aplicação.

## Dados pessoais envolvidos
- Número de apólice (identifica o segurado no portal): necessário para detectar alteração e conferir; só gestor; fora de log e aviso.
- Código de corretora pessoa física: já tratado pela leitura de corretoras (spec 043).
- Guardar por 5 anos (decisão do Enzo). Sem exclusão automática nas tabelas.

## Em aberto (não supor)
A parte 1 responde com um **teste de leitura**, com no máximo 60 chamadas, imprimindo só nomes de campo, contagens e razões entre valores.

1. **Como o cancelamento aparece?** Listar 6 meses de algumas corretoras e rodar `listar-endossos` até achar tipo ou status de cancelamento. Registrar tipo, sinal do valor, `DescricaoStatus`, situação das parcelas e se a apólice continua na lista. Não achou: o código desconhecido vai para "a conferir", sem descontar (exceção: "Restituição", ver Valor).
2. O filtro de período usa a emissão da apólice ou também a do endosso?
3. Consultar sem ramo traz todos os ramos?
4. Existe total no portal (widget de prêmio, exportação)?
5. A consulta pode ser repetida de dentro da página (como na Suhai) ou só pela tela? Quanto dura a sessão e quanto dura uma rodada?

### Respostas da parte 1 (teste de leitura, 25/12/2026)
**Provado**
- Todas as chamadas são POST com JSON; a resposta é `{mensagemRetorno, objetoRetorno, codigoHttp}`. Datas são texto `AAAA-MM-DD`; valores são número JSON.
- `NumeroApolice` vem como texto na lista e como número em `obter-corretores-apolice`.
- As parcelas são pedidas por `IdEndosso`: uma chamada por endosso.
- HTTP 400 "Não existe registro para ser apresentado pelo filtro informado!" é lista sem apólice. `listar-todas-parcelas-endossos` devolve 400 "Não existem parcelas para serem listadas." em endosso sem parcela (visto em 27/12). `listar-endossos` também deu 400 sem mensagem quando a tela foi trocada no meio: é falha.
- Vistos: `DescricaoStatus` "Emitida", `SituacaoParcela` "Pendente", `TipoComissao` "Corretagem".
- Nas apólices abertas, a soma das parcelas foi igual ao `ValorTotal` do endosso, e este ao da apólice.
- A consulta foi feita só pela tela, com a sessão aberta. O detalhe pode demorar: usar espera de 15 s.

**Não provado**
- Como o cancelamento com valor aparece (até 27/12, um só visto, de valor zero).
- Se o período usa a emissão do endosso; se a consulta sem ramo traz todos; total no portal.
- Se a consulta pode ser repetida de dentro da página; duração da sessão e da rodada.
- Os valores de `NomeTipoEndosso`, `NomeStatusParcela` e `CorretorLider`, e se `CodigoCorretor` é o mesmo código de `CodigoPessoa`.

(O IOF foi respondido pela Ezze em 28/12/2026; ver seção Valor.)

### Respostas da 2ª sonda (25 e 26/12/2026)
**Provado**
- `DetalheApolice` traz uma linha por endosso; entre elas mudam a proposta, a emissão e o início da vigência.
- O `ValorTotal` do detalhe repete o de um endosso de cobrança, não o total da apólice. Isto corrige o "e este ao da apólice" acima, visto só em apólices de um endosso.
- As parcelas de cada resposta são só as do endosso pedido, sem repetição, e somam o `ValorTotal` dele.
- `NomeTipoEndosso`: "Apólice", "Cobrança" e "Sem Movimento". Status de parcela: "Pendente" e "Quitado". O número do endosso não é sequencial.
- `CorretorLider` vem como texto "true"; `CodigoCorretor` é o `CodigoPessoa` da corretora.
- A página não expõe cliente HTTP próprio: **o leitor usa só a tela**, sem copiar cabeçalho nem token.

**Não provado:** cancelamento com valor e mais de uma corretora na mesma apólice.

**Efeito na parte 2** (`app.ezze.coletor`)
- Os três tipos vistos são conhecidos; outro vai para "a conferir".
- `CorretorLider` vai no pacote como booleano e `CodigoCorretor` como o código do vínculo (regra 3). `TipoComissao` não vai.

**Decisões do Enzo:** coleta às 12:30; sessão caída espera a leitura das 07:30; guardar por 5 anos; fora das Metas por enquanto.

## Partes (até 1 dia cada)
| # | Entrega | Arquivos | Aceite |
|---|---|---|---|
| 1 | Teste de leitura (precisa do ok do Enzo para abrir o portal) | `backend/scripts/sondar_ezze.py`, esta spec | **Dado** a sessão aberta **quando** o teste roda **então** os 6 itens têm resposta ou "não provado", sem dado pessoal na saída, em até 60 chamadas |
| 2 | Interpretação pura e pacote | `backend/app/ezze/__init__.py`, `coletor.py`, `backend/tests/test_ezze_coletor.py`, `tests/fixtures/ezze/` (fictício) | **Dado** 400 "Não existe registro" **então** zero; outro 400 **então** falha. **Dado** resposta com nome e CPF **então** o pacote não os contém |
| 3 | Leitor no Chrome | `backend/app/ezze/leitura.py`, `backend/tests/test_ezze_leitura.py` | Com portal falso: pagina tudo; respeita ritmo, teto e blocos de trava; sessão caída gera pacote de falha, sem login |
| 4 | Migração e gravador | `backend/alembic/versions/<n>_ezze_producao.py`, `backend/app/ezze/gravar.py`, `backend/tests/test_ezze_gravar.py` | **Dado** o mesmo pacote duas vezes **então** nada novo. Mudança cria linha e mantém a antiga. Outro tenant, comercial e administrativo não leem. Migração sobe e desce |
| 5 | Agenda, avisos, /robos e canário | `deploy/local/crm-ezze-coleta.{service,timer}` e `crm-ezze-gravar.service` (desabilitados), `deploy/local/README-local.md`, `backend/app/cli.py`, `robos/avisos.py`, `robos/rotinas.py`, migração 0121, testes | Unit do leitor sem credencial de banco. Cada falha da tabela gera um aviso, sem repetir no dia; /robos mostra a situação |
| 6 | API e tela | `backend/app/ezze/rotas.py`, `schemas.py`, `frontend/` (página e menu de Produção), testes | Gestor vê mês, ano e corretora; outros papéis recebem 403; fechado não muda com ajuste posterior |

## Fora do escopo
Metas e comissão; comissão por recibo e propostas pendentes como dado gravado; login automático próprio; qualquer escrita no portal; carga anterior a novembro de 2026.

## Critérios de aceite
- **Dado** uma rodada completa **quando** o gravador roda **então** o gestor vê apólices, endossos e parcelas por corretora, sem nome nem documento de segurado.
- **Dado** uma corretora sem emissão **então** a rodada segue e ela conta zero.
- **Dado** falha em uma corretora **então** nada da rodada é gravado, há um aviso e o dado anterior continua.
- **Dado** um endosso novo em apólice antiga **então** ele aparece em até 7 dias (se a rodada do último dia do prazo falhar ou for cortada pelo teto, na rodada seguinte que o alcançar), e o mês fechado não é alterado.
