# Spec 011 — Base de corretores digital (carga, cruzamento com seguradoras, Receita e SUSEP)

- **Status:** aprovada (Enzo, 2026-12-01)
- **Issue:** #<n>
- **Tamanho (/maestro):** crítica (migração de base real, dados pessoais, RLS, coleta em portais logados)
- **Autor / data:** Claude (orquestrador) — 2026-12-01

## Objetivo
Substituir a planilha "BASE DE CORRETORES" (Google Sheets, alimentada por Forms e redigitada à mão, desatualizada) pela base digital do CRM, como fonte oficial. A carga cruza cada corretora com o que as seguradoras mostram (CSV Mapfre + 7 portais), com a Receita Federal (situação cadastral) e com a SUSEP (registro regular), e manda tudo o que não for certeza para uma fila de revisão aprovada pelo Enzo.

**Exigência central: nenhum dado entra como fato sem prova.** Casamento só é automático por CNPJ ou por código já aprovado; todo casamento por nome passa por aprovação humana.

## Decisões tomadas (grill de 2026-12-01)
| # | Decisão |
|---|---|
| Q1 | Trabalho dentro do `crm-schmid` (WSL), branch e spec própria. |
| Q2 | `/maestro` recuperado da lixeira do WSL (cópia, sem apagar nada); orquestração no WSL (orq, agy, codex, tmux). A Fase 0 do prompt original (portar skills para Windows) não será feita. |
| Q3 | Fonte: Google Sheets "BASE DE CORRETORES" (id `1GSq-vSwwNlf9DDvpItxa5wxEJhidrsv5-1Sxp80vzu0`), só leitura. Por Q24, o Enzo exporta o snapshot em xlsx para `dados-reais/planilha/` (o conteúdo não passa pelo contexto de modelos). |
| Q4 | Portais agora: Youse, Mapfre, Zurich, Suhai, Justos, Bradesco, Ezze. Darwin, Pottencial, Excelsior, Sompo, MetLife, Axa ficam `nao_verificado`. |
| Q5 | Coleta única agora via claude-in-chrome, só leitura, documentada para repetir. Coletor Playwright só para portais que o Enzo pedir re-coleta. |
| Q6 | Grupo de abas próprio da sessão no Chrome; Enzo faz login/captcha/2FA. Nenhum clique que altere dados ou aceite termos. |
| Q7 | Automático só por CNPJ ou código aprovado. Nome (qualquer score) vai para revisão, pré-marcado quando score ≥ 92 e candidato único. |
| Q8 | BrasilAPI principal, ReceitaWS reserva, cache local. Receita nunca sobrescreve a planilha: guarda em colunas `*_receita` e diverge → revisão. |
| Q9 | SUSEP pela consulta pública por CPF/CNPJ (`pesquisar?cpfCnpj=`), uma consulta por corretor. O ZIP da base inteira respondeu 401 e não é usado; a busca por nome só entra para as fontes sem CNPJ (Q29) e a PF também é consultada, pelo CPF (Q31). |
| Q10 | Entregas: base no CRM + relatórios xlsx + nova planilha Google "BASE DIGITAL" (a original nunca é escrita). |
| Q11 | Protótipos pelo agy no estilo Grafite Pro (`prototipos/02-grafite-pro`) + padrão de `C:\frota_bradesco\demo\index.html`; 5 telas; 2–3 variações da lista e da fila; dados reais só locais, não publicados. |
| Q12 | Estende `corretores` (spec 006); não cria tabela `corretoras`. |
| Q13 | Responsável na carga = usuário de sistema comercial "A distribuir". Acesso por comercial × seguradora vem depois (fora do escopo). |
| Q14 | Etapa: `ativo` se ≥ 1 seguradora em `Cadastrado`/`Filial`/`Produtor` **e** SUSEP; senão `prospecto`. Baixada na Receita → fila de inativação, sem inativar sozinha. Promoção automática (aplicar-regras) só com cadastrado/filial/produtor; corretora ativa sem número SUSEP volta a prospecto se a SUSEP deixar de dizer Ativo (Q31). |
| Q15 | Banco de worktree (`wt-db create base-corretores`); produção só no corte com OK do Enzo. |
| Q16 | Revisão inicial em xlsx com coluna `DECISAO`, reimportado; revisor único: Enzo. |
| Q17 | Snapshot agora; no corte, reimportação idempotente pega o delta (dado mais novo do sistema não é sobrescrito) e a planilha é congelada. |
| Q19 | CSV Mapfre tratado como **parcial**: ausência nele vira "conferir no portal", não divergência. |
| Q20 | Ordem: carga+Receita+SUSEP (parada) → Mapfre CSV → portais um a um (parada a cada um) → conferência. Protótipos do agy em paralelo após a carga. Implementação de telas só após aprovação dos protótipos. |
| Q21 | Leitura de corretores liberada a gestor, administrativo e comercial; dados bancários continuam restritos como na spec 006. |
| Q23 | Não há corretor cadastrado à mão em produção: a carga parte de tabela vazia, sem merge. |
| Q24 | Dados reais não passam por contexto de modelo (Claude, codex, agy). Claude mapeia só a estrutura dos portais; a extração é script na página que grava CSV direto no disco; scripts locais processam e só contagens/agregados voltam ao modelo; agentes trabalham com fixtures anonimizadas; protótipos leem um JSON local só na renderização. Conferência linha a linha é do Enzo nos xlsx. |
| Q22 | Gestor/administrativo editam tudo; comercial registra contato/interação em qualquer corretora, mas cadastro/vínculos/etapa só nas dele; aprovar a fila de revisão: só gestor. |
| Q25 | Catálogo único de seguradoras: a tabela global `seguradoras` da spec 010 (portal, PK `codigo`). A 0008 acrescenta `tem_exportacao`, `tem_api`, `url_portal`, `ordem` e as 13 da planilha (`codigo` = nome em minúsculas); vínculos e aliases referenciam `seguradoras (codigo)`. Sem seed por tenant. |
| Q26 | Divergência com a Receita (itens abertos de `divergencia_receita`) é resolvida em lote pela Receita só para corretor com situação ATIVA: `base-corretores adotar-receita` grava nome (razão social), cidade e bairro da Receita, guarda o nome antigo em `nome_fantasia` (PJ sem fantasia), registra o valor anterior numa interação, fecha o item como `aprovar` com `decisao_lote: Q26` e marca a procedência como `receita` (a próxima carga da planilha diverge em vez de reverter). Não ATIVA segue na revisão manual. |

