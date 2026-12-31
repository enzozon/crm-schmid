# Spec 066 — Conferência total: Bradesco, Justos e Youse

- **Status:** rascunho
- **Issue:** #652 (complementa #494, #506 e #616)
- **Tamanho (/maestro):** crítica (dinheiro, migração, portais)
- **Autor / data:** Claude (t141a) — 2026-12-29

## Objetivo
Dar a cada valor de produção do CRM uma segunda fonte independente, comparada sozinha a cada coleta, e mostrar como não conferido tudo o que ela não provar. O gestor cobra meta e liga para corretora com esses números. As conferências das specs 053, 055 e 058 seguem valendo, mas parte delas refaz a conta do mesmo dado.

## Resposta curta

| Portal | Segunda fonte | Prova valor? | Prova quantidade? | Menor nível comparável | Hoje existe? |
|---|---|---|---|---|---|
| **Bradesco** | PDF "Mapa de Produção Comercial – Visão Assessoria" | sim, líquido | sim, itens | corretora × produto, por data de corte | não |
| **Justos** | lista de apólices (`consulting/policies`), outra consulta do portal | **não tem** | sim, apólices | apólice | só um pedaço |
| **Youse** | relatórios CSV do portal, contra os indicadores da tela | sim | sim | mês hoje; dia, se a sonda confirmar | mês sim, dia não |

Sem segunda fonte, e a tela diz "não tem":
- **Bradesco:** comparação por apólice, comissão, Prêmio Aceito e cancelamento separado do líquido.
- **Justos:** prêmio cheio na emissão, cancelado e líquida em reais; comissão.
- **Youse:** apólices ativas, cotações realizadas e os meses que vieram do arquivo da Youse.

**Limite comum:** as duas pontas saem da mesma seguradora. Isso pega erro de leitura, de filtro, de exportação e de cálculo. Não pega erro que a seguradora repita nas duas.

## Regras de negócio
1. **O que é segunda fonte:** outra tela, consulta, relatório ou documento, com leitura própria. Não contam: segundo cálculo sobre as mesmas linhas; cópia do banco; e o resumo que vem na mesma resposta das linhas. Essas provas continuam, com o nome de "segundo cálculo".
2. **Não servem no Bradesco:** a Consulta Expressa (emissão bruta), o Prêmio Aceito (outra métrica) e as APIs avaliadas na spec 008 (não trazem o realizado).
3. **Compara item a item**, em quantidade e em valor, por dia, apólice ou corretora, conforme a tabela acima. O total do mês é comparado também, mas não basta: faltas dos dois lados podem se anular.
4. **Item que só existe em um lado é diferença**, mesmo com valor zero no outro. Nunca é ignorado.
5. **Mesmo recorte ou nada.** Data de corte, período ou critério diferente dá "sem prova" (`corte_diferente`), nunca diferença. Nada é interpolado nem estimado.
6. **Folga:** zero em quantidade. Em dinheiro, zero quando as duas pontas têm centavos. Quando uma só mostra reais inteiros, a outra é arredondada para reais antes de comparar, item a item, com meio para cima (`ROUND_HALF_UP`, como em `producao/bradesco_conferencia.py:130`), e o resultado grava `precisao_reais = true`.
7. **Resultado de cada item:** `confere`, `explicada` (motivo de lista fixa, provado pelos dados), `sem_explicacao` ou `sem_prova`. Não há botão para ignorar nem motivo digitado à mão (spec 053, regra 4).
8. **Mês conferido pela segunda fonte:** só com todos os itens em `confere` ou `explicada`, e o período inteiro coberto: o mês todo, se já terminou; no mês corrente, até o corte (na Youse, até ontem). `explicada` não supre prova que falta: na Justos, o prêmio sem segunda fonte mantém o mês em `falta_conferir`, mesmo com a quantidade toda explicada.
9. **Diferença sem explicação:** o mês vira `nao_bate` e sai inteiro do percentual (spec 062, regra 3), mesmo que o total feche.
10. **Falta de prova:** o mês vira `falta_conferir`, com o motivo. Erro de leitura da segunda fonte também é falta de prova.
11. **Metas não mudam.** A segunda fonte não publica, não segura, não corrige e não fecha mês. O botão "atualizar Metas" da Justos continua exigindo a prova de hoje, e só ela.
12. **A falha da segunda fonte não derruba a coleta.** A primeira é gravada como hoje.
13. **Mês fechado** também é reconferido quando chega leitura nova. Muda a situação, nunca o valor.

