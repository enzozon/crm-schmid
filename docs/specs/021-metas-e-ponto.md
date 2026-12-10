# Spec 021 — Metas, comissão de metas e Ponto no CRM

- **Status:** rascunho para o PORTÃO 1
- **Issue:** #33 (MVP 4)
- **Tamanho (/maestro):** crítica
- **Autor / data:** Codex — 2026-12-09

## Objetivo

O comercial acompanha produção, metas e ponto com sua conta do CRM. A equipe passa a consultar uma única fonte de resultados. Até o corte C4, o Metas continua sendo o sistema de registro operacional.

## Fonte de dados e compatibilidade

A referência funcional é o deploy `84a63543` de 08/12. A produção difere do HEAD de referência em `app.js`, `index.html`, `presence.js` e `styles.css`. O relatório de estabilização conferiu o artefato publicado. As migrations 012–015 foram aplicadas à mão, sem tabela de controle. A sequência SQL 001–015 explica a evolução, mas só o dump confirma esquema, vínculos, vigências e cargas efetivos no corte. O seed descreve perfis e metas iniciais, não o histórico de produção.

O glossário, README, guia, auditoria, relatórios de estabilização, procedimentos de recuperação, modelos e testes do legado orientam os contratos abaixo. A reescrita substitui Supabase Auth, RLS e RPCs pela sessão CRM, políticas do PostgreSQL 16 e serviços do backend. O cliente só apresenta resultados e coleta entradas.

## Modelo de dados

A **competência** é o mês comercial. A meta estabelece o alvo, a venda ou leitura acumulada determina o realizado e o ponto registra a jornada da pessoa. O ponto e a venda compartilham o vínculo individual, mas seguem calendários de fechamento independentes. Relações propostas abaixo. Todas incluem inquilino, FKs compostas no mesmo inquilino e RLS.

| Entidade | Identidade e campos essenciais | Invariante |
|---|---|---|
| Usuário e vínculo comercial | UUID do usuário CRM, código comercial textual opcional, único no inquilino | O código estável identifica o titular em arquivos e históricos, independentemente de login ou nome. Editor é permissão individual. |
| Configuração | vínculos com seguradora/produto, habilitação de acumulado, participante de ponto e início de vigência (date), datas de início do programa | Alterações têm autor, vigência e histórico. Desativação preserva períodos anteriores. |
| Meta financeira | comercial, seguradora, competência (primeiro dia), valor decimal, divisor diário, week4, ativa | Uma revisão vigente por chave e mês. Inativação com efeito a partir da competência aberta. |
| Desafio e atividade | UUID, titular, tipo, prazo, alvo, eventos datados de contato, visita ou conclusão, observação opcional | Atividade pertence ao comercial. Janela e deduplicação dependem do tipo. |
| Venda individual | UUID, seguradora, id_venda textual, titular, data, valor positivo, produto opcional | Unicidade de seguradora e ID no inquilino, inclusive entre comerciais. |
| Acumulado de produção | titular, seguradora, data de corte, produtos e respectivos totais decimais | Fotografia completa do mês até a data. Uma leitura por corte. Deltas representam movimento. |
| Ponto e evento | UUID, membro, data local da entrada, quatro instantes, versão, origem, ator, request_id, motivo, antes/depois | Instantes de uma jornada permanecem juntos, inclusive após meia-noite. Auditoria acompanha batida, carga administrativa e correção. |
| Jornada de referência | membro, data, horários presumidos | Exibir origem no histórico e no Excel. Ponto efetivo prevalece e só jornada efetiva fechada entra no saldo. |
| Banco de horas e espelho | saldo derivado por semana, espelho por membro/mês/revisão, documento congelado, remetente, signatário e instantes | Aceite confirma uma versão específica pela conta individual. Revisões anteriores preservadas. |

C1 cria vínculos e configuração. C2 e C3 acrescentam tabelas e consultas por competência/membro. Ensaiar upgrade e downgrade em banco descartável. Depois de C4, recuperação de dados depende de backup e reconciliação das escritas posteriores.

## Permissões

