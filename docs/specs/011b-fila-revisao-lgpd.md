# Spec 011b — Fila de revisão da base de corretores: vínculo do item, LGPD e desfazer

- **Status:** aprovada (decisões do Enzo em 02/12/2026; ver "Decisões")
- **Issue:** #53
- **Tamanho (/maestro):** crítica (dados pessoais, RLS, migração de banco)
- **Autor / data:** Claude (executor s011b) — 2026-12-02

## Objetivo
Fechar três lacunas da fila de revisão da spec 011: (1) item `match_nome` decidido continua sem
`corretor_id`, e a anonimização do corretor aprovado não limpa o nome que veio da seguradora;
(2) a fila guarda telefone, e-mail, CPF bruto e observações em itens sem corretor, e a RLS deixa
comercial/administrativo lerem tudo direto no banco; (3) o "desfazer" da fila C (rota já existe)
não deixa rastro de auditoria e não tem prazo.

## Situação atual (código lido)
- `cruzamento.revisar_match` insere `match_nome` sem `corretor_id`; payload com `seguradora`,
  `codigo`, `nome_na_seguradora`, `candidatos[{corretor_id, score}]`, `cnpj_sugerido`,
  `observacao`, `candidatos_susep`.
- `revisao_gravar_vinculo` (0008a) grava vínculo e alias `aprovado` com o corretor escolhido,
  mas não atualiza `fila_revisao.corretor_id`. Fechamento `fechado_por_cnpj` também não.
- `corretores_anonimizar_vencidos()` limpa `fila_revisao` só `WHERE corretor_id = ANY(v_ids)` e
  `aliases_seguradora.nome_na_seguradora`: o `match_nome` resolvido mantém `nome_na_seguradora`.
- Itens sem corretor com dado pessoal: `sem_cnpj`/`cnpj_invalido` (`cnpj_bruto` — pode ser CPF —,
  `contato`, `observacoes`), `contato_sem_corretor` (`telefone`, `contato`, `corretora`),
  `duplicado` (`mantida`/`outra`).
- RLS `fila_revisao_ver` = `LEITURA` (gestor, administrativo, comercial). A API já filtra (só
  gestor: `GET /base-corretores/revisao`) e mascara o resumo (`consultas._texto_fila`).
- `POST /base-corretores/revisao/{id}/desfazer` existe (`consultas.desfazer` → `revisao_desfazer`),
  só gestor; 404 `item_inexistente`, 409 `decisao_final`/`alterado_depois`. Sem auditoria.

## Regras de negócio
1. **Item ligado ao corretor decidido.** Toda decisão de `match_nome` que grava vínculo
   (`aprovar`, `aprovar:<n>`, `trocar:<cnpj>`) grava `fila_revisao.corretor_id` = corretor
   escolhido, na mesma transação, dentro de `revisao_gravar_vinculo` (SECURITY DEFINER; o app
   não ganha `UPDATE (corretor_id)`). `fechado_por_cnpj` grava o corretor casado pelo CNPJ.
   `ignorar`/`nova` deixam `corretor_id` nulo.
2. **Desfazer devolve o item ao estado sem corretor.** `revisao_desfazer` zera `corretor_id` em
   `match_nome` (o item volta a ser "por nome").
3. **Anonimização segue o corretor e o alias.** `corretores_anonimizar_vencidos()` passa a
   trocar o payload por `{"anonimizado": <id>}` (e `antes`/`depois` = NULL) também em:
   a) `match_nome` cujo alias `(seguradora, codigo)` aponta para corretor anonimizado;
   b) itens abertos onde o corretor anonimizado aparece em `candidatos`: o candidato sai do
      array (os outros candidatos ficam; o item continua revisável).
4. **Leitura da fila por todos os papéis internos, sem máscara** (decisão do controlador, P2):
   gestor, comercial e administrativo leem a fila (RLS `fila_revisao_ver` = `LEITURA`, sem
   mudança) e `GET /base-corretores/revisao` devolve o resumo sem máscara de telefone, e-mail
   ou CPF. Justificativa do controlador: todos os papéis trabalham a fila. Decidir e desfazer
   continuam só do gestor. Portal/corretor externo segue sem acesso (RLS e allowlist). Logs
   continuam mascarados.
