# Renda Justos — integração em conferência

Implementação da [spec 045](../specs/045-renda-justos.md), [Issue #393](https://github.com/enzozon/crm-schmid/issues/393). Coletor e exportador pertencem ao [bot Justos](https://github.com/lucas-favero027/bot-justos-renda), sem cópia do navegador/sessão no CRM.

## Fluxo operacional após aprovação e deploy da PR

1. Aplicar as migrações 0082 a 0088 pelo fluxo normal de deploy, com `crm_owner`. O servidor HTTP continua `crm_app`, sem dono/superusuário. Esta implementação não executa migração na produção.
2. Concluir coleta/recuperação e snapshot financeiro completo no ambiente privado do bot. Executar a conciliação e o exportador:

```powershell
python -m justos.reconciliation --run NOME-DA-EXECUCAO
python -m justos.crm --run NOME-DA-EXECUCAO --output data/crm/justos.json
```

3. No CRM, um editor de Metas abre **Produção → Justos**, escolhe explicitamente o titular comercial e importa o JSON agregado. Não criar usuário, código comercial, permissões ou objetivo automaticamente. Vínculos continuam sob o processo existente de configuração das Metas.
4. Conferir corte, meses/ano, prêmio integral, ajustes, movimentação e comissão. Reimportar o mesmo pacote devolve o mesmo registro. Uma coleta mais antiga (`generated_at`) ou com cobertura reduzida não substitui a vigente; reupload de posição já substituída não a reativa.
5. Enquanto houver pendências, o painel e as Metas mostram **Em conferência**, fora do realizado e da comissão oficiais. Nenhuma soma entre parcela financeira e prêmio integral.
6. Para futura publicação: obter documentação, homologar cobertura/valores e gerar pacote homologado por processo de revisão. O exportador atual conserva `state=conferencia`, não contém opção de forçar homologação e recusa ajustes documentais ainda não suportados por sua versão. A API só aceita publicar pacote `homologado`, cobertura `homologada`, bloqueios zerados. Meses abertos com venda/acumulado manual Justos, de qualquer comercial, ou publicados para outro titular são pulados; os demais são publicados. Para liberar um mês, excluir os lançamentos listados na tela e publicar de novo.
7. Publicação no titular errado: **Despublicar das Metas** e importar o mesmo arquivo no titular certo. Só competências abertas são afetadas.

## Coleta automática

[Spec 046](../specs/046-justos-coleta-automatica.md), entregas 2 e 3: grava uma posição por coleta. A primeira publicação é do editor; depois dela, cada coleta atualiza sozinha os meses abertos já publicados.

- **Quando roda:** no fim do comando `leitura-portais` (spec 043), com a mesma trava do Chrome, só no tenant com `ligada`. Não depende de `CRM_LEITURA_PORTAIS`. `--dry-run` não coleta; para conferir sem gravar, `python -m app.justos.coletor --conferir`. Com `--seguradora`, só roda se `justos` estiver na lista; se a lista de corretoras da Justos estiver desligada em `CRM_LEITURA_PORTAIS`, roda só a renda.
- **Limites:** uma coleta concluída por dia, até duas tentativas, e um login por dia dividido com a lista de corretoras da Justos. Captcha, código ou senha recusada param até o dia seguinte. Pular por esses limites depois de uma falha mantém o batimento em falha e o comando termina com 1; pular porque já coletou no dia é sucesso.
- **Rede:** queda de conexão espera 30 segundos e repete uma vez, sem gastar tentativa nem login. Bloqueio por excesso de consultas (429) não repete na hora e tem motivo próprio.
- **Chrome ocupado:** se a trava não libera em 10 minutos, a rodada termina com 1, bate em falha e avisa uma vez por dia.
- **O que grava:** pacote v1 montado no servidor, `origem=portal`, `homologado` (a conferência da regra 6 já passou) e com `blockers` zerados. Conteúdo igual à posição vigente do titular, sem contar `generated_at`, não cria versão. O corte faz parte do conteúdo: um dia novo gera versão nova, que precisa ser publicada (pela automática ou pelo editor) para o corte oficial avançar. Mês com os mesmos valores por dia da posição publicada não aparece em conferência nas Metas. A posição do portal substitui a vigente de qualquer titular anterior; o que já estava publicado continua valendo até despublicar.
- **Atualização automática:** publicar uma posição `origem=portal` do titular configurado, com a coleta ligada, liga `publicar_automatico`. A partir daí, cada coleta gravada publica, na mesma transação, os meses abertos já publicados para esse titular e o mês cujo anterior estava publicado para ele. Os demais meses abertos continuam pendentes para o editor. São as mesmas travas da publicação manual: mês fechado não muda, e mês com lançamento manual ou publicado para outro titular é pulado e aparece em `meses_pulados`, sem falhar a coleta.
- **Suspensão:** despublicar uma posição do titular configurado, trocar o titular ou desligar a coleta suspende a automática. Religar a coleta não basta: o editor precisa publicar de novo, e pode publicar a mesma posição. Despublicar um titular anterior não suspende a do atual.
- **Auditoria:** em `auditoria_metas`, a publicação automática tem `operador` `coleta-justos`; a de uma pessoa, `editor:<id>`. Em `justos_renda_competencias`, `publicado_por` da automática é quem configurou a coleta. Ligar (ao publicar) e suspender (ao despublicar) gravam `justos_automatica`; trocar o titular ou desligar aparece em `justos_coleta`.
- **Falha:** se a coleta ou a publicação automática falhar, nenhuma posição é gravada nem publicada, a anterior fica como está, a leitura das outras seguradoras continua e sai aviso no Telegram só com o motivo. O comando termina com 1. A aba do portal volta à tela em que estava, salvo captcha ou código, que uma pessoa resolve ali.
- **Uma fonte por vez:** com a coleta ligada, `POST /justos/renda` responde 409.

### GET /justos/coleta

Editor. `{titular_id, ligada, ultima_coleta_em, ultima_tentativa_em, falha, pendencias, meses_com_defeito, meses_a_conferir, publicar_automatico, suspensa_por, meses_pulados, corretoras_falha, apolices_falha, fechamento_pendente}`. `fechamento_pendente` traz `{competencias, motivo}` dos meses que já passaram e seguem abertos, ou nulo. `meses_a_conferir` traz `{competencia, quantidade}` das vendas mensais em conferência, fora das Metas, também dos meses que já fecharam sem elas. Sem configuração, `ligada` e `publicar_automatico` são falsos, `meses_pulados` é vazio e o resto é nulo. `suspensa_por` é `despublicada`, `titular_trocado`, `coleta_desligada` ou nulo; nulo com `publicar_automatico` falso quer dizer que falta a primeira publicação do editor. `meses_com_defeito`, no corpo, traz `{competencia, motivo}` desses meses, com o motivo em português. `meses_pulados` traz `{competencia, motivo}` da última publicação do titular, com os motivos de `POST /justos/renda/{ident}/publicar`. `falha` é o motivo da última tentativa, em português. `pendencias` são contagens da última coleta e não impedem publicar: `anuais_sem_parcela_1`, `mensais_sem_cobranca`, `mensais_com_duas_cobrancas`, `dia_fora_do_extrato`, `anuais_com_estorno` (parcela anual devolvida: a comissão cai, as Metas não), `meses_com_defeito` (meses fechados que o portal entregou com defeito e que mantêm os números do banco), `mensais_a_conferir` (podem ter começado em um desses meses: fora das Metas) e `provisorios_antigos` (meses anteriores ao mês passado com comissão ainda provisória; também avisa no Telegram). `corretoras_falha` é o motivo de a última coleta não ter gravado a divisão por corretora, em todos os meses ou nos meses fechados que ele cita; nulo quando gravou tudo.

### PUT /justos/coleta

Editor. Recebe `{titular_id, ligada}` e devolve o mesmo corpo do GET. 422 se o titular não for comercial ativo do tenant; desligar com o mesmo titular vale mesmo inativo. Trocar o titular zera o resultado guardado, para o novo ser coletado na próxima leitura. Trocar o titular ou desligar suspende a atualização automática. Cada mudança fica em `auditoria_metas`.

## Produção por corretora

[Spec 051](../specs/051-justos-por-corretora.md). A coleta divide cada mês conferido pelo CNPJ da corretora. Se um mês não somar exato em prêmio e quantidade, ou se uma linha vier sem corretora, nenhuma divisão é gravada, sai aviso no Telegram e a coleta total segue. Mês fechado que não soma o total oficial fica sem divisão, com um aviso só; os outros meses são gravados. A ligação com a nossa base é feita na consulta: cadastro novo vale na hora.

As duas rotas recebem `competencia` (qualquer dia do mês) e `periodo` (`mes`, o padrão, ou `ano`: de janeiro até a competência). Exigem acesso às Metas, como o resto da Justos. As duas devolvem `{inicio, fim, atualizado_em, competencias_sem_detalhe, comissao_visivel, comissao_vazia, itens}`. `atualizado_em` é o do mês mais antigo gravado no período. `competencias_sem_detalhe` são os meses ainda sem divisão: com algum, a soma do período não está completa. `comissao_vazia` traz `{competencia, motivo}` dos meses fora da soma da comissão: `provisoria` (o portal ainda não a fechou) ou `diverge` (a soma por corretora não deu o total, ou não é a oficial do mês fechado). Para quem não edita Metas, `comissao_visivel` é falso, `comissao_vazia` vem vazia e toda comissão vem nula.

### GET /justos/corretoras

Corretoras da nossa base, por prêmio: `{posicao, corretor_id, nome, premio_centavos, quantidade, comissao_centavos}`. O comercial recebe só a própria carteira, com a posição dentro dela. Corretora só com parcelas antigas no período aparece apenas para o editor.

### GET /justos/corretoras/nao-vinculadas

Gestor e administrativo; comercial recebe 403. CNPJs com produção e sem cadastro: `{documento, premio_centavos, quantidade, comissao_centavos}`. `documento` nulo é a soma das corretoras pessoa física, cujo CPF não é gravado.

## Cotações e conversão por corretora

### GET /justos/cotacoes

[Issue #564](https://github.com/enzozon/crm-schmid/issues/564). Só leitura, um mês por consulta: `competencia` é qualquer dia do mês. Mesma permissão de `GET /justos/corretoras`; o comercial recebe só a própria carteira. A coleta diária roda no fim de `leitura-portais` (depois da renda da Justos, na mesma trava do Chrome e na aba já logada, sem fazer login), no mês atual e em um mês passado incompleto por dia útil, em rodízio desde `2026-01`, para um mês que sempre falha não segurar os outros; mês fechado já completo é pulado. No mês atual, corretora que cotou pela primeira vez hoje só aparece amanhã; o mês fechado só fecha após conferir que a soma por corretora bate com o total do mês sem filtro. Falha nas cotações não muda o resultado da renda nem das listas.

Devolve `{competencia, completo, leitura_incompleta, producao_parcial, regra, itens, cotam_e_nao_vendem, sem_cotacao, sem_dado, sem_ligacao, tem_sem_ligacao, sem_cadastro, pessoas_fisicas}`. `itens` e as três listas trazem `{corretor_id, nome, cotacoes, emitidas, conversao_bp, lida_em}` (em `sem_dado`, também `motivo`), com as corretoras ativas com CNPJ e as encerradas que cotaram ou emitiram no mês.

- **Corretora:** os cadastros da Justos com o mesmo CNPJ são somados antes da taxa. `cotacoes` é nulo se algum deles nunca foi lido; `lida_em` é a leitura mais antiga entre os somados. `emitidas` é nulo se a produção do mês não foi lida.
- **Conversão:** `conversao_bp` é apólices emitidas ÷ cotações do mês, em pontos-base (1250 = 12,5%). A conta é sobre cotações, com repetição, e não liga cotação a apólice; `regra` traz esse texto para a tela. Nulo é "sem taxa", nunca 0%: falta a leitura da corretora ou a produção do mês fechado, ou não houve cotação.
- **`sem_dado`:** a corretora sem leitura boa feita depois de o mês acabar (horário de São Paulo), em qualquer um dos seus cadastros. Cada corretora é julgada por si: as outras seguem nas listas e com taxa. Se a última leitura falhou, `cotacoes` e `lida_em` são da última boa; quando ela foi feita depois de o mês acabar, a corretora segue nas listas e com taxa.
- **`motivo`** (só em `sem_dado`):
  - `leitura_falhou`: algum cadastro dela nunca foi lido com sucesso, o mês ainda não teve leitura, ou ela emitiu no mês sem nenhum cadastro ligado na lista lida.
  - `lida_antes_do_fim`: só há leitura boa de antes de o mês acabar, em algum dos cadastros.
  - `sem_ligacao`: nenhum cadastro ligado ao CNPJ dela, mas há cadastro sem ligação no mês que pode ser dela.
  - `sem_cadastro_na_justos`: a corretora não cotou em nenhum mês lido, ou o mês ainda não está completo; nenhum cadastro ligado ao CNPJ dela nem cadastro sem ligação que possa ser. É o único motivo que não impede `completo`. O comercial recebe este motivo também quando os cadastros sem ligação têm todos zero cotações, porque não os enxerga: para ele, a tela deve dizer "sem cadastro ligado", e não "não existe na Justos".
- **`cotam_e_nao_vendem`:** cotaram e não emitiram. Vazia se a produção do mês não foi lida ou foi lida antes de o mês acabar.
- **`sem_cotacao`:** o portal respondeu zero, ou a corretora cotou em outro mês e não está na lista deste, já completo (a soma das corretoras é igual ao total do portal) e sem cadastro solto com cotação. No segundo caso `lida_em` é a leitura do mês, e quem emitiu no mês não entra: sai em `sem_dado` com `leitura_falhou`.
- **`completo`:** todas as cotações e a produção foram lidas sem falha, depois de o mês acabar. No mês corrente é sempre falso, sem taxa e com todas em `sem_dado`. Uma releitura com falha também o deixa falso, mesmo com `sem_dado` vazia. Também é falso com corretora em `sem_dado` por motivo diferente de `sem_cadastro_na_justos`, com `tem_sem_ligacao` verdadeiro ou com `sem_cadastro` acima de zero. Para o comercial, `sem_dado` é só da própria carteira e `sem_cadastro` não conta, porque nada disso falta nas listas dele.
- **`leitura_incompleta`:** verdadeiro se alguma leitura do mês falhou ou é de antes de o mês acabar, em qualquer carteira, também quando há leitura boa anterior ou a corretora encerrada não aparece nas listas. Explica `completo` falso quando nenhum outro campo explica. Não diz qual corretora. Nulo no mês sem leitura.
- **`producao_parcial`:** verdadeiro se a produção foi lida antes de o mês acabar: `emitidas` ainda pode crescer e não deve aparecer como final. Falso se foi lida depois. Nulo se não foi lida (`emitidas` também é nulo).
- **`sem_ligacao`:** quantidade de cadastros da Justos no mês sem ligação segura a um CNPJ, sem nome nem identificador. Não conta os de pessoa física. Acima de zero, as listas podem estar incompletas. Nulo para o comercial e no mês sem leitura.
- **`tem_sem_ligacao`:** se algum cadastro sem ligação tem cotação ou nunca foi lido (com zero cotações não conta), sem quantidade, também para o comercial: um cadastro sem ligação pode ser de uma corretora da carteira dele. Vale o que havia na última gravação do mês. Nulo no mês sem leitura.
- **`sem_cadastro`:** quantidade de cadastros da Justos ligados a um CNPJ que não está na nossa base, sem nome nem identificador. Não aparecem em `itens` nem nas listas. Nulo nos mesmos casos de `sem_ligacao`.
- **`pessoas_fisicas`:** quantidade de cadastros de pessoa física no mês, que nunca se ligam a CNPJ. Nulo nos mesmos casos de `sem_ligacao`.

## Contrato v1

### GET /justos/renda/lembrete

`{pendentes}`: titulares com o mês corrente na posição vigente e ainda sem publicar por ela. Só nos 3 últimos dias úteis do mês (fuso America/Sao_Paulo); fora deles, e para quem não edita as Metas, zero. Nos mesmos dias o Telegram avisa uma vez por titular por dia, só com a quantidade e o link.

### GET /justos/renda/titulares

Editor. Comerciais ativos e titulares inativos que ainda têm posição importada ou são o titular da coleta automática, com `ativo`.

### GET /justos/renda

Titular (o próprio) ou editor, com `usuario_id` opcional. O editor também consulta titular inativo que esteja em `titulares`. Devolve `{comissao_visivel, vigente, oficial}`.

### POST /justos/renda

Editor. Importa `{usuario_id, pacote}`, até 2 MiB, e devolve a posição, com `origem` (`arquivo` ou `portal`). Com a coleta automática ligada, 409.

### POST /justos/renda/{ident}/publicar

Editor. Torna oficiais as competências abertas sem conflito. Devolve a posição e `competencias_puladas`, lista de `{competencia, motivo}` com motivo `lancamento_manual` ou `outro_titular`. Se todas tiverem conflito, 409 citando cada mês e o motivo.

### POST /justos/renda/{ident}/despublicar

Editor. Retira a posição das competências abertas; auditado.

### GET /justos/renda/manuais

Editor. Vendas e acumulados manuais Justos dos meses abertos, de todos os comerciais do tenant: `{id, tipo, titular, data, valor_centavos}`. No acumulado, o valor é a soma dos produtos naquele corte.

### DELETE /justos/renda/manuais/{tipo}/{ident}

Editor. Exclui uma venda (`tipo=venda`) ou um corte acumulado (`tipo=acumulado`) manual Justos, só em mês aberto. Os parâmetros `data` e `valor_centavos`, obrigatórios, são os que o editor viu na lista. Responde 204; 409 em mês fechado ou se data ou valor mudaram desde a leitura ("O lançamento mudou; confira de novo"); 404 se não existir, for de outra seguradora ou de outro tenant. O registro antigo fica em `auditoria_metas`.

### Respostas

`vigente` é a última posição importada, com `competencias_publicadas`, `competencias_pendentes` (abertas, ainda sem esta posição) e `competencias_fora` (fechadas nas Metas, que ela nunca altera). `oficial` lista cada competência publicada com a posição de origem. Para quem não edita Metas, `comissao_visivel` é falso, e os campos `commission_*` e o `financial_snapshot_sha256` do pacote, que deriva da comissão, vêm vazios. No arquivo importado o hash continua obrigatório.

Conflitos respondem 409 com o motivo: coleta mais antiga, cobertura reduzida, posição substituída, homologação pendente, todos os meses abertos com lançamento manual ou publicados para outro titular, todas as competências fechadas ou nada a despublicar. Em Metas, a prévia e a confirmação de CSV ou acumulado Justos respondem 409 quando o mês tem coleta publicada.

O pacote possui `schema_version=1`, `insurer=justos`, `unit=BRL_cent`, `concept=premio_liquido_por_emissao`, intervalo, `generated_at` (data e hora da coleta, ISO 8601 com fuso), dois hashes de origem, estado/cobertura, bloqueios e listas `days`/`months`. Tipos exatos em OpenAPI (`PacoteJustos`); exemplo fictício em `backend/tests/test_justos_contract.py`. Ausência de comissão é `null`, nunca preenchida por percentual. Comissão do painel e detalhamento CSV têm campos separados. As competências financeiras são completas; o intervalo de emissão segue o corte do documento.

Os valores são inteiros em centavos; o prêmio vai de zero a R$ 100 milhões por dia ou mês. Os dias precisam ser únicos, estar no intervalo e somar exatamente os meses, inclusive quantidade de documentos e ajustes. As competências devem cobrir todo o intervalo, sem repetição. Campos pessoais/extra são recusados. O arquivo é agregado: nenhum PDF, CPF, número de apólice, URL assinada, e-mail ou sessão do portal precisa entrar no CRM para esses indicadores.

## Cancelamentos

`GET /justos/cancelamentos?ano=2026` devolve emitida, cancelada, líquida e quantidade a conferir, por mês e no ano, em centavos. Só o editor de Metas e o titular da posição vigente recebem valores. `atualizado_em` nulo indica que nenhuma apólice foi conferida. Regras na [spec 052](../specs/052-justos-cancelamentos.md).

## Versões, Metas e isolamento

`justos_renda_importacoes` mantém versões, hash semântico, titular e ator/data de importação. `justos_renda_competencias` diz qual posição vale em cada competência: uma por tenant, seja qual for o titular. Nova conferência não remove a oficial. A função de eventos para Metas devolve somente data/valor publicados, isolados por tenant. O pacote completo fica restrito ao titular/editor.

Competência fechada da Justos nunca muda: publicar e despublicar só alcançam as abertas (a corrente e a anterior, até ser publicada a primeira posição conferida lida a partir do primeiro dia útil do mês seguinte). O motor usa eventos diários publicados, com ajustes assinados, preservando objetivo, divisor, week4 e desafios existentes. Bradesco e suas fontes não são alterados.

## Pendências e ativação

A coleta técnica foi validada, mas não há homologação econômica completa. Permanecem 23 documentos substituídos, seis endossos e 13 contratos presentes na Produção sem vínculo no inventário atual. Quatro ausências são históricas de apólices canceladas em 2025. A comissão de mês aberto permanece provisória. Identificadores e dados reais ficam no ambiente privado do bot; não entram nesta documentação.

Na importação por arquivo, agendamento, sessão/OTP do portal e configuração da máquina coletora permanecem no bot. Na coleta automática, valem a sessão e o login do Chrome dos robôs. Nenhum dado real foi carregado no banco nesta execução.

## Rollback

Segue o [rollback do deploy](../../deploy/README.md#rollback).

- **Fechamento (0091→0090):** o código anterior funciona com o banco na 0091, mas a tela mostra a abertura pelo calendário. A descida volta a fechar o mês ao fim do dia 1; subir de novo não reabre o que essa regra fechou. O código novo não funciona com o banco na 0090.
- **Por corretora (0088→0087):** o código anterior funciona com o banco na 0088. A descida apaga a divisão por corretora e recusa se houver alguma gravada, salvo `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`: a de mês fechado pode não ser refeita. O código novo não funciona com o banco abaixo da 0087.
- **Atualização automática (0085→0084):** o código anterior funciona com o banco na 0085 e não publica sozinho. A descida devolve as funções anteriores e zera `publicar_automatico`; o que já foi publicado fica. Depois de subir de novo, o editor precisa publicar para reativar.
- **Entrega da coleta (0084→0083):** desligar a coleta na tela antes de descer a 0085: a tela nova não funciona com o banco na 0084. O código anterior funciona com o banco na 0084, mas aceita arquivo mesmo com a coleta ligada. A descida apaga a configuração e a coluna `origem`; recusa se a coleta estiver ligada ou se houver posição do portal, salvo `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`.
- **Só o código (caso normal):** voltar ao release anterior com o banco na 0083. O código da 0082 funciona, mas publica mês a mês sem dizer quais meses pulou, e a tela dele não exclui lançamento manual.
- **Também o banco (0083→0082):** descer primeiro, com o release **novo** ainda instalado (só ele conhece a 0083), e trocar o código logo depois. Entre os dois passos, não publicar nem excluir pela tela: o código novo espera as funções da 0083. A descida tira a exclusão e devolve a publicação tudo ou nada, sem apagar dados.

Para retirar a integração inteira, pausar importações e, ainda com o release novo, descer 0082→0081 antes de trocar o código. O downgrade remove funções, gatilhos e as tabelas Justos; recusa se houver posição importada, salvo `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`, com backup autorizado antes. Migração não altera tabelas de dados do Bradesco e não remove objetivos/metas manuais existentes. Não executar downgrade de produção como teste.
