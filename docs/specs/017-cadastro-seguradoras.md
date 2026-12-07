# Spec 017 — Cadastro de corretoras nas seguradoras

- **Status:** rascunho (PORTÃO 1)
- **Issue:** #109
- **Tamanho (/maestro):** crítica (dados pessoais e bancários, upload de documentos, endpoint público, integração externa, API de IA)
- **Autor / data:** orquestrador (Claude) — 2026-12-07

Spec geral. Cada fase (F1–F7) ganha spec curta própria (`017a`, `017b`…) e PR próprio, depois do ok desta.

## Objetivo

Substituir o Google Forms + planilha de acompanhamento por:
1. um **portal público** (`hero.tschmid.com.br`): landing de conversão (Instagram/Google) + cadastro dinâmico conforme as seguradoras escolhidas;
2. uma **ferramenta interna** no CRM: pedidos recebidos, situação corretora × seguradora com histórico, configuração por seguradora, dashboard;
3. **IA só para documentos**: conferir o que o corretor digitou contra o documento e marcar divergências (sempre com revisão humana);
4. **robô da Excelsior**: preenche o cadastro no site, mostra prévia e só finaliza depois do "Confirmar envio" no CRM.

## O que existe hoje (fase 0)

- **Hospedagem:** CRM roda no notebook (WSL2) → Caddy `127.0.0.1:8080` → `cloudflared` (Cloudflare Tunnel) → Cloudflare. O **Cloudflare Access** na frente só deixa passar e-mails `@tschmid.com.br`. Portal público precisa de hostname **fora do Access**. Com o notebook desligado, tudo que estiver nele sai do ar.
- **Reaproveitável:**
  - `corretores` (carteira), `contatos_corretor`, `corretor_dados_bancarios` + `auditoria_dados_bancarios`;
  - `seguradoras` (catálogo, 13 seguradoras = as do Forms) e `vinculos_seguradora` (`status_vinculo`: cadastrado, em_processo…);
  - `termos_uso`/`aceites_termo` (aceite versionado);
  - auditoria só por função `SECURITY DEFINER` (spec 012);
  - `base_corretores.receita` (BrasilAPI + `cliente_http`), `base_corretores.susep.consultar_susep`, `corretores.cnpj_valido/so_digitos`;
  - padrão de fila + worker systemd da coleta Bradesco (spec 016), que serve para o robô.
- **Frontend:** Vite + React SPA (`frontend/`); componentes `SituacaoChip`, `SeguradoraLogoBox`, `FichaSeguradorasSection`. Não há SSR no repo.
- **Upload:** só o da importação de produção (arquivo processado e descartado). Não há storage de documentos.

### Excelsior: mapa conferido em 07/12/2026 (com o CNPJ de teste autorizado; nada finalizado)

O mapa do prompt confere, com estes ajustes:
- **CNPJ já cadastrado vira modo "atualizar cadastro":** o site chama `api/existe-cnpj` → `api/login`, mostra "Atualize seus dados" e botão "Sair". Finalizar **sobrescreveria o cadastro existente**. O robô precisa parar quando `existe-cnpj` disser que existe (decisão D2).
- Chamadas da etapa 1: `existe-cnpj`, `cartao-cnpj`, `susep-cnpj`, BrasilAPI e ViaCEP.
- `#inscricaoMunicipal` e `#inscricaoEstadual` só aparecem depois do CNPJ (etapa 2).
- `#pis_inss` fica oculto e desabilitado com CNPJ. `#dependente*` também; podem ser ignorados.
- `contatos[1][tipo]`: dois elementos com esse nome e o `select` desabilitado (Comercial/Residencial). Conferir na F4 se já vem "Comercial".
- `seguradoras[]`: checkboxes ocultos dentro de `.seguradora-option`; marcar pelo rótulo. Opções do site: Porto, Tokio Marine, Allianz, HDI, Bradesco, SulAmérica, Mapfre, Liberty, Outros.
- `#assessoriaNome` **não se preencheu** no teste depois de digitar `#assessoriaDocumento`. O robô confere o nome e falha se vier vazio.
- `#aliquotaISS` só aparece com `#simplesNacionalSim`. É campo texto ("Ex: 2 ou 2,34 (máx: 5)").
- `#banco`: autocomplete `.autocomplete-item` no formato "341 — ITAÚ UNIBANCO S.A." mais o oculto `#bancoCodigo`. Basta escolher pelo **código** do banco; não precisa mapear por nome.
- `#pixTipo`: CPF, CNPJ, E-mail, Telefone, Chave Aleatória.
- Especialidades ficam agrupadas atrás de botões de categoria; "Responsabilidades" revela `#esp_res_51`.
- Etapa 3 termina em "Voltar" e "Finalizar".

