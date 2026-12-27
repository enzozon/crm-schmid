# Spec 057 — Papel próprio dos robôs no banco (`crm_robo`)

- **Status:** rascunho
- **Issue:** #414
- **Tamanho (/maestro):** crítica (permissões, dados pessoais, migração de banco)
- **Autor / data:** Claude (executor) — 2026-12-23

## Objetivo
Os robôs que abrem sites de terceiros usam hoje o papel dono do banco (`crm_owner`) no mesmo processo
do navegador. Queremos que esses processos usem um papel `crm_robo`, que só executa funções estreitas da
fila, para que uma falha num robô não alcance usuários, sessões, auditoria, dinheiro nem o esquema.

**Como ler as marcas.** `[C]` = comprovado no código da `main` 36fb276. `[S]` = suposição, a confirmar
na parte indicada. O levantamento foi estático: nenhum banco foi consultado e nenhum teste foi rodado.
Caminhos sem prefixo são de `backend/app/`; `NNNN:linha` é a migração em `backend/alembic/versions/`.

## Regras de negócio
1. Processo que abre site de terceiros não recebe a credencial do `crm_owner`.
2. O `crm_robo` não tem direito direto em nenhuma tabela, visão ou sequência. Só tem `EXECUTE` numa lista
   fechada de funções, como já é feito com o `crm_publico` (spec 017a).
3. O robô só lê os dados do pedido que reivindicou, enquanto a trava da execução é dele. Única exceção: a
   sondagem da Bradesco recebe o CNPJ dos pares já enviados, porque é ele que se consulta no site.
4. O robô não aprova envio, não liga envio real, não tira pausa e não cria execução.
5. Papel errado ou permissão faltando para o robô com erro visível. Nunca vira "fila vazia".
6. A troca é feita um robô por vez, e a volta não depende de migração.

## 1. Situação de hoje

### 1.1 Conexão
- `[C]` Os robôs leem `MIGRATION_DATABASE_URL` (`settings.py:12`), papel `crm_owner`, e criam a conexão sem
  conferir o papel: `robos/excelsior.py:1356`, `robos/canario.py:232`, `robos/suhai.py:1587`,
  `robos/youse.py:1554`, `robos/bradesco_cadastro.py:2474`, `robos/mapfre.py:655`,
  `robos/metlife_worker.py:301`, `robos/avisos.py:454`, `bots/zurich/src/bot_zurich/preparar_schmid.py:40`,
  `cadastros/leitura_portais.py:292`, `cadastros/vistoria.py:495`, `cadastros/listas.py:782`.
- `[C]` O app e a autenticação recusam papel errado (`db.py`, `confere_papel_app` e `confere_papel_auth`).
  Os robôs não têm guarda equivalente.
- `[C]` As units dos robôs carregam o mesmo arquivo de ambiente, então cada uma recebe também as variáveis
  das outras.
- `[S]` Quais robôs estão ligados em produção. O README local os descreve como desabilitados por padrão.

### 1.2 Serviços que abrem site de terceiros

Todos usam `crm_owner`. "Núcleo" é o conjunto da tabela 1.3. L = lê, G = grava, F = função.

| Serviço | Site aberto no processo do banco? | Além do núcleo (tudo `[C]`) |
|---|---|---|
| `crm-robo-excelsior` | Sim, Chromium (`robos/excelsior.py:1139`, `robos/finalizar.py:272`) | só o núcleo; também consome o pedido de canário |
| `crm-robo-canario` | Sim (`robos/canario.py:67`) | G `robo_pedidos` `canario.py:157,164,171,177`; F `robo_registrar_canario` `:107`; F `robo_bater` e L `robo_batimentos` `:187-188`; L `seguradora_config` `:199` |
| `crm-robo-suhai` | Sim (`robos/suhai.py:1008,1266,1491`) | L `pedido_documentos` `suhai.py:629`; G `robo_execucoes.diagnostico` `:716`; F `robo_dados_sha256` `:1090`; L prévia aprovada `:1376`; L `seguradora_config` `:1542`; F `robo_registrar_canario` `:1551` |
| `crm-robo-youse` | Sim, aba em navegador já autenticado | L `pedido_documentos` `youse.py:838`; G `robo_execucoes` `:884` (diagnostico), `:974` (tentativas), `:1420` (provedor_rascunho_id), `:1429` (documentos_enviados), `:1438` (reconciliacao_busca); L par, config e F `robo_canario_ok` `:1330-1333`; L `robo_execucoes` `:1377`; L `seguradora_config` `:1514`; F `robo_registrar_canario` `:1519` |
| `crm-robo-bradesco-cadastro` | Sim (`robos/bradesco_cadastro.py:1647,1960,2132,2358`) | L `pedido_documentos` `:828`; L/G `robo_execucoes` `:915,941,1997,2037,2273,2301`; F `robo_dados_sha256` `:1714`; sondagem: L pares, config e F `cadastro_trava_equipe` `:2160-2171`, trava do par `:2226`, G `pedido_seguradoras.sondagem_*` `:2233`, F `robo_bradesco_concluir_sondagem` `:2243`; L `seguradora_config` `:2422`; F canário `:2436` |
| `crm-robo-mapfre` | Fala com servidor de e-mail e lê respostas de fora; o Chromium só monta imagens (`robos/mapfre.py:119,142`) `[S: não acessa site]` | L `pedido_documentos` `mapfre.py:204`; F `robo_dados_sha256` `:228`; G `robo_execucoes` `:248,357,496`; L `:395,474,520`; F `robo_reconciliar_automatico` `:504`; L `seguradora_config` `:610`; G `robo_canario_execucoes` `:619` ou F `:623` |
| `crm-robo-zurich` | Sim, só no canário e só página pública (`robos/canario_zurich.py:194`); o preparo lê PDF e chama IA | F `seguradora_tem_robo` `preparar_schmid.py:45`; L `leitura_sql.py:18,29,47`; L canário e `pedido_documentos` `runtime_schmid.py:55,69`; F canário `canario_zurich.py:218`, G direto `:234`; G `orcamento_ia` `ia/extracao.py:117,124,135` |
| `crm-leitura-portais` | Sim, navegador com login salvo | ver 1.4 |
| Vistoria, listas e documentos legados (CLI manual) | Sim | ver 1.4 |

Serviços vizinhos que **não** abrem site de seguradora no processo do banco:

