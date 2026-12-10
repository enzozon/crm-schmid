# Spec 020 — Funil do cadastro com dados parciais

- **Status:** rascunho (vai ao PORTÃO 1 com o texto do aviso LGPD e as D-20-x)
- **Issue:** #<a abrir>
- **Tamanho (/maestro):** crítica (endpoint público, dados pessoais, permissões/RLS, migração)
- **Autor / data:** executor (Claude) — 2026-12-09
- **Depende de:** 017e (ingresso público, `eventos_portal`), 017f (pedido e link "completar"),
  017g (expurgo), 017k (dashboard e aba Acompanhamento), 005 (papéis), 014 (hosts e Caddy)
- **Origem:** pacote decidido pelo Enzo, seção B (`.orq/anexos/pacote-funil-robos-metas.md`).
  As decisões do pacote não são reabertas aqui; a spec só as detalha.

## Objetivo
Saber em que etapa as corretoras abandonam o cadastro do portal (`hero.tschmid.com.br/cadastro`)
e não perder o contato de quem parou no meio. A equipe (gestor e administrativo) liga depois, a
partir de uma lista de leads na aba nova **Funil** de Cadastros.

## Vocabulário (domain-modeling)
- **Funil:** as contagens agregadas por dia × etapa. É anônimo e fica para sempre.
- **Etapa:** uma das 5 etapas fixas do assistente do portal (numeração da seção "Etapas").
- **Rascunho:** os dados parciais de **uma** sessão do formulário, gravados depois do aviso LGPD
  e só até a etapa 4. Tem um dono só: quem tem o token daquela sessão.
- **Lead:** a visão da equipe sobre um rascunho: status de contato, responsável, observação e
  histórico. Um lead nasce com o rascunho e morre com ele (90 dias sem retomada).
- **Retomada:** qualquer gravação feita pelo corretor no rascunho (pela sessão ou pelo link
  "continuar"). Ação da equipe **não** é retomada e não renova o prazo de 90 dias.
- **Convertido:** o rascunho virou pedido (`POST /publico/pedidos`). Não é um status de contato;
  é um fato registrado no lead (`pedido_id`).

## O que já existe e o que se reaproveita
| Peça | Onde | Uso aqui |
|---|---|---|
| Origin, CORS, IP confiável, limites em memória, Turnstile | `backend/app/publico/seguranca.py` | Mesmo padrão nas rotas novas (pacote: "mesmo padrão da 017e") |
| Papel `crm_publico` só com funções `publico_*` `SECURITY DEFINER` | 0017, 0019, 0021 | Funções novas `publico_rascunho_*` e `publico_funil_evento`, com o inventário de ACL refeito |
| Token de 256 bits, banco guarda só SHA-256, no fragmento e no corpo do POST | 017f regra 5 | Mesmo padrão para o token do rascunho e o link "continuar" |
| `eventos_portal` (abriu/começou/enviou) | 017e | Fica como está; o funil por etapa é uma tabela nova ao lado |
| Expurgo manual `uv run python -m app.cadastros.expurgo` | `backend/app/cadastros/expurgo.py` | Ganha a chamada `funil_expurgar_leads(90)` na mesma transação |
| Dashboard e aba Acompanhamento | 017k, `/cadastros/acompanhamento` | A aba Funil fica ao lado, com o mesmo filtro de período |
| `exige_papel(...)` | `backend/app/auth/deps.py` | `exige_papel("gestor", "administrativo")` nas rotas internas |
| Política `tenant_id = (SELECT app_current_tenant()) AND (SELECT app_current_papel()) IN (...)` | 0017 | Mesmo formato (função dentro de `SELECT`, avaliada uma vez) |
| Nome, CNPJ e e-mail da controladora | `portal/src/app/privacidade/page.tsx` (`site.*`) | Variáveis do aviso LGPD |

**O link "completar" da 017f não serve para o "continuar cadastro"** (ver D-20-8):
- ele exige um pedido já enviado e só acrescenta seguradoras;
- a leitura devolve só `expira_em` e nunca os dados, e o "continuar" precisa devolver o rascunho;
- o token aparece uma única vez, no envio, e não pode ser reemitido pela equipe.

Reaproveita-se o **padrão** (fragmento, hash, POST no corpo, `no-store`, `no-referrer`), não a
rota nem a tabela.

