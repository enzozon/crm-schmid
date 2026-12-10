# Spec 020 — Funil do cadastro com dados parciais

- **Status:** D-20-1 a D-20-10 aprovadas pelo Enzo em 09/12/2026 (noite); revisão adversarial
  aplicada (t195/t197, tabela no fim). O texto do aviso LGPD segue para o jurídico (D-20-9).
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
A 017f (`uniao()`) já exige `contato_nome` e `email` antes da etapa 2.
O pacote pede o aviso logo depois do CNPJ e do contato e nenhum rascunho de dado bancário. Por
isso as etapas mudam (D-20-1):

| # | Etapa (`id`) | Campos | Grava rascunho? |
|---|---|---|---|
| 1 | CNPJ e contato (`etapa-cnpj`) | CNPJ (autopreenchimento 017e), razão social, `contato_nome` e `email` obrigatórios, **ao menos um** entre `telefone` e `whatsapp` (é para ligar) | Não antes do aviso; o aviso aparece ao concluir a etapa e, aceito, cria o rascunho |
| 2 | Seguradoras (`etapa-seguradoras`) | seguradoras escolhidas | Sim, ao concluir |
| 3 | Dados (`etapa-dados`) | razão social editável (caso a Receita tenha falhado), endereço, SUSEP, inscrição municipal, produção, Simples/ISS, multicálculo | Sim, ao concluir |
| 4 | Documentos (`etapa-documentos`) | só a lista (upload segue a 017g, depois do pedido) | Sim, ao concluir (última gravada) |
| 5 | Pagamento e consentimento (`etapa-consentimento`) | banco, agência, conta, dígito ou PIX; aceite; envio | **Nunca**. Vai só no `POST /publico/pedidos` |

As validações da etapa 1 são as mesmas para quem aceita e para quem recusa o aviso: a recusa só
decide se grava, não muda o que o formulário pede.

## Regras de negócio
1. **Aviso LGPD antes de gravar.** Ao concluir a etapa 1, o portal mostra o aviso (texto abaixo)
   com "Concordo e continuar" e "Continuar sem salvar".
   - Só "Concordo" cria o rascunho. A recusa segue o cadastro normalmente, sem rascunho e sem
     lead (D-20-2); as contagens anônimas do funil continuam.
   - O rascunho grava `aviso_versao` e o SHA-256 do texto exibido (mesmo padrão do `TERMO_VERSAO`
     da 017f).
   - **O servidor não confia no hash do portal:** o backend monta o texto canônico do aviso com os
     valores `site.*` e recalcula o SHA-256 (mesmo padrão de `app/publico/aceite.py`). Se a versão
     não for a vigente ou o hash divergir, devolve 422 `{campo: aviso}` e não grava nada.
2. **Gravação por etapa concluída**, nunca a cada tecla: ao avançar das etapas 1 (com aviso),
   2, 3 e 4. Voltar e avançar de novo regrava (merge das chaves enviadas).
   - Com `etapa = 1`, o `salvar` atualiza as colunas de contato (`razao_social`, `contato_nome`,
     `email`, `telefone`, `whatsapp`); as demais chaves vão para o `jsonb`.
   - O CNPJ do rascunho é imutável: `salvar` com outro CNPJ dá 422 `{campo: cnpj}`. Para outro
     CNPJ, o portal descarta o token e cria um rascunho novo (novo aceite do aviso).
   - `etapa_concluida = GREATEST(etapa_concluida, p_etapa)`: voltar uma etapa não faz o lead
     regredir.
3. **Nunca há rascunho de dado bancário.** Três barreiras:
   - o portal não manda as chaves da etapa 5;
   - a função aceita só chaves de uma lista fechada (`CAMPOS_RASCUNHO`) e devolve 422 `{campo}`
     para qualquer outra, inclusive `banco_codigo`, `agencia`, `conta`, `digito`, `pix_tipo`,
     `pix_chave` e `pagamento`;
   - um `CHECK` na tabela recusa essas chaves no `jsonb`.
   Documentos também não entram (o upload é da 017g, ligado ao pedido).
   - `CAMPOS_RASCUNHO` inclui `autopreenchimento_falhou`, para a retomada saber que o endereço
     foi digitado à mão (regra 14).
