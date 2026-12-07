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

**A. Onde fica o portal público** (decisão D1). Em qualquer opção, o ingresso público é **separado do CRM**:
- bloco próprio no Caddy só para `hero.tschmid.com.br`;
- encaminha só `/api/publico/*` e os arquivos do portal, e nega o resto (404);
- o host público nunca alcança `/api/*` interno, a SPA do CRM nem o OpenAPI;
- o `X-Robots-Tag: noindex` atual fica só no host do CRM.

Há teste de ingresso para isso. Hoje o Caddy atende qualquer host e encaminha todo `/api/*`; isso muda na F2b1.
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

1. **Pedido** = um envio do portal: uma corretora (CNPJ) mais as seguradoras escolhidas. Cada par pedido × seguradora tem status próprio, com histórico append-only (quem, quando, de → para, observação).
2. **Máquina de estados** (o servidor valida; cada ação tem pré-condição):

   | De | Para |
   |---|---|
   | `pendente` | `documentacao_incompleta`, `em_analise`, `cancelado` |
   | `documentacao_incompleta` | `em_analise`, `cancelado` |
   | `em_analise` | `documentacao_incompleta`, `pronto_para_envio`, `recusado`, `cancelado` |
   | `pronto_para_envio` | `em_analise`; `enviado` (só pelo robô ou pela ação "marquei envio manual"); `cancelado` |
   | `enviado` | `concluido`, `recusado`; `envio_indeterminado` (só pelo robô) |
   | `envio_indeterminado` | `enviado` ou `pronto_para_envio`, só por reconciliação humana com registro do que foi visto na seguradora |

   `concluido`, `recusado` e `cancelado` são finais. Reabrir cria um par novo.
3. **Idempotência:** no máximo um par ativo por **(tenant, CNPJ canônico, seguradora)**. O índice único parcial fica na própria tabela do par, que guarda o CNPJ, e a FK para o pedido é composta com o tenant. A criação é uma transação só; se houver concorrência, vence o primeiro.
4. **Reenvio anônimo nunca altera nada existente.**
   - Um novo envio do portal para um CNPJ que já tem par ativo **não muda** dados, documentos nem dados bancários do pedido anterior.
   - Ele vira um pedido novo marcado "duplicado — revisar", visível só internamente, e só cria pares para seguradoras sem par ativo.
   - A resposta pública é **sempre a mesma** ("recebemos seu pedido"), sem revelar se o CNPJ já existia.
   - Alterar um pedido existente exige o link "completar cadastro" ou uma ação interna.
5. **Link "completar cadastro":**
   - É um token aleatório de alta entropia (≥ 128 bits), guardado só como hash e enviado em cabeçalho, nunca no caminho nem na query.
   - O link abre a página, que lê o token do fragmento (`#`), que não vai ao servidor nem ao log.
   - Vale 30 dias, pode ser revogado e reemitido internamente, e é de uso limitado: só adiciona seguradoras e documentos.
   - Nunca devolve os dados já enviados.
   - Vem com `Cache-Control: no-store` e `Referrer-Policy: no-referrer`.
6. **Formulário dinâmico:**
   - O corretor marca primeiro as seguradoras.
   - O portal pede a **união** dos campos e documentos exigidos pela matriz `seguradora_config`.
   - Cada pedido guarda a **versão** da matriz que valia no envio.
   - Requisitos em conflito: vale o mais exigente.
   - A correspondência entre o catálogo `seguradoras` e as opções do Forms é aprovada pelo usuário na F1 e fica habilitada por tenant.
7. **CNPJ primeiro:**
   - Valida o dígito e autopreenche pelo backend a razão social e o endereço, a partir do adaptador da **rota** Receita (o `receita.py` atual não devolve endereço completo: a F2b1 define a projeção mínima), e a SUSEP (`consultar_susep`).
   - Cache com TTL e cota, orçamento total de latência de 5 s. Se passar disso, o corretor preenche à mão.
   - "SUSEP ausente" e "consulta falhou" são casos distintos.
   - ViaCEP no CEP.
