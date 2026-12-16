# Spec 035 — Tela /robos v4: etapas dos pedidos, disparo com seleção e versão

- **Status:** aprovada (protótipo v4 e abordagem A aprovados pelo Enzo em 2026-12-15)
- **Issue:** #349
- **Tamanho (/maestro):** crítica (dispara robôs e gera link externo com token)
- **Autor / data:** orquestrador — 2026-12-15

## Objetivo
A equipe abre `/robos` e sabe em segundos o que está parado, por quê e o que clicar. Hoje a tela só conta os pedidos em "pronto para envio"; os outros não aparecem, e "Disparar" manda todos de uma vez. Substitui a parte visual das specs 031 e 034. Prints, permissões e travas de envio continuam.

## Abordagens consideradas
- **A. Refazer a tela sobre a API atual (escolhida):** acrescenta etapas, seleção no disparo, falhas resolvidas, pausa, link e versão. Aproveita consulta, histórico e prints.
- **B. Só o visual:** menor, mas "Disparar" continuaria sem seleção e os pedidos incompletos, invisíveis.
- **C. Do zero:** mais trabalho e risco, sem ganho.

## Regras de negócio
1. **Disparar só prepara a prévia.** Nada é enviado. Aprovar a prévia só existe na página do pedido; a tela `/robos` nunca chama rota de envio.
2. **Etapas.** Cada par aberto das 4 seguradoras com robô está em exatamente uma etapa:
   - `falta_dado`: status `solicitado`, `pendente`, `documentacao_incompleta` ou `em_analise` (interno, anterior ao envio); ou `pronto_para_envio` sem aceite.
   - `pronto`: `pronto_para_envio` esperando disparo, na fila ou rodando.
   - `previa`: `pronto_para_envio` com prévia pronta que ainda vale.
   - `esperando`: `enviado` ou `envio_indeterminado`; ou `pronto_para_envio` com envio sem reconciliação (mostra "Confirme com a seguradora se o envio chegou").
   - `concluido`, `recusado` e `cancelado` ficam fora.
3. **O que falta** (só em `falta_dado`), códigos na ordem: `aceite`; `socios` (pedido sem sócios e não expurgado); `documento:<tipo>` para cada tipo exigido **daquela seguradora** e de cada sócio sem arquivo válido; `confirmar_planilha` quando o par está em `em_analise` e a entrada mais recente nesse status veio de `conciliar_base:em_processo` ("A planilha dizia 'em processo'. Confirme se o cadastro já foi iniciado na seguradora"); `conferencia` quando nada disso falta: "Está completo. Confira e marque como pronto para envio". A tela não inventa falta: o que o sistema não sabe medir fica em `conferencia`. Documentos opcionais (`comprovante_bancario`, `declaracao_isencoes`, `declaracao_simples`) não contam. Verso do RG também não.
4. **Disparo com seleção:** `POST /robos/{robo}/disparar` das seguradoras exige `par_ids` (1 a 100). Só dispara ids que estão na fila daquela seguradora, do tenant; id de fora volta em `ignorados` com `par_nao_encontrado`, sem dizer se existe. Rotinas continuam sem corpo.
5. **Pausa:** o gestor pausa o disparo de um robô de seguradora com um motivo (3 a 200 caracteres) e volta a ligar. Pausado, `cadastro_disparar_robo` recusa com `robo_pausado`, inclusive pelo botão da página do pedido (hoje todo disparo passa por essa função). Pausado, `robo_confirmar_envio` também recusa. Não mexe em `envio_real_ativo` nem em execução já na fila. Fica na auditoria.
6. **Link de completar:** gestor ou administrativo gera um link novo para o pedido. O anterior deixa de valer, e a tela avisa isso antes de gerar. Vale 7 dias, sai só na resposta, o banco guarda só o hash, e a geração fica na auditoria. Pedido sem par aberto → recusado.
7. **Falha resolvida:** o mesmo par teve depois uma execução `previa_pronta` ou `enviado`. Falha sem par (rotina) está resolvida se o mesmo robô teve sucesso depois.
8. **Últimos 7 dias** por robô de seguradora: preparados (`preparar` com `previa_pronta`), enviados (`finalizar` com `enviado`) e falhas (execução terminada sem sucesso), no tenant.
9. **Versão do robô:** cada processo grava em `robo_batimentos.versao` (coluna que já existe) a versão com que **iniciou**: `AAAA-MM-DD <7 do sha>`, lida uma vez, da pasta real do release. Fora de um release, grava nulo. A tela mostra "Versão bb65b70, de 15/12". Se for diferente da versão da API, mostra "Versão antiga: precisa reiniciar". Sem versão: "Versão não informada". Nas rotinas (canário, backup e coleta), `versao` é nula: são processos de timer, não robôs contínuos.
10. Saem a meta da semana, a sequência sem falha, `/robos/semana`, `dias_sem_falha` e `robos_preparados_semana`.

