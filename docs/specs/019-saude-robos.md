# Spec 019 — Saúde dos robôs

- **Status:** aprovada (09/12/2026, usuário aceitou todas as propostas)
- **Issue:** #185
- **Tamanho (/maestro):** crítica — migração de banco, permissões/RLS e fila que dispara robôs de integração externa.
- **Autor / data:** orquestrador (executor Claude) — 2026-12-09
- **Depende de:** 016 (`coletas_bradesco`, `POST /coletas`), 017i/017j (`robo_execucoes`, `robo_canario_execucoes`), 012 (auditoria).

## Objetivo
Uma tela única para o gestor e o administrativo verem se cada robô está no ar, quando rodou e vai rodar, o que errou e como corrigir. O gestor também aciona à mão o canário e a coleta Bradesco. Hoje esses erros só aparecem no `journalctl`, em issues do GitHub ou espalhados na tela do par.

## Robôs cobertos
| Robô (`robo`) | Como roda hoje | Execuções gravadas em | Acionável aqui |
|---|---|---|---|
| `excelsior` | serviço `crm-robo-excelsior` (laço de 30 s; preparar e finalizar) | `robo_execucoes` | não (preparar continua no par) |
| `canario` | timer `crm-robo-canario` (dias úteis 08:00; hoje desabilitado) | `robo_canario_execucoes` | sim |
| `bradesco` | timers `crm-bradesco` (09:00 e 14:00) e `crm-bradesco-pedidos` (2 min) | `coletas_bradesco` | sim (reusa `POST /coletas`) |
| `backup` | timer `crm-backup` (12:30) | só o batimento | não |

## Regras de negócio
1. **Estado** de cada robô, calculado no backend:
   - `no_ar`: o último batimento tem menos de N minutos e a última execução não falhou;
   - `com_erro`: o batimento está em dia, mas a última execução terminou com erro técnico (ou o último canário falhou);
   - `parado`: o último batimento passou de N minutos;
   - `sem_dados`: nunca houve batimento (robô não instalado ou timer desabilitado).
2. N por robô (constante no backend): `excelsior` 5 min; `bradesco` 10 min (batimento vem do timer de 2 min); `canario` 26 h em dia útil; `backup` 26 h.
3. **Batimento:** o próprio robô ou o wrapper do timer grava `robo_bater(robo, resultado, proxima_em)` a cada ciclo. O worker Excelsior grava no máximo 1 vez por minuto. Os timers gravam no fim de cada execução, por `ExecStopPost` ou pelo script. O app nunca lê o systemd nem chama shell.
4. **Próxima execução:** o wrapper do timer lê a própria `NextElapseUSecRealtime` (`systemctl --user show <timer>`) e grava em `proxima_em`. O worker Excelsior grava `null` (roda continuamente).
5. **Taxa de sucesso em 7 e 30 dias:** sucesso ÷ (sucesso + falha técnica). Cada código do catálogo tem um `tipo`:
   - `tecnico`: conta como falha (ex.: `tela`, `tentativas`, `lease_vencida`, `sem_protocolo`, `chrome`, `timeout`);
   - `dado`: problema do pedido, não do robô (ex.: `telefone_ausente`, `banco_nao_encontrado`); fica fora da conta;
   - `bloqueio`: parada intencional (ex.: `canario_falhou`, `sem_aceite`, `envio_desligado`); fica fora da conta.
   Sem execução no período: mostra "—", nunca 0 %.