## Abordagens (decisões de construção)

**A. Onde fica o portal público** (decisão D1)
- **A1 — tudo no notebook** (como pedido: "mesma hospedagem"): novo hostname `hero.tschmid.com.br` no túnel, fora do Access. O Caddy serve a landing estática e encaminha só `/api/publico/*`. Simples, mas a landing cai junto com o notebook e expõe o notebook à internet aberta.
- **A2 — landing estática no Cloudflare Pages + cadastro/API no notebook** *(recomendada)*: a landing fica sempre no ar e rápida (CDN), sem custo, o que importa para Google e Instagram. `/cadastro` e `/api/publico/*` vão pelo túnel. Se o notebook estiver desligado, a página de cadastro mostra "volte em instantes" e nenhum dado se perde (nada é aceito). É mais uma peça na Cloudflare, configurada pelo usuário.
- A3 — tudo num servidor/VPS novo: descartada, porque traz custo, outra máquina para manter e os dados longe do backup atual.

**B. Como a landing sai pronta do servidor (SEO)**
- **B1 — `portal/` com Vite multi-página** *(recomendada)*: a landing é HTML + CSS estáticos escritos à mão (zero JS de framework, Core Web Vitals bons no celular) e o `/cadastro` é React SPA com `noindex`, reaproveitando tipos gerados do OpenAPI. Mesma stack do repo (pnpm, Vite, React).
- B2 — Astro: bom para landing, mas é framework novo só para uma página.
- B3 — SSR no FastAPI: mistura HTML público no backend do CRM; descartada.

**C. Robô:** Playwright Python **em worker separado** (unit systemd + fila no banco, como a coleta Bradesco), com Chromium headless próprio e sem sessão. Nunca roda no processo da API nem no Chrome da coleta.

**D. Uploads:** diretório privado fora do `www` (`$CRM_RAIZ/uploads/<tenant>/<uuid>`, `0700`), nome aleatório, servido só por endpoint interno que gera link temporário (5 min) e audita. Os arquivos entram no backup cifrado (age). A criptografia do disco do notebook (BitLocker) fica como item do usuário.

## Regras de negócio

1. **Pedido** = um envio do portal: uma corretora (CNPJ) mais as seguradoras escolhidas. Cada par pedido × seguradora tem status próprio, com histórico (quem, quando, de → para, observação).
2. **Status:** `pendente` · `documentacao_incompleta` · `em_analise` · `pronto_para_envio` · `enviado` (aguardando seguradora) · `concluido` · `recusado` · `cancelado`. Transições livres para usuário interno, sempre com histórico. `enviado` só pelo robô ou pela ação "marcar envio manual".
3. **Idempotência:** no máximo um par ativo (fora de `recusado`/`cancelado`) por CNPJ × seguradora, garantido no banco (índice único parcial). Um segundo pedido do mesmo CNPJ para a mesma seguradora vira observação no pedido ativo, não um novo par.
4. **Formulário dinâmico:**
   - O corretor marca primeiro as seguradoras.
   - O portal pede a **união** dos campos e documentos exigidos por elas, conforme a matriz configurável (`seguradora_requisitos`).
   - Cada pedido recebe um link secreto "completar cadastro", guardado só como hash, que vale 30 dias. Ele serve para adicionar seguradoras ou documentos depois.