8. **Simples/ISS:** Simples sim/não. Alíquota de ISS numérica de 0,01 a 5, com aviso não bloqueante abaixo de 2 e o texto de ajuda: "Deve ser informado se houver incidência de ISS. Valor entre 0,01 e 5." Ver a decisão D7.
9. **Pagamento:** conta (banco, agência, conta, dígito) **ou** PIX (tipo + chave).
10. **Valores fixos por seguradora** ficam em `seguradora_config`, editável na tela (só gestor), versionado e auditado. Nunca no código. Exemplos: assessoria 44.922.658/0001-26, "Bradesco" em "com quais trabalha", "Google", especialidade 51, contato Comercial.
11. **IA (F3)** só em documentos:
    - **O que extrai:** dados bancários, WhatsApp, IM (válida ou emitida há < 180 dias), sócios/responsável técnico e validade dos documentos.
    - **Cada campo:** valor, confiança e trecho de origem.
    - **Uso:** compara com o que o corretor digitou e marca divergências. Nunca preenche sem revisão humana.
    - **Fora da IA:** CNPJ, razão social, endereço e SUSEP.
    - **Isolamento:** o documento é entrada não confiável. A chamada ao modelo não tem ferramentas, a saída passa por validação de esquema e texto do documento nunca vira instrução.
    - **Custo:** o orçamento é **reservado atomicamente** antes de cada chamada, inclusive reprocessamentos. Se o teto mensal estourar, o pedido vai para revisão manual.
    - **Condição:** a F3 só começa depois de D10 (base legal, transferência internacional e retenção no fornecedor).
12. **Robô Excelsior (F4):**
    1. "Disparar" (interno) põe o par na fila do worker (unit systemd com lease, como a 016).
    2. O worker preenche as 3 etapas e **para antes de "Finalizar"**.
    3. Ele grava a **prévia estruturada**: os campos exatamente como serão enviados, mascarados na tela conforme o papel. Também grava o hash imutável do conjunto (dados + documentos + versão da config + aceite).
    4. "Confirmar envio" (gestor) vincula a aprovação a esse hash. A prévia expira em 24 h e qualquer mudança nos dados a invalida.
    5. O worker refaz o preenchimento, recalcula o hash e só finaliza se ele for igual ao aprovado.
    6. **Antes de clicar**, o worker confere de novo que está no modo "cadastro novo". Isso inclui `existe-cnpj` = não, a ausência de "Atualize seus dados" e a ausência de "Sair". Qualquer dúvida para, com revisão manual.
    7. O worker **grava a intenção de clicar** antes do clique. Depois do clique: com o protocolo lido, muda o status para `enviado` e guarda a evidência final. Com timeout ou queda, muda para `envio_indeterminado` e só a reconciliação humana decide; o robô **nunca reenvia sozinho**.
    8. **CNPJ já cadastrado na Excelsior (D2):** para sem preencher e marca "já cadastrado — conferir".

    Executor de envio isolado:
    - Em dev/teste, o robô **só fala com a página falsa local**, porque a URL real é recusada fora de `APP_ENV=production`.
    - Em produção, o envio real só liga depois que o gestor ativa na configuração da seguradora, e o primeiro envio é supervisionado.
    - Desligar é imediato.
13. **Canário:**
    - Agendado para dias úteis, 1× por dia.
    - Abre a Excelsior e confere os seletores da **etapa 1**, que é o que dá para ver sem CNPJ. As etapas 2 e 3 são testadas com fixture salva da página.
    - Se falhar, o servidor **e** o worker recusam disparos, inclusive os que já estão na fila. Esses pares voltam para "manual" com alerta na tela e abre-se uma issue, como na coleta.
14. **Aceite (portal anônimo):**
    - `aceites_termo` exige usuário logado, então o portal usa evidência própria e versionada no pedido: versão do termo, itens marcados, data e hash do texto.
    - **Itens do aceite:**
      - termo atual do Forms;
      - tratamento por IA (Anthropic);
      - envio dos dados às seguradoras escolhidas;
      - exclusão dos documentos em 12 meses;
      - **Ciência específica de cada seguradora** escolhida (o texto "Termos e Condições" de cada uma). É o que autoriza o robô a marcar `#termos`.
    - Histórico importado (F6) não tem aceite. Os pares importados ficam bloqueados para o robô até um novo aceite pelo link "completar".