6. **Catálogo único de erros** em `backend/app/robos/catalogo.py`: `codigo → {robo, tipo, titulo, o_que_aconteceu, como_corrigir}`.
   - Entram todos os motivos de `excelsior.py` e `finalizar.py` (hoje no `MOTIVO` do `RoboExcelsior.tsx`).
   - Entram as falhas do canário (`canario_seletor`, `canario_etapa1`, `canario_fixtures`).
   - Entram as categorias do `bradesco.sh` (`login`, `importar`, `iniciar`, `wrapper`, `chrome`, `rede`, `download`, `seletor`, `timeout`, `coletor`), cujo texto sai do shell e vem para o catálogo.
   - O `bradesco.sh` passa a gravar `resumo.codigo` na coleta. A issue do GitHub continua, lendo o texto do catálogo por `cli catalogo <codigo>`.
   - O `RoboExcelsior.tsx` apaga o `MOTIVO` local e usa `GET /robos/catalogo`. Código desconhecido mostra o código cru e "sem orientação cadastrada".
   - Um teste falha se algum `Parada(...)`/`Indeterminado(...)`/categoria do `bradesco.sh` não estiver no catálogo.
7. **Acionar manualmente** (só gestor):
   - `canario`: cria um pedido em `robo_pedidos`. O worker Excelsior consome no seu laço de 30 s e roda o canário do tenant (D-19-1).
   - `bradesco`: a tela chama o `POST /coletas` que já existe (fila `coletas_bradesco`, consumida pelo `crm-bradesco-pedidos`).
   - Limite: 1 pedido `pendente` ou `rodando` por tenant e robô (índice único parcial); o segundo recebe 409.
   - Cada pedido grava auditoria `robo_pedir` (usuário, robô, tenant).
   - **Nunca** existe botão de "Finalizar", nem envio ou preparação em massa. Preparar continua só no par (spec 017i).
8. Pedido de canário `pendente` por mais de 15 min vira `expirado` e aparece como erro `pedido_expirado` (robô parado).
9. **Erros recentes:** união das execuções com código `tecnico` ou `bloqueio` (e `dado`, se o filtro pedir), das falhas do canário, das coletas com `erro`/`precisa_login` e dos pedidos expirados. Ordenados do mais novo para o mais velho, 30 dias.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| `robo_batimentos` | `robo` | text | não | PK; CHECK em (`excelsior`,`canario`,`bradesco`,`backup`) |
| | `ultimo_em` | timestamptz | não | `now()` a cada batida |
| | `resultado` | text | sim | `ok` / `erro` / código do catálogo; CHECK `^[a-z_]{1,40}$` |
| | `proxima_em` | timestamptz | sim | vem do timer |
| | `versao` | text | sim | commit do deploy (`current`), para suporte |
| `robo_pedidos` | `id` | uuid | não | PK |
| | `tenant_id` | uuid | não | FK `inquilinos`; RLS por tenant |
| | `robo` | text | não | CHECK em (`canario`) por ora |
| | `pedido_por` | uuid | não | usuário gestor |
| | `situacao` | text | não | `pendente`/`rodando`/`concluido`/`erro`/`expirado` |
| | `criado_em`, `iniciado_em`, `concluido_em` | timestamptz | — | |
| | `resultado` | text | sim | código do catálogo |

- Índice único parcial `robo_pedidos (tenant_id, robo) WHERE situacao IN ('pendente','rodando')`.
- `robo_batimentos` é infraestrutura, sem dado de tenant e sem RLS por tenant. O `crm_app` não tem grant na tabela; lê só por `robos_saude()` (SECURITY DEFINER, exige papel gestor ou administrativo). Só o `crm_owner` grava (`robo_bater`).
- `robo_pedidos`: RLS por tenant como em `coletas_bradesco`. O `crm_app` insere por `robo_pedir(robo)` (exige gestor; audita). O worker (`crm_owner`) reivindica com `FOR UPDATE SKIP LOCKED`.
- As taxas e os erros saem de funções de leitura (`robos_taxas(dias)`, `robos_erros(...)`) sobre as tabelas existentes, filtradas pelo tenant da sessão. Não há tabela de erros nova.
- Migração `0035_saude_robos`: só cria; o downgrade apaga as duas tabelas e as funções. Sem backfill (`sem_dados` até a primeira batida).

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| GET | `/robos` | gestor, administrativo | — | `[{robo, estado, ultimo_batimento, ultima_execucao, proxima_execucao, taxa_7d, taxa_30d, ultimo_erro: {codigo, em}\|null, acionavel, pedido_pendente}]` | 403 |
| GET | `/robos/erros` | gestor, administrativo | `robo?`, `tipo?` (`tecnico`/`dado`/`bloqueio`), `dias` (1–30, padrão 7), `cursor?` | `{itens: [{origem, id, robo, codigo, tipo, titulo, em, par_id?}], proximo}` | 403, 422 |
| GET | `/robos/erros/{origem}/{id}` | gestor, administrativo | — | item + `o_que_aconteceu`, `como_corrigir`, `tentativas`, `seletores_falhos?` | 403, 404 |
| GET | `/robos/catalogo` | interno autenticado | — | `{codigo: {robo, tipo, titulo, o_que_aconteceu, como_corrigir}}` | 401 |
| POST | `/robos/{robo}/pedidos` | gestor | — | 202 `{id, situacao}` | 403, 404 (robô não acionável), 409 (já há pedido), 423 (seguradora sem config no tenant) |