## Etapas (mudança no portal)
Hoje o contato (nome, e-mail, telefone, WhatsApp) e os dados bancários estão juntos na etapa 3.
O pacote pede o aviso logo depois do CNPJ e do contato e nenhum rascunho de dado bancário. Por
isso as etapas mudam (D-20-1):

| # | Etapa (`id`) | Campos | Grava rascunho? |
|---|---|---|---|
| 1 | CNPJ e contato (`etapa-cnpj`) | CNPJ (autopreenchimento 017e), razão social, contato | Não antes do aviso; o aviso aparece ao concluir a etapa e, aceito, cria o rascunho |
| 2 | Seguradoras (`etapa-seguradoras`) | seguradoras escolhidas | Sim, ao concluir |
| 3 | Dados (`etapa-dados`) | endereço, SUSEP, inscrição municipal, produção, Simples/ISS, multicálculo | Sim, ao concluir |
| 4 | Documentos (`etapa-documentos`) | só a lista (upload segue a 017g, depois do pedido) | Sim, ao concluir (última gravada) |
| 5 | Pagamento e consentimento (`etapa-consentimento`) | banco, agência, conta, dígito ou PIX; aceite; envio | **Nunca**. Vai só no `POST /publico/pedidos` |

## Regras de negócio
1. **Aviso LGPD antes de gravar.** Ao concluir a etapa 1, o portal mostra o aviso (texto abaixo)
   com "Concordo e continuar" e "Continuar sem salvar".
   - Só "Concordo" cria o rascunho. A recusa segue o cadastro normalmente, sem rascunho e sem
     lead (D-20-2); as contagens anônimas do funil continuam.
   - O rascunho grava `aviso_versao` e o SHA-256 do texto exibido (mesmo padrão do `TERMO_VERSAO`
     da 017f).
2. **Gravação por etapa concluída**, nunca a cada tecla: ao avançar das etapas 1 (com aviso),
   2, 3 e 4. Voltar e avançar de novo regrava (merge das chaves enviadas).
3. **Nunca há rascunho de dado bancário.** Três barreiras:
   - o portal não manda as chaves da etapa 5;
   - a função aceita só chaves de uma lista fechada (`CAMPOS_RASCUNHO`) e devolve 422 `{campo}`
     para qualquer outra, inclusive `banco_codigo`, `agencia`, `conta`, `digito`, `pix_tipo`,
     `pix_chave` e `pagamento`;
   - um `CHECK` na tabela recusa essas chaves no `jsonb`.
   Documentos também não entram (o upload é da 017g, ligado ao pedido).
4. **Token da sessão.** O primeiro salvamento devolve `{token}` (256 bits, banco só com o
   SHA-256). Toda leitura e gravação do rascunho exige esse token no corpo do POST. Nenhuma rota
   recebe id de rascunho. Validade: 24 h desde a última gravação (D-20-4).
   - O portal guarda só o token em `sessionStorage` (some ao fechar a aba), nunca os dados
     (D-20-3). Ao recarregar a página, relê o rascunho pelo token.
5. **Link "continuar cadastro".** A equipe gera o link na ficha do lead:
   `https://hero.tschmid.com.br/cadastro/continuar#<token>`.
   - Gerar troca o token do lead: o anterior (da sessão ou de outro link) deixa de valer.
   - Validade de 7 dias. Aparece uma única vez na resposta, para a equipe copiar e mandar pelo
     WhatsApp ou e-mail. O histórico registra quem gerou e quando, sem o token.
   - A página lê o rascunho e abre o assistente na etapa seguinte à última concluída, com os
     campos preenchidos. Nada é pedido de novo, exceto o Turnstile e a etapa 5.
6. **Mesmo CNPJ em sessões diferentes** gera rascunhos separados; ninguém sobrescreve o rascunho
   de outro só por saber o CNPJ. A lista de leads agrupa por CNPJ e mostra "N tentativas"
   (D-20-5).
7. **Conversão.** O `POST /publico/pedidos` aceita `rascunho_token` opcional. Com ele, na mesma
   transação do pedido:
   - o lead recebe `pedido_id`, o status vai para `retomou` (se não estava) e o histórico anota
     "enviou o pedido";
   - o `jsonb` do rascunho é apagado (os dados agora estão no pedido) e o token é revogado.
   Sem token, nada muda nos leads. A equipe vê o pedido do mesmo CNPJ na ficha (busca por CNPJ).
