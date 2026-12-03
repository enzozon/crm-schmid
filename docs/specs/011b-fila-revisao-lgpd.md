# Spec 011b — Fila de revisão da base de corretores: vínculo do item, LGPD e desfazer

- **Status:** rascunho (aguarda aprovação do Enzo)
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
4. **Leitura da fila só pelo gestor** (recomendado, P2): RLS `fila_revisao_ver` passa a
   `SO_GESTOR`. Nenhuma outra tela lê a fila; CLIs rodam como `crm_owner`. Mascaramento em
   view fica desnecessário (o único leitor é quem decide e precisa ver o valor para decidir).
5. **Retenção** (P3):
   - Item **resolvido**: `antes`/`depois` apagados 90 dias após `resolvido_em` (o desfazer
     passa a responder `decisao_final`); payload trocado por `{"expurgado": <id>}` 2 anos
     após `resolvido_em`. `tipo`, `decisao`, `resolvido_por/em` ficam (estatística).
   - Item **aberto sem corretor** com dado pessoal (`sem_cnpj`, `cnpj_invalido`,
     `contato_sem_corretor`, `duplicado`): fechado como `expirado` (resolvido_por NULL) e
     payload expurgado 1 ano após `criado_em`. Itens abertos com corretor seguem a retenção do
     corretor (anonimização da spec 006).
   - Executa pela CLI `uv run python -m app.cli base-corretores expurgar-fila` (operador,
     `crm_owner`), agendada com os demais expurgos. Retorna só contagens.
6. **Auditoria de decisão e desfazer** (P4): toda decisão via API/lote e todo desfazer grava
   uma linha em `auditoria_revisao` pela função SECURITY DEFINER, sem payload.
7. **Desfazer**: só o gestor; só item com `antes`/`depois` (decisão via API/xlsx dentro de 90
   dias); só se o estado atual do banco ainda é o `depois`; corretor anonimizado → 409.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| fila_revisao | (sem coluna nova) | | | backfill de `corretor_id` em `match_nome` resolvido; RLS `_ver` só gestor |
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
3. `auditoria_revisao` + função `auditoria_revisao_registrar` (SECURITY DEFINER, só chamada pelas
   funções de revisão; `REVOKE ALL … FROM PUBLIC, crm_app, crm_auth`); entra no inventário de
   ACL da 0009 e no `expurgar-auditoria` (5 anos).
4. `DROP POLICY fila_revisao_ver; CREATE POLICY … USING (SO_GESTOR)`.
5. Função `fila_revisao_expurgar()` (só `crm_owner`) para a regra 5.
- **Reversível:** sim. Downgrade recria as funções da 0008a e a política `LEITURA`, apaga
  `auditoria_revisao` e `fila_revisao_expurgar`. Backfill de `corretor_id` e payloads
  anonimizados/expurgados **não voltam** (perda intencional de dado pessoal; documentar).

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| POST | /base-corretores/revisao/{id}/desfazer | gestor | — | 204 | 403 papel; 404 `item_inexistente` (inclui outro tenant); 409 `decisao_final` (sem estado, >90 dias, `fechado_por_cnpj`, lote Q26/regra); 409 `alterado_depois` (estado mudou ou CHECK violado); 409 `corretor_anonimizado` |
| POST | /base-corretores/revisao/{id}/decisao | gestor | inalterado | inalterado | inalterado; passa a auditar |
| GET | /base-corretores/revisao | gestor | inalterado | `ItemRevisao` ganha `pode_desfazer: bool` só nos itens resolvidos recentes (P5) | — |

Desfazer roda numa transação: trava item, alias, vínculos e corretor; compara `revisao_estado`
com `depois`; restaura; reabre; audita. Qualquer erro desfaz tudo (inclusive a auditoria).