| Serviço | Situação |
|---|---|
| `crm-bradesco`, `-pedidos`, `-sessao` | `[C]` o `bradesco.sh` chama o coletor em processo separado, sem a credencial, e só a CLI de gravação a recebe. É o padrão a copiar. A CLI ainda trata arquivo baixado: `cli.py:681-806` (`coletas_bradesco`) e `:939-1010` (importação). `[S]` o coletor não a obtém por outro caminho (o `bradesco_coletar.py` não foi lido) |
| `crm-robo-metlife` | `[C]` sem navegador. Lê par, pedido e dados `metlife_worker.py:36-38,60`; config `:70,225`; **`usuarios` `:193`** (papel, e-mail, ativo, pendente); grava `robo_execucoes` `:129`, `metlife_acoes` `:151-166,245,275`; expurga em `metlife_retencao.py:47,83`; lê `pedido_documentos` em `metlife_executor.py:58` |
| `crm-robo-avisos` | `[C]` só Telegram. Lê fila, canário, coletas, pedidos, `inquilinos`, config, `importacoes_producao` e batimentos `avisos.py:75-188`; grava `robo_avisos` `:110-151` e `coletas_bradesco` `:262` |
| `crm-resumo-diario`, `crm-expurgo` | `[C]` sem portal. Ficam como estão |
| `crm-receita-semanal` | `[C]` sem navegador, mas consulta um serviço de terceiros pela internet e monta a conexão do dono por fora de `abrir_engine` (`cli.py`). Segue como dono até o fechamento, que decide o destino dela |

### 1.3 Núcleo comum dos robôs de cadastro (`[C]`)

| Objeto | Uso | Onde |
|---|---|---|
| `robo_execucoes` | G: encerra esgotadas, reivindica, conclui | `robos/excelsior.py:205,212-226,302,327` |
| `robo_execucoes` | G: recupera, reivindica, aborta e devolve o finalizar | `robos/finalizar.py:71-93,162,181`; L `:407` |
| `robo_execucoes`, `coletas_bradesco` | L contagem do dia; G `passo` e `diagnostico` | `robos/diagnostico.py:180-194,207,234` |
| `pedido_seguradoras` | L seguradora, status e pedido | `robos/excelsior.py:219,288-291,343`; `robos/historico.py:238` |
| `robo_canario_execucoes` | L último resultado | `robos/excelsior.py:358` |
| `robo_em_pausa` | F | `robos/excelsior.py:221`; `robos/finalizar.py:93` |
| `robo_snapshot`, `robo_dados_sha256` | F: pedido inteiro, **dados bancários**, documentos, config, aceite, sócios (0029:98, 0054) | `robos/excelsior.py:339-343` |
| `robo_motivo_finalizar`, `robo_registrar_intencao_clique`, `robo_concluir_finalizacao`, `robo_marcar_indeterminado` | F (0030) | `robos/finalizar.py:107-220` |
| `robo_registrar_rodada` | F, já `SECURITY DEFINER` (0058:70) | `robos/historico.py:173` |
| `robo_bater` | F (0073) | `robos/batimento.py:86` |

### 1.4 Leitura de portais e comandos manuais (`[C]`)
- **Controle:** `cadastros/leitura_portais.py:118,133,144,164` (`leituras_portal`);
  `cadastros/listas.py:159,168` (`controle_leitura_portal`).
- **Base:** `base_corretores/leitura_portal.py`: `corretores` L `:136,360,395`, **G `:373`**;
  `vinculos_seguradora` `:399,463,555`; `aliases_seguradora` L `:152,172`, G `:422`; `ausencias_portal`
  `:481,490`; `fila_revisao` `:144,325,454,468,502`; `controle_leitura_portal` `:610,636,678`.
- **Produção:** `producao/revincular.py` cria **sessão de gestor** `:85-88`, grava `producao_corretor` `:46` e
  `auditoria_producao` `:190`, apaga a sessão `:110`.
- **Justos (dinheiro), no mesmo processo:** `justos/coleta.py:40,139,141,156,192,217,333` e
  `justos/rotas.py:215,223,232` (importações de renda); `justos/apolices.py:258,270,279`;
  `justos/corretoras.py:156,195,199,207`; publicação por `justos_renda_publicar_meses` (0085:49).
- **Vistoria (CLI manual, portal):** `cadastros/vistoria.py:315,356,376,414-417` e `cadastro_fechar_vistoria`
  (0057:95). **Documentos legados (CLI manual):** histórico, documentos e pedidos, com
  `cadastro_registrar_documento_legado`; exige `crm_owner` em `cli.py:1555`.
- `cadastros/vistoria.py:267-270` **exige** `crm_owner`, e a leitura de portais reusa essa função. Trocar
  só a variável quebra o serviço com `papel_invalido`.

## 2. Permissões mínimas

### 2.1 Efeito da RLS: o que muda na troca
`[C]` O `crm_owner` não é superusuário nem `BYPASSRLS`, e as tabelas usam `FORCE ROW LEVEL SECURITY`.
Ele vê todos os inquilinos porque há políticas `TO crm_owner USING (true)`: `robo_execucoes` 0029:232-235,
`robo_canario_execucoes` 0030:602-612, `robo_pedidos` 0035:37-45, `coletas_bradesco` 0016:34-48, tabelas de
cadastro 0017:794, `robo_avisos` 0042:32-35, `metlife_*` 0069:54-64, leitura de portais 0075, Justos
0082 a 0091. `robo_batimentos` não tem RLS (motivo em `tests/test_privilegios_db.py`).

Há dois modos de falha se a troca for só da credencial:

| Situação do `crm_robo` | Resultado |
|---|---|
| Sem `GRANT` na tabela | Erro 42501. Visível, robô para |
| Com `GRANT` e sem política própria | `SELECT` e `UPDATE` acham **zero linhas, sem erro**; `INSERT` falha |

Onde o segundo modo muda o resultado:

| Ponto | Com zero linhas |
|---|---|
| Reivindicar (`excelsior.py:212`, `finalizar.py:85`) | fila parece vazia; pedidos esperam para sempre |
| `canario_falhou` (`excelsior.py:348-362`) | devolve "não falhou": **falha aberta**, prepara com canário vermelho |
| `robo_em_pausa` (0071:15) | devolve "não pausado": **falha aberta** |
| `robo_canario_ok` (0030) | devolve falso: recusa o envio (falha fechada) |
| `concluir`, `abortar` | parece "trava perdida"; resultado descartado |
| Canário (`seguradora_config`) | nenhum inquilino; na MAPFRE conta como sucesso (`mapfre.py`, `not tenants`) |
| Teto diário do diagnóstico por IA | conta zero e deixa de limitar |
| Avisos | silêncio, igual a "está tudo bem" |

Uma política por `app.tenant` não serve para reivindicar, porque a fila é única para todos os inquilinos
e o robô só descobre o inquilino depois. Uma política `USING (true)` devolveria ao robô o que se quer tirar.