| Capacidade | Quem pode exercer |
|---|---|
| Administrar usuários no CRM | Gestor pela spec 005. Thiago, Lucas, Hevelyn e Elder recebem **gestor no CRM inteiro**, inclusive envio real à Excelsior, dados bancários, disparo de coleta Bradesco e gestão de usuários. |
| Criar, editar e remover metas e desafios de qualquer comercial | Editor de metas e ponto, concedido apenas a Thiago, Enzo e suporte. Remoção preserva o histórico. Proposta para C1: editor também administra a configuração funcional. |
| Editar meta própria, registrar atividades, importar vendas próprias e consultar equipe comercial inteira | Usuário com código comercial (inicialmente lucas, hevelyn, elder). O servidor deriva o titular da sessão e confere o código de cada linha. |
| Bater ponto, exportar e aceitar espelho próprio | Comercial habilitado para ponto na vigência. Aceite usa login individual CRM sem desafio de 2FA adicional. |
| Lançar ponto manual, corrigir ponto, ver auditoria da equipe de ponto e solicitar aceite | Editor. Lançamentos e correções exigem justificativa. Papel gestor por si só não concede correção. |

Equipe comercial dá acesso aos indicadores de produção. O detalhe de ponto, exportação, observações individuais e assinatura têm controles próprios. Toda tabela nova usa ENABLE e FORCE RLS. A aplicação usa crm_app com tenant e usuário da sessão, e as migrações usam crm_owner. Testar acesso direto às rotas, identificador alheio e troca de inquilino inclusive em agregados.

## Regras de negócio e testes de paridade

O relógio do banco em America/Sao_Paulo fixa hoje, competência e transições. O backend calcula os números e o estado de cor para todas as telas, inclusive histórico, detalhamento e exportação. Critérios para regressão com dados sintéticos:

| Regra legada | Caso a demonstrar no CRM |
|---|---|
| Carry-forward | Para cada comercial/seguradora escolher a última revisão até o mês. Na virada, conservar alvo ativo e zerar realizado. Revisão inativa interrompe a herança sem apagar mês anterior. |
| Alvos e janelas | Meta diária = mensal/divisor arredondada a centavos. Marcos financeiros acumulam desde o dia 1 até 7, 14, 21 ou último dia, com alvo de 25/50/75% ou week4. Somar realizado somente até a data consultada, mesmo quando o marco termina depois. Atividades da semana comercial usam o início do bloco. Testar dias 7/8, 14/15, 21/22 e fevereiro. |
| Importação | CSV UTF-8 separado por ponto e vírgula, colunas data, seguradora, comercial, id_venda, valor e produto. Aceitar layout antigo sem produto e preservar classificação anterior na atualização. Prévia classifica novos, alterados e iguais. Confirmar sob trava transacional compartilhada por vendas e acumulado, revalidando dono, datas velha e nova, duplicatas e origem. Uma linha inválida desfaz o lote. Nenhuma venda futura. No dia 1 só o último dia anterior ainda recebe arquivo atrasado. |
| Realizado por produto | Incluir venda de seguradora sem meta e carteira com produtos zerados. Sem classificação aparece em “Sem produto informado”. Somar o detalhe em centavos no mesmo recorte da tabela. |
| Acumulado | Ordenar leituras por corte, separar titular/seguradora/mês, subtrair por produto inclusive quedas. Dia 1 parte de zero. Primeira leitura tardia é saldo inicial mensal, sem venda diária nem avanço de desafio. Lacuna concentra delta na leitura seguinte. Reenvio do corte substitui a fotografia. Proibir venda individual e acumulado no mesmo escopo e competência, inclusive sob concorrência. |
| Comissão de metas | 0,15% sobre a soma mensal do comercial, incluindo saldo inicial e seguradoras sem alvo. Arredondar uma vez ao centavo. Filtros de dia/semana não alteram comissão. O repasse do módulo Comissões (MVP 3) tem regra e decisão próprias. |
| Recorrência | Base de 10 contatos/dia e 5 visitas/semana (segunda a domingo), corretora distinta normalizada por período/tarefa. Após primeiro período com atividade, falha acrescenta exatamente 1 no seguinte, inclusive vazio. Com adicional, cumprir apenas a base mantém +1, cumprir o ajustado restaura a base. Cartão continua disponível. |
| Desafios | Entre início e fim inclusivos e até a data de consulta, somar produção financeira sem saldo inicial, contar contatos distintos vinculados ao desafio ou registrar uma conclusão simples. Testar evento de outro titular e fora do prazo. |
| Cores | Percentual calculado em centavos e truncado a duas casas. Alvo zero aparece como “Sem meta”. Verde a partir de 100%, amarelo de 90% a menos de 100%, laranja acima de 80% e abaixo de 90%, vermelho até 80%. Testar os limites e seus vizinhos. A tela também informa percentual em texto. |