4. **Token da sessão.** O primeiro salvamento devolve `{token}` (256 bits, banco só com o
   SHA-256). Toda leitura e gravação do rascunho exige esse token no corpo do POST. Nenhuma rota
   recebe id de rascunho. Validade: 24 h desde a última gravação (D-20-4).
   - O portal guarda só o token em `sessionStorage` (some ao fechar a aba), nunca os dados
     (D-20-3). Ao recarregar a página, relê o rascunho pelo token.
   - **Sem Turnstile no `salvar`, no `ler` e no `descartar`:** o token de 256 bits já autentica a
     sessão. Ficam os limites por IP e o global. Widgets Turnstile do portal (cada um com a sua
     `action`, uso único, `reset()` depois de cada envio ou erro):
     - `cnpj`: consulta do CNPJ na etapa 1 (017e, já existe);
     - `rascunho`: no botão "Concordo e continuar" do aviso, só para o `POST /publico/rascunhos`;
     - `pedido`: envio final na etapa 5 (017f, já existe).
     A página `/cadastro/continuar` não tem widget: o `ler` vale pelo token do link.
5. **Link "continuar cadastro".** A equipe gera o link na ficha do lead:
   `https://tschmid.com.br/cadastro/continuar#<token>` (antes de 10/12/2026: `hero.`).
   - Gerar troca o token do lead: o anterior (da sessão ou de outro link) deixa de valer.
   - Validade de 7 dias. Aparece uma única vez na resposta, para a equipe copiar e mandar pelo
     WhatsApp ou e-mail. O histórico registra quem gerou e quando, sem o token.
   - A página lê o rascunho e abre o assistente na etapa seguinte à última concluída, com os
     campos preenchidos. Nada é pedido de novo, exceto a etapa 5 (e o Turnstile `pedido` no envio).
   - Lead com `retomado_em` há mais de 90 dias, ou convertido: gerar link dá 422 (o rascunho está
     vencido ou já virou pedido).
6. **Mesmo CNPJ em sessões diferentes** gera rascunhos separados; ninguém sobrescreve o rascunho
   de outro só por saber o CNPJ. A lista de leads agrupa por CNPJ e mostra "N tentativas"
   (D-20-5).
7. **Conversão.** O `POST /publico/pedidos` aceita `rascunho_token` opcional.
   - No `PedidoEntrada` ele é **string livre opcional** (sem regex estrito): um token corrompido
     no `sessionStorage` não pode dar 422 nem falhar o pedido. Ele é retirado antes de montar o
     `jsonb` do pedido (não é gravado em `pedidos_cadastro`).
   - A SQL só vincula se o hash existir **e** o lead tiver o mesmo CNPJ do pedido, não estiver
     expirado e tiver `pedido_id IS NULL`. Senão, ignora em silêncio.
   - Vinculando, na mesma transação do pedido:
     - o lead recebe `pedido_id`, o status vai para `retomou` (se não estava) e o histórico anota
       "enviou o pedido";
     - o `jsonb` vira `'{}'` **e** as colunas de contato (`razao_social`, `contato_nome`, `email`,
       `telefone`, `whatsapp`) ficam nulas: os dados agora estão no pedido;
     - o token é revogado (`token_hash` e `token_expira_em` nulos).
   Sem token, nada muda nos leads. A equipe vê o pedido do mesmo CNPJ na ficha (busca por CNPJ).
8. **Status do lead:** `a_ligar` (inicial) · `liguei` · `retomou` · `nao_quer` · `sem_resposta`.
   - A equipe muda livremente entre eles.
   - O sistema muda para `retomou` quando há retomada depois de qualquer status diferente de
     `a_ligar`, e na conversão. O autor fica nulo ("portal") no histórico.
9. **Responsável:** um usuário ativo (não `pendente`) do tenant com papel `gestor` ou
   `administrativo` (D-20-6), ou ninguém. **Observação:** texto livre de até 1000 caracteres;
   cada mudança entra no histórico.
   - A mudança vai como `jsonb` parcial (padrão da 017m): chave ausente = não mexe; chave com
     `null` = limpa. Assim dá para desatribuir o responsável e apagar a observação.
10. **Histórico:** toda mudança de status, responsável ou observação, cada link gerado, cada
    retomada e a conversão: quem (usuário ou portal), quando, de/para. Só inserção, nunca edição.
11. **Retenção de 90 dias:** o expurgo (manual, sem timer, como os outros) trata leads cuja
    última retomada passou de 90 dias:
    - **não convertido:** apagado com o histórico;
    - **convertido:** **anonimizado**, não apagado, para manter o `pedido_id` e as contagens: a
      observação vira nula e as entradas `observacao` do histórico são apagadas (contato e `jsonb`
      já foram limpos na conversão);
    - lead com link "continuar" vigente (`token_expira_em > now()`) espera o link vencer.
    Até o expurgo rodar, as funções públicas já tratam o rascunho vencido como inexistente (422
    `token`). As contagens do funil não são apagadas.
