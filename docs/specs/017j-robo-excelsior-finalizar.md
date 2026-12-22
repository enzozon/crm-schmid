# Spec 017j — Robô Excelsior: confirmação, finalização, ativação e canário (F4b)

- **Status:** rascunho (detalha as regras 12.4–12.7 e 13 da spec 017, aprovada no PORTÃO 1 em 2026-12-07)
- **Issue:** #109 (fase F4b — issue própria a abrir)
- **Tamanho (/maestro):** crítica (envio irreversível a portal externo, concorrência, migração, worker systemd)
- **Autor / data:** agy — 2026-12-08
- **Depende de:** F1a (`017a`), F1b (`017b`), F2b2 (aceite com ciência por seguradora), F2b3 (storage privado e link temporário) e F4a (worker com lease, preparar, prévia estruturada com hash, página falsa)

## Objetivo

Concluir o ciclo de envio automático da Excelsior com segurança contra envio duplicado ou com dados alterados: permitir que o gestor aprove a prévia estruturada da F4a vinculada ao hash imutável ("Confirmar envio"), fazer o worker refazer o preenchimento e finalizar somente após rechecar hash e modo "cadastro novo", gravar a intenção de clique antes de clicar para isolar falhas em `envio_indeterminado` (sempre reconciliado por humano), controlar a ativação/desligamento imediato por seguradora e manter o canário diário em dias úteis bloqueando disparos quando o site mudar.

## Regras de negócio

As regras seguem a numeração da spec 017 (regras 2, 12.4–12.8, 13, 14 e 16; decisões D2 e D4).

1. **Aprovação vinculada ao hash e expiração (regra 12.4, D4):**
   - Somente o papel `gestor` pode executar "Confirmar envio" sobre uma prévia gerada na F4a.
   - A aprovação grava o `previa_hash` (SHA-256 canônico de: dados do pedido + dados bancários + lista ordenada dos documentos `ok` com seus `sha256` + `seguradora_config.versao` vigente + registro em `pedido_aceites` contendo a ciência da `excelsior`).
   - A prévia expira em **24 horas** a partir da conclusão da etapa `preparar` (F4a). Após esse prazo, a confirmação e a execução são recusadas e exigem nova preparação.
   - Qualquer alteração nos dados do pedido, dados bancários, documentos, versão da `seguradora_config` ou aceite invalida a aprovação automaticamente (o hash recalculado deixa de bater).
   - Pré-condições obrigatórias na confirmação:
     - par em `pronto_para_envio`;
     - aceite vigente do pedido com `excelsior` em `pedido_aceites.seguradoras_ciencia` (regra 14; pares importados na F6 sem aceite ficam bloqueados);
     - `seguradora_config.envio_real_ativo = true` para `excelsior` no tenant;
     - canário da `excelsior` em estado saudável (regra 13);
     - ausência de outra execução ativa (`preparar` ou `finalizar`) e de execução com `intencao_clique_em` gravada **ainda não reconciliada** para o mesmo par. Depois da reconciliação humana "não houve envio" (regra 4), a execução antiga fica marcada como `reconciliada_em`/`reconciliada_por` (evidência preservada) e deixa de bloquear uma nova confirmação explícita.

2. **Recheque do hash e do modo "cadastro novo" antes de finalizar (regras 12.5, 12.6, 12.8 e D2):**
   - Ao adquirir a tarefa `finalizar` da fila (com lease no worker systemd da F4a), o worker recalcula o `previa_hash` a partir do estado atual do banco antes de abrir o navegador e novamente imediatamente antes do clique.
   - Se o hash divergir do aprovado, se a prévia tiver expirado (> 24 h), se `envio_real_ativo` tiver sido desligado ou se o canário estiver falhando, o worker aborta **sem clicar**, registra o motivo (`hash_divergente`, `previa_expirada`, `envio_desligado` ou `canario_falhou`) e mantém o par em `pronto_para_envio`.
   - O worker refaz as 3 etapas na Excelsior (mesma rotina de preenchimento da F4a), conferindo também que `#assessoriaNome` foi preenchido após `#assessoriaDocumento` (falha antes do clique se vier vazio).
   - **Antes de clicar em "Finalizar" (regra 12.6):** o worker confirma novamente que o site está no modo "cadastro novo":
     - retorno de `api/existe-cnpj` = falso / não cadastrado;
     - ausência do texto `"Atualize seus dados"` na página;
     - ausência do botão `"Sair"` na página.
   - Se `existe-cnpj` indicar que o CNPJ já existe (regra 12.8 / D2), o worker para sem preencher/finalizar e marca a execução como `ja_cadastrado_conferir` ("já cadastrado — conferir"), devolvendo o par para revisão manual.
   - Qualquer ambiguidade na conferência de modo "cadastro novo" interrompe antes do clique e devolve para revisão manual (`pronto_para_envio`).