Portar os três vetores de `tests/model/metas.test.mjs` para testes do serviço: leituras sintéticas fora de ordem de 120 e 180 dão 180 no mês e zero no primeiro dia tardio, comissão de 18.000 e 1.000 centavos dá R$ 0,27 e R$ 0,02. Contatos e visitas recuperam a base após atingir o alvo ajustado. CSV preserva ID textual com zeros e produto e sinaliza repetição e código alheio. Complementar com os limites acima. Usar os cenários de `tests/db/` e `tests/browser/` para atomicidade, concorrência em duas abas, permissões, exportação e logout.

## Contrato da API proposto

Prefixos internos autenticados. Escritas usam o ator da sessão. Identificadores de membro em operações gerenciais são validados no servidor.

| Método e recurso | Entrada → saída | Autorização e falhas esperadas |
|---|---|---|
| GET/PATCH /metas/configuracao | vigências e vínculos → configuração validada | Editor altera configuração funcional. Concessão de papel segue administração separada. |
| GET /metas/relatorio | competência, período, titular/seguradora → realizado, alvos, produtos, comissão autorizada, estado | Visões individual/equipe conforme matriz. Falha de leitura retorna erro recuperável. |
| POST/PATCH/DELETE /metas/metas e /metas/desafios | titular, valores ou prazo → versão vigente | Editor gere ambos. Comercial altera apenas meta própria. Competência fechada recusa alteração. |
| POST /metas/atividades | tipo, data, referência → evento | Comercial próprio. Validar prazo e duplicidade. |
| POST /metas/importacoes e POST /metas/importacoes/{id}/confirmar | arquivo e mapeamento → prévia → contagens gravadas | Comercial próprio. Limite de arquivo, conflito de origem e lote inválido distintos. |
| GET /ponto/presenca, /ponto/banco, /ponto/exportacao | período e membro → jornadas, saldo ou XLSX | Próprio ou editor, aplicando escopo também ao arquivo. |
| POST /ponto/marcacoes ou /ponto/correcoes | ação, request_id, versão esperada, horários/motivo no manual → registro e versão | Titular bate; editor lança/corrige. Retry idêntico retorna o resultado, payload divergente conflita. |
| GET/POST /ponto/fechamentos e POST /ponto/fechamentos/{id}/aceite | mês e membro → espelho; revisão → recibo | Editor envia, titular assina a revisão atual. |

401 sem sessão, 403 para operação sem permissão, 404 para registro fora do escopo de consulta, 409 para conflito de estado/versão e 422 para entrada inválida. Linhas inválidas indicam posição e campo sem reproduzir dados pessoais.

## Telas e configuração

No frontend interno, tema Grafite Pro. **Metas** oferece Minhas metas, Equipe, Histórico, Relatório mensal e Importar vendas. Relatório abre na última competência fechada, permite consultar a atual e marca o mês anterior “Em fechamento” no dia 1. **Ponto** oferece Presença, Banco de horas e Fechamento mensal. Estados de carregamento, período vazio e consulta falha têm mensagens distintas e ação de tentar novamente.

Na configuração, selecionar quem usa acumulado (hoje Lucas), quem participa do ponto e desde quando (hoje Lucas e Hevelyn), carteira de produtos por comercial, seguradoras do cadastro CRM e datas de início/referência hoje fixas em 2026. Preservar versões aplicáveis ao histórico.

## Casos de borda e critérios de aceite da auditoria

| Fase | Cenário e resultado verificável |
|---|---|
| C2 · P1 | Excel com cabeçalho na primeira linha ou na linha 60 e 5.000 vendas importa integralmente. 5.001/5.002 vendas reais disparam erro explícito antes da confirmação. Formatação/linhas vazias ao fim não contam. |
| C3 · P1 | Participante que começa no meio da semana ou no fim de semana não recebe débito anterior a active_from. Usar a mesma meta proporcional aos dias úteis vigentes no painel, saldo e espelho, inclusive semana sem registro. |
| C2/C4 · P2 | Mesma chave canônica de produto em parser, banco e relatório. Detectar variantes de caixa/acento no lote e colisões do dump antes de gravar; nenhum segmento desaparece silenciosamente. |
| C2 · P2 | Uma planilha sintética com 1,005 produz o mesmo centavo na conversão e na importação, com regra decimal única proposta na pergunta 11. Conferir segmentos contra a linha Total na coluna escolhida. |
| C3 · P2 | Comparar projeção versionada dos campos de negócio (horários, origem relevante, totais, semanas e saldo). Campo técnico novo ou reordenação não invalida aceite. Correção material exige nova revisão sem substituir o documento aceito. |
| C2 · P2 | Falha ao consultar produção/acumulado exibe erro e permite retentar; apenas consulta bem-sucedida sem movimento produz zero. |
| C1–C4 · operação | Autoria depende de sessão individual; verificar convites, acesso cruzado, restauração e rastreabilidade das migrações. Distribuir pelo pipeline do CRM sem dependência do CDN do piloto. |