`origem` ∈ `execucao`, `canario`, `coleta`, `pedido`. O `POST /robos/bradesco/pedidos` só delega para `pedir_coleta` (mesma regra e auditoria da spec 016).

## Telas
- **Saúde dos robôs** (`/robos`, menu do gestor e do administrativo):
  - Um cartão por robô com o selo de estado (cor + texto, nunca só cor), "última execução há X", "próxima às HH:MM", taxas de 7 e 30 dias e o último erro com o título.
  - O botão "Rodar agora" aparece só para o gestor e só no canário e no Bradesco. Fica desabilitado com "pedido na fila" quando há um pendente e confirma num diálogo antes de enviar.
  - Abaixo dos cartões, a lista "Erros recentes" com filtros por robô, tipo e período (7/30 dias) e paginação por cursor.
  - Clicar num erro abre o detalhe com "O que aconteceu" e "Como corrigir", o código cru e, se houver, o link para o par.
  - Estados: carregando (esqueleto); vazio ("nenhum erro nos últimos N dias"); erro da API com "tentar de novo".
- **RoboExcelsior.tsx:** troca o mapa local pelo catálogo da API, sem mudar o layout.

## Casos de borda
- Relógio do notebook adiantado ou atrasado: tudo usa `now()` do banco.
- Notebook dormindo: todos os robôs ficam `parado`. A tela mostra "último batimento às HH:MM", sem alarme extra.
- Timer do canário desabilitado: `sem_dados`/`parado`. O pedido manual ainda roda pelo worker.
- Worker Excelsior parado com pedido de canário na fila: o pedido expira em 15 min (regra 8).
- Dois gestores clicam juntos: um recebe 202, o outro 409.
- Código novo no robô ainda fora do catálogo: a tela mostra o código cru e o teste do catálogo falha no CI.

## Permissões
- Ler (`/robos`, erros, detalhe): gestor e administrativo. Comercial, corretor e portal: 403.
- Acionar: só gestor (`robo_pedir` e `POST /coletas` checam o papel no banco).
- RLS: `robo_pedidos` por tenant. As funções de leitura filtram execuções, canário e coletas pelo tenant da sessão. O batimento é global e só sai por `robos_saude()`.

## Dados pessoais envolvidos
- Nenhum novo. A API de erros devolve só código, robô, horário, id do par e nomes de seletores; nunca nome, CNPJ/CPF, telefone, e-mail ou campos do pedido.
- O texto livre de `coletas_bradesco.resumo.erro` e `robo_canario_execucoes.erro_resumo` **não** sai na API. Só sai o código do catálogo; o texto técnico fica no `journalctl`/issue (D-19-3).
- O catálogo é texto fixo, revisado no PR; nada de interpolar dados do pedido.

## Fonte de dados
- N/A (só tabelas internas e o batimento dos próprios robôs).