3. **Intenção gravada antes do clique e `envio_indeterminado` (regra 12.7):**
   - **Barreira transacional pré-clique:** imediatamente antes de acionar o clique em "Finalizar", o worker chama `robo_registrar_intencao_clique(execucao_id, lease_token, previa_hash)` e aguarda o `COMMIT`. A função valida atomicamente: lease ativa do worker, `previa_hash` igual ao aprovado e ao estado atual, prévia não expirada, `envio_real_ativo = true`, canário saudável, `intencao_clique_em IS NULL` e **status atual do par = `pronto_para_envio`**, lido com `FOR UPDATE` do par na mesma transação (cancelamento ou volta para `em_analise` depois da confirmação abortam a execução sem clicar). As transições de status do par a partir de `pronto_para_envio` usam a mesma trava, então não há janela entre a checagem e a intenção. Só após o `COMMIT` o worker clica em "Finalizar". Se a função recusar ou o banco falhar, o clique **não acontece**.
   - **Sucesso pós-clique:** após o clique, se o portal confirmar o envio e o protocolo/comprovante for lido com clareza, o worker grava a evidência final (print/comprovante no storage privado, com `excluir_em` da regra 16) e chama `robo_concluir_finalizacao(...)` → o par vai para `enviado`, grava `protocolo_seguradora` e histórico com `origem = 'robo'`.
   - **Falha pós-clique (timeout, queda de rede, crash do worker ou tela ambígua):** o par vai para `envio_indeterminado` — imediatamente pelo worker (se ainda vivo) ou pelo recuperador de lease vencida ao encontrar `intencao_clique_em IS NOT NULL`.
   - **Nunca reenviar sozinho:** o robô jamais reenvia um par em `envio_indeterminado` nem retoma uma execução cujo `intencao_clique_em` já esteja preenchido.

4. **Reconciliação humana e envio manual (regra 2):**
   - A transição `envio_indeterminado → pronto_para_envio` (já prevista na `0017` com observação obrigatória) é complementada por `envio_indeterminado → enviado` via ação dedicada de reconciliação humana, sempre exigindo registro obrigatório (`observacao`) do que foi conferido na seguradora e aceitando `protocolo_seguradora`.
   - A ação **"Marcar envio manual"** (`pronto_para_envio → enviado`, regra 2) permite concluir o envio fora do robô (para seguradoras sem automação ou com robô bloqueado/desligado), gravando histórico com `origem = 'interno'` e auditoria.

5. **Isolamento de ambiente, ativação por seguradora e desligar imediato (regra 12):**
   - Fora de `APP_ENV=production`, qualquer tentativa de abrir a URL real da Excelsior é recusada no código antes de iniciar o navegador; o robô opera apenas contra a página falsa local (da F4a).
   - Em produção, o envio real depende de `seguradora_config.envio_real_ativo = true` (padrão `false` na `0017`), controlado apenas por `gestor`, versionado em `seguradora_config_versoes` e auditado em `auditoria_cadastro`.
   - **Desligar imediato:** ao definir `envio_real_ativo = false`:
     - novas chamadas a confirmar envio passam a responder `409` (`envio_real_desligado`);
     - na mesma transação do desligamento, todas as execuções `finalizar` ainda em `pendente` (sem `intencao_clique_em`) são canceladas com registro no histórico;
     - qualquer worker em andamento antes da barreira pré-clique é recusado em `robo_registrar_intencao_clique` e aborta sem clicar;
     - execuções que já gravaram `intencao_clique_em` não são marcadas como canceladas: terminam em `enviado` ou `envio_indeterminado` para preservar a verdade operacional.

6. **Canário em dias úteis, 1× por dia (regra 13):**
   - Executado por timer systemd do usuário no WSL em dias úteis, 1× por dia (horário a confirmar em D-F4b-2), usando Chromium headless isolado e sem sessão.
   - **Etapa 1 ao vivo:** abre a página da Excelsior sem enviar dados nem digitar CNPJ real e valida todos os seletores esperados da etapa 1.
   - **Etapas 2 e 3 em fixture salva:** valida os seletores das etapas 2 e 3 (campos fiscais, contatos, seguradoras, `#assessoriaNome`, `#aliquotaISS`, `#banco`/`#bancoCodigo`, `#pixTipo`, especialidade `#esp_res_51`, `#termos`, botão "Finalizar" e marcadores de modo "atualizar cadastro") contra a fixture HTML local sanitizada (sem dados reais).
   - **Quando falha:**
     - registra a falha no banco com os seletores quebrados e erro sanitizado;
     - **servidor e worker recusam disparos** (`preparar` e `finalizar`), inclusive execuções já enfileiradas antes de `intencao_clique_em`;
     - pares que tinham execução na fila são liberados de volta para envio manual (`pronto_para_envio`) com entrada no histórico (`origem = 'robo'`) e alerta na tela;
     - **abre issue automática no GitHub** (`CRM_ISSUES_REPO`, mesmo padrão da spec 016 regra 7b): se já houver issue aberta com o mesmo título, apenas comenta; texto sanitizado sem documentos, nomes ou segredos; falha ao abrir a issue não impede o bloqueio.
   - **Recuperação:** nova execução do canário bem-sucedida (agendada ou disparada pelo gestor) remove o bloqueio do canário sem alterar `envio_real_ativo`.