## Decisões da 2ª rodada (grill de 2026-12-02, Enzo)
Motivo: a conferência de 2026-12-02 errou em casos reais. A FIDELIX ESSENCE (11444777000161) saiu como "sem SUSEP", mas está ativa na SUSEP e cadastrada na Mapfre e na Zurich. Mapfre e Zurich ficaram com 0 vínculos confirmados porque essas fontes não trazem CNPJ.

| # | Decisão |
|---|---|
| Q27 | O portal manda. Uma corretora confirmada pelo CPF/CNPJ na lista da seguradora está cadastrada nela, seja o que for que a planilha diga. |
| Q28 | **Estado do vínculo**, em ordem: (1) `confirmado` quando `status_verificado` ∈ {cadastrado, filial, produtor, em_processo}; (1b, Q37) `sem_cadastro` quando a fonte diz explicitamente que não há cadastro (`status_verificado` sem_cadastro, nao_aprovado ou nao_tem_interesse), e `outra_assessoria` quando a fonte diz outra assessoria (`nao_verificado` conta como sem status); (2) `nao_achado_portal` quando a seguradora tem fonte carregada, a planilha diz cadastrado/filial/produtor/em_processo e a fonte não tem a corretora; (3) `outra_assessoria` quando a planilha diz outra assessoria; (4) `so_planilha` quando a seguradora não tem fonte e a planilha tem um status positivo ou informativo; (5) `sem_cadastro` no resto. A seguradora "tem fonte" quando existe pelo menos um vínculo dela com `fonte` em (portal, csv). |
| Q29 | **CNPJ de fontes sem CNPJ (Mapfre, Zurich), pelo nome.** O nome da fonte é comparado palavra a palavra: a 1ª palavra tem de ser igual e as demais, em qualquer ordem, têm de ser prefixo de palavras distintas do candidato. ADMR/ADMC/ADMIN… viram ADM e SEGU…/SEGS viram SEG. Na Mapfre (nome cortado em 30 caracteres) a última palavra é descartada. Os candidatos vêm da base (nome e razão social da Receita) e da busca pública SUSEP `pesquisar?nome=<1ª palavra>`. Resultado: **base e SUSEP com o mesmo CNPJ único → automático**; **só uma das fontes com um candidato → automático, marcado `fonte_unica`**; mais de um candidato, CNPJs divergentes ou nenhum → `match_nome` na fila com os candidatos (base + SUSEP). Substitui a Q7 só para essas fontes. Amostra de 14 conferida: 14 corretas. |
| Q30 | **AXA, Excelsior e Pottencial** vêm da planilha consolidada do Enzo (`dados-reais/portais/axa_excelsior_pottencial_<data>.xlsx`: colunas `Corretora`, `CPF/CNPJ`, `Seguradora`, `Observação`), tratada como lista completa (fonte `portal`). Linha com `Observação` preenchida tem CNPJ deduzido → vai para a fila como `match_nome` com o CNPJ sugerido. Darwin, Sompo e MetLife continuam `so_planilha` até chegar a lista delas. |
| Q31 | **SUSEP:** o selo vermelho "Sem SUSEP" (`susep_alerta`) aparece só quando a consulta pública por CPF/CNPJ não encontra a corretora (`nao_encontrada`) ou a situação não é Ativo (`suspensa`, com a situação real). Toda resposta problemática é consultada uma segunda vez antes de gravar. Número SUSEP vazio na planilha **não** é erro: os itens `susep_faltando` abertos são fechados (`fechado_regra_q31`). PF também é consultada, pelo CPF (registro público de corretores; revoga o "CPF não sai do sistema" só para a SUSEP). |
| Q32 | **Nome exibido:** razão social da Receita (com fallback para `nome`), e nome fantasia abaixo. |
| Q33 | **Conferência rigorosa:** o relatório `conferencia_regras_<data>.xlsx` tem uma linha por corretora × seguradora com o que cada fonte disse (planilha, fonte da seguradora com a origem do CNPJ, SUSEP, Receita), o estado final e a regra que decidiu. Casos reais (FIDELIX, XSAFER, nome cortado, nome abreviado, homônimos) viram testes. |
| Q34 | **Q24 relaxada** (Enzo, 2026-12-02): Claude pode ler os dados reais para conferir e testar. Continua valendo: nada de dados reais em commit, fixture, log ou agente externo. |
| Q35 | **Telas:** a Lista usa a variação A simplificada (logo e cor por seguradora, estados da Q28 e selo "Sem SUSEP") e a Fila usa a variação C. Quem implementa é o orquestrador, em branch própria, pelo contrato de `.superpowers/handoff/2026-12-02-telas-base-corretores.md`. Esta spec entrega o cálculo (`estado_vinculo`, `susep_alerta`). Célula (Enzo, 2026-12-02, revisto após ver a v6): a tela fica como está, com as tags da planilha (Cadastrado, Filial, Em processo, Outra Assessoria, Não tem interesse, Sem cadastro, Não aprovado, Produtor). O valor da tag é o conferido (`status_verificado`) quando existe; senão, o da planilha. O estado da Q28 alimenta o relatório, a fila e os filtros, não a cor da célula. Não existe a situação "em transferência"; ela não entra no enum nem nas telas. |
| Q36 | **Status de portal (Ezze, Youse):** Inativo/Cancelado = Sem cadastro; Viabilidade em análise = Em processo. |
| Q37 | **Fonte negativa (Enzo, 2026-12-03):** quando a fonte diz explicitamente que não há cadastro (sem cadastro, não aprovado, não tem interesse), o estado é `sem_cadastro`, mesmo que a planilha diga Cadastrado. Se a fonte diz outra assessoria, o estado é `outra_assessoria`. |
| Q38 | **Ausentes (Enzo, 2026-12-03):** planilha "Cadastrado" ausente na lista completa da seguradora vira Sem cadastro (`base-corretores fechar-ausentes --seguradoras ...`), exceto Suhai, cuja lista pode trazer só as ativas (Enzo confere). Vínculo manual nunca é sobrescrito. |
| Q39 | **Filial e SUSEP (Enzo, 2026-12-03):** planilha "Filial" ausente na fonte mantém Filial (ignorar). Itens de SUSEP suspensa ou não encontrada são fechados como ciente; o selo "Sem SUSEP" continua. |
| Q40 | **Planilha (Enzo, 2026-12-03):** Filial Digital = Filial; Pausado e Em transferência = Sem cadastro (não existe o estado "em transferência"). |

