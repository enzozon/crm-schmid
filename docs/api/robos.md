# Saúde dos robôs

### GET /robos

Gestor e administrativo consultam os robôs de seguradora e as rotinas. Cada cartão informa estado, último batimento, última e próxima execução, taxas percentuais em 7 e 30 dias, último erro, permissão de acionamento e existência de pedido ativo. Uma taxa nula indica ausência de execuções que entrem no cálculo. Para as seguradoras, `etapas` conta os pedidos em `falta_dado`, `pronto`, `previa` e `esperando`. O cartão também informa `sete_dias` (preparados, enviados e falhas), `envio_real` e `pausado_motivo`. Quando há batimento com versão, `versao` traz código, data e se ela é atual (mesmo commit da API; se a API não souber a própria versão, vale como atual). `ultima_previa_em` é a data da última prévia pronta da seguradora, ainda que vencida; nulo se nunca houve. Todos esses campos são nulos nas rotinas.

### GET /robos/erros

Gestor e administrativo consultam até 50 registros por página. Aceita filtros `robo`, `tipo` e `dias` (1 a 30, padrão 7). Sem tipo, inclui falhas técnicas e bloqueios. Com `todos=true`, inclui também falhas de dado. Cada falha informa `resolvida`, `pedido_id`, `protocolo` e `corretora`; os dados do pedido são nulos nas rotinas. Passe o valor de `proximo` em `cursor` para continuar com os mesmos filtros.

### GET /robos/erros/{origem}/{id}

Gestor e administrativo consultam a orientação para um erro de execução, canário, coleta ou pedido do tenant nos últimos 30 dias. Retorna 404 quando o registro está fora desse recorte. O detalhe inclui tentativas e seletores conhecidos quando disponíveis.

### GET /robos/catalogo

Usuários internos autenticados consultam o dicionário de códigos com robô, tipo, título, descrição e orientação de correção. As chaves `excelsior.seletor` e `excelsior.timeout` distinguem as orientações da Excelsior das entradas históricas do Bradesco. Os eventos continuam usando os códigos `seletor` e `timeout`. O código `site_fora` indica falha de rede ou resposta HTTP 5xx da Excelsior.

### POST /robos/{robo}/disparar

Nos robôs de seguradora (`excelsior`, `suhai`, `bradesco_cadastro`, `mapfre`, `zurich`, `youse`), gestor e administrativo selecionam de 1 a 100 pares em `{"par_ids": ["uuid"]}`. O disparo prepara a prévia. Um ID fora da fila retorna em `ignorados` com `par_nao_encontrado`. Sem seleção, a API retorna 422. Durante a pausa, retorna 409 (`robo_pausado`). Zurich ou Youse sem batimento nos últimos 5 minutos retorna 409 (`robo_parado`) e nada entra na fila. Nas rotinas, só o gestor pede um canário ou uma coleta Bradesco. A resposta 202 traz `disparados` e `ignorados`, com o par e o motivo de cada recusa (`sem_aceite`, `envio_sem_reconciliacao`, `ja_na_fila`). Robô desconhecido recebe 404. O backup, que não é disparável, e uma rotina com pedido ativo recebem 409. Um canário sem configuração da Excelsior recebe 423. O canário expira após 15 minutos de espera.

### GET /robos/execucoes/{id}/prints/{n}

Devolve o print n (a partir de 1) da prévia do robô Excelsior (spec 024), em `image/png` com `Cache-Control: no-store`. Só o gestor, no próprio tenant, e só da última preparação do par com a prévia pronta e não expirada. Outro tenant, execução inexistente, prévia expirada ou substituída e n além da lista recebem 404; n fora de 1 a 10 ou id que não é uuid recebem 422.


### GET /robos/{robo}/fila

Gestor e administrativo consultam os pares abertos da seguradora do tenant. Cada item informa etapa, identificação do pedido, data, situação, motivo, última preparação e os códigos em `faltas`. Na Youse, `relacionamento` indica que falta a declaração sobre funcionários da Youse ou da CNP. O motivo `faltam_documentos` indica que o cadastro existe e faltam anexos: o disparo do par é aceito e só anexa o que falta.

### GET /robos/leituras-portal
Gestor e administrativo (a RLS de `leituras_portal` também recusa os demais). Última leitura automática de cada seguradora (spec 043): `seguradora`, `situacao` (`rodando`, `concluida`, `falha`, `precisa_login`, `freio`), `motivo` (código curto), `iniciada_em`, `concluida_em`, `total_portal`, `novos`, `revisao`, `saidas`. Só contagens: nenhum nome ou documento.

### PUT /robos/{robo}/pausa

O gestor envia `motivo` com 3 a 200 caracteres para pausar ou nulo para retomar. Retorna 204. A pausa recusa novos disparos e a aprovação do envio (409, `robo_pausado`). Robô desconhecido, rotina ou seguradora sem configuração no tenant recebem 404.

### POST /cadastros/pedidos/{id}/link

Gestor e administrativo podem renovar o link de completar se houver par aberto. A resposta 201 traz `link` e `expira_em`. O link anterior perde a validade. O novo vale sete dias.


## Conferência MetLife (spec 040)

`GET /cadastros/pedidos/{id}/metlife/conferencia` exige gestor ou administrativo. Reutiliza a leitura do pedido na sessão atual e RLS. Retorna `homologacao: pendente`, `envio_real_habilitado: false`, `versao_fonte`, `campos_mapeados` (nomes), `pendencias` (campo/código) e `bloqueios`. Sem corpo de entrada e sem valores pessoais; resposta `Cache-Control: no-store`. 401 sem sessão, 403 sem papel, 404 para pedido invisível ou sem par MetLife. Não altera status, não cria prévia aprovada e não chama a seguradora. A continuação abaixo conecta o runtime local; o acesso ao portal permanece bloqueado.


### Fila e ações MetLife (continuação da spec 040)

A rota comum `POST /cadastros/pares/{id}/robo` recebe o preparo MetLife; o worker opcional precisa estar no ar. O painel reconhece `/robos/metlife/fila` e o disparo em lote existente.

Sob `/cadastros/pares/{par_id}/metlife`:

| Método/rota | Papel | Comportamento |
|---|---|---|
| GET /estado | gestor, administrativo | Hash da fonte, preparo, pendências e até 30 ações, sem valores pessoais |
| GET /dados | gestor | Complementos pessoais, leitura auditada, no-store |
| PUT /dados | gestor | `{versao,dados}`; controle otimista e bloqueio durante execução |
| POST /acoes | gestor; administrativo só valida documentos | `{acao,versao_fonte,documentos,signatarios,confirmar_conferencia,registro_assinatura,titularidade_bancaria_conferida}`; 202 com id |
| POST /acoes/{id}/cancelar | gestor | 204 só antes do início |
| GET /acoes/{id}/arquivo | gestor | Download auditado e sem cache, após conferir SHA/tamanho |

A identidade do tenant, pedido e revisor vem da sessão e do banco. Os anexos são IDs do próprio pedido. Sem caminhos, URLs ou snapshot de entrada. Assinaturas são atestação manual, não criptográfica. Ações externas `gerar`, `enviar_documentos`, `acompanhar`: 409 `homologacao_metlife_pendente`. `PUT /cadastros/config/metlife/robo` também recusa ativação real.

Outras recusas: 401 sem sessão; 403 sem papel; 404 par invisível/expurgado; 409 hash/versão divergente, ação em andamento ou serviço parado. Falhas do banco não devolvem valores de parâmetros. Novo registro e liberação do envio exigem homologação posterior.