## Bradesco

**Primeira fonte:** a planilha exportada da tabela do Power BI (`deploy/local/bradesco_coletar.py`, `_mapa`).
**Segunda fonte:** o PDF do Mapa. É outro arquivo, com data de corte própria impressa, total impresso por corretora e grupo, e outro leitor (`importadores/mapa_pdf.py:45`). Um erro de exportação, filtro ou coluna da planilha não se repete nele. **Limite:** os dois devem sair da mesma base do Bradesco.

**Compara:** `realizado` e `itens` do mês, por corretora × produto e no total do grupo, com a mesma data de corte. Casa pela chave do nome cortada em 32 caracteres nos dois lados. Chave repetida em um dos lados fica `sem_prova` (`nome_ambiguo`), e o total segue comparado.
- **Por apólice:** não tem. **Por dia:** só como diferença entre dois cortes, quando houver os dois PDFs.
- **Acumulado do ano:** comparado e mostrado à parte, sem decidir o mês. A spec 008 já registra divergência conhecida entre BI e PDF no ano, e a causa não está provada.

| Já existe | Onde |
|---|---|
| Leitura do PDF e da planilha, com itens | `producao/importadores/mapa_pdf.py:45`, `bi_xlsx.py` |
| Soma das corretoras × total do grupo, do mesmo arquivo | `producao/bradesco_conferencia.py:139` |
| Produção × Metas | `producao/bradesco_conferencia.py:170` |
| Tela sem valor na coluna do portal | `producao/conferencia.py:234` |

**Falta:**
- comparar o PDF com a planilha; hoje, no mesmo corte, o fechamento escolhe a planilha e não olha o PDF (`producao/fechamento.py:273`);
- conferir itens: a spec 058 não confere;
- receber o PDF sem publicar. Publicado, ele prevalece sobre o BI na tela (spec 007, regra 1.5). A prévia não serve de prova guardada, porque expira em 24 horas: o que o PDF diz fica em `conferencia_segunda_fonte`, gravado já na prévia. Sem BI do mesmo corte, os itens entram com `valor_crm` nulo, em `sem_prova` (`primeira_fonte_ausente`), e são comparados quando o BI chegar.

**Quando roda:** ao carregar o PDF em Produção → Importar, já na prévia e sem confirmar; e depois de cada coleta do BI, contra a última leitura do PDF do mesmo corte. **O PDF hoje é baixado à mão:** a comparação é automática, a chegada do arquivo não. A parte 1 diz se o robô consegue baixá-lo na sessão que já usa. Sem PDF do corte, o mês fica `falta_conferir` (`segunda_fonte_ausente`).

## Justos

**Primeira fonte:** o extrato mensal, `consulting/production` (`justos/coletor.py:39`).
**Segunda fonte:** a lista de apólices, `consulting/policies` (`justos/apolices.py:45`). É outra consulta e outra tela: uma apólice que o extrato perdeu pode aparecer nela.

**Por que as provas de hoje não bastam:** o resumo vem na mesma resposta das linhas (`justos/coletor.py:39`), e o segundo cálculo lê o arquivo gravado a partir dessas linhas (`justos/conferencia.py:1391`). Os dois provam a conta, não o extrato. Filtrar a mesma consulta por data ou corretora também não é independente.

**Compara, por apólice (código HMAC da spec 052):**

| O quê | Extrato | Lista | Situação |
|---|---|---|---|
| Quantidade | apólices com emissão no mês | apólices com início de vigência no mês | **sim**, por apólice; mês diferente nas duas fontes é `sem_prova` (`datas_diferentes`), porque o critério de data não é o mesmo (regra 5) |
| Cancelamento | apólice que o CRM descontou | inativa antes do fim do contrato | **mesma fonte**: é a lista que diz ao CRM o que foi cancelado. Mostrado como "segundo cálculo", não conta como prova (regra 1) |
| Valor pago | soma de `amount_paid_by_customer` | `amount_paid_cents` | **não tem**: a sonda de 31/12/2026 não confirmou o campo da lista |
| Prêmio cheio, cancelado e líquida em reais | cálculo do CRM | — | **não tem** |