## Telas
- Fila C: após decidir, toast "Desfeito em 90 dias" com botão **Desfazer** (já existe).
  Mensagens por código: `decisao_final` "Essa decisão não pode mais ser desfeita";
  `alterado_depois` "O cadastro mudou depois da decisão; ajuste na ficha";
  `corretor_anonimizado` "Corretor anonimizado". Comercial/administrativo não veem a aba.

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
- `fila_revisao`: SELECT e UPDATE (decisão) só gestor do tenant; INSERT só `crm_owner`.
- `revisao_desfazer`, `revisao_gravar_vinculo`: EXECUTE `crm_app`; checam papel gestor dentro.
- `auditoria_revisao`: sem privilégio para `crm_app`/`crm_auth`/`PUBLIC`; escrita só pela função;
  leitura por relatório do operador (`crm_owner`) — fora desta spec.
- `fila_revisao_expurgar`, `corretores_anonimizar_vencidos`: só `crm_owner`.

## Dados pessoais envolvidos
- Payload da fila: nome na seguradora, CPF/CNPJ bruto, telefone, e-mail, nome do contato,
  observações livres. Finalidade: o gestor decidir o item. Acesso: só gestor.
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
- **Dado** usuário comercial ou administrativo **quando** faz `SELECT * FROM fila_revisao` como
  `crm_app` **então** vê 0 linhas; **e** a rota `GET /revisao` responde 403.
- **Dado** gestor do tenant A **quando** desfaz item do tenant B **então** 404 e nada muda.
- **Dado** item decidido há 91 dias **quando** roda `expurgar-fila` e o gestor desfaz **então**
  409 `decisao_final`.
- **Dado** `contato_sem_corretor` aberto há 366 dias **quando** roda `expurgar-fila` **então** o
  item fica `expirado`, payload `{"expurgado": id}`, e a CLI imprime só contagens.
- **Dado** a 0010 aplicada **quando** roda `alembic downgrade 0008a` e `upgrade head` **então**
  ambos passam e as políticas/funções voltam ao estado de cada revisão.

## Testes que provam o isolamento
- `base_corretores/test_revisao_db.py`: SELECT/UPDATE em `fila_revisao` por papel (gestor vê; comercial,
  administrativo, corretor, sem papel: 0 linhas) e por tenant (gestor A não vê B).
- `base_corretores/test_revisao_db.py`: `revisao_desfazer` por não gestor → 42501; item de outro tenant → CR404.
- `test_auditoria_db.py`: `crm_app` não lê/insere/apaga `auditoria_revisao`; inventário de ACL.
- `base_corretores/test_anonimizar_db.py` (novo): regras 3a/3b com dois corretores fictícios (um anonimizado).
- `base_corretores/test_api.py`: rota desfazer 204/403/404/409 (três códigos) e corpo sem dado pessoal.
- Migração: up/down/up no banco do worktree.

## Perguntas para o Enzo
- **P1 — Ligar item ao corretor:** gravar `corretor_id` no item na decisão (e backfill)?
  *Recomendo sim*; seguir só o alias falha quando o alias é reaberto por código ambíguo.
- **P2 — Leitura da fila:** restringir SELECT ao gestor (RLS) ou view mascarada para todos?
  *Recomendo só gestor*: ninguém mais usa a fila e o gestor precisa do valor para decidir.
- **P3 — Retenção:** desfazer por 90 dias; payload de resolvido por 2 anos; aberto sem corretor
  expira em 1 ano? *Recomendo esses prazos*; o item expirado reaparece se a próxima carga
  trouxer a mesma linha.
- **P4 — Auditoria:** nova tabela `auditoria_revisao` (5 anos, padrão 0009)? *Recomendo sim*;
  `resolvido_por` some no desfazer e não registra quem desfez.
- **P5 — Tela:** desfazer só no toast logo após decidir, ou também numa aba "Resolvidos
  recentes"? *Recomendo só o toast agora*; aba fica para depois.

## Fora do escopo
- Aba de itens resolvidos, relatório de auditoria, desfazer em lote.
- Mudança nos tipos de revisão ou no importador/cruzamento além de gravar `corretor_id`.