12. **Métricas do funil** (tabela agregada, sem IP e sem dado pessoal):
    - por dia × etapa: `entrou`, `concluiu` e o tempo na etapa (soma e faixas);
    - `saiu` = `max(0, entrou − concluiu)` da mesma etapa (D-20-7), e a taxa de conclusão fica
      limitada a 100%. O clamp cobre a virada do dia (entrou 23:59, concluiu 00:01);
    - o portal manda **um** `entrou` e **um** `concluiu` por etapa e por sessão (conjunto em
      memória): voltar e avançar de novo não conta duas vezes;
    - só `concluiu` leva `segundos` (do `entrou` ao `concluiu` da etapa, limitado a 3600 s no
      portal, na API e na função). `segundos_medio` = `segundos_soma / total` de `concluiu`, e as
      faixas vêm das linhas de `concluiu`. `saiu` (beacon) leva só o `campo`;
    - o **nome** do último campo tocado antes de sair (`beacon` em `pagehide`), de uma lista
      fechada (`CAMPOS_FUNIL`); nome fora da lista vira `outro`. O valor nunca é enviado.
    - Valem para todas as sessões, inclusive as que recusaram o aviso e as anteriores a ele.
13. **Corretor pode apagar o próprio rascunho:** o botão "Apagar meus dados salvos" chama
    `descartar` com o token; o lead some na hora, com o histórico (D-20-10).
14. **Retomada sem dados em memória.** Em `/cadastro/continuar` não há consulta de CNPJ/CEP em
    memória. Ao hidratar:
    - endereço salvo ou `autopreenchimento_falhou = true` liga `modoManualEndereco`, para a etapa 3
      mostrar os campos de endereço;
    - seguradora salva que foi desativada desde então sai da seleção, com o aviso "A seguradora X
      não está mais disponível"; se não sobrar nenhuma, o assistente volta para a etapa 2.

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
Migração **0037_funil_cadastro**. A `0035` é da 019 (em produção) e a `0036` é do ponto do robô e
do Delta 1 da 019 (t194); a 020 usa a próxima livre, com `down_revision` = `0036`. Reversível: o
downgrade remove as funções e as três tabelas.

As três tabelas têm `ENABLE` + `FORCE ROW LEVEL SECURITY` e política `_operador` para
`crm_owner`. Grants:
- `crm_app`: `GRANT SELECT` (a leitura das rotas internas e o teste do comercial passam pela RLS)
  e `REVOKE INSERT, UPDATE, DELETE`;
- `crm_publico`: `REVOKE ALL`;
- escrita só pelas funções.

| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| `cadastro_leads` | `id` | uuid | não | PK, `gen_random_uuid()` |
| | `tenant_id` | uuid | não | FK `inquilinos`; tenant vem de `portal_inquilino` no público e de `app_current_tenant()` no interno |
| | `token_hash` | bytea | sim | SHA-256 do token vigente; `UNIQUE`; nulo depois de convertido/revogado |
| | `token_expira_em` | timestamptz | sim | sessão: +24 h a cada gravação; link: +7 dias |
| | `cnpj` | text | não | 14 dígitos (`CHECK`); índice (`tenant_id`, `cnpj`) para agrupar tentativas |
| | `razao_social`, `contato_nome`, `email`, `telefone`, `whatsapp` | text | sim | contato da etapa 1; `email` com o mesmo `CHECK` de `pedidos_cadastro`; `CHECK (pedido_id IS NOT NULL OR telefone IS NOT NULL OR whatsapp IS NOT NULL)`; ficam nulas na conversão |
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
| | `total`, `segundos_soma` | bigint | não | `segundos_soma` soma a duração limitada a 3600 s (mesmo teto do portal e da API); só linhas `concluiu` têm tempo |

Faixas de tempo: 1 = até 30 s, 2 = até 2 min, 3 = até 10 min, 4 = até 30 min, 5 = mais.

**Políticas de leitura (`crm_app`):** nas três tabelas,
`tenant_id = (SELECT app_current_tenant()) AND (SELECT app_current_papel()) IN ('gestor','administrativo')`.
`comercial` e `corretor` leem 0 linhas.

**Funções** (`SECURITY DEFINER`, `search_path` fixo, `REVOKE EXECUTE FROM PUBLIC`):

