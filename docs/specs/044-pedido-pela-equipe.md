# Spec 044 — Pedido criado pela equipe, com aceite da corretora

- **Status:** aprovada como sugestão S1/S2 em 21/12/2026; detalhes a conferir pelo Enzo
- **Issue:** #402
- **Tamanho (/maestro):** crítica (dado pessoal, consentimento, migração)
- **Depende de:** 017a, 017f (link "completar"), 017m (edição), 026 (sócios), 032 (anexar), 039 (perguntas)

## Objetivo
A equipe monta o pedido de cadastro a partir da ficha e dos documentos recebidos. A corretora só confere e aceita. Nenhum robô nem IA externa trabalha antes do aceite.

## Regras de negócio
1. **Criar.** Na ficha do corretor PJ com CNPJ, gestor e administrativo veem "Novo pedido de cadastro". O pedido nasce com origem `equipe`, ligado ao corretor e ao responsável dele, com dados copiados da ficha.
2. **Não duplicar.** Se já houver pedido em aberto do mesmo CNPJ, a tela mostra o pedido existente e não cria outro.
3. **Seguradoras.** Vêm marcadas as ativas em que o corretor não está cadastrado nem em processo. As outras aparecem desmarcadas, com a situação e a data. Marcar uma delas pede confirmação.
4. **Já enviado por fora.** Uma seguradora pode ser registrada como enviada, com protocolo e data. O par nasce em `em_analise`, com histórico, e nunca entra na fila de robô. Não exige aceite, porque nada será enviado.
5. **Aceite é da corretora.** A equipe não marca o aceite. O pedido mostra "Aguardando aceite" e o botão que gera o link "completar". A corretora vê os dados do cadastro mascarados, as seguradoras pedidas e os textos atuais, e aceita. O aceite grava versão, itens, hash e data como hoje.
6. **Trava.** Sem aceite que cubra a seguradora, o par não fica pronto, o robô não prepara e a extração por IA não roda. A trava fica no banco, não só na tela. Pedido `importado` continua com a regra atual.
7. **Leitura local.** Ao escolher PDFs, o servidor lê o texto no próprio CRM, sem serviço externo, e propõe valores do cartão CNPJ, da certidão SUSEP e do contrato social. PDF sem texto (foto) fica sem proposta e diz isso. Nada é gravado sem a pessoa conferir campo a campo.
8. **Divergência.** O CRM compara documento, ficha, pedido e consulta da Receita em razão social, CNPJ, SUSEP, CEP, cidade, UF e situação. Diferença aparece com os dois valores e a fonte. CNPJ diferente ou situação não ativa bloqueia o preparo; as outras só avisam e podem ser marcadas como conferidas, com autor e data.
9. **Campos em aberto.** Perguntas sem resposta (PEP, INSS, outra corretora, Youse, produção, tipo de conta) ficam em aberto e vão para o link. O sistema nunca supõe resposta.

## Modelo de dados
Uma migração reversível: `pedidos_cadastro.origem` aceita `equipe`; função `cadastro_criar_pedido_equipe(jsonb)` SECURITY DEFINER, só gestor e administrativo, com auditoria; tabela `pedido_divergencias_conferidas` com RLS por tenant e papel. Downgrade recusa se houver pedido `equipe`, em vez de apagar.

## Contrato da API
| Método | Rota | Permissão | Resposta | Erros |
|---|---|---|---|---|
| GET | `/cadastros/corretores/{id}/novo-pedido` | gestor, administrativo | dados da ficha, seguradoras com situação, pedido em aberto | 404 |
| POST | `/cadastros/pedidos` | idem | `{id, protocolo}` | 404, 409 `pedido_aberto`, 422 |
| POST | `/cadastros/pedidos/{id}/ler-documento/{documento}` | idem | campos propostos com trecho e página | 404, 422 `sem_texto` |
| GET | `/cadastros/pedidos/{id}/divergencias` | idem | lista | 404 |
| POST | `/cadastros/pedidos/{id}/divergencias/{campo}/conferir` | idem | 204 | 404, 409 |

O link `completar` ganha a leitura das seguradoras que aguardam aceite e o aceite delas; ele não troca seguradora nem dado já preenchido pela equipe, e a corretora pode apontar erro em texto livre.

## Casos de borda
- Link vencido ou trocado → mensagem atual, sem revelar se o pedido existe.
- Textos do termo mudaram depois do envio do link → vale o texto exibido no aceite.
- Corretora aceita só parte das seguradoras → só essas são liberadas.
- Equipe edita dado depois do aceite → o aceite continua e o histórico registra; incluir seguradora nova pede aceite novo.
- Documento protegido por senha, corrompido ou acima do limite → recusado, sem derrubar o pedido.

## Permissões e dados pessoais
Comercial e corretor não criam nem leem. Trechos lidos não vão para log. Os documentos seguem o expurgo atual, com ou sem aceite. Pedido `equipe` sem aceite em 30 dias gera aviso à equipe.