7. **Primeiro envio real supervisionado (regra 12):**
   - Só ocorre após: (a) todos os testes de concorrência, falha pós-clique, recheque e canário verdes contra a página falsa; (b) canário ao vivo verde em produção; (c) ativação explícita de `envio_real_ativo` pelo gestor.
   - Um único pedido real com aceite válido (incluindo ciência da Excelsior) é preparado (F4a), revisado campo a campo pelo gestor na prévia estruturada e confirmado com acompanhamento em tempo real dos logs mascarados do worker.
   - Imediatamente após o retorno `enviado`, o gestor confere na Excelsior se o cadastro foi criado uma única vez com os dados exatos e se o protocolo/evidência confere. Qualquer divergência aciona o desligar imediato.

## Modelo de dados

Migração própria da F4b (aplicada sobre a migração da F4a; revisão a definir na sequência das fases anteriores). Todas as tabelas mantêm `tenant_id`, FKs compostas, `ENABLE` e `FORCE ROW LEVEL SECURITY`, política `crm_owner` e escrita restrita a funções `SECURITY DEFINER` (`search_path = pg_catalog, public, pg_temp`).

| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| `robo_execucoes` *(alteração sobre F4a)* | `previa_execucao_id` | `uuid` | sim | FK composta `(tenant_id, previa_execucao_id)` para a execução `preparar` aprovada (obrigatório quando `etapa = 'finalizar'`) |
| | `aprovada_por` | `uuid` | sim | FK `(tenant_id, aprovada_por)` para `usuarios` (só gestor) |
| | `aprovada_em` | `timestamptz` | sim | momento da confirmação |
| | `aprovada_hash` | `bytea` | sim | `CHECK (octet_length(aprovada_hash) = 32)` |
| | `previa_expira_em` | `timestamptz` | sim | `preparar.concluido_em + interval '24 hours'` |
| | `intencao_clique_em` | `timestamptz` | sim | gravada em `COMMIT` próprio **antes** do clique em Finalizar |
| | `protocolo_seguradora` | `text` | sim | protocolo lido após o clique |
| | `evidencia_storage_chave` | `text` | sim | `UNIQUE`; arquivo no storage privado (`$CRM_RAIZ/uploads/<tenant>/<uuid>`) |
| | `evidencia_excluir_em` | `timestamptz` | sim | retenção de 12 meses após último par final (regra 16) |
| | `motivo_bloqueio` | `text` | sim | `ja_cadastrado_conferir`, `hash_divergente`, `previa_expirada`, `modo_atualizacao_detectado`, `canario_falhou`, `envio_desligado`, `assessoria_nome_vazio`, `erro_pos_clique` |
| `robo_canario_execucoes` *(nova)* | `id` | `bigint` | não | `GENERATED ALWAYS AS IDENTITY PRIMARY KEY` |
| | `tenant_id` | `uuid` | não | FK `inquilinos (id)`; RLS de leitura por tenant (D-F4b-3) |
| | `seguradora` | `text` | não | FK `seguradoras (codigo)` |
| | `situacao` | `text` | não | `CHECK (situacao IN ('ok', 'falha'))` |
| | `etapa1_ok` | `boolean` | não | resultado da checagem ao vivo |
| | `fixtures_ok` | `boolean` | não | resultado da checagem nas fixtures das etapas 2 e 3 |
| | `seletores_falhos` | `text[]` | não | default `'{}'`; apenas nomes de seletores, sem dados |
| | `erro_resumo` | `text` | sim | mensagem sanitizada (sem documentos/URLs privadas) |
| | `issue_url` | `text` | sim | URL da issue criada/comentada no GitHub |
| | `disparado_por` | `uuid` | sim | FK `(tenant_id, disparado_por)` para `usuarios`; `NULL` = agenda |
| | `executado_em` | `timestamptz` | não | default `now()`; índice `(tenant_id, seguradora, executado_em DESC)` |
| `auditoria_cadastro` *(alteração)* | `acao` | `text` | não | `CHECK` ampliado com `confirmar_envio`, `reconciliar_envio`, `marcar_envio_manual`, `alterar_envio_real`, `executar_canario` |

