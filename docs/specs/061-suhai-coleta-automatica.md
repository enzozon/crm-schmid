# Spec 061 — Coleta automática da produção da Suhai

- **Status:** rascunho
- **Issue:** #603
- **Tamanho (/maestro):** crítica (dados pessoais, dinheiro, migração, integração externa)
- **Autor / data:** Claude (executor) — 2026-12-26

## Objetivo
Trazer para o CRM a produção da Suhai por corretora (apólices e endossos), lida do portal sem trabalho manual, para o gestor. Hoje ela não aparece.

**Fonte.** Prova de 26/12/2026, só leitura, no portal com a sessão aberta. Segue o molde da spec 060 (Ezze). Caminhos sem prefixo são de `backend/app/`.

## Regras de negócio

### Fontes e o que guardar (mínimo pela LGPD)
| Papel | Chamada do portal | Guarda |
|---|---|---|
| Total por corretora, para conferir | `POST /api/painelNegocios/getAllPropostasDia` (agrupamento Corretor, exibição Valores, documento Apólice ou Endosso, data de emissão) | código da corretora (`id`), quantidade (`nr_Total`), valor (`vl_Total`) |
| Detalhe de apólices | `POST /api/proposta/getAll`, situação "Emitida" | `id_Proposta`, `id_Corretor`, `vl_Premio`, `id_TipoMovimento`, datas |
| Detalhe de endossos | `POST /api/endosso/getAll` | identificador, código e CNPJ da corretora, `vl_PremioLiquido`, `vl_PremioTotal`, `pc_Comissao`, tipo do movimento, datas |
| Vínculo | `POST api/corretor/getAll` (a mesma de `ler_suhai`) | só na memória: código e documento da corretora |

1. **Nome e documento do segurado vêm na resposta e não são guardados nem logados.** O leitor monta o resultado campo a campo (lista fechada). Resposta crua não vai para disco, log ou aviso.
2. O cadastro da corretora no portal traz dados bancários, contatos e um segredo de cliente (`docs/portais/suhai.md`). Nada disso é copiado.
3. Os nomes dos campos de data e do identificador do endosso ainda não foram registrados. A parte 1 os lista antes de qualquer código que dependa deles.

### Vínculo com o CRM
4. O painel e a lista de propostas trazem só o código da Suhai (4 ou 5 dígitos). A lista de endossos traz também o CNPJ.
5. A ordem para ligar é:
   1. o código em `vinculos_seguradora.codigo_na_seguradora` (seguradora `suhai`);
   2. para pessoa física, o vínculo guarda `pf-<resumo do CPF>`, não o código (`cadastros/listas.py`, `_linha`). O leitor calcula esse mesmo valor a partir de `corretor/getAll` e o leva no pacote no lugar do CPF;
   3. sem vínculo, o CNPJ (de `corretor/getAll` ou do endosso) igual ao documento de um único corretor do CRM.
6. Quem não casa, ou casa com mais de um corretor, entra com o código da Suhai, marcado "sem corretora". Conta no total geral e aparece numa lista para o gestor. Não cria corretora nem vínculo. Na coleta seguinte a ligação é refeita.

### Volume, páginas, ritmo e horário
7. Cada rodada cobre o mês anterior e o corrente. Por mês: duas consultas ao painel (Apólice e Endosso), com o dia final dentro (provado). Por período: as duas listas. Mais a lista de corretoras.
8. As listas pedem `RowsPage` 300 (aceito) e seguem `PageNumber` até não vir identificador novo. A lista de corretoras devolve um número de itens diferente do pedido: não se conclui o fim pela página curta.
9. Uma chamada por vez, com 2 s de intervalo. Teto de 100 chamadas por rodada. Passou do teto, a rodada falha.
10. **Nova tentativa:** erro 5xx ou tempo esgotado repete a mesma chamada após 10 s e após 30 s (uma consulta deu 500 e passou na repetição). Falhou a terceira: a rodada falha. 401, 403 e 429 não repetem.
11. **Horário:** dias úteis, 08:20, depois da leitura de corretoras das 07:30, com a sessão ainda nova.
12. **Aba:** o leitor usa `trava_chrome` durante a rodada, que é curta, e devolve a aba à tela em que estava, para `ler_suhai`. Se a leitura das 07:30 ainda estiver com a trava, espera até 10 min (`chrome_ocupado`).
13. **O coletor não faz login.** O único login automático do dia é o da leitura de corretoras, limitado por `controle_leitura_portal`. Sessão caída ou captcha: para, registra e avisa. A Suhai mantém a tela aberta com a sessão vencida, então 401 ou 403 na consulta conta como sessão caída.
14. **O robô nunca aceita termo de conformidade.** O portal traz um termo com "li e aceito". Se ele aparecer, o robô não clica, encerra com `termo_no_portal` e avisa.
15. O leitor só deixa sair, além de `GET`, as chamadas da tabela de fontes e as consultas que a própria tela faz para se montar (lista fechada, definida na parte 1). Qualquer outra é barrada.