## Modelo de dados
Migração 0061, reversível:
- `seguradora_config.robo_pausado_motivo text NULL`, com CHECK de 3 a 200 caracteres;
- `robo_bater` recebe `versao` (as chamadas atuais continuam válidas);
- `robos_fila` é substituída (o DROP fica para uma migração posterior: a API da 0060 ainda a usa) por `robos_pedidos(p_seguradora text)`, com todos os pares abertos, etapa e faltas; mesmas travas (`SECURITY DEFINER`, `search_path` fixo, tenant e papel, `REVOKE` de PUBLIC);
- `robo_pausar(p_seguradora, p_motivo)` (só gestor) e `cadastro_pedido_gerar_link(p_id, p_hash)` (gestor e administrativo), nos moldes de `funil_lead_gerar_link`;
- `cadastro_disparar_robo` recusa robô pausado;
- `robos_preparados_semana` sai do código agora e do banco numa migração posterior (spec 014, decisão 6).

## Contrato da API
| Método | Rota | Permissão | Corpo → resposta | Erros |
|---|---|---|---|---|
| GET | `/robos` | gestor, administrativo | `Cartao` sem `dias_sem_falha` e `esperando`, mais: `etapas: {falta_dado, pronto, previa, esperando}` (nulo nas rotinas); `sete_dias: {preparados, enviados, falhas}` (nulo nas rotinas); `envio_real: bool \| null`; `pausado_motivo: str \| null`; `versao: {codigo: str, data: date, atual: bool} \| null`; `ultimo_erro` ganha `resolvida: bool` | |
| GET | `/robos/{robo}/fila` | gestor, administrativo | `[{par_id, pedido_id, protocolo, corretora, desde, etapa, situacao, motivo, faltas: str[], preparo_situacao, preparo_motivo}]`; `situacao` como na 034, nula fora de `pronto_para_envio` | 404 |
| POST | `/robos/{robo}/disparar` | seguradoras: gestor, administrativo; rotinas: gestor | `{par_ids: uuid[]}` (seguradoras) → 202 `{disparados, ignorados: [{par_id, motivo}]}` | 403, 404, 409 (pausado ou em andamento), 422 sem ids, 423 |
| PUT | `/robos/{robo}/pausa` | gestor | `{motivo: str \| null}` (nulo volta a ligar) → 204 | 403, 404, 422 |
| GET | `/robos/erros` | gestor, administrativo | cada item ganha `resolvida: bool`, `pedido_id`, `protocolo` e `corretora` (nulos nas rotinas) | 422 |
| POST | `/cadastros/pedidos/{id}/link` | gestor, administrativo | → 201 `{link, expira_em}` | 404, 422, 503 |

`/robos/erros` continua escondendo, sem filtro, os erros do tipo `dado`; a página do robô precisa mostrar todas as falhas, então ganha `todos: bool = false`.

## Telas
Referência de desenho e comportamento: protótipo v4 (`.orq/prototipos-robos/v4/index.html`), com os componentes, as cores e a fonte do CRM.
- **/robos:** "Precisa de você agora" (até 3 avisos: robô parado ou com erro, prévias para aprovar, versão antiga, disparo pausado, pedidos com falta; cada um com o motivo e um botão); um cartão por robô de seguradora (estado, envio real, versão, 4 etapas clicáveis, última rodada, 7 dias, última falha com o que fazer, "Disparar" e "Ver robô"); "Rotinas" em cartões menores no fim, com link para a página.
- **Lista de pedidos** (painel lateral): abas das 4 etapas. Falta: o que falta, abrir o pedido e gerar/copiar o link. Prévia: "Abrir o pedido para aprovar". Nunca aprova ali.
- **Janela Disparar:** caixas por pedido, todas marcadas ao abrir; aviso "O robô vai preencher o site da seguradora e parar na prévia. Nada é enviado."; andamento por pedido. Sem pedido pronto ou pausado: botão desligado com o motivo ao lado.
- **/robos/:robo:** tudo do cartão, versão, passo a passo, 3 últimas rodadas com prints, falhas de 30 dias com filtro Todas/Abertas/Resolvidas, pausar ou voltar a ligar (gestor). Nas rotinas, o Disparar do gestor continua aqui. Os seletores sugeridos pela IA ficam aqui, recolhidos, só para o gestor.
- Cor só para situação; dourado só na ação principal. Cada bloco tem estado carregando, vazio e erro. Estado sempre em palavra. Teclado, foco preso e devolvido, Esc, alvos de 44 px, `prefers-reduced-motion`, sem rolagem lateral de 320 a 1440 px. Atualiza a cada 30 s; 5 s com disparo em andamento.

## Casos de borda
- Pedido muda de etapa com a janela aberta → o servidor decide; a tela mostra o motivo do ignorado.
- Clique duplo → o segundo recebe `ja_na_fila`; nenhuma execução duplicada.
- Área de transferência negada → o link aparece num campo para copiar à mão.
- Robô antigo no ar durante o deploy → grava sem versão; a tela diz "Versão não informada".

## Dados pessoais envolvidos
`corretora` é a razão social, já visível nos cadastros para os mesmos papéis. `faltas` traz códigos, nunca valores. O link e o token nunca vão para log nem auditoria. Testes só com dados fictícios.

## Critérios de aceite
- Um teste por regra, com isolamento de tenant e de papel em cada função e rota nova.
- Cada par aberto cai em uma só etapa, e a soma das etapas é igual ao total de abertos.
- Disparar com ids nunca cria execução fora da lista nem execução de envio.
- Link novo invalida o anterior; o token não aparece em log nem auditoria.
- Pausado: nem a tela `/robos` nem a página do pedido criam execução.
- Migração sobe, desce e sobe de novo.

## Fora do escopo
- Guardar mais de 3 rodadas com prints; página própria nova para rotinas; robô novo.