| Função | Papel | Faz |
|---|---|---|
| `publico_rascunho_criar(p_hash bytea, p_dados jsonb, p_aviso_versao text, p_aviso_hash bytea)` | `crm_publico` | valida as chaves e cria o lead no tenant do portal (versão e hash do aviso já conferidos pelo backend, regra 1) |
| `publico_rascunho_salvar(p_hash bytea, p_etapa int, p_dados jsonb)` | `crm_publico` | localiza **só** pelo hash válido; CNPJ imutável; contato nas colunas se `p_etapa = 1`; merge do resto no `jsonb`; `GREATEST` na etapa; renova 24 h; regra 8 (`retomou`) |
| `publico_rascunho_ler(p_hash bytea) RETURNS jsonb` | `crm_publico` | devolve contato + `dados` + `etapa_concluida` + `expira_em` do próprio rascunho |
| `publico_rascunho_descartar(p_hash bytea)` | `crm_publico` | apaga o lead e o histórico |
| `publico_funil_evento(p_etapa int, p_acao text, p_campo text, p_segundos int)` | `crm_publico` | upsert em `funil_etapas_dia`; campo fora de `CAMPOS_FUNIL` vira `outro` |
| `publico_criar_pedido(...)` (0017) | `crm_publico` | ganha `p_rascunho_hash bytea DEFAULT NULL` (regra 7: só vincula com mesmo CNPJ, não expirado e `pedido_id IS NULL`); assinatura nova no inventário |
| `funil_lead_atualizar(p_id uuid, p_mudancas jsonb)` | `crm_app` | confere dentro da função `tenant_id = app_current_tenant()` e `app_current_papel() IN ('gestor','administrativo')` (senão 404/403); aplica só as chaves presentes (regra 9); responsável ativo, não pendente, do tenant e com papel permitido; grava o histórico |
| `funil_lead_gerar_link(p_id uuid, p_hash bytea)` | `crm_app` | mesma checagem interna de tenant e papel; 422 se convertido ou com `retomado_em` há mais de 90 dias; troca o hash, +7 dias, histórico `link` |
| `funil_expurgar_leads(p_dias int) RETURNS int` | `crm_owner` | com `retomado_em < now() - p_dias` e sem link vigente: apaga os não convertidos e anonimiza os convertidos (regra 11); devolve a contagem |

Toda falha de validação é P0001 `pedido_invalido` com DETAIL = nome do campo (padrão da 017e).
Hash desconhecido, expirado ou revogado dão o mesmo DETAIL `token`.
- `erros_publico()` só traduz P0001 e `40*`; um `CHECK` violado viraria HTTP 500. Por isso o
  formato e o tamanho (CNPJ, e-mail, telefone, tamanho do `jsonb`, observação) são validados
  duas vezes antes do `INSERT`/`UPDATE`: no Pydantic e na função, que levanta P0001 com o DETAIL
  do campo. Os `CHECK`s ficam como última barreira.

## Contrato da API
### Público (prefixo `/publico`; no host público, `/api/publico`)
Todo POST exige `Origin` do portal, `Content-Length` e corpo até 8 KB. 422 traz só `{campo}`.
Respostas com `Cache-Control: no-store` e `Referrer-Policy: no-referrer`. Nenhuma resposta ecoa
dado, exceto `ler` para quem tem o token.

| Método | Rota | Proteção | Request | Response | Erros |
|---|---|---|---|---|---|
| POST | `/publico/rascunhos` | limite (IP 5, global 60/min) + Turnstile `rascunho` | `{aviso_versao, aviso_hash, dados: {cnpj, razao_social?, contato_nome, email, telefone?, whatsapp?}}` (ao menos um entre telefone e whatsapp) | 201 `{token}` | 403, 413, 422 (`aviso`, campo), 429, 503 |
| POST | `/publico/rascunhos/salvar` | limite (IP 30, global 600/min); sem Turnstile (o token autentica) | `{token, etapa: 1..4, dados: {...CAMPOS_RASCUNHO}}` | 204 | 403, 413, 422 (`token`, `cnpj`, campo proibido ou inválido), 429, 503 |
| POST | `/publico/rascunhos/ler` | limite (IP 20, global 300/min); sem Turnstile (o token autentica) | `{token}` | 200 `{etapa_concluida, contato{...}, dados{...}, expira_em}` | 403, 413, 422 `{campo: token}`, 429, 503 |
| POST | `/publico/rascunhos/descartar` | limite (IP 10, global 120/min) | `{token}` | 204 (igual se o token não existe) | 403, 413, 429, 503 |
| POST | `/publico/funil` | limite (IP 60, global 1200/min) | `{etapa: 1..5, acao: entrou\|concluiu\|saiu, campo?, segundos?: 0..3600}` (só com `concluiu`) | 204 | 403, 413, 422, 429, 503 |
| POST | `/publico/pedidos` (017f) | igual | ganha `rascunho_token?` (string livre) | igual | igual; token inválido **não** falha o pedido (o pedido vale mais que o vínculo) |