### Conferência antes de gravar
16. A rodada só é gravada se todas as chamadas responderam, cada lista foi até o fim sem identificador repetido, e valores e datas são legíveis. Falhou um item: não grava nada e avisa. Lista e painel vazios num período em que o CRM já tem produção: `portal_vazio`.
17. Para cada corretora, mês e tipo (apólice ou endosso), o gravador compara a soma do detalhe (endosso: `vl_PremioLiquido`; apólice: `vl_Premio`) e a quantidade com o painel. Resultado: "confere" (diferença menor que R$ 0,05 e mesma quantidade) ou "diverge". Corretora presente de um lado só é "diverge".
18. **"Diverge" não recusa a rodada** enquanto as perguntas 1 a 3 estiverem abertas: a divergência é esperada. Ela é gravada e mostrada. O número de produção exibido é o do **painel**; o detalhe aparece como apoio.

### Mês aberto, mês fechado e rastro
19. **Aberto:** o mês corrente e, até o 5º dia útil, o anterior. **Fechado:** os demais. Mudança vinda depois do fechamento é gravada, mas o número fechado não muda: a diferença aparece à parte, como ajuste.
20. **Nada é sobrescrito.** Cada mudança, do total ou do item, é uma linha nova ligada à coleta que a viu; vale a mais recente. Item que sumiu da lista não é apagado: fica marcado. Corretora que sumiu do painel ganha linha com zero.
21. Endosso entra no mês da sua própria emissão. Cancelamento vem como endosso com prêmio líquido negativo e é aceito assim.
22. Os números da Suhai **não entram em Metas** nem em comissão sem o sim do Enzo.

## Processos e papel do banco
- **Leitor** (`app.suhai_producao.leitura`): fala com o Chrome e não recebe credencial de banco (spec 057, regra 1). Grava um pacote JSON em pasta 0700, apagado em 30 dias, também quando falha, com o código do motivo.
- **Gravador** (`app.suhai_producao.gravar`): não abre navegador; confere o pacote de novo, compara com o painel e grava numa transação. Roda como `crm_owner`, como o da Ezze.
- O robô de cadastro da Suhai (`robos/suhai.py`, spec 027) usa outro site e não muda.

**Reaproveitar da Ezze** (branch `feat/589-ezze-gravador-t112g`, ainda fora da `main`):

| Arquivo | O que serve |
|---|---|
| `backend/app/ezze/leitura.py` | guarda de rede, teto e ritmo, trava, pacote de falha |
| `backend/app/ezze/coletor.py` | interpretação pura com lista fechada de campos e códigos de falha |
| `backend/app/ezze/gravar.py` | validação estrita do pacote, trava consultiva, pacote repetido ou antigo, versões só por inserção |
| `backend/alembic/versions/0120_ezze_producao.py` | RLS, permissões e descida que recusa com dados |

Do que já está na `main`: `cadastros/listas.py` (`trava_chrome`, `ler_na_aba`, `_linha`) e o jeito de chamar o `$http` da própria tela (`_SUHAI_LISTAR`). Copiar o padrão; extrair código comum só depois que a Ezze entrar.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| `suhai_coletas` | id, sha256, coletada_em, periodo_ini, periodo_fim, situacao, contagens | uuid, text, timestamptz, date, jsonb | não | sha256 único por tenant |
| `suhai_totais` | coleta_id, mes, documento (`apolice`/`endosso`), corretor_codigo, corretor_id, quantidade, valor_centavos, conferencia, detalhe_quantidade, detalhe_centavos | date, text, bigint, int | corretor_id sim | PK (tenant, mes, documento, corretor_codigo, coleta_id); total do painel |
| `suhai_apolices` | proposta, coleta_id, corretor_codigo, corretor_id, tipo_movimento, emissao, premio_centavos, na_lista | text, date, bigint, bool | corretor_id sim | PK (tenant, proposta, coleta_id) |
| `suhai_endossos` | identificador, coleta_id, corretor_codigo, corretor_id, tipo_movimento, emissao, liquido_centavos, total_centavos, comissao_pct, na_lista | text, date, bigint, numeric | corretor_id, comissao_pct sim | PK (tenant, identificador, coleta_id) |

Todas com `tenant_id`, `ENABLE` e `FORCE` RLS, chave estrangeira para a coleta e o corretor. Valores negativos são aceitos. `corretor_codigo` é o código numérico ou `pf-…`. Outras datas entram se a parte 1 mostrar que o painel filtra por elas.