**Índices de concorrência:**
- Índice único parcial em `robo_execucoes`: `(tenant_id, par_id) WHERE etapa = 'finalizar' AND situacao IN ('pendente', 'rodando', 'aguardando_confirmacao_clique')` — impede duas finalizações simultâneas do mesmo par.
- Índice único parcial em `robo_execucoes`: `(tenant_id, par_id) WHERE intencao_clique_em IS NOT NULL AND situacao = 'aguardando_confirmacao_clique'` — reforça a barreira contra reenvio.

**Funções `SECURITY DEFINER` (`crm_owner`, `EXECUTE` revogado de `PUBLIC` e `crm_publico`):**
- `robo_confirmar_envio(p_par uuid, p_previa_execucao uuid, p_previa_hash bytea) RETURNS uuid` (`crm_app`, só `gestor`): trava `(tenant, cnpj)` + `FOR UPDATE` no par, valida todas as pré-condições (status, aceite, prévia < 24 h, hash recalculado, `envio_real_ativo`, canário `ok`, sem execução ativa), cria linha `finalizar` `pendente` e audita `confirmar_envio`.
- `robo_alterar_ativacao(p_seguradora text, p_envio_real_ativo boolean, p_disparo_automatico boolean) RETURNS TABLE (versao int, execucoes_canceladas int)` (`crm_app`, só `gestor`): atualiza `seguradora_config`, versiona em `seguradora_config_versoes`, audita `alterar_envio_real` e, quando `p_envio_real_ativo = false`, cancela imediatamente todas as execuções `finalizar` em `pendente` (com `intencao_clique_em IS NULL`) registrando no histórico dos pares.
- `cadastro_reconciliar_envio(p_par uuid, p_para status_pedido_seguradora, p_obs text, p_protocolo text) RETURNS void` (`crm_app`): aceita apenas `envio_indeterminado → enviado` ou `envio_indeterminado → pronto_para_envio` com `btrim(p_obs) <> ''`; grava `protocolo_seguradora` quando `enviado`, histórico (`origem = 'interno'`) e auditoria `reconciliar_envio`.
- `cadastro_marcar_envio_manual(p_par uuid, p_obs text, p_protocolo text) RETURNS void` (`crm_app`, gestor/administrativo): aceita apenas `pronto_para_envio → enviado`, grava `protocolo_seguradora`, histórico (`origem = 'interno'`) e auditoria `marcar_envio_manual`.
- Funções do worker (papel do worker/CLI da F4a, nunca `crm_app` nem `crm_publico`):
  - `robo_registrar_intencao_clique(p_execucao uuid, p_lease_token uuid, p_previa_hash bytea) RETURNS void`;
  - `robo_concluir_finalizacao(p_execucao uuid, p_lease_token uuid, p_protocolo text, p_evidencia_chave text, p_excluir_em timestamptz) RETURNS void`;
  - `robo_marcar_indeterminado(p_execucao uuid, p_motivo text) RETURNS void`;
  - `robo_registrar_canario(p_tenant uuid, p_seguradora text, p_situacao text, p_etapa1_ok boolean, p_fixtures_ok boolean, p_seletores_falhos text[], p_erro_resumo text, p_issue_url text, p_disparado_por uuid) RETURNS bigint` (se `falha`, cancela execuções `pendente` sem `intencao_clique_em` e grava histórico).

**Migração:** reversível (`downgrade` remove tabela `robo_canario_execucoes`, colunas/índices novos, funções e volta o `CHECK` de `auditoria_cadastro`; se houver dados gravados, exige `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`, como na `0018`).

## Contrato da API

Prefixo `/api/cadastros`. Escritas exigem `X-Requested-With: crm`. Atualizar `backend/openapi.json` e `frontend/src/api/schema.d.ts`.