5. **Retenção** (P3):
   - Item **resolvido**: `antes`/`depois` apagados 90 dias após `resolvido_em` (o desfazer
     passa a responder `decisao_final`); payload trocado por `{"expurgado": <id>}` 2 anos
     após `resolvido_em`. `tipo`, `decisao`, `resolvido_por/em` ficam (estatística).
   - Item **aberto sem corretor** com dado pessoal (`sem_cnpj`, `cnpj_invalido`,
     `contato_sem_corretor`, `duplicado`): fechado como `expirado` (resolvido_por NULL) e
     payload expurgado 1 ano após `criado_em`. Itens abertos com corretor seguem a retenção do
     corretor (anonimização da spec 006).
   - Executa pela CLI `uv run python -m app.cli expurgar-fila-revisao` (operador,
     `crm_owner`), como `expurgar-auditoria` (spec 012), agendada com os demais expurgos.
     Imprime só a contagem. O desfazer também recusa (`decisao_final`) decisão com mais de
     90 dias mesmo antes do expurgo rodar.
   - O CHECK de `fila_revisao` passa a aceitar `decisao = 'expirado'` com `resolvido_por` NULL.
6. **Auditoria de decisão e desfazer** (P4): toda decisão (API, xlsx, regras/carga), todo
   desfazer e toda expiração gravam uma linha em `auditoria_revisao`, sem payload, pelo
   gatilho SECURITY DEFINER `fila_revisao_auditar` (AFTER UPDATE OF resolvido_em): cobre todos
   os caminhos sem dar EXECUTE ao `crm_app`. `revisao_gravar_vinculo` completa o
   `corretor_id` da linha `decidir` da mesma transação. Decisão `trocar:<11 dígitos>` (CPF)
   entra como `trocar:***`.
7. **Desfazer**: só o gestor; só item com `antes`/`depois` (decisão via API/xlsx dentro de 90
   dias); só se o estado atual do banco ainda é o `depois`; corretor anonimizado → 409.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| fila_revisao | (sem coluna nova) | | | backfill de `corretor_id` em `match_nome` resolvido; CHECK aceita `expirado` sem `resolvido_por`; RLS sem mudança (P2) |
| auditoria_revisao | id | bigint identity | não | PK |
| auditoria_revisao | tenant_id | uuid | não | FK tenants; RLS tenant + só gestor lê; escrita só função (padrão 0009) |
| auditoria_revisao | fila_id | bigint | não | sem FK (o item pode ser expurgado) |
| auditoria_revisao | tipo | tipo_revisao | não | |
| auditoria_revisao | acao | text CHECK (`decidir`,`desfazer`,`lote`,`expirar`) | não | |
| auditoria_revisao | decisao | text | sim | valor da decisão (`aprovar`, `trocar:<cnpj>`…); CNPJ é público, CPF nunca entra |
| auditoria_revisao | corretor_id | uuid | sim | corretor escolhido/afetado |
| auditoria_revisao | usuario_id | uuid | sim | NULL no expurgo pela CLI |
| auditoria_revisao | criado_em | timestamptz | não | índice (tenant_id, criado_em); retenção 5 anos |

**Migração 0010** (`down_revision = "0008a"`):
1. `CREATE OR REPLACE` de `revisao_gravar_vinculo`, `revisao_desfazer` (regras 1, 2, 6, 7) e
   `corretores_anonimizar_vencidos` (regra 3, mantendo o texto da 0008a mais os dois UPDATEs).
2. Backfill: `UPDATE fila_revisao f SET corretor_id = a.corretor_id FROM aliases_seguradora a
   JOIN seguradoras s … WHERE f.tipo='match_nome' AND f.resolvido_em IS NOT NULL AND
   f.corretor_id IS NULL AND a.status_revisao IN ('aprovado','auto') AND a.codigo =
   f.payload->>'codigo'`. Em seguida aplica a regra 3a nos já anonimizados.