Migração: nova, no próximo número livre na hora de implementar; inclui `suhai_producao` no canário (o nome `suhai` já é do robô de cadastro) e os motivos novos de aviso. Reversível; a descida recusa com dados, salvo `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`.

## Contrato da API
| Método | Rota | Permissão | Request (schema) | Response (schema) | Erros |
|---|---|---|---|---|---|
| GET | `/producao/suhai` | gestor | ano | totais do painel por mês e corretora, conferência, ajustes, data e situação da coleta | 403 |
| GET | `/producao/suhai/itens` | gestor | mês, corretora, tipo, página | apólices e endossos | 403 |

## Telas
- **Produção → Suhai:** mês e ano, por corretora, com a data dos dados, a marca "diverge" onde houver e a lista "sem corretora". Vazio: "nenhuma coleta ainda". Erro: último dado mantido, com o motivo. O valor aparece como "Produção no painel da Suhai"; o `vl_Premio` do detalhe não é chamado de líquido até a pergunta 1. Não soma com outras seguradoras (spec 050).

## Avisos, rotina e canário
| Situação | Código | Aviso |
|---|---|---|
| Sessão caída ou captcha | `navegador_sem_login`, `captcha_no_portal` | entrar no portal; um por dia |
| Termo de conformidade na tela | `termo_no_portal` | uma pessoa precisa ler e decidir |
| Portal mudou (campo, rota ou formato) | `formato_novo` | coleta parada até ajuste |
| Outra falha | código do motivo | um por dia |
| Voltou | `voltou` | uma vez, depois de falha |

- Os avisos usam o canal de `robos/avisos.py`, só com código e contagens.
- **/robos:** linha "Coleta de produção · Suhai" (`robos/rotinas.py`), dia útil: em dia, atrasada ou com erro. Divergência não é erro da rotina.
- **Canário:** dia útil, 08:10, antes da coleta. Faz uma consulta a cada fonte, confere os nomes dos campos e registra em `robo_canario_execucoes` como `suhai_producao`. Não grava produção nem faz login.
- **Agenda nasce desligada:** os timers são instalados desabilitados.

## Casos de borda
- Corretora nova na Suhai → entra pelo painel; fica "sem corretora" até a leitura das 07:30 criar o vínculo.
- Corretora inativa fora de `corretor/getAll` → liga pelo código já vinculado; senão, "sem corretora".
- Virada de mês → o período inclui sempre o mês anterior.
- Tipo de movimento desconhecido → gravado e marcado para conferência; nada é descartado.

## Permissões
- Leitura: só gestor, na API e na RLS. Escrita: só o gravador. Ninguém apaga nem altera pela aplicação.

## Dados pessoais envolvidos
- Número da proposta e identificador do endosso identificam o segurado no portal: necessários para detectar mudança e conferir; só gestor; fora de log e aviso.
- CPF de corretora pessoa física: usado só na memória do leitor para calcular o `pf-…`.
- Nome e documento do segurado: não guardados.
- Retenção: pergunta 7. Sem exclusão automática nas tabelas.

## Fonte de dados
- Portal de cotação da Suhai, API JSON da própria tela. Uma coleta por dia útil.
- Exemplos só fictícios, em `backend/tests/fixtures/suhai_producao/`.

## Em aberto (não supor)
As perguntas 1 a 5 são respondidas por um **teste de leitura** (parte 1): um mês fechado, no máximo 60 chamadas, saída só com nomes de campo, contagens e razões entre valores. Sessão já aberta; não faz login nem aceita termo.

1. **O `vl_Premio` da apólice é prêmio líquido?** A maioria das corretoras bate com o painel, não todas. **Teste:** em 5 propostas de corretoras que batem e 5 de que não batem, abrir o detalhe e comparar `vl_Premio` com os campos de prêmio líquido e total. Razão 1 com o líquido responde que sim; 1,0738 (relação total/líquido vista nos endossos) indica que inclui IOF. **Trava:** rotular o valor do detalhe como líquido (partes 4 e 6).
2. **Por que as listas trazem mais itens que o painel?** Suspeita não provada: a data do filtro. **Teste:** para cada campo de data da lista, contar os itens fora do período pedido; filtrar em memória pela emissão e comparar quantidade e soma por corretora com o painel; contar por `id_TipoMovimento` e identificadores repetidos; ver o efeito de `id_LinhaNegocio`. **Trava:** o filtro do detalhe e a conferência (partes 2 e 4).
3. **O painel conta todos os cancelamentos?** **Teste:** por corretora com cancelamento no mês, comparar o valor de Endosso do painel com a soma do líquido (a) de todos os endossos e (b) sem os cancelamentos. Repetir num segundo mês. Conferir se cancelamento aparece também como proposta em outra situação. **Trava:** dizer que o total exibido já desconta cancelamentos (partes 4 e 6).
4. **As três consultas podem ser repetidas pelo `$http` da própria tela**, como a de corretoras, e o que acontece com o termo? **Teste:** chamar cada uma assim e comparar a contagem com a da tela; registrar as demais chamadas que a tela faz. **Trava:** a forma do leitor (parte 3).
5. **Quem não aparece em `corretor/getAll`** (inativa ou pessoa física)? **Teste:** contar códigos do painel e das listas ausentes dela e quantos têm CNPJ no endosso. **Trava:** nada; a regra 6 cobre.
6. **Para o Enzo:** depois das respostas, divergência passa a recusar a rodada ou continua só marcada?
7. **Para o Enzo:** guardar por 5 anos, como na Ezze?
8. **Para o Enzo:** a Suhai entra nas Metas? Até o sim, fica fora.