5. **CNPJ primeiro:** valida o dígito e autopreenche pelo backend a razão social, o endereço (Receita/BrasilAPI) e a SUSEP (`consultar_susep`). O corretor pode corrigir o endereço; ViaCEP no CEP.
6. **Simples/ISS:** Simples sim/não; alíquota de ISS numérica de 0,01 a 5. Aviso não bloqueante abaixo de 2. Texto de ajuda: "Deve ser informado se houver incidência de ISS. Valor entre 0,01 e 5." Ver a decisão D7.
7. **Pagamento:** exigir conta (banco, agência, conta, dígito) **ou** PIX (tipo + chave).
8. **Valores fixos por seguradora** (assessoria 44.922.658/0001-26, "Bradesco" em "com quais trabalha", "Google" em "como conheceu", especialidade 51, contato tipo Comercial…) ficam em `seguradora_config`, editável na tela e auditado; nunca no código.
9. **IA (F3)** só em documentos:
   - Extrai dados bancários, WhatsApp, Inscrição Municipal, sócios/responsável técnico e validade. A Inscrição Municipal precisa ser válida ou emitida há menos de 180 dias.
   - Cada campo vem com valor, confiança e trecho de origem.
   - Compara com o que o corretor digitou e marca as divergências.
   - Nunca preenche nada sem revisão humana.
   - Não usa IA para CNPJ, razão social, endereço nem SUSEP.
   - Registra tokens e custo por pedido. Há um teto mensal configurável; estourado, o pedido vai para revisão manual.
10. **Robô Excelsior (F4):**
    1. "Disparar cadastro" (interno) põe o par na fila.
    2. O worker preenche as 3 etapas e para antes de "Finalizar".
    3. O worker guarda os prints (etapas e formulário pronto) e grava `preparado`.
    4. O CRM mostra a prévia.
    5. "Confirmar envio" (interno, outro clique) põe na fila a finalização.
    6. O worker refaz o preenchimento, finaliza, guarda o print final/protocolo e muda o status para `enviado`.

    Travas:
    - Se `existe-cnpj` disser que o CNPJ já existe, o robô para sem preencher (D2).
    - Uma trava no banco por par impede dois envios.
    - **Em dev/teste, o passo de finalizar não existe:** a flag `CRM_ROBO_FINALIZAR` vem desligada por padrão e o teste roda contra uma página falsa local.
11. **Canário:** teste agendado (dias úteis, 1×) que abre a Excelsior e confere se todos os seletores do mapa existem, sem digitar CNPJ nem enviar nada. Se falhar, o disparo fica desativado, os pares na fila voltam para "manual" e a tela mostra um alerta (e abre issue, como a coleta).
12. **Sem notificação automática ao corretor.** O histórico tem "corretor avisado em" (data + observação).
13. **Retenção (LGPD):** documentos e prints são excluídos 12 meses após o par chegar a `concluido`/`recusado`/`cancelado` (job diário). Os dados cadastrais ficam enquanto houver vínculo.
14. **Concluído → carteira (D3):** proposta: ao concluir, criar a corretora na carteira se o CNPJ ainda não existir e marcar `vinculos_seguradora` como `cadastrado` (fonte `manual`, por quem concluiu).

## Modelo de dados (resumo; detalhe em cada fase)

Todas as tabelas têm `tenant_id`, RLS e teste de isolamento. A auditoria é gravada por função `SECURITY DEFINER`.