3. `auditoria_revisao` (RLS FORCE, política `_funcoes` TO crm_owner, padrão 0004/0009) + gatilho
   `fila_revisao_auditar` (SECURITY DEFINER; `REVOKE ALL … FROM PUBLIC, crm_app, crm_auth`);
   entra no inventário de ACL da 0009 e no `expurgar-auditoria` (5 anos).
4. CHECK `fila_revisao_check` aceita `expirado` sem `resolvido_por` (RLS de leitura sem mudança, P2).
5. Função `fila_revisao_expurgar()` (só `crm_owner`) para a regra 5.
- **Reversível:** sim. Downgrade recria as funções da 0008a e o CHECK da 0008 (apaga antes os
  itens `expirado`, já sem dado pessoal), apaga `auditoria_revisao`, o gatilho e
  `fila_revisao_expurgar`. Backfill de `corretor_id` e payloads
  anonimizados/expurgados **não voltam** (perda intencional de dado pessoal; documentar).

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| POST | /base-corretores/revisao/{id}/desfazer | gestor | — | 204 | 403 papel; 404 `item_inexistente` (inclui outro tenant); 409 `decisao_final` (sem estado, >90 dias, `fechado_por_cnpj`, lote Q26/regra); 409 `alterado_depois` (estado mudou ou CHECK violado); 409 `corretor_anonimizado` |
| POST | /base-corretores/revisao/{id}/decisao | gestor | inalterado | inalterado | inalterado; passa a auditar |
| GET | /base-corretores/revisao | gestor, comercial, administrativo (P2) | inalterado | inalterado, resumo sem máscara (P2); sem `pode_desfazer` (P5: desfazer só no toast) | 403 corretor/portal |

Desfazer roda numa transação: trava item, alias, vínculos e corretor; compara `revisao_estado`
com `depois`; restaura; reabre; audita. Qualquer erro desfaz tudo (inclusive a auditoria).

## Telas
- Fila C: após decidir, toast "Desfeito em 90 dias" com botão **Desfazer** (já existe).
  Mensagens por código: `decisao_final` "Essa decisão não pode mais ser desfeita";
  `alterado_depois` "O cadastro mudou depois da decisão; ajuste na ficha";
  `corretor_anonimizado` "Corretor anonimizado". Comercial/administrativo veem a fila (P2),
  sem os botões de decidir/desfazer.

## Casos de borda
- Dois gestores desfazem o mesmo item ao mesmo tempo → o segundo espera o lock e recebe 409
  `decisao_final` (o primeiro zerou `antes`/`depois`).
- Desfazer depois de nova carga que mexeu no vínculo → 409 `alterado_depois`.
- `trocar:<cnpj>` para corretor que depois foi anonimizado → regra 3 limpa via `corretor_id`;
  desfazer → 409 `corretor_anonimizado`.
- Alias reaberto como `pendente` por código ambíguo (`soltar`) após a decisão → o item segue
  ligado ao corretor decidido; a anonimização usa `corretor_id` e o alias (os dois caminhos).
- Item `match_nome` com candidato anonimizado e um único candidato restante → continua aberto,
  sem pré-marcação (`pre_aprovar` vira false).
- Expurgo encontra item aberto de 1 ano com corretor → não mexe (regra só para sem corretor).
- Backfill encontra alias `rejeitado` ou sem `corretor_id` → item fica sem corretor (log de
  contagem na migração, sem valores).

## Permissões
- `fila_revisao`: SELECT por papel interno do tenant (P2); UPDATE (decisão) só gestor; INSERT só `crm_owner`.
- `revisao_desfazer`, `revisao_gravar_vinculo`: EXECUTE `crm_app`; checam papel gestor dentro.
- `auditoria_revisao`: sem privilégio para `crm_app`/`crm_auth`/`PUBLIC`; escrita só pela função;
  leitura por relatório do operador (`crm_owner`) — fora desta spec.
- `fila_revisao_expurgar`, `corretores_anonimizar_vencidos`: só `crm_owner`.

## Dados pessoais envolvidos
- Payload da fila: nome na seguradora, CPF/CNPJ bruto, telefone, e-mail, nome do contato,
  observações livres. Finalidade: trabalhar e decidir o item. Acesso: papéis internos do
  tenant, sem máscara (decisão do controlador, P2); decidir só gestor; portal nunca.