| Método | Rota | Permissão | Request (schema) | Response (schema) | Erros |
|---|---|---|---|---|---|
| `POST` | `/api/cadastros/pares/{id}/robo/confirmar` | `gestor` | `{execucao_previa_id: uuid, previa_hash: hex64}` | `202` `{execucao_id, par_id, situacao: "pendente", aprovada_em}` | `401`, `403`, `404`, `409` `{codigo: "hash_divergente" \| "previa_expirada" \| "envio_real_desligado" \| "canario_falhou" \| "sem_aceite_seguradora" \| "execucao_em_andamento" \| "transicao_invalida"}`, `422` |
| `POST` | `/api/cadastros/pares/{id}/reconciliar` | ver D-F4b-1 | `{para: "enviado" \| "pronto_para_envio", observacao: str (min 5 chars), protocolo_seguradora?: str}` | `200` `StatusAlterado` (par + último histórico) | `401`, `403`, `404`, `409` `{codigo: "transicao_invalida"}`, `422` `{campo}` |
| `POST` | `/api/cadastros/pares/{id}/envio-manual` | `gestor`, `administrativo` | `{protocolo_seguradora?: str, observacao?: str}` | `200` `StatusAlterado` | `401`, `403`, `404`, `409` `{codigo: "transicao_invalida"}`, `422` `{campo}` |
| `PUT` | `/api/cadastros/config/{seguradora}/robo` | `gestor` | `{envio_real_ativo: bool, disparo_automatico?: bool}` | `200` `{seguradora, versao, envio_real_ativo, disparo_automatico, execucoes_canceladas}` | `401`, `403`, `404`, `422` |
| `GET` | `/api/cadastros/robo/canario?seguradora=excelsior` | todos os internos | query `seguradora` | `200` `{seguradora, saudavel: bool, ultima_execucao: {situacao, etapa1_ok, fixtures_ok, seletores_falhos, executado_em, issue_url} \| null}` | `401`, `403`, `422` |
| `POST` | `/api/cadastros/robo/canario/{seguradora}/executar` | `gestor` | — | `202` `{seguradora, solicitado_em}` | `401`, `403`, `404`, `409` (já em execução) |
| `GET` | `/api/cadastros/robo/execucoes/{execucao_id}/evidencia` | `gestor`, `administrativo` | — | `200` `{url_temporaria, expira_em}` (`Cache-Control: no-store`, uso único preso à sessão, 5 min, `Content-Disposition: attachment`, auditado) | `401`, `403`, `404` |

**Contrato interno worker / CLI (`python -m app.cli` e systemd):**
- `crm-robo-excelsior.service` (da F4a): processa `etapa = 'finalizar'` e executa varredura de recuperação de leases vencidas (`intencao_clique_em IS NOT NULL` → `envio_indeterminado`; `intencao_clique_em IS NULL` → falha pré-clique e devolve para `pronto_para_envio`).
- `crm-robo-canario.timer` + `crm-robo-canario.service`: executa `python -m app.cli robo-canario --seguradora excelsior` em dias úteis, 1×/dia (`Persistent=true`).

## Telas

- **Detalhe do pedido (`/cadastros/pedidos/{id}`):**
  - **Banner de bloqueio do canário:** exibido no topo quando `canario.saudavel = false`, com data da última falha, link da issue aberta e aviso de que disparos automáticos estão bloqueados e os pares podem seguir por envio manual.
  - **Cartão da prévia (para `gestor`):** exibe resumo da prévia da F4a (mascarada por papel), hash curto (8 primeiros hex), tempo restante para expiração (24 h) e botão **"Confirmar envio"** (oculto para `administrativo` e `comercial`). Ao clicar, abre diálogo de confirmação explícita avisando que o cadastro será finalizado na Excelsior. Desabilitado se prévia expirada, canário falhando, `envio_real_ativo = false` ou pedido sem aceite.
  - **Estado `envio_indeterminado`:** chip de alerta e botão **"Reconciliar envio"**, que abre diálogo exigindo o relato do que foi visto na Excelsior (`observacao` obrigatória) e a escolha entre "Confirmar que foi enviado" (com campo opcional de protocolo) ou "Não foi enviado — voltar para pronto para envio".
  - **Aviso de CNPJ já cadastrado (D2):** quando a execução terminar em `ja_cadastrado_conferir`, mostra aviso claro de que o robô parou sem alterar o cadastro existente na Excelsior.
  - **Ação "Marcar envio manual":** disponível no par em `pronto_para_envio` para `gestor` e `administrativo`, com diálogo opcional de protocolo/observação.
  - **Evidência final:** no par `enviado` pelo robô, botão "Baixar evidência" (só `gestor` e `administrativo`) que gera o link temporário auditado.
- **Configuração (`/cadastros/configuracao`, seção da seguradora):**
  - Bloco **"Envio automático (robô)"**: mostra estado atual do canário (saudável/falha, etapa 1 ao vivo, fixtures 2–3, botão "Testar agora" para `gestor`) e o interruptor **"Envio real ativo"** (somente `gestor` edita; demais papéis veem somente leitura).
  - Ligar exige confirmação explícita; desligar mostra aviso de efeito imediato e exibe feedback com o número de execuções pendentes canceladas.
- **Estados:** carregando, vazio (sem execuções/canário ainda rodado), conflito `409` (mensagem específica por código e recarga do pedido), erro com "Tentar novamente".

## Casos de borda