**Decisão proposta:** nenhum `GRANT` de tabela e nenhuma política para `crm_robo`. O acesso passa por
funções `SECURITY DEFINER` do `crm_owner`. Dentro delas valem as políticas atuais do dono, os filtros
ficam na função e o segundo modo de falha não existe.

### 2.2 Por que `SECURITY DEFINER`, e em quais funções
`[C]` `robo_snapshot`, `robo_dados_sha256`, `robo_em_pausa`, `robo_canario_ok`, `robo_motivo_finalizar`,
`robo_registrar_intencao_clique`, `robo_concluir_finalizacao`, `robo_marcar_indeterminado`,
`robo_registrar_canario`, `robo_reconciliar_automatico`, `robo_bater`, `cadastro_trava_equipe` e
`cadastro_aguardam_aceite` rodam com os direitos de quem chama. Só funcionam porque quem chama é o dono.

Elas **não** mudam e o `crm_robo` **não** ganha `EXECUTE` nelas: várias aceitam qualquer inquilino e par, e
`cadastro_trava_equipe` precisa continuar assim para a RLS valer no `crm_app`. Criamos funções novas
`robo_svc_*`, que conferem a trava e chamam as antigas. Dentro da nova, as antigas e os gatilhos rodam
como o dono, sem direito extra para o robô.

Regras de toda `robo_svc_*`: dono `crm_owner`; `SET search_path = pg_catalog, public, pg_temp`; nomes
qualificados; sem SQL dinâmico; `REVOKE ALL ... FROM PUBLIC, crm_app, crm_auth, crm_publico`;
`GRANT EXECUTE` só ao `crm_robo`; colunas de retorno explícitas, nunca `SELECT *`. As que recebem execução
exigem também o dono da trava e recusam com `lease_perdida` se ela não for dele ou tiver vencido. As
exceções, que atuam depois do fim da execução, são só as marcadas com † em 2.3; nenhuma devolve dado pessoal.
Há mais uma, só no prazo: `robo_svc_concluir_envio` aceita a trava vencida se a execução ainda for `rodando`,
do mesmo dono e com a intenção de clique gravada, para não perder o protocolo já lido. É seguro porque a
linha fica travada e a recuperação limpa o dono e muda a situação: execução já recuperada é recusada.

### 2.3 Permissão por tabela e coluna

Direito direto do `crm_robo`: **nenhum** em todas as linhas. A tabela diz o que cada função alcança.

| Tabela | Função nova | Lê (colunas) | Grava (colunas) |
|---|---|---|---|
| `robo_execucoes` | `robo_svc_reivindicar(seguradora, etapa, dono, lease)`; embute o encerramento das vencidas | id, tenant_id, par_id, pedido_id, previa_execucao_id, aprovada_hash | situacao, motivo, trava_dono, trava_ate, tentativas, iniciado_em, concluido_em |
| `robo_execucoes` | `robo_svc_renovar(execucao, dono)` | — | trava_ate, com teto |
| `robo_execucoes` | `robo_svc_concluir_preparo(execucao, dono, ...)` | — | situacao (lista de finais do preparo), motivo, previa, dados_sha256, previa_sha256, config_versao, expira_em (calculada no banco), prints, tempos, diagnostico, trava, concluido_em |
| `robo_execucoes` | `robo_svc_abortar`, `robo_svc_devolver` | — | as de `finalizar.py:162,181` |
| `robo_execucoes` | `robo_svc_progresso(execucao, dono, ...)` (Youse, MAPFRE `mapfre.py:357`) | documentos_enviados, provedor_rascunho_id | provedor_rascunho_id, documentos_enviados |
| `robo_execucoes` | `robo_svc_desfecho(execucao)` † | situacao e motivo, só códigos | — |
| `robo_execucoes` | `robo_svc_previa_aprovada(execucao, dono)` | prévia ligada à própria execução | — |
| `robo_execucoes` | `robo_svc_motivo_finalizar(execucao, dono)`, antes de abrir o navegador | o código de `robo_motivo_finalizar`, ou nulo se pode finalizar | — |
| `robo_execucoes` | `robo_svc_indeterminadas(seguradora)` e `robo_svc_busca_registrar(execucao, achado)` † (MAPFRE, Bradesco, Youse) | id, tenant_id, par_id, datas e o identificador de busca, só `envio_indeterminado` | reconciliacao_busca, só acrescenta |
| `robo_execucoes` | `robo_svc_rascunhos_vencidos(seguradora)` † (MAPFRE `mapfre.py:520`) | id, provedor_rascunho_id | provedor_rascunho_id, só para limpar |
| `robo_execucoes`, `coletas_bradesco` | `robo_svc_diagnostico_reservar` e `_gravar` † | contagem do dia, só como sim/não | passo, diagnostico |
| `robo_execucoes` | `robo_svc_diagnostico_catalogo` †, para o motivo que o catálogo explica sem IA | — | diagnostico, só o que falta |
| `pedidos_cadastro`, `pedido_dados_bancarios`, `pedido_socios`, `pedido_aceites` | `robo_svc_snapshot(execucao, dono)` | o conteúdo atual de `robo_snapshot` do par reivindicado, hash e status | — |
| `pedido_documentos` | `robo_svc_documentos(execucao, dono)` | id, tipo, socio_id, storage_chave, mime, tamanho, sha256, só `situacao = 'ok'` do pedido reivindicado | — |
| `pedido_seguradoras` | `robo_svc_sondagem_pares`, `_reservar`, `_gravar` (só Bradesco) | tenant_id, par, cnpj e o necessário para agendar, só `enviado` | sondagem_em, sondagem_resultado; conclusão via `robo_bradesco_concluir_sondagem` |
| `pedido_seguradoras`, `pedido_historico` | `robo_svc_intencao`, `_concluir_envio`, `_indeterminado`, `_reconciliar` † | — | o que as funções de 0030 e 0052 já gravam; se o par mudou durante o envio, também o protocolo, só na execução |
| `seguradora_config` | `robo_svc_config(seguradora)` | tenant_id, versao, valores_fixos | **nenhuma** (`envio_real_ativo` e pausa seguem com o gestor) |
| `robo_canario_execucoes` | `robo_svc_canario_estado`, `robo_svc_canario_gravar` | último resultado | uma linha, cancelando a fila só no caso atual |
| `robo_pedidos` | `robo_svc_pedido_canario_*` | id do pedido pendente | situacao, trava, datas |
| `robo_batimentos` | `robo_svc_bater`, `robo_svc_ultima_batida` | ultimo_em do próprio robô | a linha do robô |
| `robo_rodadas*` | `robo_svc_registrar_rodada` † | ids apagados pela retenção, só do mesmo robô e inquilino | uma rodada, da própria execução ou do canário |
| `orcamento_ia` | `robo_svc_ia_reservar`, `_acertar` (Zurich) | saldo como sim/não | reserva e acerto; a linha do mês herda o teto da mais recente do mesmo inquilino e uso, ou US$ 20 |
| `metlife_acoes`, `metlife_dados` | `robo_svc_metlife_*` | ação reivindicada, dados do par, **"solicitante ainda pode?" como sim/não** em vez de `usuarios` | situação e resultado da ação |