8. **Status do lead:** `a_ligar` (inicial) · `liguei` · `retomou` · `nao_quer` · `sem_resposta`.
   - A equipe muda livremente entre eles.
   - O sistema muda para `retomou` quando há retomada depois de qualquer status diferente de
     `a_ligar`, e na conversão. O autor fica nulo ("portal") no histórico.
9. **Responsável:** um usuário ativo do tenant com papel `gestor` ou `administrativo` (D-20-6), ou
   ninguém. **Observação:** texto livre de até 1000 caracteres; cada mudança entra no histórico.
10. **Histórico:** toda mudança de status, responsável ou observação, cada link gerado, cada
    retomada e a conversão: quem (usuário ou portal), quando, de/para. Só inserção, nunca edição.
11. **Retenção de 90 dias:** lead cuja última retomada passou de 90 dias é apagado com o
    histórico pelo expurgo (manual, sem timer, como os outros). Até o expurgo rodar, as funções
    públicas já tratam o rascunho vencido como inexistente (422 `token`). As contagens do funil
    não são apagadas.
12. **Métricas do funil** (tabela agregada, sem IP e sem dado pessoal):
    - por dia × etapa: `entrou`, `concluiu` e o tempo na etapa (soma e faixas);
    - `saiu` = `entrou − concluiu` da mesma etapa (D-20-7);
    - o **nome** do último campo tocado antes de sair (`beacon` em `pagehide`), de uma lista
      fechada (`CAMPOS_FUNIL`); nome fora da lista vira `outro`. O valor nunca é enviado.
    - Valem para todas as sessões, inclusive as que recusaram o aviso e as anteriores a ele.
13. **Corretor pode apagar o próprio rascunho:** o botão "Apagar meus dados salvos" chama
    `descartar` com o token; o lead some na hora, com o histórico (D-20-10).

## Aviso LGPD (texto para aprovação)
Texto literal, exibido em caixa própria ao concluir a etapa 1. `{site.name}`, `{site.cnpj}` e
`{site.dpoEmail}` são os mesmos valores da página `/privacidade`. Versão: `AVISO_RASCUNHO_VERSAO`
(data da aprovação). Não foi escrito com skill de copy; vai ao PORTÃO 1 para revisão jurídica.

> **Salvamento dos dados informados até aqui**
>
> Para que possamos retomar o contato caso o cadastro não seja concluído, a {site.name}, inscrita
> no CNPJ {site.cnpj}, na qualidade de controladora, salvará os dados informados neste formulário
> a partir deste ponto: o CNPJ e a razão social da corretora, o nome, o e-mail, o telefone e o
> WhatsApp do contato, e, à medida que as etapas forem concluídas, as seguradoras escolhidas e os
> dados cadastrais da corretora.
>
> Esses dados serão tratados com base no seu consentimento (art. 7º, inciso I, da Lei nº
> 13.709/2018 – LGPD), exclusivamente para retomar o contato sobre este cadastro e permitir que
> você o conclua sem preencher tudo de novo. Eles não serão usados para outra finalidade nem
> compartilhados com terceiros, inclusive seguradoras, antes do envio do cadastro.
>
> Dados bancários, chave PIX e documentos não são salvos nesta fase: eles só são recebidos no
> envio final do cadastro.
>
> Se o cadastro não for retomado em 90 (noventa) dias, os dados salvos serão eliminados. Você pode
> revogar este consentimento e pedir a eliminação a qualquer momento, pelo botão "Apagar meus
> dados salvos" neste formulário ou pelo e-mail {site.dpoEmail}, sem prejuízo da continuidade do
> cadastro.
>
> Caso não concorde, você pode continuar o cadastro normalmente, sem que os dados sejam salvos
> antes do envio.
>
> [Concordo e continuar]   [Continuar sem salvar]

## Modelo de dados
Migração **00NN_funil_cadastro** (próxima livre depois da 019; reversível: o downgrade remove as
funções e as três tabelas). As três tabelas têm `ENABLE` + `FORCE ROW LEVEL SECURITY`, política
`_operador` para `crm_owner`, `REVOKE ALL` de `crm_app` e de `crm_publico` e escrita só pelas
funções.

| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| `cadastro_leads` | `id` | uuid | não | PK, `gen_random_uuid()` |
| | `tenant_id` | uuid | não | FK `inquilinos`; tenant vem de `portal_inquilino` no público e de `app_current_tenant()` no interno |
| | `token_hash` | bytea | sim | SHA-256 do token vigente; `UNIQUE`; nulo depois de convertido/revogado |
| | `token_expira_em` | timestamptz | sim | sessão: +24 h a cada gravação; link: +7 dias |
| | `cnpj` | text | não | 14 dígitos (`CHECK`); índice (`tenant_id`, `cnpj`) para agrupar tentativas |
| | `razao_social`, `contato_nome`, `email`, `telefone`, `whatsapp` | text | sim | contato da etapa 1; `email` com o mesmo `CHECK` de `pedidos_cadastro` |
| | `dados` | jsonb | não | demais chaves de `CAMPOS_RASCUNHO`; `CHECK (NOT dados ?\| array['banco_codigo','agencia','conta','digito','pix_tipo','pix_chave','pagamento'])`; `CHECK (pg_column_size(dados) <= 8192)`; vira `'{}'` na conversão |
| | `etapa_concluida` | smallint | não | 1..4 (`CHECK`) |
| | `aviso_versao` / `aviso_hash` | text / bytea | não | versão e SHA-256 do aviso aceito |
| | `status` | text | não | `CHECK IN ('a_ligar','liguei','retomou','nao_quer','sem_resposta')`, default `a_ligar` |
| | `responsavel_id` | uuid | sim | FK `usuarios`; a função confere papel gestor/administrativo e tenant |
| | `observacao` | text | sim | até 1000 caracteres |
| | `pedido_id` | uuid | sim | FK `pedidos_cadastro` `ON DELETE SET NULL` |
| | `criado_em` / `retomado_em` | timestamptz | não | `retomado_em` = última gravação do corretor; índice para o expurgo |
| `cadastro_lead_historico` | `id` | bigint identity | não | PK |
| | `tenant_id` | uuid | não | igual ao do lead |
| | `lead_id` | uuid | não | FK `ON DELETE CASCADE`; índice |
| | `autor_id` | uuid | sim | nulo = portal |
| | `tipo` | text | não | `status`, `responsavel`, `observacao`, `link`, `retomada`, `conversao` |
| | `de` / `para` | text | sim | valores anteriores e novos (para `observacao`, só `para`) |
| | `criado_em` | timestamptz | não | default `now()` |
| `funil_etapas_dia` | `tenant_id`, `dia` (date, America/Sao_Paulo), `etapa` (1..5), `acao` (`entrou`\|`concluiu`\|`saiu`), `campo` (text, `''` quando não se aplica), `faixa` (smallint, 0 = sem tempo) | — | não | PK composta; upsert `ON CONFLICT DO UPDATE SET total = total + 1` |
| | `total`, `segundos_soma` | bigint | não | `segundos_soma` soma a duração limitada a 3600 s |

Faixas de tempo: 1 = até 30 s, 2 = até 2 min, 3 = até 10 min, 4 = até 30 min, 5 = mais.

**Políticas de leitura (`crm_app`):** nas três tabelas,
`tenant_id = (SELECT app_current_tenant()) AND (SELECT app_current_papel()) IN ('gestor','administrativo')`.
`comercial` e `corretor` leem 0 linhas.

**Funções** (`SECURITY DEFINER`, `search_path` fixo, `REVOKE EXECUTE FROM PUBLIC`):

| Função | Papel | Faz |
|---|---|---|
| `publico_rascunho_criar(p_hash bytea, p_dados jsonb, p_aviso_versao text, p_aviso_hash bytea)` | `crm_publico` | valida as chaves e cria o lead no tenant do portal |
| `publico_rascunho_salvar(p_hash bytea, p_etapa int, p_dados jsonb)` | `crm_publico` | localiza **só** pelo hash válido; merge; renova 24 h; regra 8 (`retomou`) |
| `publico_rascunho_ler(p_hash bytea) RETURNS jsonb` | `crm_publico` | devolve contato + `dados` + `etapa_concluida` + `expira_em` do próprio rascunho |
| `publico_rascunho_descartar(p_hash bytea)` | `crm_publico` | apaga o lead e o histórico |
| `publico_funil_evento(p_etapa int, p_acao text, p_campo text, p_segundos int)` | `crm_publico` | upsert em `funil_etapas_dia`; campo fora de `CAMPOS_FUNIL` vira `outro` |
| `publico_criar_pedido(...)` (0017) | `crm_publico` | ganha `p_rascunho_hash bytea DEFAULT NULL` (regra 7); assinatura nova no inventário |
| `funil_lead_atualizar(p_id uuid, p_status text, p_responsavel uuid, p_observacao text)` | `crm_app` | confere papel; grava as mudanças e o histórico |
| `funil_lead_gerar_link(p_id uuid, p_hash bytea)` | `crm_app` | troca o hash, +7 dias, histórico `link` |
| `funil_expurgar_leads(p_dias int) RETURNS int` | `crm_owner` | apaga leads com `retomado_em < now() - p_dias` |

