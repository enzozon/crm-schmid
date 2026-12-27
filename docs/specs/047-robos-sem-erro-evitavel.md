# Spec 047 — Robôs sem erro evitável

- **Status:** aprovada (decisões do Enzo no pedido de 22/12/2026)
- **Issue:** #450
- **Tamanho (/maestro):** crítica (robôs de produção e login)
- **Autor / data:** maestro — 2026-12-22

## Objetivo
Nenhum disparo com dado faltando, nova tentativa automática quando o site falha e, em qualquer outra parada, um aviso claro do que fazer.

## Como é hoje
- O disparo confere só robô disponível, status, aceite, fila e pausa. Campo, formato e documento só são conferidos dentro do robô.
- Excelsior, Suhai, MAPFRE, Bradesco e Youse já têm `conferir_antes` e a montagem dos valores separadas do site. A Zurich tem `validar_antes_da_ia`.
- Entre os robôs de cadastro, só a Youse exige login. Quando ela para em `sem_login`, a tentativa não é gasta, mas uma pessoa precisa disparar de novo.

## Regras de negócio
1. **Conferência antes do disparo:** o servidor roda, para a seguradora escolhida, as mesmas funções que o robô usa, sem abrir navegador e sem chamar IA. Não se escreve uma segunda lista de campos.
2. A conferência junta **todas** as faltas de uma vez: campo, formato, documento e cadastro que o CRM já sabe que existe. Cada falta tem código, rótulo e lugar da correção.
3. Com falta, o par não entra na fila. No lote, os pares prontos entram e os outros voltam com o motivo.
4. O robô continua conferindo ao começar, porque o dado pode mudar na fila.
5. O que só o site ou a leitura do documento revela (recusa, divergência de SUSEP, sucursal) segue parando no robô.
6. **Falha passageira** de rede ou site no preparo tenta de novo com o limite atual de cada robô: 10 s e 30 s. A Zurich passa a ter a mesma regra.
7. **Envio nunca é repetido automaticamente.** Sem confirmação, vira `envio_indeterminado`, como hoje.
8. **Login:** o robô só clica, com a senha salva no Chrome. Nunca lê, digita, guarda ou manda a senha para a IA. Os limites de tentativa de cada portal não mudam.
9. **Captcha ou código:** nem robô nem IA resolvem. No preparo, a execução fica em espera, o robô avisa no Telegram uma vez por parada (portal e link do CRM, sem dado pessoal) e confere a página já aberta a cada minuto, sem recarregar e sem clicar em entrar.
10. Quando a tela de login ou de captcha some, o **preparo** continua sozinho. Se a página expirou, ele recomeça do início, uma vez, sem novo disparo e sem gastar tentativa.
11. A espera vence em 12 horas. Depois disso o par volta para "esperando" com o motivo. Uma parada não segura os outros robôs.
12. Captcha que aparece no **envio** (Suhai) segue como hoje: aborta e libera o envio manual. Não há retomada de envio.
13. Todos os robôs batem o batimento durante a execução, não só o Bradesco (R16).
14. A tela dos robôs avisa quando a versão do robô é diferente da versão da API (R24).
15. **Pronto** é ter gerado uma prévia real, sem enviar. A tela dos robôs mostra a data da última prévia pronta por seguradora.

## Abordagens
- **Escolhida:** chamar as funções dos robôs a partir do disparo. Uma regra só, sem divergência entre a tela e o robô.
- Repetir as regras no banco ou na tela: três listas para manter e que se desencontram.
- Rodar um preparo de ensaio: lento, usa navegador e consome consultas do portal.

## Modelo de dados
A espera usa a execução existente. Se a situação `espera_humana` exigir mudança de restrição no banco, a migração é reversível e espera o ok do Enzo.

A conferência usa `cadastro_ler_conferencia_robo` (migração 0086), com `SECURITY
DEFINER`, `search_path` fixo e execução concedida só a `crm_app`. A função
restringe a leitura ao tenant e à carteira autorizados para o disparo e registra
uma ação `conferir_disparo` por leitura, sem valores de campos. O retrato fica em
memória na API. A leitura devolve tipo, vínculo e tamanho gravados no banco para
a conferência dos documentos. Em pedidos da equipe, o estado de leitura
gravado sinaliza os PDFs que ainda aguardam conferência de divergências. A API devolve apenas código, rótulo e local da falta.