Detalhes que a implementação precisa respeitar:
- **Colunas que nunca aparecem como parâmetro:** aprovada_por, aprovada_em, aprovada_hash,
  previa_execucao_id, reconciliada_por, reconciliada_em. `intencao_clique_em` só muda por
  `robo_svc_intencao`, com as conferências de 0030.
- **Diagnóstico depois do fim:** `[S]` alguns caminhos gravam o diagnóstico quando a trava já foi limpa.
  A função aceita trava viva ou execução encerrada há até 15 minutos, e só preenche o que está vazio.
- **Histórico das rodadas:** `robo_registrar_rodada` (0058) aceita qualquer robô e inquilino e continua só do
  dono. O `crm_robo` usa `robo_svc_registrar_rodada` (0115), e `historico.py` escolhe pelo papel da conexão.
  - Com execução: inquilino, robô e pedido saem do banco, e o que for informado diferente é recusado. A rodada é
    gravada depois de concluir, ou com a trava perdida, então não se exige trava viva: basta a execução ter
    começado, a trava ou o fim ter no máximo 1 hora e o dono, se ainda houver, ser quem chama. O prazo não usa
    `iniciado_em`, que no preparo guarda a hora da primeira tentativa. Se outro robô já tomou a execução, a
    rodada `lease_perdida` do primeiro não é gravada; fica só o aviso no log.
  - Sem execução: só `canario`, sem print, global ou do inquilino com pedido de canário concluído há até
    15 minutos. `backup` e `bradesco` são recusados.
  - A poda (3 últimas e 30 dias) alcança só o mesmo robô e inquilino; a dos demais é do expurgo diário.
  - **Limite aceito:** o histórico não é prova contra um robô falho. Quem souber o id de uma execução encerrada
    há até 1 hora pode gravar 3 rodadas falsas, e a poda apaga as verdadeiras daquele robô e inquilino. No
    canário global não há janela nem execução que comprove, e todos os inquilinos veem o resultado.
  - **Texto livre:** a máscara de e-mail e número continua no Python (`_sem_dado_pessoal`). A função só limita
    o tamanho (resumo em 300 caracteres, detalhe em 64 KiB); não confere se há dado pessoal.
- **Reconciliação automática:** só sai de `envio_indeterminado` ainda sem conferência humana, como em 0052, e a
  função nova aceita só execuções da MAPFRE. Um robô falho poderia registrar protocolo falso nesse estado; o
  histórico com origem robô permite achar e corrigir.
- **Trava que hoje não é conferida:** `[C]` `youse.py:884,1420,1429` gravam só por `id`. Com a função, um
  robô que perdeu a trava passa a receber erro. É melhoria, mas muda o comportamento e precisa de teste.
- **`session_user`:** `[C]` o gatilho `metlife_congelar_edicao` (0069) compara `session_user` com
  `current_user` para liberar o `DELETE` do expurgo. Com `crm_robo` a liberação não vale, o que é o desejado:
  só o expurgo, que segue como dono, apaga. `revincular.py:87` também exige o dono e fica no gravador.
- **Definição final:** várias funções foram refeitas por substituição de texto em migrações posteriores.
  Conferir `pg_get_functiondef` e `prosecdef` num banco de teste antes de escrever a função nova.

### 2.4 Leitura de portais, Justos, vistoria e documentos legados
Não recebem o `crm_robo` para gravar. Criam corretores, abrem sessão de gestor e gravam renda, então um
papel que fizesse isso deixaria de ser mínimo. A proposta é a separação que o Bradesco já usa:

1. **Navegador**, sem nenhuma credencial de banco: lê o portal e grava um arquivo com formato fechado.
2. **Gravador**, como `crm_owner` e sem navegador: reserva o dia, valida o arquivo (formato, tamanho,
   quantidade, inquilino e seguradora esperados) e só então aplica as regras atuais.

Os freios já existentes (queda de volume, fila de revisão, homologação da Justos) continuam no gravador.

#### 2.4.1 Arquivo de uma leitura e gravador (parte 17, pronta)
Código em `cadastros/leitura_arquivo.py` (arquivo, sem banco) e `cadastros/leitura_gravador.py` (gravador,
sem Playwright). O comando `leitura-portais` usa os dois desde a parte 18 (2.4.2).

**Arquivo.** JSON em UTF-8, um por leitura, em `~/.local/state/crm/listas-entregas/` (pasta 0700, arquivo
0600), com o nome `<seguradora>_<tenant>_<leitura>.json`. A pasta é separada de `listas/` porque lá fica o
histórico que serve de base para a trava de 80%. A gravação usa rascunho, `fsync` e troca de nome.

| Campo | Tipo | Conferência no gravador |
|---|---|---|
| `versao` | inteiro, só `1` | mudança de campo exige versão nova |
| `tenant` | uuid | igual ao inquilino esperado |
| `seguradora` | texto | igual à seguradora esperada |
| `leitura` | inteiro positivo | igual à leitura reservada (`leituras_portal.id`) |
| `coletada_em` | data e hora com fuso | entre a reserva e agora; depois da última lista aplicada |
| `total` | inteiro, zero ou mais | igual à quantidade de linhas |
| `linhas` | lista de 4 textos: código, nome, documento, situação | até 20.000 linhas, 500 caracteres por campo, sem NUL |

Todos os campos são obrigatórios. Campo a mais, a menos ou de outro tipo recusa o arquivo. Ele também tem de
ser arquivo comum (sem link), do próprio usuário, fechado aos outros e de até 10 MiB.

**Gravador.** `reservar` devolve o id da leitura ou o motivo de não ler agora. `gravar` confere o arquivo,
aplica as mesmas travas de volume e regras do caminho atual, encerra a leitura e apaga o arquivo, aceito ou
recusado, porque ele tem dado pessoal. Sobras de um processo que caiu são apagadas na reserva seguinte.
- Recusa: nada muda na base e a leitura termina em `falha`, com um destes motivos: `arquivo_ausente`,
  `arquivo_inseguro`, `arquivo_grande`, `arquivo_formato`, `arquivo_outro_inquilino`,
  `arquivo_outra_seguradora`, `arquivo_outra_leitura`, `arquivo_fora_da_hora`, `arquivo_repetido`. Valem
  também os motivos que já existiam (`total_incompleto`, `lista_vazia`, `total_abaixo_de_80_por_cento`).