15. **Sem notificação automática ao corretor.** O histórico tem "corretor avisado em" (data + observação).
16. **Retenção (LGPD):**
    - **Documentos, prévias e evidências do robô:** excluídos 12 meses depois do **último** par do pedido chegar a estado final.
    - **Pedido abandonado** (nenhum par sai de `pendente`/`documentacao_incompleta`): documentos excluídos depois de D9 meses sem mudança.
    - A exclusão alcança derivados (extrações e prévias) e é refeita depois de restaurar backup.
    - Os uploads entram num **backup cifrado próprio**. Hoje o `backup.sh` só cifra o dump do banco. Há teste de restauração dos arquivos **antes** do portal real.
17. **Concluído → carteira (D3):** numa transação só, cria a corretora na carteira se o CNPJ não existir e marca `vinculos_seguradora` como `cadastrado` (fonte `manual`, por quem concluiu). Se a corretora ou o vínculo já existir, não pisa na procedência da spec 011: grava o conferido e deixa a divergência para a fila de revisão.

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

**Papel de banco novo `crm_publico`:**
- É login próprio sem nenhuma membership. `EXECUTE` é revogado de `PUBLIC` nas funções novas e conferido contra o ACL efetivo da 0009.
- Só pode executar as funções do portal, todas `SECURITY DEFINER` com dono dedicado sem `BYPASSRLS` e `search_path` fixo, validando cada campo:
  - `publico_requisitos()`: leitura mínima dos requisitos;
  - `publico_criar_pedido(jsonb)`;
  - `publico_completar_pedido(hash_token, jsonb)`;
  - `publico_registrar_documento(...)`;
  - `publico_evento(...)`.
- O tenant do portal vem de uma linha de configuração **no banco** associada a essa credencial; nunca é parâmetro do chamador.
- Todas as tabelas usam `FORCE ROW LEVEL SECURITY` e FKs compostas por tenant.
- Testes rodam sob os papéis efetivos: público, app, worker e pool reutilizado.

## Contrato da API (esboço)

- **Público** (`/api/publico/*`, router isolado, conexão `crm_publico`):
  - **CORS:** origem exata do portal, sem credenciais.
  - **IP do limite:** só o `Cf-Connecting-IP` recebido pela cadeia Tunnel → Caddy → API. O Caddy sobrescreve os cabeçalhos encaminhados e há teste com IP adulterado.
  - **Limites:** por IP e global, por operação.
  - **Turnstile:** validado no servidor (hostname, action e uso único), **antes** de qualquer operação cara. Se a validação falhar, a requisição é negada. Cobre criação, complemento, upload e consulta de CNPJ; eventos ficam só com limite.
  - **Respostas:** uniformes, e `422` nunca ecoa valores enviados.
  - **Rotas:**
    - `GET  /api/publico/requisitos`: seguradoras + requisitos (sem valores fixos).
    - `POST /api/publico/cnpj`: autopreenchimento (Receita + SUSEP), com cache, cota e orçamento de latência.
    - `POST /api/publico/pedidos`: cria o pedido e devolve um protocolo curto + o link "completar" uma única vez na resposta.
    - `POST /api/publico/complemento` (token em cabeçalho): adiciona seguradoras ou documentos.
    - `POST /api/publico/documentos` (escopo do pedido/tipo autorizado):
      - corpo limitado em streaming, ≤ 10 MB;
      - cota por pedido e global, com checagem de disco;
      - PDF/JPG/PNG pelo conteúdo real, em quarentena até validar;
      - banco e disco reconciliados.
    - `POST /api/publico/eventos`.