Apólice que começou antes de 04/2025 não tem a história inteira no extrato: quantidade `explicada` (`fora_do_historico`).

O valor pago não é comparado: `amount_paid_cents` não é o acumulado da apólice, e comparar daria diferença falsa na maioria. O prêmio cheio, o cancelado e a líquida seguem sem segunda fonte.

| Já existe | Onde |
|---|---|
| Anual ativa na lista e sem linha no extrato | `justos/conferencia.py:1582`, tabela `conferencia_faltas` |
| Situação e vigência na prova, só de apólice com linha no mês | `justos/prova.py`, `_apolices` |
| Segundo cálculo, antes de publicar | `justos/coleta.py:333` |

**Falta:** o sentido contrário (no extrato e fora da lista); mensais, suspensas e inativas; e levar as faltas para a tela da spec 062, que hoje não as lê.

**Quando roda:** em toda coleta da Justos (07:30, com segunda chance às 10:30, dias úteis), com a lista que ela já baixa. Sem consulta nem login a mais. Uma leitura cobre todos os meses de 2026. Sem a lista: `falta_conferir` (`lista_nao_lida`).

**Efeito esperado:** enquanto o prêmio não tiver segunda fonte, nenhum mês da Justos aparece como conferido, e o percentual da tela cai. É o que a regra "o que não estiver provado aparece como não conferido" pede.

## Youse

**Primeira fonte:** os indicadores da tela de relatórios, que são o número publicado.
**Segunda fonte:** os CSV de vendas e cancelamentos. São independentes como saída: o portal calcula o indicador, o CSV lista as apólices, e os dois já apareceram com contagens diferentes. **Limite:** a mesma tela entrega os dois.

**Compara:**
- **Mês, já existe:** quantidade, prêmio emitido, líquido, parcela, renovações e cancelamentos.
- **Dia, falta:** o filtro da tela em um dia só, contra as linhas do CSV daquele dia. Mostra em que dia está a diferença, e não só que ela existe.
- **Por apólice:** só o CSV tem. O indicador é um total, então não há duas pontas.

**Cuidado com o dia:** o indicador do mês pode deixar fora venda cancelada no mesmo período. No filtro de um dia, o período é o dia. Por isso a soma dos dias pode ser diferente do mês sem erro, e as duas comparações ficam separadas. A parte 1 confirma também se o filtro usa a data de início de vigência, que é a do CSV.

| Já existe | Onde |
|---|---|
| Indicador × CSV por mês, na coleta | `bots/youse/src/bot_youse_renda/conferencia.py` |
| O mesmo, refeito dos CSV guardados | `producao/youse_conferencia.py:211` |
| Linhas inteiras que explicam a diferença | `producao/youse_conferencia.py:145` |
| Filtro de período e leitura dos indicadores | `relatorios.py:134` e `:102`, no bot |

**Falta:**
- a leitura por dia;
- **o mês que não confere não chega à tela.** Ele vira prévia (spec 055, regra 4), e a conferência só lê o ativo (`producao/youse_conferencia.py:267`). A tela pode mostrar `bate` com o número antigo enquanto o portal já mostra outro. A prévia mais nova que o ativo passa a deixar o mês em `nao_bate` (`previa_nao_confere`).

**Quando roda:** o mês, em toda coleta (11:45, segunda chance às 15:45, dias úteis). Os dias, no fim da mesma sessão, depois dos meses gravados no pacote: ontem primeiro e até 10 dias ainda não lidos por rodada, dentro do prazo de 25 minutos. Dia não lido é `sem_prova`, e o mês espera. A rodada das 15:45, que hoje é pulada quando os meses já foram coletados (`producao/youse_coleta.py:209`), roda também quando faltar dia, só para os dias. Mês fechado entra enquanto couber na janela, embora a coleta de meses o pule (`:85`); a lista de dias que faltam vai no pedido ao coletor, que não lê o banco. As linhas de mês fechado vêm dos CSV guardados em `producao_youse_relatorios`.