## Critérios de aceite
- **Dado** o worker Excelsior rodando **quando** o gestor abre `/robos` **então** o cartão Excelsior mostra `no_ar` e o último batimento com menos de 1 min.
- **Dado** o último batimento do Bradesco com 11 min **quando** a tela carrega **então** o cartão mostra `parado`.
- **Dado** 3 execuções `previa_pronta` e 1 `tela` em 7 dias, mais 2 `telefone_ausente` **quando** calcula a taxa **então** mostra 75 %.
- **Dado** um gestor **quando** clica "Rodar agora" no canário **então** nasce 1 pedido `pendente`, auditado. O worker o consome em até 1 min e o cartão mostra o resultado.
- **Dado** um pedido pendente **quando** pede de novo **então** recebe 409.
- **Dado** um administrativo **quando** chama `POST /robos/canario/pedidos` **então** recebe 403 e o botão nem aparece.
- **Dado** um erro `banco_nao_encontrado` **quando** abre o detalhe **então** vê o "o que aconteceu" e o "como corrigir" do catálogo, sem nenhum dado do pedido.
- **Dado** o tenant A **quando** lista erros **então** nunca vê execuções, coletas nem pedidos do tenant B (teste de RLS).
- **Dado** um `Parada("x", "novo_codigo")` fora do catálogo **quando** roda o pytest **então** o teste do catálogo falha.
- Migração sobe e desce limpa; lint, typecheck, testes e gitleaks verdes.

## Fora do escopo
- Notificação ativa (e-mail/WhatsApp) quando um robô cai: fica com as issues do GitHub (spec 016).
- Reiniciar serviço, ligar timer ou ver logs do systemd pela tela.
- Botão de finalizar, de preparar em lote ou de envio em massa.
- Histórico de batimentos (só o último fica guardado).

## Decisões (aprovadas em 09/12/2026)
- **D-19-1:** o worker Excelsior consome o pedido manual do canário no laço de 30 s, sem unit nova.
- **D-19-2:** o pedido do Bradesco continua em `coletas_bradesco` (reusa `POST /coletas`).
- **D-19-3:** o texto técnico bruto fica fora da tela e da API (LGPD); a tela mostra o código e o texto do catálogo, e o técnico fica no `journalctl`/issue.
- **D-19-4:** backup visível para gestor e administrativo, só estado e horários.
- **D-19-5:** "parado" com 5 min (worker Excelsior), 10 min de atraso (canário) e 26 h (Bradesco e backup).
- **D-19-6:** ligar o timer `crm-robo-canario` na entrega (passo do deploy, feito pelo orquestrador).

## Delta 1–3 (pacote funil · robôs · metas, 09/12/2026, vai ao PORTÃO 1)
Implementado numa tarefa própria, encadeada depois do backend e da tela da 019 (t188 e seguintes). O resto da 019 não muda. A migração da 019 é a `0035_saude_robos` (em produção); o ponto do robô e o Delta 1 usam a `0036` (t194). Revisão adversarial aplicada em 09/12/2026 (t195/t197).

