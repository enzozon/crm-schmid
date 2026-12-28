# Spec 061 — Coleta automática da produção da Suhai

- **Status:** rascunho
- **Issue:** #603
- **Tamanho (/maestro):** crítica (dados pessoais, dinheiro, migração, integração externa)
- **Autor / data:** Claude (executor) — 2026-12-26

## Objetivo
Trazer para o CRM a produção da Suhai por corretora, lida do portal sem trabalho manual, para o gestor. Hoje ela não aparece. A versão 1 usa só o total por corretora do painel; apólices e endossos ficam para "Depois".

**Fonte.** Prova de 26/12/2026, só leitura, no portal com a sessão aberta. Segue o molde da spec 060 (Ezze). Caminhos sem prefixo são de `backend/app/`.

## Regras de negócio

### Fontes e o que guardar
| Papel | Chamada do portal | Sai do leitor |
|---|---|---|
| Total por corretora | `POST /api/painelNegocios/getAllPropostasDia`, agrupamento Corretor | código da corretora (`id`), quantidade (`nr_Total`), valor (`vl_Total`) |
| Total para conferir | a mesma, agrupamento Status da proposta | só a soma de quantidade e de valor |
| Vínculo | `POST api/corretor/getAll` (a mesma de `ler_suhai`) | código e CNPJ de pessoa jurídica, ou `pf-…` de pessoa física |

1. **Códigos do corpo do painel:** agrupamento Corretor = 6, exibição Valores = 2, documento 1 ou 2 (Apólice ou Endosso), aglutinação 4; data de emissão. A resposta do agrupamento Status da proposta traz `id`, `ds_Descricao`, `nr_Total` e `vl_Total` (visto em 28/12); falta registrar o código dele no corpo (parte 1). **O mês é o da emissão, igual ao painel (decisão de 28/12/2026):** em novembro, por ela, só há "Emitida"; por data de transmissão entram também recusadas e canceladas, com valor.
2. O leitor monta o resultado campo a campo (lista fechada). Resposta crua não vai para disco, log ou aviso.
3. O cadastro da corretora no portal traz dados bancários, contatos e um segredo de cliente (`docs/portais/suhai.md`). Nada disso é copiado.
4. `corretor/getAll` é pedido para `cd_TipoPessoa` **J e F**, cada um paginado até não vir `id_Corretor` novo. A página traz um número de itens diferente do pedido: não se conclui o fim pela página curta. O total lido tem de ser igual ao `count` do servidor, como `ler_suhai` já confere.

### Vínculo com o CRM
5. A chave de uma linha é **sempre o código numérico da Suhai**. O `pf-…` fica em coluna à parte e serve só para o vínculo.
6. O `pf-…` é `pf_codigo(cpf)` (`base_corretores/leitura_portal.py`). O leitor nunca leva CPF no pacote. CNPJ só de pessoa jurídica. Documento inválido ou ambíguo sai sem CNPJ nem `pf-…` e não derruba a rodada (por isso não se usa `cadastros/listas._linha`).
7. O gravador liga nesta ordem, ignorando corretores anonimizados:
   1. `vinculos_seguradora.codigo_na_seguradora` (seguradora `suhai`), pelo código numérico ou pelo `pf-…`, que é como o vínculo de pessoa física está gravado;
   2. `aliases_seguradora.codigo` com `status_revisao` `auto` ou `aprovado`, pelos mesmos dois valores;
   3. documento igual ao de um único corretor do CRM: CNPJ, ou `pf_codigo` calculado pelo gravador sobre os corretores pessoa física.
8. Quem não casa, ou casa com mais de um corretor, fica "sem corretora": conta no total geral e aparece numa lista para o gestor. Não cria corretora nem vínculo. Na coleta seguinte a ligação é refeita.