- Erro não previsto: a leitura termina em `falha` com o motivo fixo `erro_inesperado`, sem o conteúdo do erro,
  e o erro segue para quem chamou.
- Limite: se o processo cair entre aplicar e encerrar, a base fica certa, mas repetir a gravação encerra a
  leitura em `arquivo_repetido` com as contagens zeradas, e ela gasta uma das 2 do dia.
- Repetido: a leitura já encerrada devolve `leitura_nao_aberta` e o registro dela não muda. Uma trava no
  banco, por inquilino e seguradora, impede dois gravadores ao mesmo tempo.
- Aviso: o de sempre, por `_avisar`. Falha avisa na segunda do dia, como hoje.

#### 2.4.2 Navegador sem credencial (parte 18, pronta)
O comando `leitura-portais` (`cadastros/leitura_portais.py`) é o gravador. Para cada lista ele abre um processo
filho, `python -m app.cadastros.leitura_navegador`, que lê o portal e escreve o arquivo de 2.4.1. Argumentos,
horários, freios, avisos e unit não mudaram.

1. **Trava do Chrome:** só o gravador a segura, da reserva à gravação. O filho não a pede e não a herda. Com a
   trava na mão, o gravador chama `_interromper_abandonadas` e, por seguradora, `reservar`, o filho e `gravar`.
2. **Ambiente do filho:** lista do que passa (`HOME`, `PATH`, idioma, `XDG_*`, `WSL*`, `PYTHON*`, `PLAYWRIGHT_*` e
   poucos outros), e não do que sai. Nenhuma variável de banco chega a ele, nem os outros segredos do serviço,
   como Telegram e o segredo da Justos. Variável nova de que o navegador precise tem de entrar em `_AMBIENTE`.
3. **Resposta do filho:** uma linha, `ok` ou um motivo de `leitura_arquivo.MOTIVOS_NAVEGADOR`. O filho filtra e o
   gravador confere de novo; qualquer outra coisa vira `navegador_resposta_invalida`. A saída de erro é descartada,
   porque pode citar dado do portal. Em `erro_inesperado` e na queda ao subir (`navegador_caiu`), a linha traz
   também o nome da classe do erro: só letras, números e sublinhado, até 60 caracteres. O gravador registra esse
   nome no log, nunca a mensagem nem o traceback.
4. **Queda e demora:** cada passada tem até 10 minutos. Depois disso o filho recebe SIGTERM, para fechar a aba que
   abriu, e em 10 segundos o grupo de processos dele é morto. A leitura termina em `falha`, com
   `navegador_travado` ou `navegador_caiu`, e a próxima seguradora segue. O Chrome dos robôs continua aberto, como
   sempre. Se o gravador morrer, o sistema encerra o filho (`PR_SET_PDEATHSIG`). O filho recebe o pid do
   gravador e sai antes de usar o Chrome se ele já tiver morrido.
5. **Login:** a primeira passada só responde `login_necessario` se a sessão caiu. O gravador reserva o login do
   dia (`leitura_gravador._reservar_login`, com a trava da Youse entre inquilinos) e abre a segunda passada, com
   uma permissão de uso único: se o portal devolver ao login depois de entrar, termina em `navegador_sem_login`,
   sem segundo login, e o dia não fica bloqueado: a leitura seguinte vale se alguém entrar à mão.
   Reserva negada termina em `login_bloqueado`; na Youse, em `navegador_sem_login`, que não bloqueia o dia. São
   no máximo duas passadas na mesma leitura. `login_necessario` nunca é motivo final.
   Na Youse a reserva também é feita antes de abrir a segunda passada, e não mais logo antes do botão: se essa
   passada falhar antes do clique (Chrome fora do ar, demora), o login do dia fica gasto para todos os inquilinos
   e para a vistoria, sem clique nenhum. O erro é para o lado seguro: nunca há dois logins no dia.
6. **Fim da rodada:** um só `_avisar` com todos os resultados; batimento e `_revincular_producao` no gravador.
   Erro não previsto em uma seguradora vira `erro_inesperado` nela e não para as outras. Erro de banco ainda para
   a rodada, como antes.
7. **Prazo da rodada:** 50 minutos, contados do começo do comando em relógio monotônico; a unit mata em 70. A
   espera da trava (até 10 minutos) e cada passada usam no máximo o que resta.
   - Uma passada só começa com o tempo dela inteiro pela frente (10 minutos e 10 segundos). Sem isso, a
     seguradora sai como `pulada sem_tempo`. A mesma conta é feita antes de reservar o login, que então não é
     gasto. A reserva da leitura é apagada: não conta entre as 2 do dia nem aparece como falha do portal.
   - Receita e SUSEP: depois do prazo, a consulta vale como fora do ar e o corretor fica para a próxima leitura.
     Só o pedido já aberto pode passar do prazo.
   - Renda da Justos: só começa se couber (`pulada sem_tempo`, sem gastar tentativa). No prazo, ela é cortada no
     próprio processo, por alarme: a tentativa fica `interrompida`, como em uma queda, e sai o aviso `justos_falha`.
   - Batimento e avisos saem do mesmo jeito. Rodada em que faltou tempo bate `falha` e o comando sai com 1. Não
     há aviso próprio no Telegram para seguradora pulada: isso pede um motivo novo em `robos/avisos.py`.
8. **Ensaio (`--dry-run`):** o mesmo filho sem credencial entrega o arquivo em uma pasta temporária, apagada no
   fim, com o número de leitura fixo 1, que não existe no banco. `leitura_gravador.ensaiar` faz as conferências
   do arquivo, menos as que dependem da leitura reservada (hora e repetição), e as regras sem gravar. A única
   escrita possível é a de antes: com a sessão caída, a reserva do login do dia, porque o login é real.

**O que ainda falta.**
- A renda da Justos roda no fim do mesmo comando e ainda abre o navegador no processo que tem a credencial: ela
  usa o banco entre as leituras. Sai nas partes 19 e 20. Até lá, com a coleta da Justos ligada, o serviço não
  cumpre a regra inteira.
- O filho roda com o mesmo usuário do sistema. Ele não recebe a senha, mas um invasor com execução de código
  poderia ler os arquivos desse usuário ou o ambiente do processo pai. Só a pergunta 3 fecha isso.