## Dados pessoais envolvidos e retenção

Titular, códigos, marcações, justificativas, corretoras contatadas e autoria servem à operação e à conferência individual. Logs técnicos registram identificadores de operação e contagens; fixtures são fictícias. Ponto identificável por **cinco anos**, depois anonimizar, incluindo auditoria, justificativas, exportações armazenadas e cópias dos espelhos sob controle do CRM. Confirmar com contador/jurídico no PORTÃO 1 o prazo e marco inicial. Proposta: contar do fechamento da competência e documentar tratamento dos backups. Preservar o documento aceito imutável durante a retenção; ao expirar eliminar a cópia identificada e conservar apenas agregados anônimos. Testar a fronteira com relógio controlado.

## Plano de entrega, migração e corte

Uma issue de implementação e um PR por fase após aprovação do PORTÃO 1, vinculados à #33. Maestro coordena, Claude implementa as telas, Codex revisa e Enzo aprova o corte e o merge crítico.

| Fase e spec | Responsável | Dependências | Tarefas e critério de pronto |
|---|---|---|---|
| [C1 — Modelo e acesso](021a-modelo-e-acesso.md) | Executor CRM (backend) e Claude (tela) | Portão 1, 005, cadastro de seguradoras | Vínculos, editor, configuração e RLS homologados com gestor sem editor e dois inquilinos. |
| [C2 — Metas e vendas](021b-metas-e-vendas.md) | Executor CRM e Claude (telas) | C1 | Motor financeiro, atividades, importação e relatórios com paridade em centavos e aceite dos casos P1/P2. |
| [C3 — Ponto](021c-ponto-e-espelho.md) | Executor CRM e Claude (telas) | C1, após C2 na fila | Batidas, banco, Excel, espelhos e anonimização validados no relógio do banco, inclusive retry concorrente. |
| [C4 — Migração e corte](021d-migracao-e-corte.md) | Claude ou maestro opera o dump; Enzo autoriza corte e desliga legado | C1–C3 homologadas, dump e mapa de identidades | Ensaio restaurável, reconciliação assinada, corte em dia útil diferente de 1, sem ponto aberto nem espelho pendente. Legado somente leitura por 30 dias. |
| [C5 — Acumulado automático](021e-acumulado-bradesco.md) | Executor CRM e operador da coleta, com validação do gestor | C4, coleta 016, origem e coluna confirmadas | Semana de totais conciliada com upload antes de desligar o manual Bradesco no escopo validado. CSV/Excel continua nas demais seguradoras. |

C4 preserva UUIDs, eventos, jornada de referência, cargas administrativas e recibos aceitos sem recálculo. Mapeia actor_user, requested_by e signed_by às contas CRM, confere contagens e totais por competência para vendas, acumulado, saldo semanal e aceites. Dump fora do Git, manipulado somente por Claude ou maestro. Se faltar, solicitar ao Enzo no início da fase.

## Perguntas de negócio do Metas

A coluna central descreve o legado até decisão no PORTÃO 1. Nos defeitos de integridade, a última coluna indica como cumprir o critério de aceite antes de liberar o CRM.