### Volume, ritmo e horário
9. Cada rodada cobre o mês anterior e o corrente. Por mês e documento (Apólice, Endosso): o painel por Corretor e por Status, com o dia final dentro (provado). Mais a lista de corretoras. `--mes AAAA-MM`, só no leitor, faz a carga à mão de um mês (o gravador usa os `meses` do pacote); a primeira é novembro de 2026.
10. Uma chamada por vez, com 2 s de intervalo, até 100 por rodada. Passou do teto, a rodada falha.
11. Erro 5xx ou tempo esgotado repete a mesma chamada após 10 s e após 30 s (uma consulta deu 500 e passou na repetição). Falhou a terceira: a rodada falha. 401, 403 e 429 não repetem.
12. **Horário:** dias úteis, 08:20, depois da leitura de corretoras das 07:30.
13. O leitor usa `trava_chrome` durante a rodada e devolve a aba à tela em que estava. Trava ocupada: espera até 10 min (`chrome_ocupado`).
14. **O coletor não faz login.** O único login automático do dia é o da leitura de corretoras (`controle_leitura_portal`). Sessão caída ou captcha: para, registra e avisa. A tela pode continuar aberta com a sessão vencida, então 401 ou 403 na consulta conta como sessão caída.
15. **O robô nunca aceita termo de conformidade.** Se o termo com "li e aceito" aparecer, não clica, encerra com `termo_no_portal` e avisa.
16. Além de `GET`, o leitor só deixa sair as chamadas da tabela de fontes e as que a tela faz para se montar (lista fechada, definida na parte 1).

### Conferência antes de gravar
17. A soma do agrupamento Corretor é igual à do agrupamento Status da proposta, em quantidade e em valor (centavos), por mês e documento. Diferença **recusa a rodada** (`painel_nao_fecha`). Provado para apólice (26/12) e para apólice e endosso (28/12), sempre em novembro; outro mês, a parte 1 confere. A soma por Status é a de todas as linhas de status do mês e documento.
17a. Só o status "Emitida" (sem diferenciar maiúsculas nem espaços nas pontas) pode ter produção. Outro status com quantidade ou valor diferente de zero **recusa a rodada** (`status_desconhecido`), em apólice e endosso, mesmo com a soma fechando. É conferida antes das regras 17 e 18. O rótulo não vai para saída nem log.
18. Painel vazio num mês e documento que já tem valor gravado: recusa (`portal_vazio`). Vale também quando todas as linhas vêm zeradas. Sem valor gravado, é mês sem produção.
19. A rodada também é recusada se alguma chamada falhou, se a lista de corretoras chegou ao limite de páginas ou não bate com o `count`, se o código se repete no painel ou se um valor é ilegível. Rodada recusada não grava total nenhum; registra a coleta com o motivo e avisa. As regras 17, 17a, 18 e 19 não valem para o canário.

### Mês aberto, mês fechado e rastro
20. **Aberto:** o mês corrente e, até o 5º dia útil, o anterior. **Fechado:** os demais.
21. **Coleta boa** é a de `tipo` `coleta` e `situacao` `ok`. **Número fechado:** o da última coleta boa do mês feita depois do último dia dele (dia em São Paulo) e até o 5º dia útil do mês seguinte. Se não houve, o da primeira coleta boa posterior, **marcado** como tal (é o caso das cargas com `--mes` feitas depois do prazo). Coleta feita antes de o mês acabar nunca o fecha: sem nenhuma depois, o mês fica encerrado, sem número fechado nem ajuste, até uma carga com `--mes`. Mudança depois do número fechado é gravada e aparece à parte, como ajuste. Em mês fechado, os números são os da coleta que fechou e a corretora mostrada é a da ligação mais recente do código, a mesma para o fechado e para o ajuste. Mês que a coleta diária já não cobre só refaz a ligação com nova carga `--mes`.
22. **Nada é sobrescrito.** Cada mudança é uma linha nova ligada à coleta que a viu; vale a mais recente. Corretora que sumiu do painel ganha linha com zero. Pacote repetido (mesmo sha256), ou mais antigo que a última coleta boa que cobre o mesmo mês, não grava total nenhum. Canário e falha não entram nessa comparação.
23. A Suhai fica **fora das Metas** até os valores baterem com o painel e o Enzo aprovar a entrada. Comissão também depende do sim do Enzo. Decisão de 28/12/2026.