- Dois gestores clicam "Confirmar envio" ao mesmo tempo → trava transacional + índice único parcial garantem 1 execução; o segundo recebe `409 execucao_em_andamento`.
- Dois workers tentam pegar a mesma execução `finalizar` → trava de lease (F4a) garante no máximo um executor.
- Dados do pedido, dados bancários, documentos ou `seguradora_config` mudam após a confirmação → hash recalculado diverge no worker → aborta sem clicar, registra `hash_divergente`, par permanece `pronto_para_envio`.
- Prévia completa 24 h enquanto aguarda na fila → worker aborta sem clicar com `previa_expirada`.
- Worker grava `intencao_clique_em`, clica em "Finalizar" e sofre timeout/SIGKILL/queda de rede antes de gravar `enviado` → recuperador vê `intencao_clique_em IS NOT NULL` e marca `envio_indeterminado`; o robô nunca reenvia.
- Worker cai antes de gravar `intencao_clique_em` → recuperador marca execução como falha pré-clique e o par permanece `pronto_para_envio`.
- Gestor desliga `envio_real_ativo` milissegundos antes do clique → `robo_registrar_intencao_clique` falha e o clique não acontece.
- Gestor desliga `envio_real_ativo` logo após `intencao_clique_em` → execução segue para `enviado` ou `envio_indeterminado` (nunca mente dizendo que foi cancelada).
- CNPJ é cadastrado manualmente na Excelsior entre `preparar` e `finalizar` → recheque de `existe-cnpj` / `"Atualize seus dados"` / `"Sair"` detecta e para sem clicar (`ja_cadastrado_conferir`).
- `#assessoriaNome` vem vazio após digitar `#assessoriaDocumento` → aborta antes do clique (`assessoria_nome_vazio`).
- Canário falha com execuções na fila → servidor e worker recusam novos e antigos (pré-clique), fila volta para manual com alerta, issue criada/comentada no GitHub.
- GitHub fora do ar na hora do canário falhar → falha ao abrir issue é registrada no log sanitizado sem impedir o bloqueio do robô.
- Pedido importado (F6) sem aceite com ciência da Excelsior → `confirmar` retorna `409 sem_aceite_seguradora`.
- `APP_ENV != production` com URL real da Excelsior → bloqueado no código antes de abrir o navegador.

## Permissões

Conforme tabela D4 da spec 017:

| Ação | gestor | administrativo | comercial |
|---|---|---|---|
| Ver status do canário e status do par | sim | sim | sim |
| Ver prévia / baixar evidência final (auditado) | sim | sim | não (`403`) |
| Marcar envio manual (`pronto_para_envio → enviado`) | sim | sim | não (`403`) |
| Reconciliar `envio_indeterminado` | sim | ver D-F4b-1 | não (`403`) |
| Confirmar envio (`finalizar`) | sim | não (`403`) | não (`403`) |
| Ligar / desligar `envio_real_ativo` | sim | não (`403`) | não (`403`) |
| Disparar rechecagem manual do canário | sim | não (`403`) | não (`403`) |

RLS (`FORCE ROW LEVEL SECURITY`) aplicado em `robo_execucoes` e `robo_canario_execucoes`; `crm_publico` não possui nenhum privilégio sobre tabelas nem funções do robô.

## Dados pessoais envolvidos

- **Campos:** CNPJ, razão social, endereço, contato (nome, e-mail, telefone, WhatsApp), dados fiscais, dados bancários/PIX, documentos e evidência final do envio.
- **Finalidade e base:** envio do cadastro à Excelsior sob consentimento explícito registrado em `pedido_aceites` (incluindo ciência da Excelsior, regra 14).
- **Acesso e auditoria:** prévia e evidência restritas a `gestor` e `administrativo`, com download por link temporário de uso único auditado em `auditoria_cadastro`.
- **Retenção (regra 16):** evidências finais e prévias excluídas 12 meses após o último par do pedido atingir estado final (inclusive após restauração de backup). Arquivos entram no backup cifrado de uploads (F2b3).
- **Mascaramento:** logs do worker, `erro_resumo`, `seletores_falhos`, alertas de tela e issues automáticas do GitHub nunca podem conter CPF, CNPJ, e-mail, telefone, conta bancária, chave PIX ou nomes de corretoras.
- **Fixtures:** dados reais nunca entram no repositório, em fixtures ou em prompts; o CNPJ de teste autorizado da Excelsior não entra em fixture, teste, commit nem log.

## Fonte de dados

- **Produção:** formulário público de cadastro de corretores da Excelsior (somente com `APP_ENV=production` e `envio_real_ativo=true`).
- **Desenvolvimento e testes:** página falsa local da F4a + fixture HTML sanitizada das etapas 2 e 3 em `backend/tests/fixtures/robo_excelsior/`.

## Critérios de aceite

