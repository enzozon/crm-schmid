# Spec 034 — Tela /robos v3: visão geral e disparo

- **Status:** aprovada (protótipo v3 aprovado pelo Enzo em 2026-12-15)
- **Issue:** #341
- **Tamanho (/maestro):** crítica (dispara robôs em lote)
- **Autor / data:** orquestrador — 2026-12-15

## Objetivo
Qualquer pessoa da equipe abre `/robos` e entende em segundos se está tudo bem, o que precisa fazer e o que cada robô fez. O gestor dispara um robô ou todos de uma vez. Substitui a parte visual da spec 031; o histórico, os prints e as permissões dela continuam.

## Regras de negócio
1. **Disparar só prepara a prévia.** Nada é enviado à seguradora: o envio continua pedindo a aprovação do gestor, presa ao hash da prévia (017j). A tela diz isso no painel de confirmação.
2. **Robôs de seguradora** (`excelsior`, `suhai`, `bradesco_cadastro`, `mapfre`): disparar põe na fila todos os **pedidos esperando** daquele robô, um a um, por `cadastro_disparar_robo`, que mantém todas as travas atuais (status, aceite, já na fila).
3. **Pedido esperando** = par em `pronto_para_envio`, sem execução `pendente` ou `rodando` e sem prévia pronta que ainda valha (não expirada e com os dados iguais aos atuais). Só a última execução `preparar` do par vale, como em `cadastro_ler_previa`: uma prévia antiga não conta se uma tentativa mais nova falhou. Par que a trava recusa (ex.: `sem_aceite`) aparece na fila com o motivo, não conta como esperando e não impede os outros. Envio indeterminado sem reconciliação (mesmo critério do `conciliar-base`) deixa o par `bloqueado` com o motivo `envio_sem_reconciliacao`, e o disparo pula esse par.
4. **Rotinas:** `bradesco` (coleta) e `canario` (teste diário) usam os pedidos que já existem. `backup` não é disparável: "Só roda de madrugada, fora do expediente".
5. **Disparar todos** é a tela chamando o disparo de cada robô marcado, em sequência. A falha de um não interrompe os outros, e cada linha mostra o seu andamento: na fila, rodando, pronto, precisa de você. Nos robôs de seguradora, o desfecho vem da última preparação de cada par na fila, não das 3 rodadas guardadas: se a de algum par falhou, a linha mostra "precisa de você" com o motivo. O mesmo motivo aparece no pedido que voltou a esperar.
6. **Meta da semana** (segunda a sexta, America/Sao_Paulo): pedidos com prévia preparada na semana, de um total = preparados + os que ainda esperam. Conta cada par uma vez, no dia da primeira prévia pronta da semana. Sem pedido nenhum: "Nenhum pedido nesta semana". Nenhum número inventado nem meta fixa.
7. **Sequência sem falha:** o `dias_sem_falha` da spec 031, por robô.
8. A frase do topo responde "está tudo bem? preciso fazer algo?". Robô parado ou com erro vem primeiro, com o botão que leva à página dele.

## Contrato da API
| Método | Rota | Permissão | Response | Erros |
|---|---|---|---|---|
| GET | `/robos` | gestor, administrativo | `Cartao` de hoje + `esperando: int` (0 nas rotinas) e `bloqueio: str \| null` (por que não pode disparar, em português) | |
| GET | `/robos/semana` | gestor, administrativo | `{inicio: date, preparados: int, esperando: int, dias: [{data: date, preparados: int}]}` (sempre 5 dias) | |
| GET | `/robos/{robo}/fila` | gestor, administrativo | `[{par_id, pedido_id, protocolo, corretora, desde, situacao, motivo, preparo_situacao, preparo_motivo}]`; `situacao` = `esperando`, `na_fila`, `rodando`, `previa_pronta`, `bloqueado`; `motivo` só no bloqueado; `preparo_*` = última preparação do par, nulos se nunca houve; lista vazia nas rotinas | 404 |
| POST | `/robos/{robo}/disparar` | seguradoras: gestor, administrativo; rotinas: gestor | 202 `{disparados: int, ignorados: [{par_id, motivo}]}` (rotina: `disparados: 1`) | 403, 404, 409 já em andamento ou não disparável, 423 |

`acionavel` passa a valer para os robôs de seguradora, conforme o papel. `POST /robos/{robo}/pedidos` sai: só a tela usava.

Sem tabela nova. Se o `crm_app` não puder ler `robo_execucoes`, uma função `SECURITY DEFINER` só de leitura, filtrada por `app_current_tenant()` e pelo papel, entra na migração 0060 (reversível).

## Telas
Referência visual e de comportamento: protótipo v3 (`.orq/prototipos-robos-v3/index.html`), com os componentes, as cores e a fonte do CRM.
- **/robos:** frase do topo com a ação principal; "Disparar todos"; bloco único com a meta da semana e a sequência sem falha; tabelas "Cadastro nas seguradoras" e "Rotinas" (estado, última vez, próxima vez, últimas rodadas, Disparar). A lista de erros e os seletores propostos de hoje ficam abaixo, recolhidos.
- **Painel "Disparar robôs":** caixas por robô, com o que vai fazer e quantos esperam; robô sem pedido vem desmarcado; robô bloqueado não pode ser marcado e mostra o motivo.
- **/robos/:robo:** estado, Disparar, sequência, última rodada em destaque (print, "o que aconteceu / por quê / o que fazer"), histórico das 3 rodadas com detalhes, e os pedidos da fila com link para o pedido.
- O confete e o anel da spec 031 saem. Atualização a cada 30 s; 5 s enquanto houver disparo em andamento.
- Estados: carregando, vazio e erro em cada bloco. Estado sempre em palavra e forma, além da cor. Teclado, foco preso e devolvido no painel, alvos de 44 px, `prefers-reduced-motion`, sem rolagem horizontal de 320 a 1440 px.

## Casos de borda
- Clique duplo em Disparar → o segundo recebe `ja_na_fila` por par e não duplica execução.
- Dados mudaram depois da prévia → o pedido volta a contar como esperando.
- Pedido de outro tenant → nunca aparece nem é disparado.
- Administrativo → dispara seguradoras, não rotinas; continua sem ver prints.

## Dados pessoais envolvidos
`corretora` é a razão social, já visível na tela de cadastros para os mesmos papéis. Nada novo em log. Testes só com dados fictícios.

## Critérios de aceite
- Teste por regra, inclusive isolamento de tenant, papel, clique duplo e um par recusado no meio do lote.
- Teste que prova que disparar nunca cria execução de envio (só a etapa de preparo).
- Nenhuma chamada de envio a partir de `/robos`.
