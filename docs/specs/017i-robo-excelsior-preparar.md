# Spec 017i — Cadastro nas seguradoras: robô Excelsior até a prévia (F4a)

- **Status:** implementada (detalha a spec 017: regra 12, itens 1–3, 6 e 8, "Executor de envio
  isolado", D2 e abordagem C)
- **Issue:** #139
- **Tamanho (/maestro):** crítica (integração externa, dados pessoais e bancários, migração)
- **Autor / data:** executor (Claude) — 2026-12-08
- **Depende de:** 017a (pares, aceite, `seguradora_config`, `auditoria_cadastro`), 017g
  (documentos), 017h (padrão do worker operador)

## Objetivo
"Disparar (preparar)" põe um par Excelsior na fila de um worker separado da API. O worker abre
o site da Excelsior num Chromium headless próprio, confere que é um **cadastro novo**, preenche
as 3 etapas e **para antes de "Finalizar"**. Ele grava a prévia estruturada (os campos como
seriam enviados) com um hash imutável. Confirmar e finalizar ficam para a F4b.

## Regras de negócio
1. **Fila com lease (regra 12.1, padrão da 016):** `robo_execucoes` com uma execução ativa
   (`pendente`/`rodando`) por par. O worker reivindica com `FOR UPDATE SKIP LOCKED` e grava
   `trava_dono` e `trava_ate` (300 s). Uma lease vencida volta para a fila. Depois de 3
   tentativas, a execução vira `erro` (`tentativas`). O fim só é gravado se a lease ainda é do
   mesmo worker; senão, o resultado é descartado (`lease_perdida`).
2. **Disparar:** gestor e administrativo; o comercial recebe 403 (D4). Só para par `excelsior`
   em `pronto_para_envio`, com aceite cuja Ciência inclui a Excelsior (regra 14). Recusas (409,
   `detail`): `robo_indisponivel`, `status_invalido`, `sem_aceite`, `ja_na_fila`. O disparo é
   auditado (`disparar_robo`).
3. **Pares importados sem aceite** ficam bloqueados no servidor (`sem_aceite`) e no worker
   (`bloqueado`). Um par que saiu de `pronto_para_envio` depois do disparo também fica
   `bloqueado` (`status_invalido`). Exceção (09/12, migração 0032, ver adendo da `017l`):
   importado com aceite `forms-legado` e item `termo` tem a Ciência das seguradoras do próprio
   pedido (`ciencia_origem` no snapshot).
4. **Modo cadastro novo (regra 12.6, D2):** o robô digita só o CNPJ e lê a resposta de
   `api/existe-cnpj`.
   - `existe = true`: para sem preencher mais nada e marca `ja_cadastrado` ("já cadastrado —
     conferir").
   - Resposta ilegível: `revisao_manual` (`modo_incerto`).
   - Título "Atualize seus dados" visível (conferido depois do CNPJ e de novo no fim):
     `revisao_manual` (`modo_atualizar`). O botão "Sair" não conta (ver adendo de 09/12).
5. **Preenchimento:**
   - **Etapa 1:** dados do pedido (CNPJ, razão social, SUSEP, endereço).
   - **Etapa 2:**
     - inscrição municipal e contato;
     - `seguradoras[]` marcadas pelo rótulo, a partir de `valores_fixos.seguradoras_site`;
     - `#assessoriaDocumento` vem de `valores_fixos.assessoria_documento`. O robô espera
       `#assessoriaNome` ser preenchido pelo site (5 s); se ficar vazio, vai para
       `revisao_manual` (`assessoria_nome_vazio`);
     - Simples (`#aliquotaISS` só com "sim");
     - banco escolhido pelo **código** no autocomplete, conferindo `#bancoCodigo`;
     - agência, conta e dígito; PIX;
     - especialidades de `valores_fixos.especialidades` (ids `esp_<cat>_<n>`).
   - **Etapa 3:** `#termos`, autorizado pela Ciência do aceite. **Nada clica em "Finalizar".**
   - Seletor ausente, timeout ou tela diferente: `revisao_manual` (`tela`).
6. **Prévia (regra 12.3):** os campos são lidos de volta da página depois de preenchidos
   (`[{etapa, campo, valor}]`).
   - `dados_sha256` = sha256 do snapshot canônico do banco (`robo_snapshot`): dados do pedido
     (sem token), bancários, documentos `ok` (id, tipo, sha256), versão e valores fixos da
     config e o último aceite.
   - `previa_sha256` = sha256(`dados_sha256` ‖ JSON canônico da prévia).
   - Prévia, hashes, versão da config e validade são imutáveis (trigger, `55000`).
7. **Validade (regra 12.4):** a prévia expira em 24 h. Qualquer mudança no snapshot (dados,
   bancários, documentos, config, aceite) faz `invalidada = true` na leitura. A F4b vai exigir
   prévia válida e não invalidada.
8. **Executor isolado:**
   - Worker em processo próprio, nunca na API nem no Chrome da coleta do Bradesco.
   - Chromium headless, contexto novo, sem `storage_state`.
   - `EXCELSIOR_URL` é recusada fora de `APP_ENV=production` se o host não for loopback
     (127.0.0.1, localhost, ::1). Em produção, só https.
   - Fora de produção, toda requisição da página para fora do loopback é abortada.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| `robo_execucoes` | `id` | uuid | não | PK |
| | `tenant_id`, `par_id` | uuid | não | FK composta → `pedido_seguradoras (tenant_id, id)` |
| | `etapa` | text | não | `preparar` \| `finalizar` (F4b) |
| | `situacao` | text | não | `pendente`, `rodando`, `previa_pronta`, `ja_cadastrado`, `revisao_manual`, `bloqueado`, `erro` |
| | `motivo` | text | sim | código curto `^[a-z_]{1,40}$` (nunca texto livre) |
| | `pedido_por` | uuid | sim | FK → `usuarios` |
| | `tentativas`, `trava_dono`, `trava_ate` | int, uuid, timestamptz | — | lease; `rodando` ⇔ trava preenchida |
| | `previa`, `dados_sha256`, `previa_sha256`, `config_versao`, `expira_em` | jsonb, bytea, bytea, int, timestamptz | sim | todos juntos ⇔ `previa_pronta`; imutáveis |
| | `criado_em`, `iniciado_em`, `concluido_em` | timestamptz | — | |

- Índice único parcial `(tenant_id, par_id) WHERE situacao IN ('pendente','rodando')`.
- RLS ligado e `FORCE`; política só para `crm_owner` (operador). `REVOKE ALL` do `crm_app`.
- Funções:
  - `robo_snapshot` e `robo_dados_sha256`: sem `EXECUTE` para `PUBLIC`/`crm_app`.
  - `cadastro_disparar_robo(uuid)` e `cadastro_ler_previa(uuid)`: `SECURITY DEFINER`,
    `search_path` fixo, `EXECUTE` só para `crm_app`.
  - `auditoria_cadastro.acao` ganha `disparar_robo` e `ler_previa`.

Migração: `0023`. É reversível: o downgrade recusa apagar execuções ou auditoria sem
`CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`.

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| POST | `/cadastros/pares/{id}/robo` | gestor, administrativo | — | 201 `RoboDisparado {id}` | 403, 404, 409 `RoboRecusado {detail}` |
| GET | `/cadastros/pares/{id}/previa` | gestor, administrativo | — | `ExecucaoRobo \| null` (última execução) | 403, 404 |

- `ExecucaoRobo` traz situação, motivo, `previa`, `previa_sha256` (hex), versão da config,
  `expira_em`, `expirada`, `invalidada`, quem disparou e datas. A leitura é auditada
  (`ler_previa`).
- **Máscara por papel:** o gestor (que confirma na F4b) vê a prévia inteira. O administrativo
  vê e-mail, telefone, agência, conta, dígito e chave PIX mascarados.

## Telas
- **Detalhe do pedido, card do par Excelsior:** seção "Robô Excelsior" (só gestor e
  administrativo).
  - Selo da situação e motivo em português.
  - Botão "Disparar (preparar)" quando o par está em `pronto_para_envio` e nada está na fila.
  - Tabela da prévia (etapa, campo, "como será enviado").
  - Validade e aviso de "parou antes de Finalizar".
  - Alertas de prévia expirada ou invalidada.
  - Recusas do 409 explicadas.
  - Não há botão de finalizar.

## Casos de borda
- Dois workers ao mesmo tempo → só um reivindica (SKIP LOCKED); o outro não vê a execução.
- O worker cai no meio → a lease vence, outro worker assume; o primeiro não grava mais nada.
- Disparo duplo → `ja_na_fila`.
- O site não preenche o nome da assessoria → `revisao_manual`, sem prévia.
- Configuração sem `assessoria_documento` → `revisao_manual` (`config_incompleta`), sem abrir
  o navegador.
- Os dados mudam depois da prévia → `invalidada`; disparar de novo gera prévia nova.

## Permissões
- Disparar e ver a prévia: gestor e administrativo; o comercial recebe 403. Outro inquilino
  recebe 404.
- O app nunca lê `robo_execucoes` direto, só pelas funções.

## Dados pessoais envolvidos
- A prévia contém os dados do cadastro, inclusive bancários, PIX, e-mail e telefone. A leitura
  é auditada e mascarada para o administrativo.
- O log do worker leva só ids, situação e motivo.
- Retenção: a prévia segue a regra 16 (12 meses depois do estado final). O expurgo das prévias
  fica para a F4b, junto com as evidências.
- Testes e página falsa só com dados fictícios. O CNPJ de teste da Excelsior não entra em lugar
  nenhum.

## Fonte de dados
- Página **falsa** em `backend/tests/fixtures/excelsior_falsa/index.html`, servida por um
  servidor local de teste com `api/existe-cnpj`, `api/login`, `api/cartao-cnpj`,
  `api/susep-cnpj` e `api/submit`.
- Ela reproduz os seletores do mapa de 07/12/2026 (spec 017, linhas 30–45). Os ids não citados
  no mapa (`#cnpj`, `#razaoSocial`, `#agencia`, `#conta`, `#digito`, `#pixChave`, endereço e
  contatos) são **suposições** a conferir no canário e na F4b.
- O site real nunca foi acessado nesta fase.

## Critérios de aceite
- **Dado** um par Excelsior pronto com aceite **quando** o gestor dispara e o worker roda
  contra a página falsa **então** a prévia fica pronta, `api/submit` nunca é chamado e o hash
  confere.
- **Dado** um CNPJ que a página falsa diz existir **quando** o robô prepara **então** para sem
  preencher e marca `ja_cadastrado`.
- **Dado** `#assessoriaNome` vazio **então** `revisao_manual` sem prévia.
- **Dado** dois workers **quando** disputam a mesma execução **então** só um a pega; com a
  lease vencida, outro assume e o primeiro perde a gravação.
- **Dado** `APP_ENV` diferente de production **quando** a URL não é loopback **então** é
  recusada.
- **Dado** uma prévia pronta **quando** passa de 24 h ou os dados mudam **então** aparece como
  expirada ou invalidada.
- **Dado** o comercial **quando** tenta disparar ou ver a prévia **então** recebe 403.
- **Dado** outro inquilino **então** recebe 404.

## Testes e CI
- `tests/test_robo_excelsior.py`. Os testes com navegador levam o marcador `navegador`.
- Sem Chromium no CI, eles pulam com aviso. Fora do CI, falham, para não passarem em silêncio:
  rode `uv run playwright install chromium`, sem sudo.

## Fora do escopo
- "Confirmar envio", recheque do hash, intenção gravada, clique em "Finalizar",
  `envio_indeterminado`, ativação por seguradora e canário: F4b.
- Prints e evidências do robô e expurgo das prévias: F4b.
- Renovação da lease durante a execução: o preparo leva bem menos que 300 s.

## Adendo 09/12/2026 — formulário novo da Excelsior (t177)
O primeiro teste real (09/12) parou em `revisao_manual/tela`: o site mudou desde o mapa de 07/12.
O robô, a página falsa e o canário seguem agora a captura de 09/12 (página vazia, sem dados).

**Fluxo novo (3 etapas, botões `#btnProximo` / `#btnAnterior` / `#btnFinalizar`):**
1. Identificação: só `#documento` ("CPF ou CNPJ"). O robô espera `api/existe-cnpj` como antes;
   sem resposta ou resposta ambígua, `revisao_manual/modo_incerto`.
2. Dados pessoais e contato: `#camposDinamicos` (criado pelo JS depois da consulta; o robô
   espera `#razaoSocial`, `#susep`, `#inscricaoMunicipal`), endereço com `select#estado` (valor
   = UF), `contatos[1][nome|tipo|email|telefone|whatsapp]`, assessoria, seguradoras (lista
   aberta por `#seguradorasDisplay`; "Outros" pede `#outrasSeguradorasTexto`), "Onde conheceu a
   Excelsior?" (`conheceu[]` + texto de detalhe) e redes sociais (`redesSociais[]` ou
   `#semRedeSocial`).
3. Complementares: PIS/INSS e dependentes (só CPF), dados fiscais (só CNPJ), banco, PIX
   (`#pixTipo` por valor: cpf/cnpj/email/telefone/aleatoria), especialidades em acordeão e
   `#termos`. O robô para antes de `#btnFinalizar`.

**Conferido no `cadastro.js` (09/12):** a consulta é `POST /cadastrocorretorupd/api/existe-cnpj`
e responde `{"exists": bool}` (não `existe`); `#razaoSocial`, `#susep` e `#inscricaoMunicipal`
são criados em `#camposDinamicos`. Se o site responder erro HTTP, o próprio site trata como "não
existe"; o robô não: cai em `revisao_manual/modo_incerto`.

**Barreiras ajustadas:**
- Modo atualizar: o parágrafo fixo "Atualize seus dados." agora aparece também no cadastro
  novo; só conta o título (heading) com esse texto. O "Sair" (`#btnSair`) deixou de contar:
  o site abre sessão (`api/login`) e mostra "Sair" para todo documento validado na SUSEP, novo
  ou existente (primeiro teste real, 09/12, deu falso `modo_atualizar` com `exists = false`).
- PIS/INSS ou dependentes visíveis na etapa 3 = o site tratou o documento como CPF:
  `revisao_manual/modo_cpf`.

**Campos novos sem dado no CRM (nunca inventados):** vêm de `seguradora_config.valores_fixos`,
sem padrão no código. Sem o valor, o worker para antes de abrir o navegador com
`revisao_manual/<código>`:

| Chave em `valores_fixos` | Campo do site | Código sem o valor |
|---|---|---|
| `contato_tipo` (`comercial` ou `residencial`) | `contatos[1][tipo]` | `contato_tipo_ausente` |
| `conheceu` (LinkedIn, Instagram, Google, Time Comercial, Evento, Indicação, Outros) | `conheceu[]` | `conheceu_ausente` |
| `conheceu_detalhe` (se `conheceu` for Time Comercial, Evento, Indicação ou Outros) | texto ligado | `conheceu_detalhe_ausente` |
| `sem_rede_social` (`true`) | `#semRedeSocial` | `rede_social_ausente` |
| `outras_seguradoras` (se `seguradoras_site` tiver "Outros") | `#outrasSeguradorasTexto` | `outras_seguradoras_ausente` |

Também passaram a ser exigidos (o site marca como obrigatórios): `seguradoras_site` não vazio
(`seguradoras_site_ausente`), `especialidades` não vazio (`especialidades_ausente`) e telefone
ou WhatsApp no pedido (`telefone_ausente`). PIS/INSS e dependentes são só de CPF e o robô não
os preenche. A prévia ganha `contato_tipo`, `whatsapp`, `outras_seguradoras`, `conheceu`,
`redes_sociais` e `sem_rede_social`; `pix_tipo` passa a ser o valor do select (ex.: `email`).

### Guarda de rede do preparo (R23)

A guarda libera os POSTs de consulta `existe-cnpj`, `cartao-cnpj`, `susep-cnpj` e
a abertura de sessão `login` nos caminhos da API do site. Formulário desconhecido
ou redirecionamento de uma consulta leva à revisão manual com o motivo `tela`
em uma única tentativa. O log identifica o bloqueio sem dados da requisição.