| Tabela | Conteúdo | Fase |
|---|---|---|
| `pedidos_cadastro` | CNPJ, razão social, SUSEP, endereço em campos, contato (nome, e-mail, telefone, WhatsApp), multicálculo, foco[], produção aproximada, Simples, ISS, IM, origem (portal/importado), `corretor_id` (opcional), responsável, aceite (`aceites_termo`), hash do link "completar" | F1 |
| `pedido_dados_bancarios` | banco (código), agência, conta, dígito, PIX tipo/chave; acesso auditado como `corretor_dados_bancarios` | F1 |
| `pedido_seguradoras` | pedido × seguradora, status, responsável, protocolo, `corretor_avisado_em`; índice único parcial CNPJ × seguradora | F1 |
| `pedido_historico` | append-only: de → para, quem, quando, observação | F1 |
| `pedido_documentos` | tipo, chave no storage, MIME real, tamanho, sha256, `excluir_em` | F1 (tabela) / F2b (upload) |
| `seguradora_config` | por seguradora: valores fixos (jsonb), matriz de requisitos (campos/documentos obrigatórios), disparo automático ligado/desligado | F1 |
| `extracoes_documento` | modelo, campos [{campo, valor, confiança, trecho}], divergências, tokens, custo, revisado por/em | F3 |
| `robo_execucoes` | par, etapa (preparar/finalizar), situação, prints, erro, trava | F4 |
| `eventos_portal` | abriu_landing / começou_cadastro / enviou_cadastro, `utm_source`, dia; sem IP nem dado pessoal | F2a |

**Papel de banco novo `crm_publico`:** sem SELECT/UPDATE/DELETE em nada. Só `EXECUTE` em funções `SECURITY DEFINER`:
- `publico_criar_pedido(jsonb)`;
- `publico_completar_pedido(token, jsonb)`;
- `publico_registrar_documento(...)`;
- `publico_evento(...)`.

O tenant do portal vem da configuração.

## Contrato da API (esboço)

- **Público** (`/api/publico/*`, router isolado, conexão `crm_publico`, CORS só da origem do portal, Turnstile validado no backend, limite por IP):
  - `GET  /api/publico/seguradoras`: lista + requisitos (sem valores fixos).
  - `GET  /api/publico/cnpj/{cnpj}`: autopreenchimento (Receita + SUSEP), com cache e limite.
  - `POST /api/publico/pedidos`: cria o pedido e devolve o protocolo (o link "completar" segue só por e-mail? ver D8).
  - `POST /api/publico/pedidos/{token}/documentos`: upload (PDF/JPG/PNG, tipo real por assinatura, ≤ 10 MB).
  - `POST /api/publico/eventos`.
- **Interno** (`/api/cadastros/*`, sessão + papel):
  - lista com filtros (status, seguradora, período, responsável);
  - detalhe, mudança de status, link temporário de documento;
  - configuração por seguradora;
  - disparar, prévia, confirmar envio;
  - revisão da IA;
  - dashboard.

## Telas

- **Interno (F1, F5):**
  - **Pedidos recebidos:** lista + filtros. O detalhe mostra dados, documentos, IA com divergências, histórico e "corretor avisado em".
  - **Situação:** matriz corretora × seguradora com `SituacaoChip`, ação "Disparar cadastro" (Excelsior na F4; demais "manual").
  - **Configuração por seguradora.**
  - **Dashboard:** contagem por status/seguradora, tempo médio por etapa, parados há mais de N dias, pendências de documento.
- **Portal (F2a/F2b):**
  - Landing `hero.tschmid.com.br`:
    - SEO local: `title`/`description` "assessoria de seguros em Vitória/ES", um H1, Open Graph, schema.org `InsuranceAgency`, `sitemap.xml`, `robots.txt`, canônica.
    - Conteúdo real ou `[PREENCHER]`.
  - Cadastro `hero.tschmid.com.br/cadastro` (`noindex`): CNPJ → seguradoras → campos/documentos da união → aceite LGPD → enviar.

## Permissões (proposta, D4)

| Ação | gestor | administrativo | comercial |
|---|---|---|---|
| Ver pedidos e situação | sim | sim | sim, sem documentos nem dados bancários |
| Ver documentos e dados bancários (auditado) | sim | sim | não |
| Mudar status / registrar "corretor avisado" | sim | sim | não |
| Revisar resultado da IA | sim | sim | não |
| Disparar robô (preparar) | sim | sim | não |
| Confirmar envio (finalizar) | sim | não | não |
| Editar configuração por seguradora | sim | não | não |

## Dados pessoais envolvidos

- CPF/RG e dados dos sócios e do responsável técnico (nos documentos).
- Dados bancários e chave PIX.
- E-mail, telefone e WhatsApp.
- Endereço e Inscrição Municipal.