Toda falha de validação é P0001 `pedido_invalido` com DETAIL = nome do campo (padrão da 017e).
Hash desconhecido, expirado ou revogado dão o mesmo DETAIL `token`.

## Contrato da API
### Público (prefixo `/publico`; no host público, `/api/publico`)
Todo POST exige `Origin` do portal, `Content-Length` e corpo até 8 KB. 422 traz só `{campo}`.
Respostas com `Cache-Control: no-store` e `Referrer-Policy: no-referrer`. Nenhuma resposta ecoa
dado, exceto `ler` para quem tem o token.

| Método | Rota | Proteção | Request | Response | Erros |
|---|---|---|---|---|---|
| POST | `/publico/rascunhos` | limite (IP 5, global 60/min) + Turnstile `rascunho` | `{aviso_versao, aviso_hash, dados: {cnpj, razao_social?, contato_nome, email, telefone?, whatsapp?}}` | 201 `{token}` | 403, 413, 422, 429, 503 |
| POST | `/publico/rascunhos/salvar` | limite (IP 30/min) | `{token, etapa: 1..4, dados: {...CAMPOS_RASCUNHO}}` | 204 | 413, 422 (`token`, campo proibido ou inválido), 429, 503 |
| POST | `/publico/rascunhos/ler` | limite (IP 20/min) + Turnstile `rascunho_ler` | `{token}` | 200 `{etapa_concluida, contato{...}, dados{...}, expira_em}` | 403, 413, 422 `{campo: token}`, 429, 503 |
| POST | `/publico/rascunhos/descartar` | limite (IP 10/min) | `{token}` | 204 (igual se o token não existe) | 413, 429, 503 |
| POST | `/publico/funil` | limite (IP 60, global 1200/min) | `{etapa: 1..5, acao: entrou\|concluiu\|saiu, campo?, segundos?: 0..86400}`; aceita `text/plain` (JSON) para o `navigator.sendBeacon` sem preflight | 204 | 403, 413, 422, 429, 503 |
| POST | `/publico/pedidos` (017f) | igual | ganha `rascunho_token?` | igual | igual; token inválido **não** falha o pedido (o pedido vale mais que o vínculo) |

O token nunca vai em caminho, query ou cabeçalho; o access log do Caddy já não grava URI nem
corpo do host público.

### Interno (prefixo `/api/cadastros`; `exige_papel("gestor", "administrativo")`; CSRF do CRM nos POST/PATCH)
| Método | Rota | Request | Response | Erros |
|---|---|---|---|---|
| GET | `/cadastros/funil` | `de?`, `ate?` (mesma validação do dashboard: até 366 dias, padrão 30) | `FunilEtapas`: `[{etapa, entrou, concluiu, saiu, taxa_conclusao, segundos_medio, faixas[5], ultimos_campos: [{campo, total}] (top 5)}]` + `leads: {total, por_status{}}` | 401, 403, 422 `{campo: periodo}` |
| GET | `/cadastros/leads` | `status?`, `responsavel_id?`, `q?` (CNPJ ou razão social), `pagina?` (50) | `{itens: [{id, cnpj, razao_social, contato_nome, telefone, whatsapp, email, etapa_concluida, status, responsavel, tentativas, convertido, retomado_em, expira_em_dias}], total}` | 401, 403, 422 |
| GET | `/cadastros/leads/{id}` | — | lead + `dados` (sem banco, por construção) + `historico[]` + `pedido_id?` | 401, 403, 404 |
| PATCH | `/cadastros/leads/{id}` | `{status?, responsavel_id?, observacao?}` (pelo menos 1) | 200 lead | 401, 403, 404, 422 `{campo}` |
| POST | `/cadastros/leads/{id}/link` | — | 201 `{link, expira_em}` (único momento em que o token aparece) | 401, 403, 404, 422 (lead convertido) |