- Os novos `*_global` entram em `LIMITES` de `seguranca.py`. O 403 das rotas é o do `Origin`.
- `/publico/funil` aceita `application/json` e `text/plain` (JSON no corpo), para o
  `navigator.sendBeacon` sem preflight. Como o FastAPI com modelo Pydantic no parâmetro recusa
  `text/plain` com 422, a rota lê `await request.body()` (com o limite de 8 KB) e valida com
  `FunilEvento.model_validate_json(...)` nos dois tipos.

O token nunca vai em caminho, query ou cabeçalho; o access log do Caddy já não grava URI nem
corpo do host público.

### Interno (prefixo `/api/cadastros`; `exige_papel("gestor", "administrativo")`; CSRF do CRM nos POST/PATCH)
| Método | Rota | Request | Response | Erros |
|---|---|---|---|---|
| GET | `/cadastros/funil` | `de?`, `ate?` (mesma validação do dashboard: até 366 dias, padrão 30) | `FunilEtapas`: `[{etapa, entrou, concluiu, saiu, taxa_conclusao, segundos_medio, faixas[5], ultimos_campos: [{campo, total}] (top 5)}]` + `leads: {total, por_status{}}` (**estoque atual**: todos os leads ainda não expurgados, sem filtro de `de`/`ate`, porque o lead não é um evento do período) | 401, 403, 422 `{campo: periodo}` |
| GET | `/cadastros/leads` | `status?`, `responsavel_id?`, `q?` (CNPJ ou razão social), `pagina?` (50) | `{itens: [{id, cnpj, razao_social, contato_nome, telefone, whatsapp, email, etapa_concluida, status, responsavel, tentativas, convertido, retomado_em, expira_em_dias}], total}` | 401, 403, 422 |
| GET | `/cadastros/leads/{id}` | — | lead + `dados` (sem banco, por construção) + `historico[]` + `pedido_id?` | 401, 403, 404 |
| PATCH | `/cadastros/leads/{id}` | `{status?, responsavel_id?, observacao?}` (pelo menos 1; `null` em `responsavel_id` ou `observacao` limpa; chave ausente não mexe) | 200 lead | 401, 403, 404, 422 `{campo}` |
| POST | `/cadastros/leads/{id}/link` | — | 201 `{link, expira_em}` (único momento em que o token aparece) | 401, 403, 404, 422 (lead convertido ou com mais de 90 dias sem retomada) |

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
  - Widgets Turnstile: `cnpj` na etapa 1 (já existe), `rascunho` na caixa do aviso (renderizado
    quando a caixa abre; `reset()` depois do envio ou de erro) e `pedido` na etapa 5 (já existe).
    `salvar`, `ler` (F5) e `descartar` não têm widget.
  - Falha ao salvar (rede/503) **não** bloqueia o cadastro: avisa "não conseguimos salvar agora"
    e segue; a próxima etapa tenta de novo.
- **Portal `/cadastro/continuar`:** lê o token do fragmento, apaga o fragmento da barra
  (`history.replaceState`), lê (sem Turnstile) e abre o assistente na etapa certa, hidratado
  conforme a regra 14. Token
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
- Token corrompido no `sessionStorage` enviado no pedido → o pedido é criado; o lead não é
  vinculado.
- Token de um rascunho com outro CNPJ enviado no pedido → não vincula.
- Corretor volta à etapa 1 e troca o CNPJ → `salvar` dá 422 `cnpj`; o portal descarta o token e
  pede o aviso de novo para o CNPJ novo.
- Corretor volta da etapa 4 para a 2 e avança → `etapa_concluida` continua 4; o funil não conta
  `entrou`/`concluiu` de novo na mesma sessão.
- Entrou na etapa às 23:59 e concluiu às 00:01 → dia 1 tem `entrou` sem `concluiu` e dia 2 o
  contrário; `saiu` nunca fica negativo e a taxa nunca passa de 100%.
- Lead convertido com 91 dias → anonimizado, `pedido_id` mantido.
- Lead com link "continuar" gerado no dia 89 → o expurgo espera o link vencer.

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
  `jsonb` e as colunas de contato; o lead convertido fica anonimizado com o `pedido_id`) ou
  descarte pelo corretor.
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
  colunas de contato nulas, token nulo e status `retomou`; **e** com token inválido, corrompido
  (fora do formato) ou de outro CNPJ o pedido é criado normalmente, sem vínculo, e o token não
  aparece no `jsonb` do pedido.