Tratamento:
- Mascarados em log (telefone, e-mail, CPF/CNPJ e conta).
- Documentos nunca vão para log nem para prompt de agente.
- O envio à Anthropic é só pela API, com o aceite do item "tratamento por IA".
- Fixtures só com dados fictícios. O CNPJ de teste da Excelsior não entra em fixture, teste, commit nem log.

Consentimento: o termo atual do Forms ganha três itens:
- tratamento dos documentos por IA (Anthropic);
- envio dos dados às seguradoras escolhidas;
- exclusão dos documentos 12 meses após a conclusão.

O mesmo aceite cobre a "Ciência" que o robô marca.

## Casos de borda

- CNPJ inválido ou baixado na Receita: bloqueia o envio. SUSEP não encontrada: aceita, com o alerta "Sem SUSEP" (como na carteira).
- BrasilAPI/SUSEP fora do ar: o corretor preenche à mão; o pedido marca "autopreenchimento falhou".
- Arquivo com extensão de PDF e conteúdo de outro tipo: recusado. Mais de 10 MB: recusado.
- Corretor reenvia o formulário: o CNPJ já tem pedido ativo, então os dados entram no pedido existente como nova versão, com aviso interno.
- Portal acessado com o notebook desligado (A2): a página de cadastro avisa que está fora do ar e não perde nada.
- Excelsior muda a tela: o canário desliga o disparo. Se o robô falhar no meio, o par volta para `pronto_para_envio` com o erro.
- Teto de IA estourado: segue sem IA e marca "revisão manual".

## Critérios de aceite (gerais; cada fase detalha)

- **Dado** um pedido para Excelsior e Bradesco **quando** o corretor envia **então** existem 2 pares `pendente` com histórico, e nenhum dado pessoal aparece no log.
- **Dado** um par ativo CNPJ × Excelsior **quando** chega outro pedido do mesmo CNPJ para a Excelsior **então** não nasce um segundo par.
- **Dado** o papel `crm_publico` **quando** tenta SELECT em qualquer tabela **então** recebe erro de permissão. Teste de RLS para cada tabela.
- **Dado** um upload `.pdf` com conteúdo PNG renomeado para executável **quando** enviado **então** recebe 422.
- **Dado** `CRM_ROBO_FINALIZAR` desligado **quando** o robô roda **então** nunca clica em "Finalizar" (teste contra página falsa).
- **Dado** um CNPJ que a Excelsior diz já existir **quando** o robô prepara **então** para sem preencher e marca "já cadastrado na Excelsior".
- **Dado** o canário falhando **quando** alguém tenta disparar **então** o botão fica desativado com alerta.

## Plano de fases

| Fase | Entrega | Responsável | Depende de | Pronto quando |
|---|---|---|---|---|
| F1a | Migração 0017: tabelas, `crm_publico`, RLS, funções de auditoria | claude (executor) | — | migração up/down, testes de RLS e de `crm_publico` |
| F1b | Rotas internas (pedidos, status, histórico, config) + OpenAPI | codex | F1a | testes de aceite da F1 verdes |
| F1c | Telas internas: pedidos, detalhe, situação, configuração | claude (executor) | F1b | typecheck, vitest, revisão de UI (agy só leitura) |
| F2a | Landing estática (`portal/`), SEO, eventos | claude (executor) | D1, conteúdo | Lighthouse mobile ≥ 90, HTML válido, CWV ok |
| F2b | Router público + cadastro dinâmico + uploads + Turnstile + limite | claude (executor) | F1a, F2a | testes de segurança (CORS, captcha, MIME, limite) |
| F3 | Extração de documentos (API Claude) + tela de revisão + custo | claude (executor) | F2b | testes com documentos fictícios e cliente da API simulado |
| F4 | Robô Excelsior (worker, prévia, confirmar) + canário | claude (executor); canário: codex | F1b, F2b | teste contra página falsa; canário real só lendo seletores |
| F5 | Dashboard | claude (executor) | F1 | números conferidos com consulta SQL |
| F6 | Importador do histórico (Forms + planilha) | codex | F1a | testes com planilha fictícia; o usuário roda com dados reais |
| F7 | Próximas seguradoras, uma por PR | codex/claude | F4 | idem F4 |