`backend/openapi.json` e `frontend/src/api/schema.d.ts` são atualizados.

## Telas
- **CRM, aba "Funil"** em `/cadastros/funil`, na subnavegação de Cadastros ao lado de
  Acompanhamento; oculta para `comercial` (que também recebe 403 na URL direta).
  - Topo: filtro de período (igual ao dashboard) e a barra do funil por etapa: entrou → concluiu,
    `saiu` e a taxa. Ao lado de cada etapa: tempo médio, faixas e os 5 últimos campos tocados
    antes de sair (nome legível do campo).
  - Abaixo: lista de leads com filtros de status e responsável, busca por CNPJ/razão social e
    colunas da rota. "N tentativas" quando o CNPJ tem mais de um rascunho.
  - Ficha do lead (painel lateral): contato com botões de copiar, etapa onde parou, dados salvos,
    status, responsável, observação, histórico e "Gerar link continuar" (mostra o link uma vez,
    com aviso de que o anterior deixa de valer). Link para o pedido quando convertido.
  - Estados vazio, carregando e erro no padrão das outras abas.
- **Portal `/cadastro`:** etapas reordenadas, caixa do aviso ao fim da etapa 1, indicação discreta
  "salvo" ao avançar, e o botão "Apagar meus dados salvos" quando há rascunho.
  - Falha ao salvar (rede/503) **não** bloqueia o cadastro: avisa "não conseguimos salvar agora"
    e segue; a próxima etapa tenta de novo.
- **Portal `/cadastro/continuar`:** lê o token do fragmento, apaga o fragmento da barra
  (`history.replaceState`), passa no Turnstile, lê e abre o assistente na etapa certa. Token
  inválido: "Este link expirou. Você pode começar um novo cadastro." com o botão para `/cadastro`.

## Casos de borda
- Corretor recusa o aviso → nenhum rascunho; só contagens anônimas; envio funciona igual.
- Corretor tenta mandar `pix_chave` no `salvar` (portal adulterado) → 422 `{campo: pix_chave}`,
  nada gravado; o `CHECK` barra mesmo se a função falhar.
- Token de A usado para ler/salvar/descartar → só alcança o rascunho de A; não há parâmetro de id.
- Dois rascunhos com o mesmo CNPJ → dois leads, agrupados na lista; um não lê nem altera o outro.
- Link "continuar" gerado duas vezes → só o último vale; o primeiro dá 422 `token`.
- Link aberto depois da conversão → 422 `token` (revogado na conversão).
- Rascunho com 90 dias sem retomada e expurgo ainda não rodado → as funções públicas o tratam
  como inexistente; a lista interna mostra "vence hoje".
- Equipe muda status de lead que acabou de ser apagado pelo corretor ou pelo expurgo → 404.
- Responsável com papel `comercial` ou de outro tenant → 422 `{campo: responsavel_id}`.
- `campo` do beacon com valor (ex.: um e-mail) → não está na lista → vira `outro`.
- Notebook desligado → o portal segue sem salvar (017f: "volte em instantes" só no envio).
- Sessão longa: o corretor demora mais de 24 h numa aba → `salvar` dá 422 `token`; o portal
  descarta o token e segue sem salvar.

## Permissões
| Ação | gestor | administrativo | comercial | corretor | `crm_publico` |
|---|---|---|---|---|---|
| Ver aba Funil, métricas e leads | sim | sim | não (403 e RLS 0 linhas) | não | não (sem `SELECT`) |
| Mudar status, responsável, observação | sim | sim | não | não | não |
| Gerar link "continuar" | sim | sim | não | não | não |
| Criar, salvar, ler, descartar rascunho | — | — | — | — | só pelas funções, só com o token |

## Dados pessoais envolvidos
- **Rascunho:** CNPJ, razão social, nome, e-mail, telefone e WhatsApp do contato, endereço e
  dados cadastrais da corretora. Finalidade: retomar o contato sobre o cadastro. Base: consentimento
  (D-20-9). Acesso: gestor e administrativo. Retenção: 90 dias sem retomada, conversão (apaga o
  `jsonb`) ou descarte pelo corretor.