**Janela do portal:** ele devolve cerca de seis meses. A partir de 02/01/2027, julho de 2026 já não cabe inteiro. Dia que sair da janela sem leitura nunca mais terá essa prova. Julho não espera a parte 5: se a sonda confirmar o filtro por dia, os 31 dias são lidos na própria parte 1 e guardados fora do repositório, para a parte 5 gravar.

**Meses vindos do arquivo da Youse:** segunda fonte não tem. Aparecem com o valor, em `falta_conferir` (`sem_segunda_fonte`). Isso muda a regra 11 da spec 055, que hoje os deixa fora da conferência.

## Diferenças explicadas
Só estes motivos, e só quando os dados provam:

| Portal | Motivo | Prova exigida |
|---|---|---|
| Youse | `linhas_fora_do_indicador` | linhas inteiras explicam a diferença exata, em quantidade e valor (spec 055) |
| Justos | `fora_do_historico` | apólice que começou antes do primeiro mês do extrato (04/2025) |

No Bradesco não há motivo explicado conhecido. Motivo novo entra por mudança desta spec, com teste. Na Youse, a diferença explicada conta como conferida, com a explicação à vista (resposta 4).

## Modelo de dados

| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| conferencia_segunda_fonte | tenant_id | uuid | não | RLS `ENABLE` e `FORCE` |
| | seguradora, fonte | text | não | código fixo |
| | mes | date | não | primeiro dia |
| | item_tipo | text | não | `mes`, `dia`, `corretora`, `apolice` |
| | item | text | não | dia; chave da corretora e produto; ou HMAC. Nunca nome de segurado nem número de apólice |
| | medida | text | não | `quantidade`, `valor`, `valor_pago`, `cancelada` e afins |
| | valor_crm, valor_fonte | bigint | sim | centavos ou unidades; nulo é "não existe nesse lado" |
| | situacao, motivo | text | não, sim | regra 7; motivo obrigatório fora de `confere` |
| | precisao_reais | boolean | não | comparado em reais inteiros (regra 6); padrão `false` |
| | corte | date | não | até que dia a leitura vale |
| | base | text | não | importação, coleta ou SHA-256 comparado |
| | lida_em | timestamptz | não | |

Chave: tenant, seguradora, fonte, mês, tipo, item e medida. A leitura nova troca o mês inteiro, na mesma transação. Se `base` não é mais o que o CRM mostra, o resultado vale como `conferencia_antiga`.

Migração: uma tabela nova, com o próximo número livre; reversível. A descida apaga só resultados: Justos e Bradesco se refazem com nova leitura, mas **o dia da Youse fora da janela se perde**. Por isso ela recusa com dado da Youse, salvo `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`.

## Contrato da API
Sem rota nova. Campos acrescentados às rotas da spec 062:

| Rota | Campo | Conteúdo |
|---|---|---|
| `GET /producao/conferencia` | `segunda_fonte` em cada seguradora | `nome` (nulo se não tem), `situacao`, `motivo`, `lida_em`, `itens`, `sem_explicacao`, `precisao_reais`, `total` (valor da segunda fonte na medida principal do mês; nulo sem prova), `decidiu` (verdadeiro só quando a segunda fonte pôs o estado em `nao_bate` no CRM; falso se a primeira fonte já divergia) |
| `GET /producao/conferencia/{seguradora}` | `diferencas[]` | tipo, dia ou corretora, medida, CRM, segunda fonte, diferença, motivo, `situacao` (a do item) |

- Apólice da Justos sai agrupada por dia, medida, motivo e situação, só com a contagem. O código HMAC não vai para a resposta.
- `POST /producao/fechamento/marcas` passa a responder 409 com diferença sem explicação.

## Telas
Sem tela nova. Na tela da spec 062:

