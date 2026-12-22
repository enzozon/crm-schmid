# Ponto: presença, banco de horas e espelho mensal

Spec [021c](../specs/021c-ponto-e-espelho.md). Rotas para usuários internos (`gestor`, `administrativo`, `comercial`). Em todas as tabelas de ponto, a RLS mostra apenas o próprio titular ou, para o `editor_metas_ponto`, toda a equipe do tenant. O papel `gestor` sozinho não dá acesso ao ponto de colegas.

Códigos comuns: `401` sem sessão. `403` para operação proibida ao perfil ou `membro_id` alheio sem editor. `404` para ID inexistente, de outro tenant ou oculto pela RLS. `409` para conflito de estado ou versão, `request_id` reusado com outro pedido ou jornada estourada (> 16 h). `422` para entrada inválida.

### GET /ponto/presenca

Lista as jornadas do período (`de` e `ate`; por padrão, do dia 1 do mês até hoje) do `membro_id`, que por padrão é a própria sessão. A resposta também traz as jornadas de referência das datas sem ponto real e `pendentes`, o número de jornadas abertas há mais de 16 h.

**Resposta.** `200` · `Presenca`. Cada `Jornada` traz os quatro instantes, `versao`, `origem` (`batida`, `manual`, `correcao`, `legado_migrado`), `aberta`, `estourada` e `segundos` (trabalhados menos o almoço real ou o desconto padrão de 1 h).

### GET /ponto/banco

Banco de horas encadeado por semana ISO (segunda a domingo) até `ate`. Cada semana traz `trabalhado`, `esperado` (8h24 por dia útil vigente a partir de `max(início do ponto, active_from)`, sem débito fora da vigência, em feriado nacional ou em dia sem batida ainda não decidido como falta), `delta`, `saldo_abertura` e `saldo_final`, com os dias e os dias úteis vazios. O saldo de abertura soma a âncora consolidada e todos os deltas anteriores. Jornadas abertas e jornadas de referência não entram no cálculo. `sem_batida` lista os dias úteis sem jornada desde o início do ponto até ontem, com `decisao` (`abonado`, `falta` ou nulo) e `motivo`; `a_justificar` conta os que ainda não têm decisão.

### GET /ponto/participantes

O editor recebe os participantes ativos e os ex-participantes dos últimos 5 anos, com `pendentes` (alerta de jornada estourada) e `a_justificar` (dias sem batida à espera de decisão). Os demais usuários recebem só a própria linha, se participarem do ponto.

### GET /ponto/jornadas-longas

Somente o editor. Lista as jornadas fechadas com mais de 16 h de toda a equipe, das mais recentes para as mais antigas. É só um aviso: nenhum horário é alterado.

**Erros.** `403` sem editor.

### GET /ponto/eventos

Trilha auditada das batidas e correções do membro (`jornada_id` opcional): `acao`, `versao`, `origem`, `ator_id`, `motivo`, `antes` e `depois`. Retorna até 500 eventos, os mais recentes primeiro.

### POST /ponto/marcacoes

Batida do titular com o relógio do banco (`America/Sao_Paulo`). O corpo leva `acao` (`entrada`, `saida_almoco`, `volta_almoco` ou `saida`), `request_id` (8 a 80 caracteres) e `versao_esperada` (vazio na entrada; nas demais ações, a versão da jornada aberta). A `data_trabalho` é a data local da entrada. Até 16 h, a jornada aceita as batidas seguintes, mesmo depois da meia-noite.

**Erros.**
- `403` · Fora da vigência do ponto (inclusive ex-participante).
- `409` · Jornada já aberta ou já registrada na data, nenhuma jornada aberta, sequência impossível, versão obsoleta, `request_id` reusado com outro pedido ou jornada aberta há mais de 16 h (almoço e saída ficam bloqueados até a correção do editor; a entrada de um novo dia local continua liberada).

Repetir o mesmo `request_id` com o mesmo corpo devolve o resultado já gravado.

### POST /ponto/correcoes