## Abordagens consideradas
1. **Escolhida — extensão do CRM + coleta assistida via claude-in-chrome.** Reaproveita `corretores`, RLS, validação de CNPJ e telas existentes; coleta lê a tabela ou o endpoint JSON do portal com a sessão do Enzo. Custo baixo, sem scraper para manter.
2. Projeto separado (scripts + xlsx) que depois alimenta o CRM: mais rápido no início, mas cria segunda base e retrabalho de migração. Descartada (Q1).
3. Coletores Playwright para os 7 portais desde já: repetível, mas 7 scrapers frágeis para uma limpeza única. Adiado para portais com re-coleta pedida (Q5).

## Dados de entrada
- **Planilha, aba `OFICIAL`:** cabeçalho na linha 2; 663 linhas, 658 com CNPJ. CNPJ vem como float (normalizar para 14 dígitos com zeros à esquerda). Colunas: `Corretoras`, `CNPJ`, `Cidade`, 13 seguradoras (`Bradesco, Suhai, Ezze, Excelsior, Justos, Mapfre, Pottencial, Darwin, Sompo, Youse, Zurich, Axa, MetLife`), `Susep` (float), `Bairro`, `Coluna 17` (ignorar), `Multicálculo`, `Contato`, `Observações`, `Ultima Visita`, `Dias`, `Proxima Visita` (fórmula WORKDAY → campo calculado).
  - Status por seguradora: `Cadastrado`, `Filial`, `Em processo`, `Outra Assessoria`, `Não tem interesse`, `Sem cadastro`, `Não aprovado`, `Produtor`, vazio (→ `nao_verificado`).
  - Nomes com espaço/quebra de linha no fim e sufixo "(GRUPO X)" → `grupo_economico`.