- **Dado** uma prévia válida (< 24 h) de um par `pronto_para_envio` com aceite da Excelsior, `envio_real_ativo = true` e canário saudável **quando** o gestor confirma o envio contra a página falsa **então** o worker recheca o hash e o modo "cadastro novo", grava `intencao_clique_em` antes do clique, finaliza, salva a evidência final e o protocolo, e muda o par para `enviado` com histórico de origem `robo`.
- **Dado** uma prévia aprovada pelo gestor **quando** um dado do pedido, dado bancário, documento ou `seguradora_config` muda antes do clique **então** o worker detecta divergência de hash, não clica em Finalizar e mantém o par em `pronto_para_envio`.
- **Dado** uma prévia com mais de 24 horas **quando** o gestor tenta confirmar ou o worker tenta executar **então** a operação é recusada (`409 previa_expirada`) e nada é clicado.
- **Dado** dois gestores confirmando o mesmo par ao mesmo tempo (teste de concorrência) **quando** as duas requisições correm em paralelo **então** exatamente uma execução `finalizar` é criada e a outra recebe `409 execucao_em_andamento`.
- **Dado** dois workers disputando a mesma fila de finalização (teste de concorrência) **quando** ambos fazem claim ao mesmo tempo **então** apenas um adquire a lease e a página falsa recebe exatamente um clique.
- **Dado** uma falha simulada (timeout ou encerramento abrupto do worker) entre a gravação de `intencao_clique_em` + clique na página falsa e a gravação final no banco **quando** o recuperador de lease roda **então** o par passa para `envio_indeterminado`, a página falsa não recebe um segundo clique e o robô recusa qualquer reenvio automático.
- **Dado** um par em `envio_indeterminado` **quando** o usuário reconcilia sem observação **então** recebe `422`; **quando** reconcilia com observação escolhendo `enviado` (com protocolo) ou `pronto_para_envio` **então** o status muda e o relato fica no histórico e na auditoria.
- **Dado** uma falha simulada antes da gravação de `intencao_clique_em` **quando** o recuperador roda **então** o par permanece em `pronto_para_envio` (não vai para `envio_indeterminado`).
- **Dado** a página falsa respondendo `existe-cnpj = true` ou exibindo `"Atualize seus dados"` / `"Sair"` no recheque pré-clique **quando** o worker roda `finalizar` **então** para sem clicar e marca `ja_cadastrado_conferir`.
- **Dado** execuções `finalizar` pendentes na fila **quando** o gestor desliga `envio_real_ativo` **então** todas as pendentes sem `intencao_clique_em` são canceladas imediatamente, novas confirmações retornam `409 envio_real_desligado` e o worker não clica.
- **Dado** um seletor quebrado na etapa 1 simulada ou na fixture das etapas 2–3 **quando** o canário roda **então** grava `falha`, cancela disparos na fila devolvendo os pares para envio manual com alerta na tela, servidor e worker recusam novos disparos e a abertura de issue no GitHub é invocada com texto sanitizado (sem dados pessoais).
- **Dado** `APP_ENV` diferente de `production` **quando** o worker tenta abrir a URL real da Excelsior **então** falha imediatamente antes de abrir o navegador.
- **Dado** `administrativo` ou `comercial` **quando** chama `/robo/confirmar` ou `PUT /config/excelsior/robo` **então** recebe `403`.
- **Dado** o checklist do primeiro envio real supervisionado em produção **quando** executado pelo gestor **então** o cadastro aparece uma única vez na Excelsior com os dados e protocolo conferidos.

## Plano de tarefas

| ID | Responsável | Arquivos | Critério de pronto |
|---|---|---|---|
| `F4b-1` | claude (executor) | `backend/alembic/versions/<rev>_robo_finalizar_canario.py`, `backend/tests/test_robo_finalizar_db.py` | Migração up/down/up limpa; RLS e ACL testados sob `crm_app`, `crm_publico` e papel do worker; testes de concorrência (confirmação dupla, intenção única) e de `cadastro_reconciliar_envio`/`marcar_envio_manual` verdes. |
| `F4b-2` | claude (executor) | `backend/app/cadastros/rotas.py`, `backend/app/cadastros/consultas.py`, `backend/app/cadastros/schemas.py`, `backend/openapi.json`, `frontend/src/api/schema.d.ts`, `backend/tests/test_robo_finalizar_api.py` | Rotas novas implementadas com autorização por papel/recurso, códigos `409`/`422`/`403`, logs sem vazamento de dados pessoais e `test_openapi` verde. |
| `F4b-3` | claude (executor) | `backend/app/robo/excelsior_finalizar.py`, `backend/app/robo/worker.py`, `backend/app/cli.py`, `backend/tests/test_robo_finalizar_worker.py` | Recheque de hash e modo "cadastro novo", barreira `intencao_clique_em`, leitura de protocolo, evidência cifrada no storage, recuperador de lease e testes de concorrência + falha entre clique e gravação contra a página falsa verdes. |
| `F4b-4` | codex | `backend/app/robo/canario.py`, `backend/tests/fixtures/robo_excelsior/`, `deploy/local/crm-robo-canario.service`, `deploy/local/crm-robo-canario.timer`, `backend/tests/test_robo_canario.py` | Canário (etapa 1 ao vivo + fixtures etapas 2–3), trava no servidor e no worker, devolução da fila para manual, abertura/dedupe de issue sanitizada e testes verdes. |
| `F4b-5` | claude (executor) + revisão UI (agy só leitura) | `frontend/src/pages/cadastros/`, `frontend/src/pages/cadastros/*.test.tsx` | Diálogo de confirmação do gestor, banner do canário, reconciliação de `envio_indeterminado`, envio manual, download de evidência e kill switch na configuração; `pnpm lint`, `typecheck` e `vitest` verdes. |
| `F4b-6` | usuário + claude (executor) | Checklist operacional em produção (fora do código) | Canário verde ao vivo, 1º envio real supervisionado confirmado na Excelsior sem duplicidade e protocolo batendo com o CRM. |