- **Interno** (`/api/cadastros/*`, sessão + papel; autorização e auditoria **por recurso**: documento, dados bancários, extração e prévia). O documento sai como anexo (`Content-Disposition: attachment`) por link de uso único preso à sessão (5 min):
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
| Ver pedidos e situação | sim | sim | sim, sem documentos, dados bancários, extrações nem prévias |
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

- CNPJ inválido ou baixado na Receita: bloqueia o envio. SUSEP ausente: aceita, com alerta "Sem SUSEP". Consulta falhou: preenchimento manual, marcado "autopreenchimento falhou".
- Upload com extensão de PDF e conteúdo de outro tipo, mais de 10 MB, cota estourada ou disco cheio: recusado sem gravar nada.
- Reenvio do mesmo CNPJ: regra 4 (pedido novo "duplicado — revisar"; nada antigo muda; resposta igual).
- Portal com o notebook desligado (A2): a página de cadastro avisa que está fora do ar; nada é aceito pela metade.
- Excelsior muda a tela: o canário bloqueia no servidor e no worker. Falha antes do clique: volta para `pronto_para_envio`. Falha depois do clique: `envio_indeterminado` (regra 12.7).
- Teto de IA estourado: segue sem IA, marcado "revisão manual".

## Critérios de aceite (gerais; cada fase detalha)

- **Dado** um pedido para Excelsior e Bradesco **quando** o corretor envia **então** existem 2 pares `pendente` com histórico, e nenhum dado pessoal aparece no log.
- **Dado** um par ativo CNPJ × Excelsior **quando** chega outro pedido do mesmo CNPJ para a Excelsior **então** não nasce um segundo par.
- **Dado** o papel `crm_publico` **quando** tenta SELECT em qualquer tabela **então** recebe erro de permissão. Teste de RLS para cada tabela.
- **Dado** um upload `.pdf` com conteúdo PNG renomeado para executável **quando** enviado **então** recebe 422.
- **Dado** `APP_ENV` diferente de production **quando** o robô tenta abrir a URL real da Excelsior **então** é recusado (só a página falsa).
- **Dado** uma prévia aprovada **quando** os dados mudam antes da finalização **então** a aprovação é invalidada.
- **Dado** um timeout logo depois do clique em Finalizar **quando** o worker volta **então** o par fica `envio_indeterminado` e nada é reenviado.
- **Dado** um reenvio anônimo de CNPJ com par ativo **quando** chega **então** nada do pedido antigo muda e a resposta é idêntica à de um CNPJ novo.
- **Dado** o host `hero` **quando** alguém pede `/api/auth/*`, `/api/openapi.json` ou `/` do CRM **então** recebe 404.
- **Dado** um token "completar" **quando** a requisição é registrada no log do Caddy **então** o token não aparece.
- **Dado** um CNPJ que a Excelsior diz já existir **quando** o robô prepara **então** para sem preencher e marca "já cadastrado na Excelsior".
- **Dado** o canário falhando **quando** alguém tenta disparar **então** o botão fica desativado com alerta.

## Plano de fases