**Como voltar atrás.** Publicar de novo o código anterior à parte 18 e nada mais: não há migração, variável nem
mudança na unit. As tabelas, a trava do Chrome e a pasta `listas/` são as mesmas nas duas versões. Se a troca
acontecer no meio de uma rodada, a leitura aberta é encerrada como `interrompida` na rodada seguinte. O código
antigo não olha `~/.local/state/crm/listas-entregas/`: se sobrar arquivo lá, apague a pasta, porque ele tem dado
pessoal. Motivos novos já gravados aparecem na tela com o texto genérico.

## 3. O que o papel não alcança, e a prova

Os testes ficam em `backend/tests/test_crm_robo_db.py`, conectados de fato como `crm_robo`. Cada negação
tem de ser o SQLSTATE 42501, para "zero linhas" não passar por sucesso.

| Não alcança | Teste |
|---|---|
| Usuários e hash de senha (`usuarios`) | `test_robo_nao_le_nem_grava_usuarios` |
| Sessões, tentativas de login, 2FA, convites, funções `auth_*` | `test_robo_nao_alcanca_autenticacao`: tabelas e `EXECUTE` de cada `auth_*` do catálogo |
| Auditoria (`auditoria_*`, `metlife_auditoria`) | `test_robo_nao_le_nem_grava_auditoria`; a conclusão legítima da sondagem grava uma linha só, com origem robô |
| Dinheiro: produção, prêmio aceito, metas, Justos, orçamento de IA | `test_robo_nao_alcanca_dinheiro`, parametrizado pelas tabelas do catálogo com esses prefixos |
| Dados bancários avulsos (`pedido_dados_bancarios`, bancários de corretores) | `test_robo_nao_le_bancario_direto` |
| Pedido que não reivindicou, de qualquer inquilino | `test_snapshot_exige_trava`: sem trava, trava vencida, dono errado e execução de outro inquilino dão `lease_perdida` |
| Aprovar, criar execução, ligar envio real, pausar, reconciliar como gestor | `test_robo_nao_aprova_nem_configura`: sem `EXECUTE` em `robo_confirmar_envio`, `robo_alterar_ativacao`, `robo_pausar`, `cadastro_reconciliar_envio`; sem `UPDATE` em `seguradora_config` |
| Clicar sem aprovação válida | `test_intencao_recusa_hash_pausa_e_canario` |
| Funções internas com inquilino livre (`robo_snapshot` etc.) | `test_robo_nao_chama_funcoes_internas` |
| Esquema, papéis, tabelas temporárias | `test_robo_sem_ddl_nem_papeis`: `CREATE`, `ALTER`, `SET ROLE` para cada papel; `pg_has_role` falso para todos; atributos do papel |
| Qualquer coisa nova | `test_lista_fechada_do_robo`: compara o catálogo (`has_table_privilege`, `has_any_column_privilege`, `has_sequence_privilege`, `has_function_privilege` em `public`) com uma lista fixa; função nova sem `REVOKE` de `PUBLIC` ou `GRANT` novo quebra o CI |

Lista esperada: zero tabelas, visões e sequências. Funções: as `robo_svc_*`,
`robo_bradesco_concluir_sondagem` (se não for embrulhada) e as auxiliares já abertas a `PUBLIC`, cada uma
com motivo escrito no teste, no estilo de `tests/test_privilegios_db.py`.

**Limite honesto.** O papel protege o banco, não o computador. `[C]` Os serviços rodam no mesmo usuário do
sistema e guardam anexos em disco. Quem controlar o processo ainda alcança o que esse usuário alcança. O
ganho completo depende também do isolamento do sistema (pergunta 3). E o `crm_robo` é comum aos robôs:
um deles pode reivindicar a fila de outro (pergunta 1).

**Mais dois limites do papel único.** Qualquer robô pode gravar um canário bom para qualquer inquilino e
seguradora. Isso derruba só essa barreira: a aprovação do gestor, o envio real ligado e o hash continuam
valendo. E, nos 15 minutos depois do fim de uma execução, quem souber o id grava o passo e o diagnóstico
dela, mesmo de outro inquilino, porque a trava já foi limpa; os ids vêm da fila comum. O mesmo vale para a
rodada do histórico, até 1 hora depois do fim. O banco confere o
formato do que é gravado, não a autoria. Só um papel por robô (pergunta 1) reduz os dois.

**Diagnóstico recusado no fim do preparo.** `robo_svc_concluir_preparo` recusa a conclusão inteira se o
diagnóstico estiver fora do formato (`parametro_invalido`). O robô repete a conclusão com o diagnóstico
nulo e registra a recusa no log; sem isso, a execução volta à fila e termina em `tentativas`, sem o motivo
real. O mesmo vale para `robo_svc_abortar`. Regra das partes 8 a 12.

**Falta de permissão com o pedido em mãos.** Com 42501 ou 42883 o pedido não vai à revisão manual, mas a
tentativa é gasta. No preparo, a execução volta à fila quando a trava vence (40 minutos) e, na terceira vez,
termina em `erro`/`tentativas`; corrigida a permissão, o preparo precisa ser pedido de novo. No envio há uma
tentativa só: nada é clicado, a execução termina em `abortada`/`lease_vencida`, o par continua em
`pronto_para_envio` e o gestor confirma de novo. O painel da Excelsior fica em erro até a mesma etapa
provar que a permissão voltou, ou até o robô ser reiniciado: no preparo, uma execução concluída com a trava;
no envio, só um `enviado`. Fila vazia, aborto, pausa e trava perdida não limpam o erro.

## 4. Migração em fases

### 4.1 Credencial
- Variável nova: `ROBO_DATABASE_URL`. Fica num arquivo de ambiente só dela, com modo 0600, fora do git.
- `make_robo_engine` em `db.py`, no molde de `make_auth_engine`: exige o papel `crm_robo`, sem superusuário,
  `BYPASSRLS`, `CREATEDB`, `CREATEROLE`, herança nem participação em outro papel. O erro nunca mostra a URL.
- Seletor explícito por serviço: `CRM_ROBO_PAPEL`, com `crm_owner` (padrão na transição) ou `crm_robo`. Com
  `crm_robo` e variável ausente ou papel errado, o serviço não sobe. **Não existe volta automática ao dono.**
- O ajuste da unit de cada robô migrado define `CRM_ROBO_PAPEL=crm_robo`, carrega o arquivo novo e retira
  `MIGRATION_DATABASE_URL` do processo com `UnsetEnvironment=`. `[S]` Confirmar na documentação da versão
  instalada do systemd que isso vale também para o que veio de `EnvironmentFile=`; o serviço confere na
  subida e para se a variável do dono ainda estiver presente.

