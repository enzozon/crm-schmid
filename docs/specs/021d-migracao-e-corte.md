# Spec 021d — C4 · Importação do dump e corte

PORTÃO 1 aprovado em 09/12/2026 (noite); revisão adversarial aplicada · #33 · Codex/agy · 09/12/2026. Depende da [021](021-metas-e-ponto.md) e de [C1](021a-modelo-e-acesso.md), [C2](021b-metas-e-vendas.md) e [C3](021c-ponto-e-espelho.md) homologadas. Somente Claude ou maestro manipula o dump real; Enzo fornece o arquivo, autoriza o corte e desliga o Supabase ao final.

## Ensaio

1. Exercitar o importador (`app.cli`, como `crm_owner`) em base isolada com dados fictícios. No início da C4, solicitar ao Enzo o dump se ausente em pasta privada fora do Git (ex.: `~/dados/metas/`). Proibir dados reais em fixture, teste, log, commit, PR, issue ou prompt a outro executor.
2. Restaurar cópia privada isolada, verificar integridade e inventariar esquema efetivo e objetos manuais (012–015: intervalo de almoço, referência, banco semanal e espelho), sem reaplicar SQL manual apenas pela falta de tabela de controle.
3. **Mapa de identidades e contas históricas inativas:** validar mapa explícito de `profile_id` e UUID de Supabase Auth (`actor_user`, `requested_by`, `signed_by`) para `usuarios` do mesmo tenant no CRM. Para ex-colaboradores ou atores históricos sem conta ativa ou com e-mail fora de `DOMINIO_EMAIL_INTERNO` (filtro exclusivo do convite HTTP da [spec 005](005-autenticacao.md)), provisionar previamente pela CLI (`crm_owner`) **contas históricas inativas** (`ativo = false`, `senha_hash = NULL`, sem convite e sem sessão possível, com `metas_usuarios` `comercial_ativo = false` quando aplicável). Nunca atribuir eventos históricos à conta do operador nem migrar senhas/sessões Supabase; identidade ausente ou ambígua aborta a carga.
4. **Carga integral e compatibilidade dos recibos com a C3:** importar configuração/vigências, metas, desafios, atividades, vendas e leituras de acumulado; em seguida pontos, eventos, jornadas de referência, cargas administrativas e recibos de todas as revisões, preservando UUIDs, ordem, timestamps, atores e FKs compostas (`seguradora_codigo` validado contra `seguradoras.codigo`). Conservar o JSONB original dos recibos aceitos estritamente imutável com `origem = 'legado_migrado'`, validando no ensaio que a projeção de negócio da [C3](021c-ponto-e-espelho.md) os reconhece como vigentes (`vigente = true`) sem falso-positivo estrutural, só exigindo nova revisão se uma jornada daquele período sofrer edição pós-corte.
5. **Idempotência, conciliação e ajuste auditado de `active_from`:** repetir o mesmo dump em área isolada mantém IDs, contagens e somas; conflito aborta a promoção. Conciliar origem × destino por competência e titular: contagem/centavos de vendas por seguradora, leituras e totais por corte/produto, segundos de saldo semanal, revisões/estados e integridade dos recibos aceitos, além de referência, cargas administrativas e eventos. Para o salto entre o saldo congelado nos recibos legados e o saldo recalculado pela correção P1 de `active_from`, emitir demonstrativo por membro `(saldo_legado, saldo_recalculado_C3, delta_active_from)`: recibos aceitos permanecem intactos como prova histórica, o banco corrente opera com o cálculo corrigido (registrando evento/âncora auditada da transição quando autorizado no termo do corte) e **qualquer diferença de segundos fora da fórmula exata de `active_from` bloqueia o corte**.

## Mapeamento do ponto legado