- **Dado** leads não convertidos com última retomada há 91 e há 89 dias, um convertido com 91 dias
  e um com 91 dias e link vigente **quando** o expurgo roda **então** só o não convertido de 91
  dias some (com o histórico), o convertido fica com `pedido_id` e sem observação, o do link
  vigente fica intacto, `funil_etapas_dia` fica intacta e a saída do CLI informa a contagem.
- **Dado** um rascunho **quando** o corretor chama `descartar` **então** o lead e o histórico somem
  e a resposta é 204; **e** um token inexistente também dá 204.
- **Dado** um token de sessão com mais de 24 h sem gravação, ou um link com mais de 7 dias
  **quando** chama `ler` ou `salvar` **então** 422 `{campo: token}`.
- **Dado** `criar` com `aviso_versao` antiga ou `aviso_hash` que não bate com o texto canônico
  **então** 422 `{campo: aviso}` e nenhum lead.
- **Dado** `PATCH` com responsável `comercial`, de outro tenant, inativo ou pendente **então** 422
  `{campo: responsavel_id}`; **e** `responsavel_id: null` desatribui e grava o histórico.
- **Dado** um gestor do tenant X **quando** chama `funil_lead_gerar_link` ou `funil_lead_atualizar`
  com o id de um lead de Y **então** 404 e nada muda; **e** com papel `comercial` na sessão a
  função recusa.
- **Dado** um lead com mais de 90 dias sem retomada ou convertido **quando** a equipe gera o link
  **então** 422.
- **Dado** `salvar` com outro CNPJ **então** 422 `{campo: cnpj}`; **e** `salvar` da etapa 2 depois
  da 4 mantém `etapa_concluida = 4`.
- **Dado** um beacon com `Content-Type: text/plain` **então** 204 e a linha agregada conta.
- **Dado** eventos com virada de dia **então** `saiu >= 0` e `taxa_conclusao <= 100%`.
- **Dado** um e-mail inválido ou `dados` acima de 8 KB **então** 422 com o campo, nunca 500.
- **Portal (T20-5):** o aviso aparece ao concluir a etapa 1 com o texto literal; "Continuar sem
  salvar" não chama `criar`; o widget `rascunho` é resetado depois do envio; F5 relê o rascunho
  sem Turnstile; `/cadastro/continuar` liga o modo manual de endereço quando há endereço salvo e
  avisa a seguradora desativada; nenhuma chave da etapa 5 sai no `salvar`.
- **CRM (T20-6):** a aba Funil não aparece para `comercial`; o link gerado aparece uma vez só, com
  o aviso de que o anterior deixa de valer; estados vazio, carregando e erro.
- **Dado** um beacon com `campo = "fulano@exemplo.com"` **então** a linha agregada tem
  `campo = 'outro'`; nenhuma coluna de `funil_etapas_dia` guarda IP ou valor digitado.
- **Dado** a massa fictícia de eventos **quando** o gestor consulta `/cadastros/funil` **então**
  `entrou`, `concluiu`, `saiu`, tempo médio e top campos batem com a consulta SQL de referência
  (padrão da 017k).

## Plano de tarefas
| Id | Responsável | Arquivos | Depende de | Pronto quando |
|---|---|---|---|---|
| T20-1 | claude | `backend/alembic/versions/0037_funil_cadastro.py`, `backend/tests/test_funil_banco.py` | PORTÃO 1 | Tabelas, `CHECK`s, RLS, `GRANT SELECT` para `crm_app`, funções (com checagem interna de tenant e papel) e inventário de ACL; testes de isolamento por token, de tenant, de papel e do `CHECK` bancário verdes; migração sobe e desce (depois da `0036`) |
| T20-2 | claude | `backend/app/publico/rascunho.py`, `backend/app/publico/rotas.py`, `backend/app/publico/pedido.py`, `backend/tests/test_publico_rascunho.py` | T20-1 | Rotas públicas com Origin, limites por IP e globais, Turnstile só no `criar`, hash do aviso recalculado, `text/plain` no funil e `no-store`; `rascunho_token` livre no pedido; testes do contrato e dos 422 verdes |
| T20-3 | claude | `backend/app/cadastros/funil.py`, `backend/app/cadastros/rotas.py`, `backend/app/cadastros/schemas.py`, `backend/openapi.json`, `frontend/src/api/schema.d.ts`, `backend/tests/test_cadastro_funil_api.py` | T20-1 | Rotas internas com `exige_papel`, números batendo com SQL de referência, 403 do comercial, `test_openapi` verde |
| T20-4 | claude | `backend/app/cadastros/expurgo.py`, `backend/tests/test_expurgo.py` | T20-1 | `funil_expurgar_leads(90)` na transação do expurgo; teste 89/91 dias, convertido anonimizado, link vigente preservado e agregados intactos |
| T20-5 | claude | `portal/src/components/forms/cadastro-form.tsx`, `portal/src/components/forms/cadastro/*`, `portal/src/app/cadastro/continuar/page.tsx`, `portal/src/lib/cadastro.ts`, `portal/src/components/forms/forms.test.tsx` | T20-2 e o texto do aviso aprovado | Etapas reordenadas, aviso literal versionado, gravação por etapa, beacon, continuar, apagar; lint, tsc e vitest verdes |
| T20-6 | claude | `frontend/src/pages/cadastros/CadastrosFunilPage.tsx` (+ `.test.tsx`), `frontend/src/App.tsx`, subnavegação de Cadastros | T20-3 | Aba Funil com métricas, lista, ficha e gerar link; oculta para comercial; lint, typecheck e vitest verdes |
| T20-7 | agy (só leitura) | nenhum (revisão de T20-5 e T20-6) | T20-5, T20-6 | `.tasks/T20-7.done` com achados de UI, acessibilidade e de vazamento de dado pessoal na tela |