- **Nunca:** dados bancários, PIX e documentos (regra 3).
- **Métricas:** sem IP, sem token, sem valor de campo; só etapa, ação, nome de campo e tempo.
- **Logs:** nenhuma rota loga corpo, token ou contato. A observação do lead nunca entra em
  métrica.
- **Testes:** só dados fictícios (CNPJ gerado, `@exemplo.com`, telefone `(27) 90000-0000`).

## Fonte de dados
- N/A (dados digitados no portal).

## Critérios de aceite
- **Dado** um corretor que aceitou o aviso **quando** conclui as etapas 1 a 4 **então** há 1 lead
  `a_ligar` com `etapa_concluida = 4`, contato e `dados` sem nenhuma chave bancária.
- **Dado** um corretor que recusou o aviso **quando** conclui as etapas **então** não há lead e o
  funil conta as etapas.
- **Dado** `salvar` com `banco_codigo`, `agencia`, `conta`, `digito`, `pix_tipo`, `pix_chave` ou
  `pagamento` **então** 422 com o nome do campo e nada muda; **e** um `UPDATE` direto como
  `crm_owner` com essas chaves falha no `CHECK`.
- **Dado** os rascunhos A e B **quando** o token de A chama `ler`, `salvar` e `descartar`
  **então** só A é lido, alterado ou apagado, e B fica idêntico (teste de isolamento por token).
- **Dado** o papel `crm_publico` **então** ele não tem `SELECT` em nenhuma das três tabelas e
  executa só as `publico_*` da lista (inventário de ACL).
- **Dado** os tenants X e Y **quando** o gestor de X lista leads e o funil **então** nada de Y
  aparece (RLS).
- **Dado** um usuário `comercial` **quando** chama qualquer rota interna do funil **então** 403;
  **e** um `SELECT` direto com papel `comercial` na sessão devolve 0 linhas.
- **Dado** um lead `liguei` **quando** o corretor salva pelo link "continuar" **então** o status
  vai para `retomou`, `retomado_em` é renovado e o histórico tem `retomada` com autor portal.
- **Dado** um lead **quando** a equipe gera o link duas vezes **então** só o segundo token lê o
  rascunho e o histórico tem duas entradas `link` sem o token.
- **Dado** um pedido enviado com `rascunho_token` **então** o lead tem `pedido_id`, `dados = {}`,
  token nulo e status `retomou`; **e** com token inválido o pedido é criado normalmente.
- **Dado** leads com última retomada há 91 e há 89 dias **quando** o expurgo roda **então** só o
  de 91 dias some (com o histórico), `funil_etapas_dia` fica intacta e a saída do CLI informa a
  contagem.
- **Dado** um beacon com `campo = "fulano@exemplo.com"` **então** a linha agregada tem
  `campo = 'outro'`; nenhuma coluna de `funil_etapas_dia` guarda IP ou valor digitado.
- **Dado** a massa fictícia de eventos **quando** o gestor consulta `/cadastros/funil` **então**
  `entrou`, `concluiu`, `saiu`, tempo médio e top campos batem com a consulta SQL de referência
  (padrão da 017k).