| Situação | Estado | O que aparece |
|---|---|---|
| Segunda fonte confere, e o resto também | `bate` | como hoje, com o nome da segunda fonte e a hora |
| Diferença sem explicação | `nao_bate`, `onde = crm` | valor dos dois lados, quanto falta e quantos itens |
| Total igual e itens diferentes | `nao_bate` | "o total bate, mas há diferença em N itens" (`itens_se_compensam`), com `falta` nula |
| Segunda fonte ausente, antiga ou com outro corte | `falta_conferir` | o que falta e o que fazer |
| Não existe segunda fonte | `falta_conferir` | "não tem segunda fonte" |

- **Ordem:** sem dado ou incompleto; diferença já provada hoje; diferença da segunda fonte; Metas; falta de prova; bate.
- A regra entra **depois** de `_resumir` (`producao/conferencia.py:215`). Essa função também decide o envio às Metas em `_exigir_prova` (`:279`), que não pode mudar. O fechamento mensal não passa por ela (`producao/fechamento.py:362`, `:432`): lê a mesma situação por conta própria, também na parte 2, para as duas telas nunca se contradizerem.
- A lista por corretora do Bradesco segue a regra 6 da spec 062: se não soma a diferença, vem nula, com motivo.
- **Marcar conferido:** recusado com diferença sem explicação. Se ela surgir depois da marca, o mês mostra "mudou depois de conferido". Falta de prova não trava a marca, como hoje, mas o motivo fica à vista.

## Aviso
Pelo canal que já existe (`robos/avisos.py:486`), motivo `conferencia_sem_explicacao`.
- Leva seguradora, mês e quantos itens. Nunca valor, corretora ou apólice.
- Sai uma vez por conjunto de diferenças; se o conjunto mudar, sai de novo.
- Usa `robo = 'leitura_portais'`, que a tabela `robo_avisos` já aceita. Segunda fonte ausente não avisa: aparece na tela.

## Casos de borda
- PDF de outro corte → `corte_diferente`; o mês continua como estava.
- PDF ilegível ou com produto novo → recusado como hoje; `segunda_fonte_ausente`.
- BI reprocessado no mesmo corte → compara de novo com a leitura guardada do PDF.
- Corretora só no PDF ou só no BI → diferença, com o outro lado vazio.
- Lista da Justos incompleta → não compara; nunca lista vazia.
- Venda do último dia que muda de mês entre as duas consultas → diferença nos dois meses, até a parte 1 definir a regra de data.
- Dia da Youse sem venda → zero nos dois lados confere.
- Indicador da Youse mudou entre a leitura do mês e a do dia → o dia é relido na rodada seguinte.
- Mês corrente → comparado até o corte; só conta como mês inteiro depois de fechado.

## Permissões
As da spec 062: Bradesco e Youse, só gestor; Justos, editor de Metas e titular da posição. A RLS da tabela repete essas regras. Grava a coleta (`crm_owner`); na carga do PDF, quem já pode carregar hoje (gestor e administrativo, `producao/importacoes.py:44`), só do próprio tenant e só em linhas do Bradesco, por uma função do banco que troca o mês. O administrativo grava, mas não lê o resultado: a leitura segue só do gestor.

## Dados pessoais envolvidos
- Nenhum de segurado. Apólice só por HMAC; o PDF tem nome de corretora, que já fica em `producao_corretor`.
- Os campos de valor pago da Justos não são lidos para esta comparação. Nome, placa e CPF continuam descartados na página.
- Log e aviso só com código e contagem. Fixtures 100% fictícias.

## Fonte de dados
- Bradesco: PDF do Mapa, por data de corte. Justos: `consulting/policies`, por coleta. Youse: tela de relatórios filtrada por dia. Só leitura, na sessão que a coleta já abre, sem login a mais; captcha só humano. Justos e Youse têm trava de um login por dia; o Bradesco não tem (`bradesco_coletar.py:244`, `bradesco.sh:172`). Se o PDF for automatizado, o robô o baixa na sessão aberta e desiste se ela cair.

## Partes
Cada uma cabe em um dia. A 1 vem antes de todas; 3, 4 e 5 dependem da 2 e são independentes entre si.