## Decisões (aprovadas pelo Enzo em 09/12/2026, noite, conforme as recomendações)
- **D-20-1 — Reordenar as etapas.** Contato sobe para a etapa 1 e banco/PIX descem para a etapa 5.
  Alternativa: manter a ordem e gravar a etapa 3 parcialmente (sem as chaves bancárias).
  **Aprovada:** **Recomendo reordenar:** o aviso fica onde o pacote pede e não há etapa "meio gravada".
- **D-20-2 — Recusa do aviso.** **Aprovada:** **Recomendo "Continuar sem salvar"** (consentimento livre, não
  perde o cadastro). Alternativa: aviso obrigatório para seguir, que contraria o art. 8º, §3º se a
  base for consentimento.
- **D-20-3 — Onde o portal guarda o token.** **Aprovada:** **Recomendo `sessionStorage`, só o token** (recarregar
  não perde nada; fechar a aba encerra). Alternativa: só memória, mais estrita, mas F5 perde a
  sessão. A 017f proíbe guardar o **formulário** no navegador, não um token opaco.
- **D-20-4 — Validade dos tokens.** **Aprovada:** **Recomendo sessão 24 h desde a última gravação e link 7
  dias**, um token vigente por lead. Alternativa: um prazo só de 90 dias (token vira credencial
  longa que expõe contato).
- **D-20-5 — Mesmo CNPJ em sessões diferentes.** **Aprovada:** **Recomendo rascunhos separados agrupados na
  lista.** Alternativa: um lead por CNPJ com sobrescrita, que deixa qualquer um que saiba o CNPJ
  trocar o contato de outra pessoa.
- **D-20-6 — Quem pode ser responsável.** **Aprovada:** **Recomendo só gestor e administrativo** (são quem vê a
  aba). Alternativa: incluir comercial como responsável sem acesso à aba (aviso por outro canal).
- **D-20-7 — Como medir "saiu".** **Aprovada:** **Recomendo `entrou − concluiu`** como número oficial e o
  `beacon` só para o nome do último campo (o `pagehide` falha em celular). Alternativa: só beacon.
- **D-20-8 — Link "completar" da 017f.** **Aprovada:** **Recomendo não reaproveitar a rota**, só o padrão de
  token: ela exige pedido enviado e não devolve dados.
- **D-20-9 — Base legal do aviso.** **Recomendo consentimento (art. 7º, I)**, coerente com o botão
  de recusa e a revogação. Alternativa: legítimo interesse (art. 7º, IX), que dispensa o aceite
  mas exige teste de balanceamento e direito de oposição. **Aprovada: consentimento.** Nota:
  confirmar com o jurídico.
- **D-20-10 — "Apagar meus dados salvos" no portal.** **Aprovada:** **Recomendo incluir** (atende revogação e
  eliminação sem depender de e-mail). Alternativa: só pelo e-mail do DPO.

## Fora do escopo
- Disparo automático de e-mail ou WhatsApp para o lead (a equipe liga e manda o link).
- Upload de documentos antes do envio (continua 017g, depois do pedido).
- Timer para o expurgo (rotinas LGPD seguem manuais).
- Atribuição automática de responsável, metas por responsável e ranking.
- Testes A/B do formulário.

## Triagem da revisão
Revisão adversarial da t195 (20 apontamentos), triada pelo orquestrador e aplicada na t197. Os
itens 17 a 20 são da seção Delta da `019-saude-robos.md`.

