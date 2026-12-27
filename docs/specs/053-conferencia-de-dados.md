# Spec 053 — Conferência de dados (portal × arquivo × banco × tela × Metas)

- **Status:** protótipo escolhido (`prototipos/conferencia-dados/final.html`); entrega a concluída, próxima é a entrega b
- **Issue:** #494
- **Tamanho (/maestro):** crítica (muda o que vai para as Metas e o que o Enzo confia)
- **Autor / data:** agy (t060) — 2026-12-23. Protótipos: `prototipos/conferencia-dados/`.

## Objetivo
O Enzo abre uma tela e vê, com prova, se o CRM bate com o que foi extraído de cada site, por seguradora e mês, para prêmio, quantidade, cancelamento e comissão. Mês que não bate não vai para as Metas.

## Regras de negócio
1. **Situações** (por seguradora × mês × medida). Tolerância: 1 centavo por linha, como a regra 6 da Justos (`justos/coletor.py:197`), e zero para quantidades.
   - **Confere:** as 5 colunas (portal, arquivo, banco, tela, Metas) existem e a diferença está dentro da tolerância.
   - **Diverge:** todas existem e alguma passa da tolerância. Barra a publicação.
   - **Parcial:** parte das medidas ou parte das colunas confere e o resto não pôde ser lido (ex.: mês provisório sem comissão por linha, `coletor.py:215`). Não publica a medida faltante.
   - **Sem prova:** falta o arquivo extraído, o resumo do portal ou o segundo cálculo. **Falta de arquivo nunca é "confere"**: sem arquivo, a linha é "sem prova" e o mês fica barrado se ainda não foi publicado.
2. **Segundo cálculo independente:** parte só do arquivo extraído e **não importa nenhuma função do robô** (`coletor.py`, `importadores/`). Ponto de partida: o script da t477c (`docs/auditorias/justos-robo-producao.md`, seção 12), que bateu nos 12 meses de 2026. Compara também com o resumo do próprio portal, quando existe (Justos: `summary`, `docs/auditorias/justos-robo-producao.md` §2).
3. **Quando roda:** depois de cada coleta e **antes de publicar nas Metas**. Hoje a Justos publica na mesma transação da gravação (`justos/coleta.py:160`, `_gravar`) e o acumulado Bradesco depois da importação (`metas/coleta.py:22`). A conferência entra entre os dois passos.
4. **Trava das Metas, por medida:** a medida que diverge ou está sem prova **não atualiza as Metas**, e vale o último valor bom dela. No mês parcial, o que confere é publicado e só a medida que falta fica barrada: a comissão provisória do mês corrente não segura o prêmio. Prêmio e cancelamento andam juntos, porque a líquida depende dos dois. Mês já publicado sem arquivo guardado continua publicado, marcado "sem prova"; a tela mostra o motivo; o Enzo recebe aviso pelo canal de `robos/avisos.py:321` (`avisar`). Reaproveita `meses_pulados` da Justos (migração 0085, `justos_renda_publicar_meses`). Só a regra de "mês oficial" já existente pode liberar, nunca um clique de ignorar.
5. **Limite da prova:** prova que o CRM **reproduz o portal**, não que o portal está completo. Faltas ficam na lista própria **"o portal não trouxe"** (exemplo: as 7 apólices ativas que a Justos não listou na produção; achado 3 e item 12 da auditoria). Entra nessa lista o que outra fonte do portal mostra e a produção não: Justos `consulting/policies` ativas sem linha; Bradesco, apólice na base e fora do BI. Está fora da conta de "confere".
6. **Linha aberta mostra:** hora da coleta, regra usada (código + versão), SHA-256 do arquivo e a diferença até a corretora e a apólice pelo código irreversível já autorizado (HMAC; nunca nome, CPF ou placa de segurado). A prova guarda só o código da corretora; a tela mostra o nome dela, buscado no cadastro do CRM na hora, conforme a permissão de quem vê. Sem cadastro, mostra "não vinculada" e o código.