### Parte 1 — Sonda (só leitura, feita pelo orquestrador)
**Começar pela Youse, antes de 02/01/2027**, para não perder julho.
- **Youse:** o filtro de um dia funciona? Por qual data? Quanto demora?
  - **Respondido em 29/12/2026:** funciona. Vendas saem pela data de início de vigência e cancelamentos pela data do cancelamento, as mesmas dos CSV. Cada dia leva cerca de 5,5 segundos. Julho de 2026 inteiro foi lido e guardado fora do repositório.
  - Contra os CSV guardados, os 31 dias iguais em vendas novas, prêmio emitido, prêmio líquido e quantidade de vendas; cancelamentos, 30 iguais e 1 dia em que o portal conta menos que o CSV. A soma dos dias deu igual ao indicador do mês em vendas novas, prêmio líquido, quantidade de vendas e nos dois de cancelamento.
- **Justos:** o que é `amount_paid_cents`? A data de início casa com a da emissão? Alguma consulta ou documento da apólice traz o prêmio contratado?
  - **Respondido em 31/12/2026** (extratos de 04/2025 a 12/2026 contra a lista inteira):
  - **`amount_paid_cents`: não confirmado, vira "não tem".** Nas anuais ativas iniciadas desde 04/2025, só cerca de 1 em 5 bate, com folga de 1 centavo, com o acumulado pago pelo cliente; nas mensais ativas, menos de 1 em 10. Com o prêmio líquido sem IOF não bate quase nenhuma. O campo não é o acumulado, e o significado dele segue desconhecido. Parte da lista vem sem o campo.
  - **Data de início × emissão:** a mesma em cerca de 3 de cada 4 apólices que estão nas duas fontes. Quase todas as outras têm início mais de 30 dias antes da primeira cobrança lida, em outro mês. Em 2026, quase todas as anuais ativas caem no mesmo mês nas duas fontes, então a quantidade serve de segunda fonte, apólice por apólice.
  - **Prêmio contratado: não tem.** Nenhum campo das duas consultas, na linha examinada de cada uma, traz prêmio contratado, documento ou link.
  - **Consequência:** a parte 4 compara só a quantidade. Valor pago e prêmio ficam sem segunda fonte, e o mês segue em `falta_conferir`.
- **Bradesco:** de onde sai o PDF, o robô consegue baixá-lo e o portal guarda os meses fechados?
  - **Respondido em 29/12/2026:** nenhum dos 13 itens de "Relatórios Gerenciais BARE" é um PDF para baixar. O PDF que já temos foi gerado pelo MicroStrategy, não pelo Power BI, então vem mesmo de outro sistema. A origem provável é o item "Piloto MicroStrategy - Painel Assessorias", não confirmada: ele não abriu na sessão do robô.
  - **Baixar pelo robô:** não tem. **Meses fechados:** não tem; o "Mapa de Produção" do Power BI só mostra o mês corrente, sem filtro de mês. O "Resultado Comercial" traz prêmio ganho e sinistro, que não é produção emitida e não serve de prova.
  - **Consequência:** a parte 3 segue só com o PDF carregado à mão. Mês sem PDF fica em `falta_conferir`.
- **Aceite:** respostas escritas aqui, sem valor real. O que não se confirmar vira "não tem".
- **Arquivos:** esta spec; script descartável fora do repositório.

### Parte 2 — Tabela e estado na conferência
- **Aceite:** migração sobe, desce e sobe; RLS isola tenant e papel; cada linha da tabela de "Telas" tem um teste, na conferência e no fechamento; prévia da Youse mais nova que o ativo deixa o mês em `nao_bate`; a prévia e o envio às Metas dão o mesmo resultado com e sem diferença gravada.
- **Arquivos:** `backend/alembic/versions/NNNN_conferencia_segunda_fonte.py`, `backend/app/producao/segunda_fonte.py` (novo), `producao/conferencia.py`, `producao/fechamento.py`, `producao/youse_conferencia.py`, `backend/tests/test_segunda_fonte_db.py` (novo), `test_conferencia_valores_db.py`.

### Parte 3 — Bradesco: PDF × BI
- **Aceite:** PDF carregado compara sem publicar e sem mudar a Produção; 1 real ou 1 item alterado em uma corretora aparece nela; duas alterações que se anulam dão `itens_se_compensam`; corte diferente não compara; nova coleta do BI compara de novo.
- **Arquivos:** `backend/app/producao/segunda_fonte_bradesco.py` (novo), `producao/importacoes.py`, `backend/app/cli.py`, testes. O download automático fica fora: a sonda não achou de onde baixar o PDF.