| Fase | Entrega | Responsável | Depende de | Pronto quando |
|---|---|---|---|---|
| F1a | Migração 0017: tabelas, máquina de estados, `crm_publico` (ACL), RLS/FORCE, FKs compostas, auditoria, evidência de aceite | claude (executor) | D2–D4, D9 | migração up/down; testes de RLS e de ACL sob os papéis efetivos |
| F1b | Rotas internas (pedidos, status, histórico, config versionada, link temporário) + OpenAPI | codex | F1a | testes de aceite da F1, autorização por recurso |
| F1c | Telas internas: pedidos, detalhe, situação, configuração | claude (executor) | F1b | typecheck, vitest, revisão de UI (agy só leitura) |
| F2b1 | Ingresso público: Caddy/túnel por host, router público, CORS, IP confiável, Turnstile, limites, `cnpj`, `requisitos`, `eventos` | claude (executor) | F1a, D1 | testes de ingresso (host público não alcança o CRM), IP adulterado, captcha |
| F2a | Landing estática (`portal/`), SEO, eventos | claude (executor) | F2b1 (eventos), conteúdo | Lighthouse mobile ≥ 90, HTML válido, CWV ok |
| F2b2 | Cadastro dinâmico + pedido + aceite + link "completar" | claude (executor) | F2b1 | regras 3–6 e 14 com testes |
| F2b3 | Upload: streaming, quarentena, cotas, storage, backup cifrado dos arquivos + teste de restauração | claude (executor); backup: codex | F2b2 | testes de MIME/limite/cota; restauração ok **antes** de abrir o portal real |
| F3 | Extração de documentos (API Claude) + revisão + orçamento atômico | claude (executor) | F2b3, **D10** | testes com documentos fictícios e cliente da API simulado; injeção no documento não muda a saída |
| F4a | Robô: worker com lease, preparar, prévia estruturada com hash, página falsa | claude (executor) | F1b, F2b2 | testes contra a página falsa; URL real recusada fora de produção |
| F4b | Confirmar/finalizar com recheque, intenção gravada, `envio_indeterminado`, ativação por seguradora + canário | claude (executor); canário: codex | F4a | testes de concorrência e de falha entre o clique e a gravação; primeiro envio real supervisionado |
| F5 | Dashboard | claude (executor) | F1, F4 | números conferidos com consulta SQL |
| F6 | Importador do histórico (Forms + planilha), sem aceite, bloqueado para o robô | codex | F1a, política de dedupe da regra 4 | testes com planilha fictícia; o usuário roda com dados reais |
| F7 | Próximas seguradoras, uma por PR | codex/claude | F4b estável (30 dias sem incidente) | idem F4 |

- **Revisão:** codex em toda PR; nas fases com tela, também agy/agy2 só leitura.
- **Merge:** F1a, F2b*, F3 e F4* são críticas e seguem a regra do repositório.
- **Ordem:** F1a → F1b → F1c ‖ F2b1 → F2a ‖ F2b2 → F2b3 → F3 → F4a → F4b → F5 → F6 → F7.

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
- **D9. Pedido abandonado:** excluir os documentos depois de quantos meses sem andamento? *Recomendo 6.*
- **D10. Antes da F3 (IA):** base legal para os documentos de sócios e do responsável técnico (dados de terceiros), transferência internacional para a Anthropic e retenção no fornecedor. Precisa do seu ok (e do jurídico, se houver). Sem ele, a F3 não começa e a revisão segue manual.
- **D8. Link "completar cadastro":** sem notificação automática, a equipe envia o link por fora (WhatsApp/e-mail)? E mostrar o link na tela de "enviado" para o corretor guardar? *Recomendo as duas coisas.*

### Fora do código (com você)

- Perfil da Empresa no Google apontando para `hero.tschmid.com.br` e Search Console verificado: é o que mais pesa para "assessoria de seguros Vitória".
- DNS `hero` + hostname no túnel **sem** Access; Cloudflare Pages (se A2); chave do Turnstile.
- `ANTHROPIC_API_KEY` em `~/.config/secrets/crm-producao.env`.
- BitLocker ligado no Windows (documentos ficam no disco do notebook).
- **[PREENCHER] da landing:** números (corretoras atendidas, tempo de mercado), seguradoras parceiras e logos autorizados, depoimentos, endereço em Vitória, telefone/WhatsApp, @ do Instagram, texto atual do termo LGPD do Forms.

## Revisão adversarial (codex, rodada 1) — triagem

25 apontamentos (18 ALTO, 7 MÉDIO) e 1 BAIXO informativo (escopo da revisão, sem mudança). Todos foram **aplicados** nesta versão: entraram nas regras 2–7, 11–17, no papel `crm_publico`, no contrato público, nas permissões, nos casos de borda, nos critérios de aceite e no plano. Os que dependem do usuário viraram D9 e D10. Nenhum foi rejeitado.

## Fora do escopo

- Notificar o corretor automaticamente.
- Ler as respostas reais do Forms ou da planilha. A F6 só escreve o importador; quem roda com os dados reais é o usuário.
- Robô para outras seguradoras antes da F7.
- Chamar `api/submit` da Excelsior direto.