O dump traz o esquema `app_private` com seis tabelas `presence_*`. O `metas-importar-legado` lê os blocos COPY delas como faz com `public` e grava na ordem do item 4: configuração e vigências, metas, jornadas, eventos, jornadas de referência e recibos. O mapeamento segue o esquema real do dump, com os CHECKs. Toda coluna sem destino aparece como aviso no relatório, só com o nome dela. Toda coluna obrigatória ausente vira pendência e bloqueia a gravação.

**Identidades.** `profile_id`/`actor_profile` (texto) → `profiles.id` → `metas_usuarios.codigo_comercial` → `usuarios.id`, o mesmo mapa das metas. `actor_user`/`requested_by`/`signed_by` (UUID do Supabase Auth) → `profiles.user_id` do dump → mesmo caminho. Se faltar perfil, código ou usuário, é pendência. UUID de Auth em mais de um perfil também é pendência, e `actor_user` e `actor_profile` apontando para pessoas diferentes também.

**Conta histórica inativa.** Um ator do legado sem conta ativa no CRM recebe uma conta histórica pelo comando `uv run python -m app.cli metas-conta-historica --tenant <id> --codigo <código> --nome <nome>` (`crm_owner`). Isso vale para ex-colaboradores e para a conta administrativa/suporte. O comando é idempotente. A conta tem e-mail não roteável `<código>@legado.invalid` (RFC 2606), papel `comercial` (o interno mais restrito), `ativo = false` e `senha_hash = NULL`. Não recebe convite, redefinição nem sessão. O `metas_usuarios` sai com `codigo_comercial = <código>`, `comercial_ativo = false` e sem editor. O importador casa o perfil legado por esse código. O perfil legado `thiago` não é pessoa da equipe: é a conta administrativa/suporte usada pelo Enzo, que não bate ponto e vê o ponto de todos. Repetir o comando com outro `--nome` mantém o nome e avisa "já existia, nome mantido". Uma execução simultânea espera a outra (`ON CONFLICT`), e um conflito restante sai como recusa clara. `metas-vincular-usuario` recusa `--comercial on` e `--editor on` para essa conta. O domínio reservado é comparado normalizado (NFKC, minúsculas, sem espaços nem ponto final). A conta inativa não passa em login, TOTP, preview ou aceite de convite, redefinição de senha pela CLI nem `resetar-2fa`. O backend recusa com `422 conta_historica` qualquer reativação, alteração, convite, reemissão ou redefinição de acesso de e-mail `@legado.invalid`, mesmo para gestor e sem `DOMINIO_EMAIL_INTERNO`. Nenhuma rota troca e-mail. A tela de usuários mostra o selo "Histórica (legado)" e nenhuma ação. Para que seus eventos não caiam na conta do operador, rodar antes da carga `metas-conta-historica --tenant <id> --codigo thiago --nome "Suporte Metas (legado)"`.