## Processos e papel do banco
- **Leitor** (`app.suhai_producao.leitura`): fala com o Chrome e não recebe credencial de banco (spec 057, regra 1). Grava um pacote JSON em pasta 0700, apagado em 30 dias, também quando falha, com o código do motivo.
- **Gravador** (`app.suhai_producao.gravar`): não abre navegador; confere o pacote de novo e grava numa transação. Roda como `crm_owner`, como o da Ezze.
- **Pacote** (JSON, campos fechados), sempre com `versao` (1), `tipo` (`coleta` ou `canario`), `coletada_em` (data e hora com fuso), `meses` (lista de `AAAA-MM`) e `falha` (nula ou um código da lista abaixo). Com `falha`, não há mais nada. Sem `falha`:
  - coleta: `totais` (`mes`, `documento` `apolice` ou `endosso`, `codigo` em texto só com dígitos, `quantidade` inteira, `valor_centavos` inteiro), `status` (`mes`, `documento`, `nome`, `quantidade`, `valor_centavos`; `nome` é o rótulo do agrupamento Status da proposta, de 1 a 40 caracteres, sem dígito; uma linha por `nome`, sem repetir, e pelo menos uma por mês e documento pedidos; `nome` nulo só com quantidade e valor zero, e então é a única linha do par) e `corretores` (`codigo` e, no máximo, um de `cnpj` ou `pf`);
  - canário: `contagens` (nome e inteiro), sem código, documento nem valor.
- **Códigos de falha do leitor:** `navegador_sem_login`, `captcha_no_portal`, `termo_no_portal`, `chrome_ocupado`, `formato_novo`, `tempo_esgotado`, `erro_portal`, `teto_de_chamadas`, `lista_incompleta`, `codigo_repetido`, `valor_ilegivel`, `falha_na_coleta`. Código fora da lista vira `falha_na_coleta`. O gravador acrescenta `status_desconhecido`, `painel_nao_fecha`, `portal_vazio` e `pacote_invalido`; pacote ilegível, sem data confiável (`pacote_ilegivel`), ou mais antigo que a coleta boa que cobre o mesmo mês (`pacote_antigo`), só avisa, sem linha em `suhai_coletas`.
- O robô de cadastro da Suhai (`robos/suhai.py`, spec 027) usa outro site e não muda.

**Reaproveitar da Ezze** (branch `feat/589-ezze-gravador-t112g`, ainda fora da `main`): `ezze/leitura.py` (guarda de rede, ritmo, trava, pacote de falha), `ezze/coletor.py` (interpretação pura, códigos de falha), `ezze/gravar.py` (validação do pacote, trava consultiva, versões só por inserção) e a migração `0120_ezze_producao.py` (RLS, permissões, descida). Da `main`: `trava_chrome`, `ler_na_aba` e o `$http` da própria tela (`_SUHAI_LISTAR`), em `cadastros/listas.py`. Copiar o padrão; extrair código comum só depois que a Ezze entrar.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| `suhai_coletas` | id, tipo (`coleta`/`canario`), sha256, coletada_em, periodo_ini, periodo_fim, situacao (`ok`/`falha`), falha, contagens | uuid, text, timestamptz, date, jsonb | só `falha` | sha256 único por tenant; `falha` preenchida só quando `situacao` é `falha` (CHECK, como na 0120) |
| `suhai_totais` | coleta_id, mes (dia 1º), documento (`apolice`/`endosso`), corretor_codigo, pf_codigo, corretor_id, quantidade, valor_centavos | uuid, date, text, int, bigint | pf_codigo, corretor_id sim | PK (tenant, mes, documento, corretor_codigo, coleta_id) |

As duas com `tenant_id`, `ENABLE` e `FORCE` RLS e chaves estrangeiras. Valores negativos são aceitos. Migração no próximo número livre. Os motivos de aviso não precisam de migração. Reversível; a descida recusa com dados, salvo `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`.

## Contrato da API
| Método | Rota | Permissão | Request (schema) | Response (schema) | Erros |
|---|---|---|---|---|---|
| GET | `/producao/suhai` | gestor | ano | totais por mês, documento e corretora, fechado e ajuste, data e situação da coleta | 403 |

## Telas
- **Produção → Suhai:** mês e ano, por corretora, com a data dos dados, a lista "sem corretora" e a marca de fechado depois do prazo. Vazio: "nenhuma coleta ainda". Erro: último dado mantido, com o motivo. O valor aparece como "Produção no painel da Suhai", sem chamá-lo de líquido nem afirmar que desconta cancelamentos (perguntas 1 e 3). Não soma com outras seguradoras (spec 050).