## Plano de tarefas
| Id | Responsável | Arquivos | Depende de | Pronto quando |
|---|---|---|---|---|
| T20-1 | claude | `backend/alembic/versions/00NN_funil_cadastro.py`, `backend/tests/test_funil_banco.py` | PORTÃO 1 | Tabelas, `CHECK`s, RLS, funções e inventário de ACL; testes de isolamento por token, de tenant, de papel e do `CHECK` bancário verdes; migração sobe e desce |
| T20-2 | claude | `backend/app/publico/rascunho.py`, `backend/app/publico/rotas.py`, `backend/app/publico/pedido.py`, `backend/tests/test_publico_rascunho.py` | T20-1 | Rotas públicas com Origin, limites, Turnstile e `no-store`; `rascunho_token` no pedido; testes do contrato e dos 422 verdes |
| T20-3 | claude | `backend/app/cadastros/funil.py`, `backend/app/cadastros/rotas.py`, `backend/app/cadastros/schemas.py`, `backend/openapi.json`, `frontend/src/api/schema.d.ts`, `backend/tests/test_cadastro_funil_api.py` | T20-1 | Rotas internas com `exige_papel`, números batendo com SQL de referência, 403 do comercial, `test_openapi` verde |
| T20-4 | claude | `backend/app/cadastros/expurgo.py`, `backend/tests/test_expurgo.py` | T20-1 | `funil_expurgar_leads(90)` na transação do expurgo; teste 89/91 dias e agregados intactos |
| T20-5 | claude | `portal/src/components/forms/cadastro-form.tsx`, `portal/src/components/forms/cadastro/*`, `portal/src/app/cadastro/continuar/page.tsx`, `portal/src/lib/cadastro.ts`, `portal/src/components/forms/forms.test.tsx` | T20-2 e o texto do aviso aprovado | Etapas reordenadas, aviso literal versionado, gravação por etapa, beacon, continuar, apagar; lint, tsc e vitest verdes |
| T20-6 | claude | `frontend/src/pages/cadastros/CadastrosFunilPage.tsx` (+ `.test.tsx`), `frontend/src/App.tsx`, subnavegação de Cadastros | T20-3 | Aba Funil com métricas, lista, ficha e gerar link; oculta para comercial; lint, typecheck e vitest verdes |
| T20-7 | agy (só leitura) | nenhum (revisão de T20-5 e T20-6) | T20-5, T20-6 | `.tasks/T20-7.done` com achados de UI, acessibilidade e de vazamento de dado pessoal na tela |

## Decisões em aberto
- **D-20-1 — Reordenar as etapas.** Contato sobe para a etapa 1 e banco/PIX descem para a etapa 5.
  Alternativa: manter a ordem e gravar a etapa 3 parcialmente (sem as chaves bancárias).
  **Recomendo reordenar:** o aviso fica onde o pacote pede e não há etapa "meio gravada".
- **D-20-2 — Recusa do aviso.** **Recomendo "Continuar sem salvar"** (consentimento livre, não
  perde o cadastro). Alternativa: aviso obrigatório para seguir, que contraria o art. 8º, §3º se a
  base for consentimento.
- **D-20-3 — Onde o portal guarda o token.** **Recomendo `sessionStorage`, só o token** (recarregar
  não perde nada; fechar a aba encerra). Alternativa: só memória, mais estrita, mas F5 perde a
  sessão. A 017f proíbe guardar o **formulário** no navegador, não um token opaco.
- **D-20-4 — Validade dos tokens.** **Recomendo sessão 24 h desde a última gravação e link 7
  dias**, um token vigente por lead. Alternativa: um prazo só de 90 dias (token vira credencial
  longa que expõe contato).
- **D-20-5 — Mesmo CNPJ em sessões diferentes.** **Recomendo rascunhos separados agrupados na
  lista.** Alternativa: um lead por CNPJ com sobrescrita, que deixa qualquer um que saiba o CNPJ
  trocar o contato de outra pessoa.
- **D-20-6 — Quem pode ser responsável.** **Recomendo só gestor e administrativo** (são quem vê a
  aba). Alternativa: incluir comercial como responsável sem acesso à aba (aviso por outro canal).
- **D-20-7 — Como medir "saiu".** **Recomendo `entrou − concluiu`** como número oficial e o
  `beacon` só para o nome do último campo (o `pagehide` falha em celular). Alternativa: só beacon.
- **D-20-8 — Link "completar" da 017f.** **Recomendo não reaproveitar a rota**, só o padrão de
  token: ela exige pedido enviado e não devolve dados.
- **D-20-9 — Base legal do aviso.** **Recomendo consentimento (art. 7º, I)**, coerente com o botão
  de recusa e a revogação. Alternativa: legítimo interesse (art. 7º, IX), que dispensa o aceite
  mas exige teste de balanceamento e direito de oposição. Decisão final do jurídico.
- **D-20-10 — "Apagar meus dados salvos" no portal.** **Recomendo incluir** (atende revogação e
  eliminação sem depender de e-mail). Alternativa: só pelo e-mail do DPO.

## Fora do escopo
- Disparo automático de e-mail ou WhatsApp para o lead (a equipe liga e manda o link).
- Upload de documentos antes do envio (continua 017g, depois do pedido).
- Timer para o expurgo (rotinas LGPD seguem manuais).
- Atribuição automática de responsável, metas por responsável e ranking.
- Testes A/B do formulário.