- Retenção: regra 5; anonimização: regra 3. Auditoria sem payload, sem CPF/telefone/e-mail.
- Logs: CLI e migração imprimem só contagens. Atualizar `docs/produto/lgpd.md` (tabela de
  auditorias + "Outras retenções").
- Dados reais nunca entram no repositório, em fixtures ou em prompts.

## Fonte de dados
- N/A (sem fonte nova). Fixtures anonimizadas existentes em `backend/tests/fixtures/base_corretores/`.

## Critérios de aceite
- **Dado** item `match_nome` aberto **quando** o gestor decide `aprovar:2` **então**
  `fila_revisao.corretor_id` = 2º candidato e há linha `decidir` em `auditoria_revisao`.
- **Dado** esse item decidido **quando** o gestor desfaz **então** vínculo e alias voltam ao
  estado anterior, o item reabre com `corretor_id` NULL e há linha `desfazer`.
- **Dado** o corretor aprovado num `match_nome` vencido para anonimização **quando** roda
  `corretores_anonimizar_vencidos()` **então** o payload do item é `{"anonimizado": id}`, sem
  `nome_na_seguradora`, e o alias tem `nome_na_seguradora` NULL.
- **Dado** item aberto com o corretor anonimizado entre os candidatos **quando** a anonimização
  roda **então** o candidato sai de `candidatos` e o item continua aberto.
- **Dado** usuário comercial ou administrativo **quando** chama `GET /revisao` **então** recebe a
  fila com telefone/CPF sem máscara (P2); **e** decidir/desfazer respondem 403.
- **Dado** usuário corretor (portal) ou de outro tenant **quando** lê `fila_revisao` como
  `crm_app` **então** vê 0 linhas; a rota responde 403.
- **Dado** gestor do tenant A **quando** desfaz item do tenant B **então** 404 e nada muda.
- **Dado** item decidido há 91 dias **quando** roda `expurgar-fila-revisao` e o gestor desfaz **então**
  409 `decisao_final`.
- **Dado** `contato_sem_corretor` aberto há 366 dias **quando** roda `expurgar-fila-revisao` **então** o
  item fica `expirado`, payload `{"expurgado": id}`, e a CLI imprime só contagens.
- **Dado** a 0010 aplicada **quando** roda `alembic downgrade 0008a` e `upgrade head` **então**
  ambos passam e as políticas/funções voltam ao estado de cada revisão.

## Testes que provam o isolamento
- `base_corretores/test_revisao_db.py`: SELECT em `fila_revisao` por papel (internos veem; corretor,
  sem papel: 0 linhas) e por tenant (gestor A não vê B).
- `base_corretores/test_revisao_db.py`: `revisao_desfazer` por não gestor → 42501; item de outro tenant → CR404.
- `test_auditoria_db.py`: `crm_app` não lê/insere/apaga `auditoria_revisao`; inventário de ACL.
- `base_corretores/test_anonimizar_db.py` (novo): regras 3a/3b com dois corretores fictícios (um anonimizado).
- `base_corretores/test_api.py`: rota desfazer 204/403/404/409 (três códigos) e corpo sem dado pessoal.
- Migração: up/down/up no banco do worktree.

## Decisões (Enzo, 02/12/2026)
- **P1:** sim — gravar `corretor_id` na decisão + backfill pelo alias.
- **P2 (decisão do controlador, contra a recomendação):** todos os papéis internos (gestor,
  comercial, administrativo) leem a fila com todos os dados, sem máscara de telefone/CPF.
  Justificativa: todos os papéis trabalham a fila. Portal/corretor externo continua sem acesso;
  logs continuam mascarados.
- **P3:** retenção aprovada (desfazer 90 dias; payload resolvido 2 anos; aberto sem corretor 1 ano).
- **P4:** `auditoria_revisao`, 5 anos.
- **P5:** desfazer só no toast.

## Fora do escopo
- Aba de itens resolvidos, relatório de auditoria, desfazer em lote.
- Mudança nos tipos de revisão ou no importador/cruzamento além de gravar `corretor_id`.