| Nº e pergunta ao Enzo | Comportamento atual | Recomendação para decisão |
|---|---|---|
| 1. Qual a primeira competência real? | Novembro/2026 é o início provisório usado no piloto. | Confirmar o primeiro mês com carga efetiva no dump e gravar a data na configuração. |
| 2. Como usar a referência geral de R$ 2,95 mi e a soma individual de R$ 3 mi? | Equipe usa a soma individual; a referência da planilha não compõe o cálculo. | Manter a soma como denominador e só exibir referência geral separada se o gestor definir sua finalidade. |
| 3. Fixar dias 7/14/21/fim e percentuais 25/50/75/100? | São os marcos do piloto, com week4 gravado na meta. | Manter os marcos e validar em fevereiro e nos meses de 31 dias. |
| 4. Week4 pode diferir da mensal? | Modelo lê week4 próprio; tela grava o mesmo valor que a mensal. | Usar mensal para novas metas e preservar divergências históricas identificadas na migração. |
| 5. Divisor 19/20 manual ou calendário? | Divisor vem da meta na planilha; feriados não o recalculam. | Manter manual por meta até existir calendário comercial aprovado. |
| 6. Comissão sobre tudo? Há faixas? Editor vê todos? | Taxa única de 0,15% no total mensal, inclusive sem meta e saldo inicial. Cartão individual em Minhas metas. | Preservar base e taxa sem faixas. Manter comissão individual até autorização expressa para visão gerencial. |
| 7. Fim de semana vazio aumenta segunda? Atingir a base basta? | Após início da rotina, sábado/domingo contam. Segunda pode receber +1. Com adicional, atingir só a base mantém +1. | Preservar limiar ajustado. Propor contar apenas dias de expediente para contatos futuros se a equipe confirmar essa escala. |
| 8. Desafios precisam de edição ou cancelamento? | Piloto oferece criação e acompanhamento, sem fluxo de edição/cancelamento. | Implementar a gestão já atribuída ao editor com mudanças auditadas e remoção por cancelamento para preservar lançamentos. |
| 9. Um dia basta para atrasos? Atividade aceita ontem no dia 1? | No dia 1, arquivo aceita o último dia do mês anterior. Atividade manual exige competência aberta. | Manter a exceção exclusiva da importação e reavaliar se houver atrasos documentados. |
| 10. Qual Realizado é oficial? Ampliar o acumulado? | Operador escolhe a coluna Realizado mensal na Visão Assessoria e a data “Dados até”. Apenas Bradesco/Lucas grava. | Validar semanticamente a coluna mensal contra o total do relatório. Iniciar com esse vínculo e exigir conciliação para habilitar outro. |
| 11. Como arredondar e identificar produto? | Python usa Decimal half-up, JS arredonda em binário. Banco usa lower, cliente também remove acentos. | Decimal half-up e chave única sem acentos, minúscula e com espaços normalizados. Colisão ambígua interrompe a carga para resolução. |
| 12. Seguradora + id_venda basta entre portais e corretoras? | Chave global da seguradora no piloto; reenvio atualiza a mesma venda. Referência de outro titular é recusada. | Manter chave no inquilino e verificar colisões no dump. Se IDs forem locais ao portal, aprovar namespace de origem antes da carga. |
| 13. Feriados, férias, atestados ou folgas reduzem 42h? | Sem abatimento por essas ocorrências. Semana cheia usa 42h, primeira semana do programa proporcional. | Manter paridade até RH definir ocorrências e escala. Depois tratar abatimento aprovado com vigência e auditoria. |
| 14. Manter desconto de 1h sem almoço, inclusive no manual? | Jornada fechada sem intervalo tem desconto padrão, inclusive no manual sem par de almoço. Intervalo registrado usa duração real. | Preservar fallback para o histórico e exigir o intervalo real em novos lançamentos manuais após decisão do RH. |
| 15. Contar semanas cujo domingo cai no mês? | Espelho inclui saldo dessas semanas, inclusive quando começam no mês anterior. | Manter até validação do RH/jurídico, com datas da semana visíveis na conferência. |
| 16. Corrigir depois do aceite ou travar o mês? | Correção material permite novo envio e aceite; recibo anterior permanece. | Manter correção justificada por editor e novo aceite da versão alterada. |
| 17. Por quanto tempo editor vê ex-participantes? | Recibos permanecem, mas filtros de ativos ocultam histórico na visão gerencial após inativação. | Permitir consulta histórica do editor no prazo de retenção de cinco anos, sujeito à confirmação no Portão 1. |
| 18. Rejeitar Excel acima de 5.000 ou importar em lotes? | Limite declarado de 5.000. A leitura parcial pode truncar sem aviso. | Rejeitar integralmente com limite e contagem; só planejar lotes depois de medir necessidade. |
| 19. Ponto noturno pertence à data de entrada? | A saída pode cair no dia seguinte; jornada e saldo seguem a data de entrada. | Confirmar e manter inclusive na virada de mês/ano. |

## Fora do escopo

Repasse de comissões do MVP 3, folha de pagamento, expansão automática a outros portais e alteração do repositório metas-schmid. Este pacote entrega specs para aprovação; implementação, dump real e publicação ficam para as fases autorizadas.