## De onde sai cada coluna
| Coluna | Justos | Bradesco | Youse |
|---|---|---|---|
| Portal | `summary` por mês (`coletor.py:163` `extrato`, campos `bilhetes_issued`, `statement_gross`) | PDF/XLSX do BI e "Prêmio aceito"; totais do próprio arquivo (`producao/importacoes.py:71` `totais`) | **não existe hoje** (robô só cadastra pedido: `robos/youse.py`; sem leitura de produção) |
| Arquivo extraído | linhas lidas em memória (`coletor.py` `Linha`), guardadas por mês como prova (`justos/prova.py`) | arquivo enviado/coletado; guarda nome, SHA-256 e tamanho, **não o conteúdo** (`importacoes.py:224`, `arquivo_bytes` é inteiro) | **não existe hoje** |
| Banco | `justos_renda_importacoes.payload` (pacote v1, `coleta.py:45`) e detalhe por corretora (`corretoras.py:98`) | `importacoes_producao` + produção/parcelas (0004), impressão do conteúdo (`importacoes.py:109`) | **não existe hoje** |
| Tela | Produção Justos (`frontend/src/pages/producao/JustosPage.tsx`) | Produção Bradesco (`frontend/src/pages/producao/`) | **não existe hoje** |
| Metas | `justos_renda_competencias` (publicadas, 0083/0085) | `metas_sincronizar_acumulado_bradesco` (`metas/coleta.py:30`) | **não existe hoje** |
| Cancelamento | só após #474 (hoje `adjustment_cents` fixo em 0, `coletor.py:267`) | a conferir no BI | **não existe hoje** |
| Comissão | `commission_csv_cents` × `commission_panel_cents` (`schemas.py:72`) | **não existe hoje** na produção lida | **não existe hoje** |

Cada linha "não existe hoje" aparece na tela como **sem prova**, nunca vazia nem verde. Quando a entrega c/d criar a coluna, a linha passa a usar a regra 1.

## Arquivo de prova
- Guardar **5 anos** o que foi extraído, **sem nome, CPF nem placa** (a Justos já descarta nome e placa antes de sair do navegador; `auditoria` §8), **fora do git**, diretório com permissão 0700/arquivos 0600, **dentro do backup** (`deploy/`).
- A leitura da Justos é guardada desde a #506 (abaixo). O Bradesco guarda nome, SHA-256 e tamanho, não o conteúdo (conferido em `importacoes.py:224` e 0004:747). Conferir na entrega c se `resumo` (jsonb) traz algo além de contagens e soma.
- Arquivo que não puder ser limpo **não é guardado**; para o Enzo decidir antes. Mês sem arquivo guardado vira "sem prova" na reconferência.