## Critérios de aceite
- **Dado** uma ficha com CNPJ **quando** a equipe cria o pedido **então** ele nasce sem aceite, e nenhum robô o prepara, mesmo chamando a função direto no banco.
- **Dado** o link **quando** a corretora aceita duas de três seguradoras **então** só as duas ficam liberadas.
- **Dado** Bradesco já enviado com protocolo **quando** o pedido é criado **então** o par fica em análise e fora da fila.
- **Dado** um cartão CNPJ com cidade diferente da ficha **quando** a leitura termina **então** as duas cidades aparecem com a fonte.
- **Dado** um usuário comercial **quando** chama qualquer rota **então** recebe 403.
- **Dado** um pedido sem aceite **quando** a extração por IA procura trabalho **então** ele não é escolhido.

## Fora do escopo
Envio do link por WhatsApp ou e-mail automático; leitura de foto por OCR; envio real às seguradoras.

## Ajustes na implementação
Onde a spec deixava margem, valeu o lado mais restritivo. Itens com **(dono)** podem ser afrouxados se o dono quiser.

- **Trava em um lugar só.** `cadastro_trava_equipe` responde `sem_aceite`, `enviado_por_fora` ou `divergencia_bloqueia`. O `robo_snapshot` a usa para a ciência que todos os robôs e o disparo exigem, um gatilho recusa `pronto_para_envio`, a vistoria da Youse e a sondagem do Bradesco pulam o par, e a fila dos robôs mostra `falta_dado` (com `divergencia` quando é o caso). Pedido `importado` e `portal` seguem a regra de antes.
- **Aceite parcial em duas vezes.** O snapshot olhava só o último aceite; para `equipe` ele procura o aceite que cobre a seguradora. O mesmo limite continua nos pedidos do portal (não mudou aqui).
- **IA.** A extração escolhia qualquer origem diferente de `importado`. Para `equipe` exige aceite com `ia_anthropic`, na consulta e em um gatilho.
- **Link.** `/publico/completar/ler` ganha `equipe` (nulo nas outras origens) com dados mascarados e as seguradoras que aguardam aceite. Textos mostram só a primeira letra de cada palavra; a UF sai inteira. O link não lista nem apaga documento anexado pela equipe, e não informa os pares enviados por fora. `erro_apontado` (até 1.000 caracteres) vai para o histórico de cada par aberto; com o pedido encerrado, 422.
- **Enviado por fora.** Data em `pedido_seguradoras.enviado_por_fora_em`, protocolo no campo que já existia. Só esses pares vão de `em_analise` direto para `concluido`. Enquanto estiver em análise, o par conta como pedido em aberto do CNPJ.
- **Seguradora já cadastrada.** O servidor exige o código em `confirmar`; sem isso, 422.
- **Divergência que bloqueia.** O documento guarda só os códigos `cnpj` e `situacao`, nunca o valor lido. Antes de liberar o par ou disparar o robô, a API lê os documentos que ninguém abriu. Só bloqueia o rótulo que é da própria empresa: `NÚMERO DE INSCRIÇÃO` e `SITUAÇÃO CADASTRAL` do cartão CNPJ e a única `Situação` da certidão da SUSEP. CNPJ em certidão e tudo no contrato social aparecem como divergência, sem bloquear. Documento ilegível ou sem texto não bloqueia: a conferência é manual. CNPJ e situação não podem ser marcados como conferidos **(dono)**.
- **Documento errado.** A equipe remove o arquivo do pedido `equipe` (`DELETE /cadastros/pedidos/{id}/documentos/{documento}`, com auditoria), e o bloqueio dele sai junto. O que já valeu para um par liberado não sai (409 `par_liberado`); o anexado depois da liberação sai.
- **Conferida** vale para os valores vistos: se um deles mudar, a divergência reabre.
- **Leitura do PDF.** `pypdf` (já era dependência) em processo separado, até 40 páginas, 300 mil caracteres, 512 MB e 15 s, duas leituras por vez; sem vaga em 10 s, 503 `ocupado`. A leitura roda sem transação aberta e nada do texto fica em memória. O documento guarda se foi lido, está sem texto ou ilegível, para não ser relido a cada chamada; `ler-documento` sempre tenta de novo. Qualquer PDF cifrado é recusado, mesmo com senha vazia. No contrato social, valor que aparece com mais de uma versão não é proposto. Códigos 422 além de `sem_texto`: `documento_ilegivel` e `tipo_nao_lido`.
- **Receita.** As divergências usam o que já está gravado na ficha; nenhuma consulta externa é feita.
- **Comercial** não lê pedido `equipe` nem no banco (políticas RESTRICTIVE), inclusive o responsável pela ficha **(dono)**.
- **Aviso de 30 dias** sai pelo Telegram dos robôs, sem dado do pedido no texto.
- **Tipo de conta** não existe no modelo do pedido nesta branch, então não entra nas perguntas em aberto. INSS e outra corretora entram: a equipe pode salvar os sócios sem respondê-las.
- **Fora desta entrega:** incluir seguradora em pedido da equipe já criado (não há rota).