O descarte da marca "já cadastrado" (#546, migração 0107) fica em
`cadastro_marcas_descartadas`, preso à execução ou à sondagem que gerou a marca. Só
`cadastro_pares_ja_cadastrado()` decide se há marca ativa; um resultado posterior volta a bloquear.

Na tela do pedido (#550), gestor e administrativo descartam a marca que viram: o pedido traz
`marca_ja_cadastrado` (texto opaco) e o POST a devolve. A rota toma a trava de CNPJ e lê, compara
e descarta num só retrato (REPEATABLE READ); marca diferente ou par alterado no meio responde 409
`marca_mudou`. Sem marca ativa, o selo da sondagem, o do robô e o contador "Em revisão" deixam de
mostrá-la. Limite: em par concluído, recusado ou cancelado a função não lista marcas, e o que foi
descartado volta a aparecer como antes; o comercial continua vendo o selo da sondagem. A prévia do
robô não toma a trava de CNPJ: se entrar no mesmo instante, o descarte passa em vez de responder
`execucao_em_andamento`. A confirmação do envio toma a trava.

## Contrato da API
| Método | Rota | Permissão | Response | Erros |
|---|---|---|---|---|
| GET | `/cadastros/pares/{id}/robo/conferencia` | a mesma do disparo | `{pronto, faltas: [{codigo, rotulo, onde}]}` | 404 fora do RLS, 403 sem permissão, 503 conferência indisponível |
| POST | disparo atual, individual e em lote | a atual | acrescenta `faltas` nos ignorados com motivo `falta_dado` | os atuais |
| POST | `/cadastros/pares/{id}/ja-cadastrado/descartar` | gestor e administrativo | 204, corpo `{motivo, marca}` | 404, 403, 422, 409 `sem_marca_ja_cadastrado`, `execucao_em_andamento` ou `marca_mudou` |

As faltas nunca trazem o valor do campo. `onde` indica a seção e, quando
disponível, o campo ou tipo de documento, como `pedido.cep` ou
`documentos.contrato_social`. O disparo individual devolve 409 com
`detail: falta_dado` e `faltas` quando o preparo requer correção. A falha interna
de conferência devolve `conferencia_indisponivel` no individual e no item ignorado
do lote. Na Youse, a retomada de uma execução que só precisa anexar documentos
usa a prévia já aprovada e mantém as verificações de bloqueio do par.

## Telas
- **Pedido:** "Falta para a <seguradora>" com cada item e o link para o campo ou documento. O botão de preparar fica desativado e diz o motivo.
- **Robôs, lote:** quantos entraram, quantos ficaram e por quê.
- **Robôs, parada humana:** "Precisa de você no <portal>" com o tempo de espera.

## Casos de borda
- Dado muda depois da conferência → o robô confere de novo e para com o mesmo código.
- Robô reinicia durante a espera → retoma a espera, sem novo login nem novo aviso.
- Login resolvido com o robô pausado → continua só depois de despausar.
- Duas pessoas disparam juntas → vale a trava atual.
- Função de conferência falha por erro interno → não dispara e mostra "não consegui conferir".

## Dados pessoais envolvidos
Os já usados pelos robôs. A resposta da conferência identifica a falta por código, rótulo e
local. Em caso de indisponibilidade, o log registra o tipo da exceção, o robô e o ID do par.
A mensagem da exceção e os valores dos campos ficam fora do log.

## Critérios de aceite
- **Dado** um par sem um campo exigido **quando** disparo **então** ele não entra na fila e a tela diz o que falta e onde corrigir. Um teste por seguradora, com campo ausente, formato errado e documento ausente.
- **Dado** um par completo **quando** disparo **então** a conferência e o robô chegam ao mesmo resultado.
- **Dado** um erro 503 no preparo **quando** o site volta **então** a prévia sai sem ação humana.
- **Dado** um envio sem resposta **então** existe exatamente um envio.
- **Dado** um captcha no login do preparo **quando** a página passa a mostrar a área logada **então** o preparo continua e houve um só aviso, sem dado pessoal.
- **Dado** uma página expirada após o login **então** o preparo recomeça uma única vez.
- Prévia real, sem envio, em Excelsior, Suhai, Bradesco, Youse, Zurich e MAPFRE.

## Entregas
1. **a:** conferência antes do disparo, na API e na tela.
2. **b:** espera e retomada depois do login, aviso no Telegram (espera o ok: login).
3. **c:** batimento durante a execução, nova tentativa da Zurich, aviso de versão e última prévia pronta.

## Fora do escopo
- Ligar envio real em qualquer robô.
- Resolver captcha ou código.
- Prazo de guarda dos prints (R22), que depende de decisão do Enzo.