### 4.2 Quem faz o quê
| Passo | Quem | Exige |
|---|---|---|
| Criar o papel e a senha: `LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT`, como no README local para o `crm_publico` | Enzo | superusuário do Postgres; sem sudo no notebook |
| `GRANT CONNECT` no banco, se `PUBLIC` não o tiver | Enzo | dono do banco |
| Gravar `ROBO_DATABASE_URL` no arquivo de segredo | Enzo | acesso ao usuário do serviço |
| Migração com as funções e os `GRANT` | `atualizar.sh`, como `crm_owner` | nada novo; `exige_papel(conn, 'crm_robo')` falha antes de aplicar se o papel faltar |
| Trocar a unit de um robô e reiniciá-lo | Enzo | systemd de usuário, sem sudo |
| Staging, se em uso (`deploy/staging/provisionar.sh`) | Enzo | root |

Nenhum agente recebe a senha nem roda passo de superusuário.

### 4.3 Fases
| Fase | Entrega | Volta |
|---|---|---|
| 0. Preparo | papel no CI e nos ambientes de teste; migração só aditiva; testes da seção 3; guarda. Nada muda em produção | deixar as funções sem uso, ou migração para baixo |
| 1. Código | robôs chamam `robo_svc_*`, ainda como `crm_owner` | release anterior (as funções a mais não atrapalham) |
| 2. Excelsior e canário | primeira troca de papel, menor superfície | tirar o ajuste da unit e reiniciar só esse robô |
| 3. Suhai | anexos e prévia aprovada | igual |
| 4. Bradesco cadastro | sondagem e renovação da trava | igual |
| 5. Youse | progresso parcial | igual |
| 6. MAPFRE e Zurich | e-mail, reconciliação, IA | igual |
| 7. MetLife e avisos | não abrem site; entram para o arquivo comum perder a credencial | igual |
| 8. Leitura de portais e Justos | navegador separado do gravador | release anterior, com o timer desligado antes |
| 9. Vistoria, listas, documentos legados | mesma separação | release anterior |
| 10. Fechamento | tirar `MIGRATION_DATABASE_URL` do arquivo comum e remover `CRM_ROBO_PAPEL`; só `crm_robo` é aceito | recolocar a variável e a release anterior |

Nas fases 2 a 7 a fase 1 já está em produção, então a volta é só de configuração: o dono executa as
mesmas funções. Um robô só passa à fase seguinte depois de 5 dias úteis com canário verde, uma execução
real ou simulada até a prévia e nenhum erro 42501. Antes de cada troca, esperar a execução em andamento
terminar. O serviço que não estiver ligado em produção é trocado e provado só com página simulada.

O `atualizar.sh` continua como `crm_owner`: precisa travar as tabelas para esvaziar a fila, fazer backup e
migrar. O backup passa a conter concessões ao `crm_robo`, então o papel precisa existir **antes** de restaurar.

## Modelo de dados
Sem tabela nem coluna nova. Um papel do cluster (criado fora da migração) e as funções da seção 2.3.

Migração: aditiva; reversível, removendo as funções novas e seus `GRANT`. Não apaga nem altera função
existente. O papel não é removido pela migração para baixo, porque é do cluster e não do banco.

## Contrato da API
N/A. Nenhuma rota muda.

## Telas
N/A. Um robô parado por falta de permissão aparece pelo batimento, que já existe.

## Casos de borda
- `ROBO_DATABASE_URL` aponta para o dono → não sobe, com o nome do papel e sem a URL.
- Função nova existe e o `GRANT` foi esquecido → erro 42501, robô em erro no painel; não vira fila vazia.
- Trava vence durante o preenchimento → a gravação é recusada com `lease_perdida`; nada é sobrescrito.
- Trava vence antes do clique → `robo_svc_abortar` e `robo_svc_devolver` também são recusadas, nos dois papéis. O
  motivo real (`ja_cadastrado`, por exemplo) vira `abortada`/`lease_vencida`, e o robô pausado nesse momento
  perde a confirmação do gestor, que confirma de novo. Nada é enviado.
- Intenção de clique gravada e o robô é trocado de papel → a recuperação marca `envio_indeterminado`, como hoje.
- Dois robôs, um em cada papel, na mesma fila → permitido na transição; a trava da linha é a mesma.
- Release nova com banco antigo → o `atualizar.sh` migra antes de trocar a release.
- Banco restaurado sem o papel → a conferência da restauração falha com o nome do papel.

## Permissões
Seções 2 e 3. Tabela nova nasce sem acesso para o `crm_robo`: os privilégios padrão (0001 e 0078) só citam o
`crm_app`, e o teste de lista fechada impede que isso mude sem revisão.

## Dados pessoais envolvidos
- O robô continua lendo dados cadastrais, de sócios e bancários do pedido em execução, porque preenche o
  formulário com eles. Passa a não ler os dos outros pedidos.
- A função não registra dados em log nem em mensagem de erro: só código curto. `hide_parameters` continua ligado.
- Testes só com dados fictícios. Retenção não muda.

## Fonte de dados
N/A. Nenhuma fonte nova.

## Riscos
| Risco | Como reduzir |
|---|---|
| Função `SECURITY DEFINER` larga demais vira atalho para o dono | regras de 2.2, teste de lista fechada, revisão de segurança por função |
| Zero linhas sem erro | nenhuma concessão direta; testes exigem 42501; reivindicação com e sem fila testada |
| Regressão no envio real (duplicar ou perder) | reaproveitar as funções de 0030 sem reescrever a regra; rodar os testes dos robôs nos dois papéis |
| Snapshot diferente muda o hash e derruba prévias prontas | a função nova devolve o resultado de `robo_snapshot` sem tocar nele; teste de igualdade |
| Papel único: um robô alcança a fila de outro | sem listar pedidos, só reivindicar; pergunta 1 |
| Arquivos do mesmo usuário do sistema | pergunta 3; a separação da fase 8 reduz, não elimina |
| Robô desligado ser "migrado" sem prova real | registrar como não provado e repetir a conferência quando ligar |
| Papel ausente em CI, banco de teste ou restauração | parte 1 antes de qualquer migração |

## Partes de implementação (até meio dia cada)
1. **Papel nos ambientes:** `.github/workflows/ci.yml`, `tests/conftest.py`, `deploy/staging/provisionar.sh`,
   `testar-restauracao.sh`, README local; `wt-db`, que fica fora deste repositório.