### Parte 4 — Justos: extrato × lista
- **Aceite:** apólice só no extrato e apólice só na lista aparecem, de qualquer tipo e situação; lista não lida dá `falta_conferir`; falha na comparação não derruba a coleta nem muda publicação ou fechamento; prêmio sem segunda fonte nunca sai `bate`; nenhum identificador em claro no banco ou no log.
- **Arquivos:** `backend/app/justos/segunda_fonte.py` (novo), `justos/apolices.py`, `justos/coletor.py`, `justos/coleta.py`, testes. O arquivo de prova (spec 053) não muda de formato.

### Parte 5 — Youse: dia a dia
- **Aceite:** no portal simulado, diferença em um dia aparece só nele; falha ou prazo nos dias não perde os meses já lidos; no máximo 10 dias por rodada, sem reler dia conferido e não alterado; `sem novidade` ainda grava os dias lidos.
- **Arquivos:** `bots/youse/src/bot_youse_renda/relatorios.py`, `backend/app/producao/youse_coletor.py`, `producao/youse_coleta.py`, `producao/segunda_fonte_youse.py` (novo), testes. O pacote da spec 055 não muda: os dias seguem à parte.

### Parte 6 — Textos, marca e aviso
- **Aceite:** cada motivo novo tem frase em português na tela; a marca é recusada com diferença sem explicação, e marca antiga mostra que mudou; o aviso sai uma vez por conjunto, sem valor nem nome.
- **Arquivos:** `frontend/src/components/producao/conferencia/` (`textos.ts`, `Detalhe.tsx`, `Caminho.tsx`), `frontend/src/api/schema.d.ts`, `backend/app/producao/fechamento.py`, `backend/app/robos/avisos.py`, testes.

### Parte 7 — 2026 mês a mês
- **Aceite:** cada mês de 2026 com situação nos três portais, e a tabela entregue ao Enzo fora do repositório: portal, meses conferidos, bate ou não, diferença em reais, o que falta. Nada é corrigido sem ele ver.
- **Arquivos:** nenhum no repositório, salvo o status desta spec.

## Critérios de aceite
- **Dado** segunda fonte igual item a item, no mesmo corte e no mês inteiro, **e** as provas de hoje em ordem **então** o mês fica `bate`.
- **Dado** um item diferente sem motivo provado **então** o mês fica `nao_bate`, sai do percentual, avisa uma vez e não pode ser marcado como conferido.
- **Dado** faltas que se anulam no total **então** o mês não fica `bate`.
- **Dado** segunda fonte ausente, ou que não existe, **então** o mês nunca fica `bate`, e o motivo aparece.
- **Dado** só o segundo cálculo sobre as mesmas linhas **então** ele não conta como segunda fonte.
- **Dado** qualquer resultado desta spec **então** valor das Metas, publicação e fechamento da Justos são idênticos aos de antes.
- **Dado** outro tenant ou papel sem acesso **então** nada aparece.

## Fora do escopo
- Ezze, Suhai, MAPFRE e Zurich (mesma tabela e regras, em spec própria); corrigir valor, mês fechado ou Metas; tela nova; motivo digitado à mão; login ou horário novo nos portais.

## Respostas do Enzo (2026-12-29)
1. **PDF do Bradesco:** sai de "Relatórios Gerenciais BARE" (`painel-do-usuario/assessorias/relatorios-gerenciais-bare`), página que o robô já abre. O relatório geral sai de "Consulta Expressa Assessoria", que continua sem servir de prova (regra 2). A parte 1 não achou o PDF nessa página (ver a resposta da sonda); falta ele mostrar onde clica.
2. **Justos em "falta conferir"** enquanto o prêmio não tiver segunda fonte: sim.
3. **Relatório mensal por apólice da Justos e da Youse:** ele vai verificar; voltar ao assunto em 04/01/2027.
4. **Diferença explicada da Youse** conta como conferida, com a explicação à vista: sim.
5. **Meses da Youse vindos do arquivo** aparecem como "não tem segunda fonte": sim.