## Partes (até 1 dia cada)
| # | Entrega | Arquivos | Aceite | Depende de |
|---|---|---|---|---|
| 1 | Teste de leitura (só leitura no portal, já autorizada em 25/12) | `backend/scripts/sondar_suhai_producao.py`, esta spec | **Dado** a sessão aberta **quando** o teste roda **então** as perguntas 1 a 5 têm resposta ou "não provado", os nomes de campo ficam registrados, sem dado pessoal nem valor na saída, em até 60 chamadas | sessão aberta no portal |
| 2 | Interpretação pura e pacote | `backend/app/suhai_producao/__init__.py`, `coletor.py`, `backend/tests/test_suhai_producao_coletor.py`, `backend/tests/fixtures/suhai_producao/` | **Dado** respostas com nome e CPF **então** o pacote não os contém. **Dado** campo ausente **então** `formato_novo`. **Dado** corretora pessoa física **então** sai `pf-…` | 1 (perguntas 2 e 4) |
| 3 | Leitor no Chrome | `backend/app/suhai_producao/leitura.py`, `backend/tests/test_suhai_producao_leitura.py`, `backend/tests/fixtures/suhai_falsa/` | Com portal falso: pagina tudo; um 500 isolado é repetido; três falham a rodada; 401 ou termo gera pacote de falha, sem login e sem clique no aceite; chamada fora da lista é barrada | 2 |
| 4 | Migração e gravador | `backend/alembic/versions/<n>_suhai_producao.py`, `backend/app/suhai_producao/gravar.py`, `backend/app/cli.py`, `backend/tests/test_suhai_producao_gravar.py` | **Dado** o mesmo pacote duas vezes **então** nada novo. Mudança cria linha e mantém a antiga. Soma diferente do painel marca "diverge". Os três níveis de vínculo funcionam. Outro tenant, comercial e administrativo não leem. Migração sobe e desce | 2; pergunta 2 |
| 5 | Agenda, avisos, /robos e canário | `deploy/local/crm-suhai-{coleta,canario}.{service,timer}` (desabilitados), `deploy/local/README-local.md`, `robos/avisos.py`, `robos/catalogo.py`, `robos/rotinas.py`, testes | Unit do leitor sem credencial de banco. Cada falha da tabela gera um aviso, sem repetir no dia; /robos mostra a situação; instalar não liga o timer | 3, 4 |
| 6 | API e tela | `backend/app/suhai_producao/rotas.py`, `schemas.py`, `frontend/` (página e menu de Produção), testes | Gestor vê mês, ano e corretora, "diverge" e "sem corretora"; outros papéis recebem 403; mês fechado não muda com ajuste posterior | 4; perguntas 1 e 3 |

A parte 6 pode sair antes das respostas 1 e 3 só com o total do painel, sem chamar o detalhe de líquido e sem afirmar que desconta cancelamentos.

## Critérios de aceite
- **Dado** uma rodada completa **quando** o gravador roda **então** o gestor vê a produção por corretora, igual ao painel, sem nome nem documento de segurado.
- **Dado** detalhe diferente do painel **então** a rodada é gravada e a corretora fica marcada "diverge".
- **Dado** código sem corretora no CRM **então** o valor aparece como "sem corretora" e conta no total.
- **Dado** falha em qualquer chamada **então** nada da rodada é gravado, há um aviso e o dado anterior continua.
- **Dado** um mês fechado **quando** o portal muda o número **então** o fechado não muda e a diferença aparece como ajuste.

## Fora do escopo
Metas e comissão; propostas não emitidas; devolução de prêmio; login próprio do coletor; qualquer escrita no portal; carga anterior a novembro de 2026.