## Decisões do usuário (08/12/2026)

1. **D-F4b-1:** só o `gestor` reconcilia `envio_indeterminado` (para `enviado` ou `pronto_para_envio`). O `administrativo` vê o par mas não reconcilia.
2. **D-F4b-2:** canário às **08:00 em dias úteis** (timer systemd, feriados pela tabela existente).
3. **D-F4b-3 (decisão do orquestrador, revisável):** resultado do canário guardado **por tenant**, seguindo o padrão `tenant_id` de todas as tabelas.
4. **D-F4b-5 (decisão do orquestrador, revisável):** lease pós-clique vencida após **5 min** vira `envio_indeterminado`.

## Como a implementação aplicou as decisões

Trocar qualquer item exige migração/teste novos.

- **D-F4b-1:** só o `gestor` reconcilia `envio_indeterminado` (administrativo e comercial: 403).
- **D-F4b-2:** canário em dias úteis às 08:00 (`crm-robo-canario.timer`, `Persistent=true`; feriados pela tabela existente), unit e timer **desabilitados** (não instalados pelo `instalar.sh`).
- **D-F4b-3 (resolvida):** canário **por tenant**, como decidido em 08/12. `robo_canario_execucoes.tenant_id` NOT NULL com FK e RLS (o `crm_app` só lê o próprio tenant); o agendamento (`rodar_todos`) roda uma vez por tenant com a seguradora habilitada (linha em `seguradora_config`) e pula feriados; a falha cancela a fila e bloqueia os disparos só do tenant afetado. Canário que nunca rodou conta como não saudável para confirmar/finalizar; só uma falha explícita bloqueia o preparar.
- **D-F4b-4:** protocolo lido do texto da página por regex configurável em `valores_fixos.protocolo_regex` (grupo 1); padrão `[Pp]rotocolo:?\s*([A-Za-z0-9./-]{4,60})`. Sem casar em 30 s → `envio_indeterminado`.
- **D-F4b-5:** lease de 300 s (a da F4a); vencida com intenção gravada → `envio_indeterminado`, sem intenção → `abortada` e o par fica em `pronto_para_envio`. Finalizar nunca é retentada sozinha.
- **Implementação:**
  - 409 da confirmação no formato `{"detail": código}` (igual ao disparo da F4a; o cliente do frontend lê `detail`).
  - Ligar/desligar o envio real gera versão nova da config e, portanto, invalida prévias abertas (preparar de novo depois de ligar).
  - A checagem do canário confere a presença dos seletores das 3 etapas na mesma página (fora de produção, a página falsa), sem digitar, sem clicar e abortando qualquer requisição que não seja GET.
  - Reconciliar também aceita um par já devolvido a `pronto_para_envio` pela `cadastro_mudar_status` (0017) com execução não reconciliada: só registra a reconciliação e libera nova confirmação.
  - Reconciliar também aceita um par `cancelado` entre a intenção de clique e a conclusão (o robô preserva o `cancelado` e deixa a execução `envio_indeterminado`). O par **continua `cancelado`** nos dois desfechos: a execução fica reconciliada (com `protocolo_seguradora` quando "enviado"), o histórico registra `cancelado → cancelado` com "envio externo ocorreu/não ocorreu" + observação, e a auditoria registra `reconciliar_envio`. Se o cadastro existe na seguradora, o gestor decide fora deste fluxo o que fazer com o par.
- **Fora desta entrega (pendente):** evidência final (print) no storage e rota de download, "Marcar envio manual", "Testar agora" do canário pela tela e issue automática no GitHub.

## Fora do escopo

- Robôs para outras seguradoras além da Excelsior (fase F7, somente após 30 dias estáveis da F4b).
- Chamar `api/submit` da Excelsior diretamente.
- Reenvio automático de pares em `envio_indeterminado`.
- Notificação automática ao corretor após o envio (regra 15).

### Proteções antes do clique (R3)

A finalização usa o prazo de abertura, o repasse das consultas CNPJ e a recarga
limitada da etapa 1 do preparo. A recarga acontece antes da barreira de intenção de
clique. Após a intenção, qualquer falha mantém o envio indeterminado.