| Legado (`app_private`) | CRM (C1/C3) | Regra |
|---|---|---|
| `presence_settings.singleton`, `enabled` | — | Sem destino: no CRM o ponto vale por vigência. Aviso: conferir `metas_programa_datas.inicio_ponto` |
| `presence_members.profile_id` | `metas_vigencias.usuario_id` (`tipo = 'ponto'`) | mapa de identidades |
| `presence_members.active_from` | `metas_vigencias.active_from` | igual |
| `presence_members.active` | `metas_vigencias.active_until` | `t` → `NULL`. `f` exige uma vigência encerrada já cadastrada no CRM, porque o legado não guarda a data de saída; sem ela, é pendência. Uma vigência do CRM que difere do legado também é pendência |
| — | `metas_vigencias.id`, `criado_por` | id `uuid5` (tenant, perfil); `criado_por` = o próprio membro, porque o legado não guarda autor (aviso no relatório). **Decisão do Enzo, 11/12/2026** |
| `presence_records.id` | `ponto_jornadas.id` | preservado |
| `presence_records.profile_id` | `ponto_jornadas.usuario_id` | mapa de identidades |
| `presence_records.business_date` | `ponto_jornadas.data_trabalho` | igual. O gatilho da C3 exige a data local da entrada; se divergir, é pendência |
| `presence_records.check_in_at` | `ponto_jornadas.entrada_em` | igual |
| `presence_records.lunch_out_at` | `ponto_jornadas.almoco_saida_em` | igual |
| `presence_records.lunch_in_at` | `ponto_jornadas.almoco_volta_em` | igual |
| `presence_records.check_out_at` | `ponto_jornadas.saida_em` | igual. Jornada aberta entra aberta (a C3 permite encerrar dentro do teto) |
| `presence_records.version` | `ponto_jornadas.versao` | igual |
| `presence_records.source` | `ponto_jornadas.origem`, `criado_por` | `point` → `batida` com `criado_por` = membro. Qualquer `source` diferente de `point` (no esquema, `administrative_import`) → `legado_migrado` (carga administrativa), com `criado_por` nulo e aviso. **Decisão do Enzo, 11/12/2026** |
| `presence_records.lunch_required` | `ponto_jornadas.almoco_fallback` | `not lunch_required`: sem almoço obrigatório, a jornada sem intervalo desconta 1 h (regra da criação). Valor nulo ou inválido é pendência |
| `presence_events.id` (bigint) | `ponto_eventos.id` | preservado (`OVERRIDING SYSTEM VALUE`). Na aplicação, a sequência avança até o maior id |
| `presence_events.record_id` | `ponto_eventos.jornada_id` (+ `usuario_id`, `data_trabalho` da jornada) | Jornada fora do dump é pendência |
| `presence_events.actor_user`/`actor_profile` | `ponto_eventos.ator_id` | mapa de identidades. Em `administrative_import` os dois são nulos no legado. O evento entra sem ator, o que a C3 aceita em `origem = 'legado_migrado'`, sem exigir outro ator |
| `presence_events.request_id` | `ponto_eventos.request_id` | UUID como texto |
| `presence_events.operation` | `ponto_eventos.acao` | Todos os valores do CHECK legado: `check_in`→`entrada`, `lunch_out`→`saida_almoco`, `lunch_in`→`volta_almoco`, `check_out`→`saida`, `adjust`→`correcao`, `manual`→`manual`, `administrative_import`→`manual` (carga administrativa) |
| `presence_events.occurred_at` | `ponto_eventos.em` | igual |
| `presence_events.reason` | `ponto_eventos.motivo` | igual (obrigatório no legado em `adjust`, `manual` e `administrative_import`) |
| `presence_events.before_record`/`after_record` | `ponto_eventos.antes`/`depois` | JSONB intacto. `versao` = `after_record.version`; se faltar, é pendência |
| `presence_events.request_payload` | — | sem coluna no CRM (aviso) |
| — | `ponto_eventos.origem`, `pedido_hash` | `legado_migrado`, nulo |
| `presence_reference_days.business_date` | `ponto_jornadas_referencia.data` + `usuario_id` | O legado guarda só datas globais (dias úteis de 01/01 a 30/11/2026). A C3 guarda uma linha por membro e data. Cada data vira uma linha para cada membro de `presence_members` vigente nela segundo `ponto_vigencias()` da C3. id `uuid5` (tenant, perfil, data). A C3 já só exibe a referência onde falta ponto real |
| — | `ponto_jornadas_referencia.entrada`/`almoco_saida`/`almoco_volta`/`saida` | O dump não traz os horários presumidos do legado; ficavam no `presence.js`. Padrão **08:00, 12:00, 13:00, 18:00** (entrada, saída e volta do almoço, saída), por **decisão do Enzo de 11/12/2026**. O operador pode sobrescrever com `--referencia entrada,almoço_saída,almoço_volta,saída` (HH:MM crescentes; almoço opcional, em par) |
| `presence_month_receipts.profile_id` | `ponto_fechamentos.usuario_id` | mapa de identidades |
| `presence_month_receipts.month_start` | `ponto_fechamentos.competencia` | igual |
| `presence_month_receipts.revision` | `ponto_fechamentos.revisao` | todas as revisões. id `uuid5` (tenant, perfil, mês, revisão) |
| `presence_month_receipts.snapshot` | `ponto_fechamentos.documento` | JSONB original intacto, com `origem = 'legado_migrado'`. A projeção C3 (`ponto.projecao`) o reconhece como vigente |
| (do `snapshot`) | `segundos_trabalhados`, `saldo_semanal_segundos` | lidos do JSONB (`worked_seconds`/`segundos_trabalhados`, `weekly_balance`/`saldo_semanal`), sem recálculo. Sem eles, é pendência |
| `presence_month_receipts.requested_at`/`requested_by` | `solicitado_em`/`solicitado_por` | mapa de identidades (Auth) |
| `presence_month_receipts.signed_at`/`signed_by` | `assinado_em`/`assinado_por` | mapa de identidades (Auth) |