## Avisos, rotina e canário
| Situação | Código | Aviso |
|---|---|---|
| Sessão caída ou captcha | `navegador_sem_login`, `captcha_no_portal` | entrar no portal; um por dia |
| Termo de conformidade na tela | `termo_no_portal` | uma pessoa precisa ler e decidir |
| Portal mudou (campo, rota ou formato) | `formato_novo` | coleta parada até ajuste |
| Conferência falhou | `status_desconhecido`, `painel_nao_fecha`, `portal_vazio` | dado anterior mantido |
| Outra falha | código do motivo | um por dia |
| Voltou | `suhai_coleta_voltou` | uma vez, depois de falha |

- Os avisos usam o canal de `robos/avisos.py`, só com código e contagens. O robô é `suhai` e todo motivo começa com `suhai_coleta_`, inclusive o de volta: `suhai` já é o robô de cadastro, e motivo igual faria um calar o outro.
- **/robos:** linha "Coleta de produção · Suhai" (`robos/rotinas.py`), dia útil: em dia, atrasada ou com erro.
- **Canário** (todo robô novo tem): dia útil, 08:10. É o leitor com `--canario`: consulta o mês anterior nos dois agrupamentos e uma página de corretoras, confere os nomes dos campos e gera um pacote pequeno. O gravador registra em `suhai_coletas` com `tipo` `canario`. Não usa `robo_canario_execucoes`, não cria seguradora, não grava produção nem faz login.
- **Agenda nasce desligada:** os timers são instalados desabilitados.

## Casos de borda
- Corretora nova na Suhai → entra pelo painel; fica "sem corretora" até o vínculo existir.
- Corretora fora de `corretor/getAll` → liga pelo código já vinculado; senão, "sem corretora". A chave não muda.
- Virada de mês → o período inclui sempre o mês anterior.

## Permissões
- Leitura: só gestor, na API e na RLS. Escrita: só o gravador. Ninguém apaga nem altera pela aplicação.

## Dados pessoais envolvidos
- Nenhum dado de segurado é lido: o painel só traz totais.
- CPF de corretora pessoa física: usado só na memória, para o `pf-…`.
- `pf-…` é **pseudônimo**, não anônimo (o CPF se recupera por força bruta): só no pacote e no banco, fora de log e aviso.
- Retenção dos dados gravados: 5 anos (decisão de 28/12/2026). Sem exclusão automática nas tabelas.

## Fonte de dados
- Portal de cotação da Suhai, API JSON da própria tela. Uma coleta por dia útil.
- Exemplos só fictícios, em `backend/tests/fixtures/suhai_producao/`.

## Em aberto (não supor)
4. **As consultas podem ser repetidas pelo `$http` da própria tela**, e o que acontece com o termo? Também falta o código do agrupamento Status no corpo do pedido. **Trava:** parte 6.
5. **Quem não aparece em `corretor/getAll`** (inativa ou pessoa física)? Contar os códigos do painel ausentes dela. **Trava:** nada; a regra 8 cobre.
8. **`portal_vazio` legítimo:** se o único endosso de um mês for cancelado de verdade, a regra 18 recusa toda rodada seguinte até o mês sair do período. Falta decidir como liberar depois de conferir no portal. **Trava:** ligar a agenda (parte 7).

## Depois (fora da versão 1)
Detalhe de apólices (`proposta/getAll`) e endossos (`endosso/getAll`), com tabelas, rota e conferência próprias. Só se especifica depois de responder:
1. O `vl_Premio` da apólice é prêmio líquido, ou inclui IOF?
2. Apólice, por que a lista traz mais itens que o painel: a lista filtra pela data da proposta, mistura endossos e cancelamentos, e o painel conta pela emissão (28/12: 96 na lista sem endosso, 95 emitidas no painel por transmissão, 89 por emissão). A lista não mostra a data de emissão. Endosso: 14 na lista e 9 no painel, **sem explicação ainda**.
3. O painel desconta todos os cancelamentos?