### Justos (#506, parte 1)
- **Quando:** a cada coleta aceita, um arquivo por mês lido, desde 04/2025. Mês com defeito também é guardado, com o código do motivo; se não deu para ler inteiro, fica sem o resumo.
- **O que tem:** regra e versão, mês, resumo do portal (linhas, prêmio, comissão, provisório, emissões) e, por linha, tipo, HMAC da apólice, HMAC da corretora, parcela, data e hora, prêmio e comissão. A lista é fixa no código: campo novo do portal não entra. O HMAC da apólice é o mesmo da spec 052, o que permite cruzar com os cancelamentos. Corretora com CPF fica só com a marca `pf`.
- **Situação e vigência (formato 2, #506):** `apolices` traz, só para as apólices com linha no mês e presentes na lista do portal, o HMAC, a situação como o portal a escreve, o início e o fim da vigência. `lista_lida` diz se a lista foi lida naquela coleta. Sem ela, `apolices` é nulo, nunca lista vazia. Data inválida ou fora do calendário vira nulo e não derruba a prova.
- **Arquivos do formato 1** continuam válidos, com o mesmo SHA-256, e servem para provar o número original de parcelas. Para eles, cancelada e líquida ficam "sem prova".
- **A hora da coleta fica no índice, não no arquivo.** Com ela no conteúdo, a mesma leitura teria outro SHA-256 a cada dia. As linhas são ordenadas, então a ordem do portal também não muda o SHA-256.
- **Onde:** `$CRM_RAIZ/justos-prova/<tenant>/<sha256>.json` (padrão `~/.local/state/crm`), 0700 e 0600, por arquivo temporário e troca. Conteúdo repetido não gera outro arquivo.
- **Índice:** `justos_provas` (migração 0102), uma linha por coleta e mês: hora, posição gravada, SHA-256, tamanho, regra e versão. Só gestor e administrativo do tenant leem; só a coleta grava.
- **Falha não derruba a coleta nem muda valor.** O mês fica sem prova e sai um aviso só com o código. Sem o segredo das apólices, ou com ele trocado (`segredo_mudou`, spec 052), nenhum mês tem prova: o HMAC novo não cruzaria com `justos_apolices`. Se só a conferência das provas anteriores falhar, o aviso diz isso e a prova da coleta vale.
- **Banco e disco:** o índice só é gravado depois do arquivo. Se a transação cair, sobra arquivo sem índice, nunca o contrário. Cada coleta confere se os arquivos do índice existem e têm o tamanho gravado, e avisa uma vez por conjunto de meses. Quem lê a prova confere também o SHA-256: arquivo alterado vale como ausente.
- **Retenção:** 5 anos a partir da última coleta que usou o arquivo. O expurgo diário tira as linhas vencidas do índice e depois apaga os arquivos que nenhuma coleta usa; `expurgo.sh --dry-run` só conta. A limpeza só apaga arquivo comum `<64 hex>.json` ou `.*.parcial` dentro de `<tenant>`: link simbólico, subpasta e outros nomes ficam. Arquivo fora do índice também espera 5 anos, para não perder prova depois de restaurar um banco antigo.
- **Backup:** `AAAA-MM-DD.provas.tar.age`, cifrado com a mesma chave (guarda 7). `restaurar.sh --provas` e o ensaio semanal conferem o SHA-256 de cada arquivo. O ensaio dá às provas um resultado separado do dump: prova alterada ou ilegível reprova; prova do índice sem arquivo só é contada. Falha no backup das provas não segura a cópia do dump para o Google Drive, e o backup sai com erro no fim.

## Segundo cálculo da Justos (#506, parte 2)
- **Onde:** `justos/conferencia.py`, sem importar `coletor.py`, `apolices.py` nem `prova.py`. Roda em `_gravar`, na mesma transação, depois da prova e antes de publicar. Compara com o pacote gravado, que é o que vai para as Metas. **Ainda não trava nada** (parte 3).
- **Medidas por mês:** emitida, emissões, movimento (soma das parcelas), linhas, comissão, cancelada e líquida. O portal informa movimento, linhas, comissão e emissões (`bilhetes_issued`). A emitida não tem coluna do portal: ela e as emissões só conferem se a soma das linhas também bate com o resumo dele.
- **Tolerância:** 1 centavo por linha em movimento e comissão, 1 centavo por apólice emitida na emitida e zero nas quantidades.
- **Emissões do portal:** `bilhetes_issued` conta toda cobrança mensal positiva e a parcela 1 das anuais; o CRM conta só a primeira cobrança da mensal. A coluna mostra o número do portal sem mexer nele, e a conferência o refaz pela regra dele: se não bate, "diverge" (`emissoes_do_portal`). Por isso a coluna pode ser maior que a do CRM num mês que confere. Sem o campo, a coluna fica vazia e o resto vale como antes.
- **Cancelada:** as regras da spec 052 escritas de novo. O arquivo prova o valor; o CRM só completa o que ele não prova, e aí o mês não passa de "parcial".
  - **Anual:** está cancelada a inativa cuja vigência durou menos de 355 dias. O valor é a emitida original menos o pago comprovado no extrato. O cancelado de um mês é a diferença entre a última coleta boa dele e a do mês anterior; a primeira coleta com a lista é o ponto de partida. Coleta sem a lista ou sem conferir os cancelamentos não serve de ponta.
  - **Cada coleta só se compara com o que o CRM descontou até o dia dela.** O que muda depois da primeira coleta com a lista, no mesmo mês, fica para a ponta seguinte.
  - **Última coleta do mês sem prova:** o desconto que o CRM fez depois da última ponta do mês e que a coleta seguinte confirma no mesmo valor deixa os dois meses "parcial" (`historico_incompleto`): o arquivo prova o valor, não o mês. Com outro valor, "diverge".
  - **Mensal:** a primeira cobrança devolvida por inteiro, no dia do estorno. Se o CRM a pôs em mês posterior porque o do estorno já tinha fechado, é "parcial".
  - **Só conta o que contou nas Metas** (spec 052, regras 6 e 7): mês da emissão publicado para o titular e apólice que não nasceu cancelada.
  - **Cancelamento que só uma marca do CRM exclui** (nunca contou, saiu do extrato, primeira vista ou primeiro desconto depois da publicação) é "parcial" (`so_o_crm_exclui`), mesmo com a marca certa, porque nenhum arquivo a confirma. A coluna do arquivo mostra o valor provado. Não depende de marca, e segue como antes, o mês nunca publicado para o titular e a apólice que os arquivos de hoje, todos lidos, não trazem.
  - **"Parcial":** apólice fora da lista ou que sumiu do extrato, vigência ilegível, à vista, sem redução de parcelas, pagamento ou estorno sem prova, original incerto ou diferente do que o CRM guarda, mensal cobrada de novo, desconto anterior à primeira coleta com a lista, e mês ilegível antes ou no meio do histórico. A dúvida fica no mês em que aparece, não nos seguintes.
  - **"Sem prova":** arquivo do formato 1 ou coleta sem a lista. **"Diverge":** o publicado não bate com o provado mais o que só o CRM diz.
- **Líquida:** emitida menos cancelada, com a pior situação das duas. Erros que se compensam não a deixam certa.
- **Parcela encolhida no cancelamento:** os arquivos de coletas anteriores do mesmo mês são procurados para toda anual do mês, sem depender do que o CRM guardou. Arquivo com mais parcelas do que o publicado é "diverge". Emitida que só bate pelo original do CRM, ou anual sem original guardado no CRM (já cancelada na primeira vista, ou nova em coleta sem a lista de apólices), é "parcial". O arquivo antigo só prova quando o número encolheu. Anual que vai de 10 a 12 parcelas e volta a 10 é "parcial" (#545): o 12 não é o original. Aumento, ou `parcelas_mudaram` no CRM, é "parcial". Se os arquivos antigos mostram mais de um número acima do de hoje (10, 7 e hoje 3), não se sabe qual vale: "parcial", mesmo quando o encolhimento foi em duas etapas. Se o prêmio mudou junto com as parcelas, vale a emitida guardada no CRM, também "parcial".
- **Emissão no extrato de outro mês:** a parcela 1 pode estar no extrato de um mês com o dia em outro. Se falta ler o mês do extrato, a emitida e as emissões que só batem com a apólice guardada no CRM são "parcial", não "diverge". Isso não vale para a apólice que a prova já põe em outro mês, que segue "diverge", salvo a mensal que pode ter nascido no mês que faltou.
- **Mês com defeito** fica sem prova. Nos seguintes, a última leitura boa dele diz que mensais já existiam; sem ela, a mensal nova deixa emitida e emissões "parcial". O mês com mensal a conferir (spec 046, regra 15) também fica "parcial" nas duas (`historico_incompleto`), mesmo que os valores batam: falta a venda dos dois lados.
- **Coleta sem conferir os cancelamentos** (spec 052, regra 9): emitida e emissões "parcial". **Mês provisório:** só a comissão é "parcial".
- **O portal não trouxe:** anual ativa na lista e sem linha nos arquivos. Com algum mês sem ler ou sem a lista, fica a relação anterior.
- **Falha não derruba a coleta:** os meses ficam sem prova e sai o aviso `conferencia_falhou`. Vale também para a montagem dos códigos das anuais ativas.
- **Exigências para a parte 3 (trava e tela):**
  - A trava só aceita conferência com `importacao_id` **e** `conferida_em` da coleta atual. Se a gravação da conferência falha, fica a da coleta anterior, e `importacao_id` sozinho não mostra isso: a posição é reaproveitada quando os números não mudam.
  - A tela diz que, em movimento e comissão, portal e banco vêm do mesmo resumo: ali só o arquivo confere de fato.

## Quem vê
Gestor e administrativo (mesmo padrão de `robos/rotas.py:35`, `Leitor`). **Comissão** só para quem edita Metas (`app_current_editor_metas()`, `metas/rotas.py:162`; precedente `rotas.py:304`). Comercial não vê. Se a seguradora tem regra mais restrita, vale a mais restrita: a **Youse** é só do gestor (decisão do Enzo em 22/12/2026, PR #433). Nas linhas da **Justos** em `conferencias` e `conferencia_faltas` vale a regra de `justos_apolices` (0090): só o editor de Metas e o titular da posição vigente, e a comissão continua só do editor. O gestor que não edita Metas não lê nada da Justos.

## Fechamento mensal e saúde das rotinas
- **Fechamento:** no 1º dia útil, uma tela lado a lado (portal · CRM · Metas) do mês anterior, com botão "marcar conferido" por seguradora, só para quem edita Metas e travado apenas quando há divergência. Mês com situação diferente de "confere" mostra o motivo antes de fechar (achado 4: fechamento em fim de semana/feriado).
- **Saúde:** última execução boa de coleta, leitura, backup e teste diário, reaproveitando `frontend/src/pages/robos` (`RobosPage.tsx`, `CartaoRobo.tsx`) e `GET /robos` (`robos/rotas.py:277`, `quadro_saude`) mais batimento (`robos/batimento.py:67`). Backup e teste diário **não existem hoje** como batimento: entram na entrega b.

### Fechamento (#577)
- **Tela** `/producao/fechamento` e rotas `GET /producao/fechamento?mes=AAAA-MM-01` (sem mês, o anterior) e `POST /producao/fechamento/marcas`. Nada é conferido de novo: a tela lê o que cada conferência concluiu e acrescenta o valor das Metas, lido na hora.
- **Metas:** a Justos usa a posição publicada para a competência, comparada sem folga: as Metas guardam uma cópia da posição, então 1 centavo já é outra posição. O Bradesco usa o último acumulado do mês do comercial que recebe a coleta, o mesmo que o relatório das Metas soma, seja qual for o arquivo escolhido para o CRM. Valor diferente em acumulado do mesmo dia ou posterior diverge; em acumulado de dia anterior ao do CRM é "sem prova" (`acumulado_de_dia_anterior`). Sem acumulado, sem o produto ou com vendas lançadas uma a uma, o motivo diz isso. Se outro comercial também tem acumulado ou venda do Bradesco no mês, a linha fica sem valor das Metas, com o motivo `mais_de_um_comercial`, sem dizer quem: a tela nunca soma, porque na troca de vínculo a mesma leitura contaria duas vezes. A comparação do comercial que recebe a coleta continua valendo: se ela diverge, a linha segue "diverge" e travada, com o motivo `metas_diferente_e_mais_de_um_comercial`, que diz as duas coisas sem o valor. O que a conferência apontou continua ao lado, e uma divergência dela também trava. Sem comercial vinculado nem leitura no mês, o motivo é `sem_vinculo`. As Metas não recebem a Youse, nem a produção do Bradesco no ano ou por total, nem o Prêmio Aceito.
- **Situação:** a da conferência, piorada quando preciso. Metas com valor diferente do CRM é "diverge" (`metas_diferente`). Sem valor nas Metas, sem conferência ou sem arquivo é "sem prova" com o motivo, nunca zero. Conferência da Justos de uma coleta que não é a atual também é "sem prova" (`conferencia_antiga`), igual para todos que veem a linha: a função `justos_conferencia_antiga` devolve só o sim ou não, sem abrir `justos_provas`. Quando o motivo mostrado é das Metas ou de coleta nova, o da conferência vem junto em `motivo_conferencia`.
- **Quem vê:** Justos, o editor de Metas e o titular da posição vigente; Bradesco e Youse, só o gestor; comissão, só o editor. O titular que não foi quem publicou o mês não recebe o valor das Metas (`metas_de_outro_titular`), nem quem não está ativo nelas (`sem_leitura_das_metas`): para os dois a parte das Metas fica fora do aviso de mudança. Posição publicada que não traz o mês é `mes_fora_da_posicao`.
- **Marcar conferido:** grava quem e quando em `conferencia_marcas` (migração 0116), só para o editor de Metas que vê a seguradora. O servidor recusa mês que ainda não terminou (data de São Paulo), se alguma medida diverge ou se os números mudaram desde que a tela abriu. "Parcial" e "sem prova" não travam. A tabela só recebe linhas novas: vale a última marca e as anteriores ficam. Não há como desfazer.
- **Mudou depois de conferido:** a marca guarda o SHA-256 do que estava na tela, em três partes (CRM, Metas e comissão). A das Metas leva também o motivo de não haver valor ou comparação, então a troca só do motivo já acende o aviso. Cada pessoa compara só as partes que pode ler, então a mudança na comissão não aparece para quem não a vê. Coleta que a conferência ainda não leu não entra na impressão: a faixa deixa de ser verde e avisa (`coleta_nova`).
- **A marca não libera nem segura publicação:** nenhuma rotina das Metas a lê.

### Saúde, como ficou (#575)
- `GET /robos/rotinas` (gestor e administrativo), bloco "Saúde das rotinas" em `/robos`. Situações: em dia, em andamento, atrasada, com erro, sem registro e sem prazo definido.
- Com tentativa em curso (coleta Bradesco pendente ou rodando; Justos e leitura há pouco iniciadas) nunca é "em dia": sem erro anterior nem atraso, fica "em andamento". Coleta Bradesco `parcial` conta como erro.
- "Precisa de você agora" mostra rotina com erro ou atrasada, ou a falha de leitura da rota; não diz "Tudo em dia" antes da resposta.
- Última boa é só sucesso registrado, nunca batimento: `coletas_bradesco`, `justos_coleta_config`, `producao_youse_coletas`, `leituras_portal` (freio não é sucesso), `robo_rodadas` (backup) e `robo_canario_execucoes` (teste diário).
- Atraso: 26 h sem sucesso (o limite diário do batimento). Fora o backup, fim de semana e feriado não contam, como nos timers e canários. Sucesso em dia não útil conta o prazo a partir do dia útil seguinte.
- A coleta da Youse é importada à mão (spec 055): sem agenda, fica "sem prazo definido".
- A linha da Justos só vem para o editor de Metas; a da Youse, só para o gestor (RLS).
- Limite: `robo_rodadas` guarda 3 rodadas; após 3 backups com erro seguidos a última boa some e a linha fica "com erro".

## Dados pessoais e modelo
- Nada pessoal na prova: só somas, contagens, SHA-256 e HMAC da apólice/corretora. Logs e avisos só com códigos.
- Tabelas (migração 0103): `conferencias`, só com a última situação de cada seguradora, mês e medida (portal, arquivo, banco, motivo, regra e versão, SHA-256, posição e hora), e `conferencia_faltas` ("o portal não trouxe", só o código e desde quando). Tela e Metas não têm coluna, porque a conferência roda antes de publicar: quem mostra lê na hora. RLS por tenant, só gestor e administrativo; a linha de comissão, só o editor de Metas; as da Justos, só o editor e o titular ("Quem vê").

## Ordem das entregas
a) esta spec e os protótipos; b) Justos (segundo cálculo da t477c, arquivo de prova, trava, tela, fechamento, saúde); c) Bradesco (todos os meses de 2026); d) Youse (primeiro precisa existir leitura de produção); e) cada robô novo nasce com a conferência.