**Valores malformados.** Inteiro ou JSON inválido (`version`, `revision`, `after_record`, `snapshot`) é pendência, que cita tabela e coluna mas não o valor. Total do recibo ausente ou que não é inteiro também é pendência, nunca 0.

**Efeitos fora da transação.** As tabelas gravadas (`metas_*`, `metas_vigencias`, `ponto_*`) só têm gatilhos `BEFORE` e advisory locks da própria transação. Não há NOTIFY, outbox nem chamada externa. O ensaio não consome sequência, porque os ids vêm do dump (`ponto_eventos` com `OVERRIDING SYSTEM VALUE`), e o `setval` só roda ao aplicar.

**Idempotência.** O mesmo id no mesmo tenant com todas as colunas mapeadas iguais conta como "iguais". Id com dados diferentes, id de outro tenant, violação de restrição ou erro de gatilho da C3 é pendência. Com pendência, nada é gravado.

**Pendência do corte (não bloqueia a carga).** O demonstrativo `(saldo_legado, saldo_recalculado_C3, delta_active_from)` por membro não está implementado. O dump não traz a fórmula do saldo legado nem as chaves do saldo congelado no `snapshot`. O saldo legado só fica congelado nos recibos (`presence_month_receipts`). Com recibos legados, o relatório do importador lista essa pendência, que precisa ser resolvida antes do corte. Com 0 recibos, não há saldo congelado nem delta de `active_from` a conciliar. Nesse caso o relatório imprime `demonstrativo: não se aplica (0 recibos legados)` e não gera a pendência do corte. O ensaio real de 11/12/2026 leu 0 recibos.

## Corte e recuperação

Escolher dia útil diferente do dia 1. O legado permanece operacional até a C4. Conferir ausência de ponto aberto e de espelho pendente, colocar o legado em **somente leitura**, repetir a verificação e extrair o dump final. Se alguma pré-condição falhar, reabrir o legado e remarcar. Gerar backup restaurável do CRM, executar a importação e validar a conciliação completa antes de abrir a escrita no CRM.

Se a validação falhar **antes** de abrir a escrita no CRM, descartar a carga isolada e devolver a escrita ao legado. **Depois que a escrita de Metas e Ponto abre no CRM, o corte é estritamente unidirecional (sem exportador reverso para o Supabase):** nunca reabrir escrita no legado; qualquer incidente pós-abertura é tratado por correção no CRM ou restauração do backup do CRM. Validar por papel indicadores, batida e leitura de recibo migrado. Manter o Supabase em modo somente leitura por 30 dias para consulta histórica; ao fim do prazo, Enzo o desliga (liberando a [C5](021e-acumulado-bradesco.md) logo após o corte).

**Pronto quando** o ensaio com ex-colaborador inativo fora do domínio interno, a compatibilidade da projeção C3 sobre recibo legado, a reconciliação matemática do delta de `active_from` e a repetição idempotente passarem, Enzo aprovar o corte unidirecional e estiverem registrados data e responsável pelo desligamento de 30 dias (sem dados pessoais nos relatórios operacionais).