- **Aba `CONTATOS`:** nome da corretora, telefone, nome do contato. Liga por nome normalizado; o que não casar vai para revisão.
- **Aba `CORRETORES PARA INATIVAR`:** modelo vazio → vira `solicitacoes_inativacao`.
- **CSV Mapfre** (`Valores distribuídos (33).csv`): `;`, UTF-8 com BOM e zero-width space no início das linhas; `Hierarquia` = `"<código> - <nome truncado em 30>"`; 301 linhas; sem CNPJ; saldos ignorados.
- **Portais:** sem exportação; dados só com login.
- **BrasilAPI** `https://brasilapi.com.br/api/cnpj/v1/{cnpj}`; reserva ReceitaWS (3 req/min).
- **SUSEP:** ZIP da base de corretores (endereço citado no PDF de instruções da API SUSEP; validar formato ao baixar).

Arquivos reais ficam em `dados-reais/` (já no `.gitignore`): `dados-reais/planilha/`, `dados-reais/mapfre/`, `dados-reais/portais/<seguradora>_<data>.csv`, `dados-reais/cache_cnpj/`, `dados-reais/susep/`, `dados-reais/relatorios/`. Fixtures anonimizadas em `backend/tests/fixtures/base_corretores/`.

## Regras de negócio
1. **CNPJ** normalizado para 14 dígitos; dígito verificador validado (`cnpj_valido`). Inválido ou ausente → não entra em `corretores`; vai para `fila_revisao` (`cnpj_invalido`/`sem_cnpj`).
2. **Duplicado** (mesmo CNPJ em duas linhas) → uma linha entra, a outra vai para revisão (`duplicado`) com as duas versões.
3. **Idempotência:** reimportar a mesma planilha não muda nada. Campo alterado no sistema depois da carga (`atualizado_em` > data da carga e origem ≠ planilha) nunca é sobrescrito pela planilha; a diferença vira revisão.
4. **Etapa** conforme Q14. Corretor sem SUSEP mas com cadastro em seguradora → `prospecto` + revisão `susep_faltando`.
5. **Responsável** = usuário de sistema comercial "A distribuir" (criado pela migração/CLI, sem login).
6. **Observações** → `interacoes_corretor` (tipo `outro`, autor = usuário de sistema "Importação planilha"). Quebra por padrões de data (`dd/mm`, `dd/mm/aa`, `dd/mm/aaaa` seguidos de `-`, `:` ou espaço); sem ano → ano inferido pela ordem e pela `Ultima Visita`, e marcado como inferido no texto. Texto preservado integralmente; trechos > 2.000 caracteres viram várias interações. Sem data → uma interação com a data da carga.
7. **Próxima visita** = `ultima_visita` + `intervalo_visita_dias` dias úteis (feriados nacionais e do ES). Calculada, não armazenada como digitada.
8. **Receita:** guarda razão social, nome fantasia, município, bairro, UF, situação cadastral e data da consulta em colunas `*_receita`. Nunca sobrescreve `nome`/`cidade`/`bairro`; diferença relevante → revisão `divergencia_receita`. Situação `BAIXADA`/`INAPTA`/`SUSPENSA`/`NULA` → revisão `inativar_receita` com sugestão de inativação.
9. **SUSEP:** consulta pública da SUSEP por CPF (PF) ou CNPJ (PJ), uma consulta por corretor (o arquivo ZIP da base inteira respondeu 401; Q9, Q31). A busca por nome vale só para a Mapfre e a Zurich (Q29). Registra situação e número. SUSEP da planilha ≠ SUSEP oficial, SUSEP não encontrada ou situação diferente de ativa → revisão `divergencia_susep`.
10. **Casamento com seguradora** (motor único, adapter por fonte → DataFrame `codigo;nome;cnpj;status_no_portal;data_coleta`):
    a. CNPJ presente e igual → automático.
    b. Código já aprovado em `aliases_seguradora` → automático.
    c. Nome: normaliza (maiúsculas, sem acento/pontuação), expande abreviações (`CORR`/`COR`→CORRETORA, `SEGS`/`SEG`→SEGUROS, `ADM`/`ADMR`/`ADMC`→ADMINISTRADORA, `CONS`→CONSULTORIA, `LTD`/`LT`/`L` final→LTDA, `&`→E), compara com os primeiros N caracteres da razão social (N = tamanho do truncamento da fonte) por prefixo e por `rapidfuzz.token_set_ratio`. **Sempre** vai para revisão; pré-marcado "aprovar" se score ≥ 92 e candidato único; top 3 candidatos no payload; < 75 → "não encontrada na base".