## Critérios de aceite
- **Dado** um valor alterado de propósito em teste **quando** a conferência roda **então** a linha é "diverge", a publicação do mês é barrada, o último valor bom permanece e o aviso sai.
- **Dado** um mês sem arquivo guardado **quando** a tela abre **então** mostra "sem prova", nunca "confere".
- **Dado** Justos e Bradesco **então** todos os meses de 2026 aparecem com situação, hora, regra e SHA-256.
- **Dado** uma apólice ativa no portal sem linha de produção **então** aparece em "o portal não trouxe".
- **Dado** um usuário sem edição de Metas **então** a coluna e a linha de comissão não vêm na resposta da API (não só ocultas na tela).
- Teste de RLS entre tenants; segundo cálculo revisado por outro agente; sem dado real em fixtures.

## Decisões
- **Protótipo (Enzo, 23/12/2026):** segue o B (pendências primeiro), com a tabela do A numa aba. A referência para a tela é `final.html`; `a.html` e `b.html` ficam como histórico.
- **Arquivo do Bradesco (Enzo, 23/12/2026, "sem nomes"):** o arquivo do BI traz nomes, então o original não é guardado. Guarda-se uma versão sem nomes, refeita das linhas lidas, com o SHA-256 dela.
- **Comissão do Bradesco (Enzo, 23/12/2026):** o mês do Bradesco pode aparecer como "confere" com a comissão sem prova, porque o arquivo do BI não traz comissão. A comissão continua marcada "sem prova" e não vai para as Metas.
- **Marcar conferido (Enzo, 23/12/2026):** é por seguradora e só fica travado quando alguma medida diverge.
- A tolerância de 1 centavo por linha vale também para a comissão. Os 2 centavos por corretora vistos na auditoria são a soma de linhas e cabem nela.
- Guardar a leitura da Justos por 5 anos, sem nome, CPF nem placa: aprovado no pedido de 23/12/2026. A spec 046 foi atualizada na #506.

## Fora do escopo
Corrigir cancelamento da Justos (#474), robôs novos de outras seguradoras (seção 5 do pedido), qualquer valor real em fixtures.