- **Revisão:** codex em toda PR. Quando houver tela, também o agy/agy2, só leitura.
- **Merge:** fases críticas (F1a, F2b, F3, F4) seguem a regra do repositório.
- **Ordem sugerida:** F1 → F2a e F2b em paralelo → F3 → F4 → F5 → F6.

## Skills

| Skill | Situação | Fonte |
|---|---|---|
| brainstorming, writing-plans, test-driven-development, systematic-debugging, verification-before-completion | já tinha | superpowers (plugin oficial) |
| grilling, domain-modeling | já tinha | ~/.claude/skills, mattpocock-skills |
| claude-api | já tinha | embutida |
| claude-in-chrome | já tinha (ferramentas indisponíveis nesta sessão: a fase 0 usou Playwright no Chrome da coleta) | anthropic-skills |
| design-taste-frontend, copywriting, cro, seo-audit, core-web-vitals, accessibility, kpi-dashboard-design, dataviz, web-design-guidelines, browser-qa | já tinha | ~/.claude/skills (o executor claude usa o mesmo `~/.claude`) |
| obsidian-decide/log | já tinha | plugin obsidian-second-brain |
| unslop-anything | **instalada** no projeto (`.claude/skills/unslop-anything`, v3.5.0, sem hook; código lido, sem rede nem `child_process`) | npm `unslop-anything` ← erkamyaman/unslop-anything |
| impeccable | **faltando**: fonte `pbakaus/impeccable`, fora da lista autorizada (D6) | GitHub |

## Decisões para o PORTÃO 1

- **D1. Hospedagem do portal:** A2 (landing no Cloudflare Pages + cadastro/API no notebook) ou A1 (tudo no notebook)? *Recomendo A2.*
- **D2. CNPJ já cadastrado na Excelsior:** o robô para e marca "já cadastrado — conferir" (nunca atualiza)? *Recomendo sim.*
- **D3. Concluído → carteira:** criar a corretora na carteira e marcar o vínculo como `cadastrado`? *Recomendo sim.*
- **D4. Permissões:** a tabela acima. Confirmar envio só gestor?
- **D5. Google Analytics/Meta Pixel:** *Recomendo não por agora* (só os eventos próprios, sem cookie e sem banner). Se sim, banner LGPD e o Pixel só depois do aceite.
- **D6. Instalar `impeccable`** (`pbakaus/impeccable`)? Sem ela, as telas internas usam `frontend-design` + `unslop-anything`.
- **D7. ISS com Simples = não:** a Excelsior só pede ISS com Simples = sim. Pedir ISS só quando Simples = sim?
- **D8. Link "completar cadastro":** sem notificação automática, a equipe envia o link por fora (WhatsApp/e-mail)? E mostrar o link na tela de "enviado" para o corretor guardar? *Recomendo as duas coisas.*

### Fora do código (com você)

- Perfil da Empresa no Google apontando para `hero.tschmid.com.br` e Search Console verificado: é o que mais pesa para "assessoria de seguros Vitória".
- DNS `hero` + hostname no túnel **sem** Access; Cloudflare Pages (se A2); chave do Turnstile.
- `ANTHROPIC_API_KEY` em `~/.config/secrets/crm-producao.env`.
- BitLocker ligado no Windows (documentos ficam no disco do notebook).
- **[PREENCHER] da landing:** números (corretoras atendidas, tempo de mercado), seguradoras parceiras e logos autorizados, depoimentos, endereço em Vitória, telefone/WhatsApp, @ do Instagram, texto atual do termo LGPD do Forms.

## Fora do escopo

- Notificar o corretor automaticamente.
- Ler as respostas reais do Forms ou da planilha. A F6 só escreve o importador; quem roda com os dados reais é o usuário.
- Robô para outras seguradoras antes da F7.
- Chamar `api/submit` da Excelsior direto.