2. **Guarda:** `ROBO_DATABASE_URL`, `CRM_ROBO_PAPEL`, `make_robo_engine` e testes.
3. **Funções do preparo:** reivindicar, renovar, snapshot, documentos, concluir, config; testes de trava.
4. **Funções do finalizar:** intenção, conclusão, indeterminado, abortar, devolver, prévia aprovada.
5. **Funções de apoio:** canário, pedido de canário, batimento, diagnóstico; teste de lista fechada e seção 3.
6. **Núcleo Python** (`excelsior.py`, `finalizar.py`, `diagnostico.py`, `canario.py`, `batimento.py`), testes nos dois papéis.
   Feita (t414i, t414m). O histórico sai igual nos dois papéis: como `crm_robo`, por `robo_svc_registrar_rodada`
   (0115), com a execução e o dono que o núcleo passa. Continua em SQL direto, só do dono, e cada item precisa sair antes da troca do robô que o usa:
   - Avisos do gasto da IA (80% e excedente), que leem `orcamento_ia`: parte 16.
   - `devolver_a_fila` da Youse com a intenção já gravada: parte 11.
   - Motivo e campos em `registrar_rodada_envio`, quando o robô não informa o desfecho: partes 8 a 12.
   - Rodada do preparo: cada robô passa `execucao` e `dono` a `historico.registrar_execucao`, senão o `crm_robo`
     a recusa. A do envio já passa: partes 8 a 14.
   - Falta de permissão em Suhai, Bradesco, Youse e MAPFRE: eles ainda não usam `batimento.sem_acesso`. Um 42501
     iria à revisão manual como `tela`, ou abortaria o envio sem clicar, com o painel em ok: `barreira_falhou`
     em Suhai e Youse, `tela` no Bradesco e `transporte_fora` na MAPFRE. Cada um
     precisa subir o erro e mostrá-lo no painel, como a Excelsior, antes de trocar de papel: partes 8 a 12.
   - Diagnóstico de `coletas_bradesco` e batida dos serviços que não são robôs de cadastro: seguem com o dono.
7. **Units:** ajuste por robô, guia de troca e de volta. Habilita a fase 2.
8. **Suhai.**
9. **Bradesco cadastro:** funções da sondagem.
10. **Bradesco cadastro:** código e testes.
11. **Youse.** Antes de trocar de papel, falta o `fim()` de `youse.py` chamar `_indeterminado` quando ela é
    pausada com a intenção já gravada: `robo_svc_devolver` recusa, e a execução vai a `faltam_documentos`.
12. **MAPFRE.**
13. **Zurich**, com o orçamento de IA.
14. **MetLife:** funções, com a troca da leitura de `usuarios` por sim/não.
15. **MetLife:** código; o expurgo dela passa para o expurgo diário, que já é do dono.
16. **Avisos.**
17. **Leitura de portais:** formato do arquivo e gravador com validação.
18. **Leitura de portais:** navegador sem credencial. **Pronta** (2.4.2); a renda da Justos fica para 19 e 20.
19. **Justos:** gravador.
20. **Justos:** navegador sem credencial.
21. **Vistoria e listas.**
22. **Documentos legados.**
23. **Fechamento:** retirar a variável comum, o seletor e o SQL direto que sobrou. Antes de tirar
    `MIGRATION_DATABASE_URL` do arquivo comum, resolver a conexão da `crm-receita-semanal`: sem a
    variável, ela para com código 2.

As partes 3 a 5 formam uma sequência de migrações aditivas. Cada parte é um PR crítico: testes nos dois papéis e revisão de segurança por quem não implementou, antes do merge.

## Critérios de aceite
- **Dado** o `crm_robo` **quando** o teste percorre o catálogo **então** não há tabela, visão ou sequência
  acessível e as funções são exatamente as da lista.
- **Dado** o `crm_robo` **quando** tenta cada item da seção 3 **então** recebe 42501, ou `lease_perdida` no
  acesso a execução que não é dele; as funções † não devolvem dado pessoal.
- **Dada** uma fila com pedidos de dois inquilinos **quando** o robô reivindica **então** recebe um só e lê
  apenas aquele.
- **Dado** o mesmo pedido fictício **quando** o robô roda como `crm_owner` e como `crm_robo` **então** prévia,
  hash, situação e histórico são iguais.
- **Dado** canário em falha ou robô pausado **quando** roda como `crm_robo` **então** a fila não anda, como hoje.
- **Dado** `CRM_ROBO_PAPEL=crm_robo` **quando** a URL falta, é de outro papel ou a variável do dono está no
  processo **então** o serviço não sobe e a mensagem não contém a URL.
- **Dado** um robô migrado **quando** o ajuste da unit é retirado e o serviço reiniciado **então** ele volta ao
  papel anterior sem migração e os outros robôs não param.
- **Dada** a migração **quando** sobe, desce e sobe **então** termina sem erro e as funções antigas seguem iguais.
- **Dada** a leitura de portais separada **quando** o arquivo tem formato, inquilino ou volume fora do esperado
  **então** nada é gravado e sai aviso.
- **Dada** a fase 10 concluída **quando** se conferem as units **então** nenhum processo que abre site de
  terceiros recebe `MIGRATION_DATABASE_URL`.

## Fora do escopo
- Papel do gravador do Bradesco, do resumo diário, do expurgo e da importação de produção.
- Trocar regra de negócio, prazo de trava, teto de IA ou conteúdo da prévia.
- Tirar o SQL direto do `crm_app` ou rever suas permissões.
- Cofre de segredos, troca periódica de senha e isolamento do sistema operacional (pergunta 3).

## Perguntas para o Enzo
1. **Um papel para todos os robôs ou um por robô?** Recomendação: um só agora. As funções já impedem listar
   pedidos; separar depois é repartir `GRANT`, sem refazer código.
2. **Justos e leitura de portais: separar navegador e gravador, ou dar funções ao `crm_robo`?** Recomendação:
   separar. É dinheiro e criação de corretor, e o Bradesco já funciona assim.
3. **Rodar os robôs com outro usuário do sistema?** Recomendação: sim, em issue própria depois da fase 2.
   Exige sudo uma vez e é o que protege os arquivos de segredo; não deve segurar esta entrega.
4. **Quais robôs estão ligados hoje?** Recomendação: começar pela Excelsior; se estiver desligada, começar
   pelo robô ligado de menor volume, para a prova ser real.
5. **MetLife e avisos entram, mesmo sem abrir site?** Recomendação: sim, por último. Sem eles a credencial do
   dono continua no arquivo comum.
6. **Cinco dias úteis de observação por robô?** Recomendação: sim nos ligados; nos desligados, só a prova
   simulada e nova conferência ao ligar.
7. **Trocar a senha do `crm_owner` no fechamento?** Recomendação: sim, na fase 10, porque ela passou por
   processos que abrem sites. Não há indício de vazamento neste levantamento.
