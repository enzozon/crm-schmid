# Saúde dos robôs

### GET /robos

Gestor e administrativo consultam os quatro robôs. Cada cartão informa estado, último batimento, última e próxima execução, taxas percentuais em 7 e 30 dias, último erro, permissão de acionamento e existência de pedido ativo. Uma taxa nula indica ausência de execuções que entrem no cálculo. O backup exibe estado e horários.

### GET /robos/erros

Gestor e administrativo consultam até 50 registros por página. Aceita filtros `robo`, `tipo` e `dias` (1 a 30, padrão 7). Sem tipo, inclui falhas técnicas e bloqueios. Passe o valor de `proximo` em `cursor` para continuar com os mesmos filtros.

### GET /robos/erros/{origem}/{id}

Gestor e administrativo consultam a orientação para um erro de execução, canário, coleta ou pedido do tenant nos últimos 30 dias. Retorna 404 quando o registro está fora desse recorte. O detalhe inclui tentativas e seletores conhecidos quando disponíveis.

### GET /robos/catalogo

Usuários internos autenticados consultam o dicionário de códigos com robô, tipo, título, descrição e orientação de correção. As chaves `excelsior.seletor` e `excelsior.timeout` distinguem as orientações da Excelsior das entradas históricas do Bradesco. Os eventos continuam usando os códigos `seletor` e `timeout`. O código `site_fora` indica falha de rede ou resposta HTTP 5xx da Excelsior.

### POST /robos/{robo}/disparar

Nos robôs de seguradora (`excelsior`, `suhai`, `bradesco_cadastro`, `mapfre`), gestor e administrativo põem na fila de preparo todos os pedidos que esperam; nada é enviado à seguradora. Nas rotinas, só o gestor pede um canário ou uma coleta Bradesco. A resposta 202 traz `disparados` e `ignorados`, com o par e o motivo de cada recusa (`sem_aceite`, `envio_sem_reconciliacao`, `ja_na_fila`). Robô desconhecido recebe 404. O backup, que não é disparável, e uma rotina com pedido ativo recebem 409. Um canário sem configuração da Excelsior recebe 423. O canário expira após 15 minutos de espera.

### GET /robos/execucoes/{id}/prints/{n}

Devolve o print n (a partir de 1) da prévia do robô Excelsior (spec 024), em `image/png` com `Cache-Control: no-store`. Só o gestor, no próprio tenant, e só da última preparação do par com a prévia pronta e não expirada. Outro tenant, execução inexistente, prévia expirada ou substituída e n além da lista recebem 404; n fora de 1 a 10 ou id que não é uuid recebem 422.