| # | Apontamento | Decisão | Como foi resolvido |
|---|---|---|---|
| 1 | `REVOKE ALL` de `crm_app` quebra a leitura interna | Aplicar | `GRANT SELECT` e `REVOKE INSERT, UPDATE, DELETE` para `crm_app` (Modelo de dados) |
| 2 | `funil_lead_gerar_link` sem checagem de tenant e papel | Aplicar | As duas funções `crm_app` conferem `app_current_tenant()` e `app_current_papel()` por dentro; aceite com lead de outro tenant |
| 3 | Hash do aviso não validado no servidor | Aplicar | Backend recalcula o SHA-256 canônico com `site.*` (padrão `aceite.py`); 422 `aviso` (regra 1) |
| 4 | Conversão deixa PII nas colunas; expurgo apaga convertidos | Aplicar | Conversão limpa as colunas de contato; expurgo anonimiza o convertido e mantém `pedido_id` (regras 7 e 11) |
| 5 | Token estrito falha o pedido; vínculo sem checagens | Aplicar | `rascunho_token` string livre, fora do `jsonb` do pedido; vincula só com mesmo CNPJ, não expirado e `pedido_id IS NULL` (regra 7) |
| 6 | `salvar` não trata contato, CNPJ nem regressão de etapa | Aplicar | Contato nas colunas com `etapa = 1`, CNPJ imutável (422 `cnpj`), `GREATEST` (regra 2) |
| 7 | Turnstile de uso único sem widgets por action | Aplicar, com ajuste | Turnstile dispensado em `salvar`, `ler` e `descartar` (o token autentica); limites por IP e globais mantidos; widgets `cnpj`, `rascunho` e `pedido` especificados (regra 4 e Telas) |
| 8 | `saiu` negativo, taxa > 100%, teto 3600 × 86400 | Aplicar | Um `entrou`/`concluiu` por etapa e sessão, clamp `max(0, …)` e taxa ≤ 100%, teto 3600 s em tudo, só `concluiu` leva tempo (regra 12) |
| 9 | `text/plain` dá 422 no FastAPI; faltam globais e 403 | Aplicar | `request.body()` + `model_validate_json`; `*_global` em `LIMITES`; 403 nas rotas (Contrato) |
| 10 | Numeração da migração colide com a 019 | Aplicar, com ajuste | `0037_funil_cadastro`, depois da `0035` (019) e da `0036` (ponto do robô e Delta 1, t194) |
| 11 | `funil_lead_atualizar` não distingue omitido de `null` | Aplicar | `p_mudancas jsonb` com chave presente (padrão 017m); responsável ativo e não pendente (regra 9) |
| 12 | Link perto dos 90 dias colide com o expurgo | Aplicar | Gerar link dá 422 após 90 dias ou se convertido; expurgo espera link vigente (regras 5 e 11) |
| 13 | Telefone e WhatsApp opcionais; razão social sem edição | Aplicar | Ao menos um entre telefone e WhatsApp (com `CHECK`); razão social editável na etapa 3; mesma validação com ou sem aviso (Etapas) |
| 14 | Retomada perde endereço manual e seguradora desativada | Aplicar | `autopreenchimento_falhou` em `CAMPOS_RASCUNHO`; `modoManualEndereco` ao hidratar; seguradora desativada filtrada com aviso (regra 14) |
| 15 | Violação de `CHECK` vira HTTP 500 | Aplicar | Validação no Pydantic e P0001 com DETAIL na função antes do `INSERT`/`UPDATE` (Modelo de dados) |
| 16 | Filtro de `leads` indefinido; faltam aceites | Aplicar | `leads` é o estoque atual, sem filtro de período; aceites de descartar, 24 h/7 d, aviso, responsável, tenant, portal e CRM |
| 17 | 019: `PlaywrightTimeout` não separa seletor de demora; 5xx não lança | Aplicar | Classificador por `response.status >= 500` e `locator.count() == 0` (019, Delta 1) |
| 18 | 019: função errada; `modo_incerto` engole erros; `finalizar.py` fixo | Aplicar | Classificador em `processar_um` e no pré-clique de `finalizar.py`; `net::ERR`/5xx não viram `modo_incerto` (019, Delta 1) |
| 19 | 019: teste do catálogo não cobre os códigos novos | Aplicar | Teste do catálogo com todos os códigos do classificador e teste de taxa com os 3 novos (019, Delta 1) |
| 20 | 019: spike sem barreira contra PII e sem trava de custo | Aplicar | Lê só o catálogo, nunca tabelas operacionais; `MAX_CHAMADAS = 3` e `MAX_TOKENS` no código; teste com mock sem rede (019, Delta 3) |