11. **Vínculo:** cada par corretor × seguradora tem status da planilha e status verificado (fonte `planilha`/`portal`/`csv`/`manual`, data, por quem). Os dois são guardados; a conferência compara.
12. **Ausência na fonte parcial** (CSV Mapfre) → "conferir no portal", nunca divergência.
13. **Revisão:** xlsx gerado com uma linha por item e coluna `DECISAO` (`aprovar` / `trocar:<cnpj>` / `nova` / `ignorar`). Reimportação aplica só as decisões preenchidas; cada decisão grava `resolvido_por`/`resolvido_em`. Só papel gestor.
14. **Planilha original nunca é escrita.** A "BASE DIGITAL" é uma planilha Google nova gerada a partir do banco.

## Modelo de dados
Migração `0008_base_corretores`, padrão 0003/0004: `tenant_id`, `ENABLE` + `FORCE ROW LEVEL SECURITY`, políticas por papel.

| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| corretores (alteração) | grupo_economico | text | sim | |
| | multicalculo | text | sim | |
| | ultima_visita | date | sim | |
| | intervalo_visita_dias | int | sim | CHECK > 0 |
| | origem | enum `origem_cadastro` (`planilha`,`sistema`,`forms`) | não | default `sistema`; backfill `sistema` |
| | razao_social_receita, nome_fantasia_receita, municipio_receita, bairro_receita, uf_receita | text | sim | |
| | situacao_receita | text | sim | |
| | receita_consultada_em | timestamptz | sim | |
| | susep_situacao | text | sim | |
| | susep_consultada_em | timestamptz | sim | |
| seguradoras (catálogo global da 0007, Q25) | + tem_exportacao, tem_api, url_portal, ordem | boolean, boolean, text, smallint | ordem/url sim | ordem UNIQUE (ordem da planilha); as 13 por `codigo` (`bradesco` … `metlife`) |
| vinculos_seguradora | tenant_id, corretor_id, seguradora | uuid, uuid, text FK `seguradoras (codigo)` | não | PK (tenant_id, corretor_id, seguradora) |
| | status_planilha | enum `status_vinculo` | não | valores da planilha + `nao_verificado` |
| | status_verificado | enum `status_vinculo` | sim | |
| | codigo_na_seguradora | text | sim | |
| | fonte | enum `fonte_vinculo` (`planilha`,`csv`,`portal`,`manual`) | não | |
| | verificado_em / verificado_por | timestamptz / uuid | sim | |
| aliases_seguradora | id, tenant_id, seguradora (text FK `seguradoras (codigo)`), codigo, nome_na_seguradora, corretor_id (nullable), confianca, status_revisao (`auto`,`pendente`,`aprovado`,`rejeitado`) | | | UNIQUE (tenant_id, seguradora, codigo) |
| contatos_corretor | id, tenant_id, corretor_id, nome, telefone, email, cargo, principal | | | |
| fila_revisao | id, tenant_id, tipo (enum), corretor_id (nullable), payload jsonb, decisao, resolvido_por, resolvido_em, criado_em | | | tipos: `sem_cnpj`, `cnpj_invalido`, `duplicado`, `match_nome`, `contato_sem_corretor`, `divergencia_receita`, `inativar_receita`, `divergencia_susep`, `susep_faltando`, `divergencia_status`, `atribuir_responsavel` |
| solicitacoes_inativacao | id, tenant_id, corretor_id, motivo, seguradoras text[], data_pedido, status (`pendente`,`aprovada`,`rejeitada`), criado_por, decidido_por, decidido_em, motivo_decisao, etapa_anterior (#388) | | | |

`interacoes_corretor` (spec 006) é reaproveitada para as observações. Usuários de sistema "A distribuir" (comercial) e "Importação planilha" criados pelo CLI, sem credencial.

Migração reversível: `downgrade` remove tabelas/colunas/enums novos e a política de leitura ampla, restaurando `corretores_ver` da 0003.

## Decisões do orquestrador (revisão do construtor, 2026-12-01; Enzo pode corrigir)
1. **Efeito de cada `DECISAO`:**
   | tipo | `aprovar` | `trocar:<cnpj>` | `nova` | `ignorar` |
   |---|---|---|---|---|
   | sem_cnpj / cnpj_invalido | — | grava o CNPJ informado e importa a linha | importa como novo com CNPJ informado em `trocar` | descarta a linha |
   | duplicado | mantém a versão já no banco | — | substitui pela outra versão | mantém a do banco |
   | match_nome | cria vínculo + alias `aprovado` com o candidato pré-marcado | vincula ao CNPJ informado | corretora não existe: entra em "possíveis novas" (não cria corretor sem CNPJ) | alias `rejeitado` |
   | divergencia_receita | adota o valor da Receita no campo (nome/cidade/bairro) | — | — | mantém planilha |
   | inativar_receita | cria `solicitacoes_inativacao` (etapa só muda ao aprovar a solicitação) | — | — | mantém |
   | divergencia_susep / susep_faltando | adota número SUSEP oficial | grava o número informado (`trocar:<susep>`) | — | mantém |
   | contato_sem_corretor | liga ao candidato | liga ao CNPJ informado | — | descarta |
   | divergencia_status | adota status verificado no vínculo | — | — | mantém status da planilha |
   | atribuir_responsavel | fora desta spec (vem com a regra comercial × seguradora) | | | |
2. **Proteção por campo:** tabela `procedencia_campos (tenant_id, corretor_id, campo, valor_hash, fonte, gravado_em)`. Importador só sobrescreve campo cujo valor atual tem hash igual ao último gravado pela planilha; senão vai para revisão. Enriquecimento Receita/SUSEP grava só em colunas próprias, então não conta como edição.
3. **Etapa `ativo`:** SUSEP da planilha basta (regra do banco); SUSEP oficial divergente só gera revisão. Status considerado = planilha. Etapa calculada só na carga; depois muda só por decisão de revisão ou edição manual.
4. **CPF na coluna CNPJ:** a coluna tem 514 valores com 14 dígitos, 123 com 13, 10 com 12, 7 com 10, 4 com 11 e 23 vazios. Normalizador: tenta CNPJ com zeros à esquerda; se inválido e 11 dígitos com CPF válido → `pf`; ambíguo (válido nos dois) ou inválido → revisão. O aceite passa a contar pelas linhas reais da planilha, não por 658/663 fixo.
5. **Corretora que sumiu da planilha na reimportação** → revisão `sumiu_da_planilha`; nunca inativa sozinha.
6. **SUSEP sem CNPJ no ZIP:** casa pelo número SUSEP da planilha **e** nome compatível (token_set_ratio ≥ 92) → automático; senão revisão.
7. **"BASE DIGITAL":** gerada por script como xlsx em `dados-reais/relatorios/` ao fim de cada fase; o Enzo sobe no Drive (Q24 impede o conector de carregar os dados). Sem service account nem segredo novo no backend; automação fica para o corte.

## Contrato da API
Fase de carga: só CLI (`python -m app.cli base-corretores importar|enriquecer-receita|cruzar-susep|cruzar <seguradora>|gerar-revisao|aplicar-revisao|relatorio`). Endpoints para as telas são definidos depois da aprovação dos protótipos (spec 011b).

## Telas (protótipo antes, implementação só após aprovação)
1. Lista da base: busca nome/CNPJ/SUSEP; filtros seguradora, status, cidade, responsável, situação Receita, próxima visita; chip por seguradora; KPIs; ações em lote; exportar Excel.
2. Ficha da corretora: selo "verificado na Receita"/"SUSEP regular", contatos, grade de vínculos, linha do tempo, próxima visita, "Registrar contato", "Solicitar inativação".
3. Fila de revisão: fonte × candidatos com score; Aprovar/Trocar/Criar nova/Ignorar; atalhos de teclado.
4. Conferência/divergências: matriz corretor × seguradora (confere/diverge/não verificado) + listas de ação.
5. Cadastro/edição com consulta de CNPJ que preenche dados.

## Permissões
- Leitura de `corretores` e tabelas novas: gestor, administrativo, comercial (nova política substitui a restrição por carteira na leitura — Q21).
- Edição de cadastro, vínculo e etapa: gestor/administrativo em qualquer corretor; comercial só nos seus (`responsavel_id`).
- Registrar interação/contato: qualquer papel interno, em qualquer corretor.
- `fila_revisao` decidir, `aliases_seguradora` aprovar, `solicitacoes_inativacao` aprovar: só gestor.
- Aprovação da inativação (#388): todo papel interno lê a lista; só o gestor aprova ou recusa, e a recusa exige motivo. Aprovar muda a etapa para `inativo`, exceto se o corretor já estiver `encerrado` ou `perdido` (a etapa e o prazo de retenção ficam). A decisão é final e grava autor, horário, motivo e etapa anterior. A política de RLS confere papel, autoria e que o pedido ainda está pendente.
- Dados bancários: inalterado (spec 006).

## Dados pessoais envolvidos
- Nomes e telefones de contatos, observações com nomes e telefones pessoais, CPF de corretores PF eventuais. Finalidade: relacionamento comercial. Nunca em log, fixture, commit ou prompt de agente externo; relatórios e protótipos com dados reais ficam em `dados-reais/` e não são publicados.
- Sessões de portal: perfil do Chrome do Enzo; nenhuma senha/cookie/token salvo em código, `.env`, log ou arquivo.

## Coleta nos portais (por seguradora, uma de cada vez)
1. Abrir o portal no grupo de abas da sessão; Enzo faz login.
2. Navegar só leitura até a lista de corretores/produtores vinculados; olhar Network: se houver endpoint JSON, ler por ele na própria página; senão ler a tabela página a página com pausa.
3. Documentar em `docs/portais/<seguradora>.md` (caminho, estrutura, paginação, se tem CNPJ ou só código, campos) — sem dados reais.
4. Salvar `dados-reais/portais/<seguradora>_<data>.csv` no formato padrão; adapter `backend/app/base_corretores/adapters/<seguradora>.py`; rodar o motor; relatório.
5. **Parar e mostrar ao Enzo** antes da próxima.

Sem cliques em salvar, alterar vínculo, enviar, aceitar termos. A URL do Bradesco aponta para "alterar vínculo": só leitura da lista.

## Relatórios
- `relatorio_carga_<data>.xlsx`: inseridos, duplicados, CNPJ inválido/ausente, Receita (ativas/baixadas/inaptas), SUSEP (regular/divergente/não encontrada).
- `cruzamento_<seguradora>_<data>.xlsx`: Casadas, Revisar, Só na seguradora, Só na base (ou "conferir no portal"), Divergência de status, Resumo.
- `conferencia_base_<data>.xlsx`: matriz, KPIs (% verificado, divergências por seguradora, inativas na Receita, sem contato, sem cidade, visitas atrasadas), listas de ação.
- `revisao_<data>.xlsx`: itens da fila com `DECISAO`.

## Casos de borda
- CNPJ float com zeros perdidos → zfill(14) antes de validar.
- Corretora PF na Mapfre (ex.: nome de pessoa) → match por nome só para revisão; sem CPF não entra automático.
- Mesmo código Mapfre apontando para dois corretores → revisão, nunca automático.
- BrasilAPI 429/5xx → retry com espera exponencial; após 3 falhas tenta ReceitaWS; persistindo, marca "não consultado" e segue (reexecução retoma pelo cache).
- Observação sem data, ou data impossível → uma interação com a data da carga.
- Linha da planilha com status desconhecido → `nao_verificado` + revisão.
- Reimportação com planilha mais nova → só delta; conflito com edição do sistema → revisão.

## Critérios de aceite
- **Dado** o snapshot da planilha **quando** rodo `importar` **então** 658 linhas com CNPJ são processadas, os válidos e únicos entram em `corretores`, e cada inválido/duplicado/sem CNPJ aparece em `fila_revisao` e no relatório de carga; soma confere com 663.
- **Dado** a carga feita **quando** rodo `importar` de novo **então** nenhuma linha muda (idempotente).
- **Dado** um corretor editado no sistema **quando** reimporto a planilha **então** o campo editado não é sobrescrito e a diferença vai para revisão.
- **Dado** o CSV Mapfre **quando** rodo `cruzar mapfre` **então** nenhum vínculo é criado só por nome sem decisão `aprovar`, e o relatório tem as 6 abas.
- **Dado** um CNPJ baixado na Receita **quando** rodo `enriquecer-receita` **então** o corretor continua com a etapa atual e há item `inativar_receita` na fila.
- **Dado** um comercial logado **quando** lista corretores **então** vê todos; **quando** edita um corretor de outro responsável **então** recebe 403/404; dados bancários continuam invisíveis para ele.
- Testes: normalizador de CNPJ, expansor de abreviações/matcher, quebra de observações, cálculo de dias úteis, cada adapter (com fixture anonimizada), idempotência do importador, políticas RLS.

## Fora do escopo
- Regra de acesso por comercial × seguradora/produto (próxima spec).
- Coletores Playwright recorrentes (só sob pedido por portal).
- Integração do Forms gravando direto no sistema (Fase 6/corte, spec própria).
- Portais Darwin, Pottencial, Excelsior, Sompo, MetLife, Axa.
- Implementação das telas antes da aprovação dos protótipos.