## Partes (até 1 dia cada)
| # | Entrega | Arquivos | Aceite | Quando |
|---|---|---|---|---|
| 1 | Leitura de 28/12 (só leitura no portal, já autorizada em 25/12; até 60 chamadas, sem dado pessoal nem valor na saída) | `backend/scripts/sondar_suhai_producao.py`, esta spec | Perguntas 1 a 5 com resposta ou "não provado"; códigos, campos e chamadas permitidas registrados; regra 17 conferida para endosso e outro mês | 28/12, sessão aberta |
| 2 | Migração | `backend/alembic/versions/<n>_suhai_producao.py`, `backend/tests/test_suhai_producao_rls.py` | Sobe e desce; descida com dados recusa; outro tenant, comercial e administrativo não leem | **já, sem portal** |
| 3 | Interpretação pura e pacote | `backend/app/suhai_producao/coletor.py`, testes, `backend/tests/fixtures/suhai_producao/` | Gera pacote que o modelo da parte 4 aceita; resposta com CPF → pacote sem CPF; pessoa física sai `pf-…`; documento ruim não derruba; campo ausente → `formato_novo`; lista de corretores vazia com totais no painel → `lista_incompleta` | campos do Status já vistos em 28/12 e modelo da parte 4 |
| 4 | Gravador: modelo do pacote, validação, conferência e versões | `backend/app/suhai_producao/__init__.py`, `gravar.py`, `backend/app/cli.py`, `backend/tests/test_suhai_producao_gravar.py` | Regras 17, 17a, 18, 19 e 22 com pacotes fictícios; o mesmo pacote duas vezes não grava nada; duas falhas iguais em dias diferentes geram duas linhas; canário ou falha mais nova não barra coleta boa pendente; canário só registra a coleta | **já, sem portal**, depois da 2 |
| 5 | Vínculo no gravador | `gravar.py` e seu teste | Os três passos da regra 7, inclusive pessoa física; anonimizado ignorado; dois candidatos → "sem corretora" | **já, sem portal**, depois da 4 |
| 6 | Leitor no Chrome, com `--mes` e `--canario` | `backend/app/suhai_producao/leitura.py`, `backend/tests/test_suhai_producao_leitura.py`, `backend/tests/fixtures/suhai_falsa/` | Portal falso: J e F paginados; um 500 é repetido e três falham; 401 ou termo gera pacote de falha, sem login nem clique no aceite; chamada fora da lista é barrada | depois da 1 e da 3 |
| 7 | Agenda, avisos, /robos e canário | `deploy/local/crm-suhai-{coleta,canario}.{service,timer}` e `crm-suhai-gravar.service`, `deploy/local/README-local.md`, `robos/avisos.py`, `robos/catalogo.py`, `robos/rotinas.py`, testes | Unit do leitor sem credencial de banco; o gravador roda após coleta e canário, também em falha; um aviso por falha por dia; pacote já tratado (inclusive `pacote_antigo`) sai da fila; `repetida` não conta como sucesso nem como volta, vale a `situacao` gravada; instalar não liga o timer | depois da 4 e da 6 |
| 8 | API e tela | `backend/app/suhai_producao/rotas.py`, `schemas.py`, `frontend/` (página e menu de Produção), testes | Gestor vê mês, ano, corretora e "sem corretora"; outros papéis 403; regra 21 nos dois casos; ajuste compara números, não linhas (versão nova pode mudar só o `pf-…`); soma só a versão mais recente de cada linha; anonimizado aparece "sem corretora"; definir qual ligação vale para mês fechado | **já, sem portal**, depois da 5 |

## Critérios de aceite
- **Dado** uma rodada completa **quando** o gravador roda **então** o gestor vê a produção por corretora, igual ao painel.
- **Dado** soma por Corretor diferente da soma por Status, ou falha em qualquer chamada **então** nenhum total é gravado, há um aviso e o dado anterior continua.
- **Dado** código sem corretora no CRM **então** o valor aparece como "sem corretora" e conta no total.
- **Dado** um mês fechado **quando** o portal muda o número **então** o fechado não muda e a diferença aparece como ajuste.

## Fora do escopo
Metas e comissão; propostas não emitidas; devolução de prêmio; login próprio do coletor; qualquer escrita no portal; carga anterior a novembro de 2026.