Somente o editor. Sem `jornada_id`, lança um dia manual; com `jornada_id` e `versao_esperada`, corrige os horários. Exige `membro_id`, `entrada_em`, `saida_em`, o par de almoço opcional, `justificativa` (1 a 500 caracteres) e `request_id`. A saída no dia seguinte fica preservada.

**Erros.**
- `403` · Sem editor.
- `404` · Jornada ou membro inexistente ou oculto.
- `409` · Já existe jornada na data, sobreposição, versão obsoleta ou período consolidado.
- `422` · Horário no futuro, sequência impossível, mais de 16 h, almoço incompleto, correção sem mudança ou troca da data de trabalho.

**Efeitos.** Marca como pendentes de nova revisão o espelho já emitido do mês da data e, se a semana terminar no mês seguinte, também o desse mês. As revisões anteriores e os meses posteriores não mudam.

### POST /ponto/dias-sem-batida

Somente o editor. Decide um dia útil sem batida: `abonado` não gera hora devida; `falta` desconta 8h24. O corpo leva `membro_id`, `data`, `decisao` e `motivo` (1 a 500 caracteres). Cada decisão é gravada como linha nova, com autor e horário, e vale a última. Repetir o mesmo pedido não grava de novo.

**Resposta.** `200` · `DiaSemBatida` (`data`, `decisao`, `motivo`).

**Erros.**
- `403` · Sem editor.
- `404` · Membro inexistente ou oculto.
- `422` · A data não é um dia útil vigente já encerrado e sem jornada, ou falta o motivo.

**Efeitos.** Marcar ou desmarcar uma falta reabre os espelhos já emitidos do mês da data e do mês do domingo da semana.

### GET /ponto/exportacao

XLSX gerado em memória (`Cache-Control: no-store`) para `ano`/`mes`. Com `membro_id`, exporta um membro; sem ele, o editor exporta a equipe e os demais exportam só o próprio ponto. A coluna Tipo distingue `Batida`, `Carga administrativa` e `Jornada de referência`. A jornada de referência aparece só onde falta ponto real e não tem horas. Toda célula é gravada como texto, e os valores que começam (com ou sem espaços) por `=`, `+`, `-`, `@`, tab ou CR recebem o prefixo `'`.

### GET /ponto/fechamentos

Lista os espelhos do membro, com todas as revisões e a mais recente primeiro. `competencia` (`AAAA-MM`) é opcional. `vigente` indica a revisão mais recente não reaberta, que é a que o titular aceita.

### POST /ponto/fechamentos

Somente o editor, depois do fim do mês. O corpo leva `membro_id` e `competencia`. O espelho traz as jornadas do mês (`records`), as semanas cujo domingo cai no mês (`weeks`) e `weekly_balance`. Se a projeção de negócio (registros e semanas, sem considerar ordem nem campos técnicos, compatível com o `snapshot` legado da C4) for igual à da última revisão, devolve essa revisão sem invalidar o aceite. Caso contrário, emite a revisão seguinte.

**Erros.**
- `403` · Sem editor.
- `409` · Mês ainda não terminado ou jornada aberta ou estourada nas datas consideradas.
- `422` · Nenhum dia útil vigente e nenhuma batida no mês. Um participante vigente sem batidas gera espelho com `0h`.

### POST /ponto/fechamentos/{fechamento_id}/aceite

O titular, inclusive ex-participante, aceita a revisão vigente pela sessão do CRM, sem 2FA adicional. O aceite é idempotente.

**Erros.** `403` para quem não é o titular (inclusive editor). `404` para espelho oculto ou inexistente. `409` para revisão substituída ou reaberta.

## Operação

`uv run python -m app.cli anonimizar-ponto` roda como `crm_owner`, de forma manual e sem timer. Para competências fechadas há mais de 5 anos, o comando consolida os deltas semanais em `ponto_saldo_ancora`, preservando o saldo atual ao segundo. Também limpa justificativas, `antes`/`depois`, `request_id` e autoria das jornadas e dos eventos, e esvazia o documento dos espelhos, anulando titular, solicitante e signatário. Os totais agregados são mantidos.