- **Delta 1: erros da Excelsior por tipo.**
  - Hoje todo erro de página vira `revisao_manual/tela` em dois lugares:
    - em `excelsior.py`, no `except PlaywrightError` de `processar_um`. Antes disso, `_consultar_documento` e `_avancar` engolem o `PlaywrightError` e devolvem `modo_incerto`;
    - em `finalizar.py`, no pré-clique, com o motivo fixo `tela`.
  - Ele passa a separar em três códigos novos do catálogo, todos com `tipo = tecnico`:

    | Código | Quando acontece | O que aconteceu | Como corrigir |
    |---|---|---|---|
    | `seletor` | o elemento esperado não existe na página | "o site mudou um campo ou botão" | "rodar o canário; se ele também falhar, abrir issue com o passo do log" |
    | `timeout` | o elemento existe mas não ficou pronto a tempo | "o site demorou ou um botão não liberou" | "tentar de novo em alguns minutos; se repetir, ver o motivo do passo anterior" |
    | `site_fora` | erro de rede, HTTP 5xx ou `net::ERR_*` | "o site da Excelsior não respondeu" | "esperar e tentar de novo; o canário confirma quando voltar" |

  - **Classificador** (uma função só, usada pelos dois arquivos). O tipo da exceção não basta: `PlaywrightTimeout` herda de `PlaywrightError` e acontece tanto quando o seletor não existe quanto quando ele demora. Por isso:
    1. `site_fora`: a resposta de `page.goto()` tem `response.status >= 500` (o `goto` não lança erro em 5xx; sem essa checagem vira timeout depois), ou a mensagem do erro tem `net::ERR_`;
    2. `seletor`: depois de um `PlaywrightTimeout`, `locator.count() == 0` para o seletor esperado;
    3. `timeout`: `PlaywrightTimeout` com `locator.count() > 0`;
    4. `tela`: qualquer outro caso.
  - **Onde se aplica:** em `processar_um` (`excelsior.py`) e no pré-clique de `finalizar.py`, no lugar do motivo fixo `tela`.
    - `_consultar_documento` e `_avancar` deixam de transformar `net::ERR_*` e 5xx em `modo_incerto`: esses erros sobem para o classificador e viram `site_fora`.
    - `modo_incerto` fica só para o caso de negócio que já existia (resposta da página que o robô não reconhece).
  - A classificação usa a mensagem do Playwright só dentro do processo: o texto bruto não sai da API (D-19-3).
  - A migração amplia o `CHECK` de `robo_execucoes.motivo` se for preciso (hoje é `^[a-z_]{1,40}$`, e os três códigos novos já passam).
  - **Testes:**
    - no site falso, um cenário por código e por arquivo (`processar_um` e pré-clique de `finalizar.py`): 5xx no `goto`, `net::ERR_*`, seletor ausente, seletor presente mas lento, e um erro que cai em `tela`;
    - um cenário prova que `net::ERR_*` em `_consultar_documento` vira `site_fora`, não `modo_incerto`;
    - o teste do catálogo passa a conferir **todos** os códigos que o classificador devolve (`seletor`, `timeout`, `site_fora`, `tela`), não só os de `Parada`/`Indeterminado`;
    - um teste de taxa de sucesso com execuções dos 3 códigos novos confere que eles contam como falha técnica.
- **Delta 2:** "Como corrigir" é o texto fixo do catálogo. Sugestão por IA fica para uma fase futura.
- **Delta 3: spike de IA, fora do produto.**
  - Um script em `backend/scripts/spike_ia_robos.py`, que não entra no app nem em timer.
  - **Entrada só do catálogo:** o script lê o código e o texto de 3 erros do catálogo (módulo Python do catálogo). Ele não abre conexão com o banco e não lê nenhuma tabela operacional (`robo_execucoes`, pedidos, leads) nem log bruto. Assim nenhum dado de cliente chega ao prompt.
  - Ele manda ao Haiku atual (modelo conferido pela skill `claude-api`) esses códigos e textos e pede a sugestão de correção em saída estruturada.
  - **Trava no código:** constantes `MAX_CHAMADAS = 3` e `MAX_TOKENS` pequeno; o script para com erro se tentar a 4ª chamada. O custo fica abaixo de US$ 0,10 no total.
  - **Teste com mock** (`backend/tests/test_spike_ia_robos.py`): cliente da API falso, sem rede; confere que são no máximo 3 chamadas, que cada uma usa `max_tokens = MAX_TOKENS`, e que o prompt só contém textos do catálogo.
  - A chave `ANTHROPIC_API_KEY` vem do ambiente (`mise.local.toml`) e nunca aparece em código, prompt ou log.
  - O script só roda depois do ok do PORTÃO 1. O resultado vai para a seção "Fase futura: IA" abaixo.

## Fase futura: IA
(preenchida pelo spike do Delta 3)
