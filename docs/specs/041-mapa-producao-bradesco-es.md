# Spec 041 — Mapa e ranking da produção Bradesco por região do ES

- **Status:** aprovada pelo Enzo em 21/12 (portão 1)
- **Issue:** #379
- **Tamanho (/maestro):** crítica (migração, permissões/RLS, dependência nova de frontend)
- **Autor / data:** orquestrador (Claude) a partir do brief aprovado pelo Enzo — 2026-12-21
- **Brief (fonte da verdade):** `docs/superpowers/specs/2026-12-21-mapa-producao-bradesco-es-design.md`. Esta spec detalha o brief; em caso de conflito, vale o brief. Numeração: o pedido citava 033, que já é `033-vistoria-listas`; a próxima livre é 041.

## Objetivo
Uma aba **Regiões** dentro de Produção Bradesco que mostra, por região do Espírito Santo, quanto a carteira produz, quem são os principais corretores de cada região e como a carteira se divide entre os responsáveis. Serve ao uso diário e à apresentação ao gestor. Entrega 1: dados, planilha e lista. Entrega 2: mapa 3D (MapLibre GL).

## Regras de negócio
1. **Métrica:** `realizado` de `producao_corretor` (a mesma fonte da Visão Geral), com `objetivo` e `% real/obj`. Filtros: `referencia` e `periodo` (`mes` | `ano`), como no `SeletorReferencia`, e `produto` (`auto` | `residencial` | `demais_re`; ausente = Total, como nas rotas atuais).
2. **Município do corretor:** `municipio_receita`/`uf_receita`; se vazios, `cidade`/`uf`. Antes de normalizar, remove o sufixo de UF no texto da cidade ("Vitória - ES", "Vitória/ES"). Casamento pelo nome normalizado sem acento, caixa ou espaço extra e sem corte de tamanho (`nome_normalizado` corta em 32 caracteres, então use a parte de `normalizar` dela ou uma função própria testada) contra `municipios_es.nome_normalizado`, e só quando a UF é `ES`. Nenhuma consulta externa em tempo de execução, nem para CPF nem para CNPJ.
3. **Faixas fora do mapa:**
   - **Fora do ES:** UF diferente de `ES`.
   - **Sem localização:** duas parcelas, com valor separado na resposta.
     - **Não vinculada:** linhas de `producao_vigente`/`q.pel` com `corretor_id IS NULL`, agrupadas por `q.identidade`, sem join em `vinculos_producao`. Em `vinculos_producao` o `corretor_id` é NOT NULL, e a leitura dessa tabela é só da gestão.
     - **Sem município:** corretores com UF `ES` cujo município não casa com a tabela ou está vazio.
   - **Diferença não discriminada** (só gestão): total oficial menos a soma de todas as linhas de corretor, vinculadas ou não.
4. **Total de referência:**
   - `gestor`/`administrativo`: total oficial da Visão Geral (`q.grupo`, com o Mapa antes do BI, mesma regra de `indicadores.py`).
   - `comercial`: soma da própria carteira, sem faixa de não vinculados nem de diferença.
   - **Invariante (testada):** `Σ regiões + fora_es + sem_localizacao + diferenca_nao_discriminada = total da Visão Geral`. Vale para a mesma referência, produto e período, para gestão. No comercial, `Σ regiões + fora_es + sem_localizacao = soma da carteira`.
   - **Linhas por corretor:** as mesmas da Visão Geral, ou seja, `q.pel` → `q.agrupar` → `q.principais`. No Total, sem linha `total`, cai para a soma dos produtos, como lá.
   - **Segunda invariante, independente da diferença:** `Σ regiões + fora_es + sem_localizacao = Σ realizado das linhas`. Nenhuma linha some e nenhuma é contada duas vezes.
   - **`producao_grupo` com `realizado` nulo para o produto e período:** total e diferença ficam `null`, como na Visão Geral (`indicadores.py:200-210`).
   - **Escopo:** com `responsavel_id` informado, o total é a soma das linhas filtradas e a diferença é `null`.
   - **Valores:** cálculo em `Decimal`; a resposta sai em reais (`float`), como as rotas atuais.
5. **Crescimento:**
   - **Corretor:** `pct_cresc_real` oficial, contra o mesmo período do ano anterior.
   - **Região:** base do ano anterior por `indicadores.base_oficial(realizado, pct)` e `cresc_reg = (Σ realizado / Σ base − 1) × 100`.
     - Decisão do Enzo (portão 1, 21/12): cálculo **parcial**. Entram só os corretores com base oficial; os sem `pct_cresc_real` ficam fora da conta.
     - A tela mostra a cobertura junto do número, por exemplo "+8% (12 de 15 corretores)".
     - Nenhum corretor elegível ou `Σ base ≤ 0` dá `null`.
     - A resposta expõe `cobertura_cresc` como `{com_base, total}`.
   - **Mês anterior:** só no KPI de total, com os helpers `variacao`/`mes_anterior`. Com `periodo=ano`, compara com o acumulado do ano no mês anterior, que é o mesmo período um mês antes.
   - **`cresc_total`:** na gestão, `pct_cresc_real` do `producao_grupo`; sem ele, a fórmula da região sobre todas as linhas. No comercial, sempre a fórmula.
   - **Referência padrão:** `q.contexto`, a mesma da Visão Geral.
6. **Alertas:** "em queda" = `pct_cresc_real < 0`; "sem produção" = realizado 0 na referência (linha existente com realizado 0, ou corretor vinculado sem linha na referência). O universo são os corretores com alguma linha de produção Bradesco nos 12 meses anteriores à referência e sem produção no período escolhido. Confirmado pelo Enzo no portão 1, em 21/12. No comercial, só a própria carteira.
7. **Regionalização:**
   - Duas divisões: 4 Regiões Geográficas Intermediárias do IBGE (2017) e 10 microrregiões de planejamento do ES (Lei 9.768/2011 e alterações; fonte IJSN).
   - A tabela município → microrregião → intermediária vem da fonte oficial, citada no seed com link e versão da lei. A lista informal do pedido original não vale.
8. **Responsáveis:**
   - A divisão da carteira é `corretores.responsavel_id`.
   - A cor de cada responsável é fixa e determinística: paleta categórica indexada pela ordem estável de `usuario_id`, para não trocar entre recargas.
   - A tela funciona com N responsáveis.
9. **Visibilidade de corretores** (crítico): `corretores_ver` é leitura para todo interno desde a 0008, e a RLS só filtra as linhas de produção. Toda consulta nova que liste corretores, inclusive sem produção, contagens, `responsaveis[]` e alertas, aplica no SQL o filtro de `q.corretor`, `app_current_papel() IN ('gestor','administrativo') OR responsavel_id = app_current_usuario()`. Isso não altera política: é um filtro a mais na consulta.
10. **Nome de corretor:**
    - corretor anonimizado (`anonimizado_em`) aparece como "Corretor anonimizado";
    - linha não vinculada aparece como "Produção não vinculada", nunca com `nome_origem`, que pode ser nome de pessoa física.
11. **Ranking:**
   - Regiões ordenadas por realizado, de forma decrescente.
   - Os top corretores de cada região são os 5 primeiros na resposta JSON e todos na planilha. Empate: nome em ordem crescente.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| `municipios_es` | `codigo_ibge` | `integer` | não | PK, 7 dígitos (32xxxxx) |
| | `nome` | `text` | não | nome oficial com acento |
| | `nome_normalizado` | `text` | não | `UNIQUE`; mesma normalização do backend |
| | `microrregiao` | `text` | não | `CHECK` nos 10 nomes |
| | `intermediaria` | `text` | não | `CHECK` nos 4 nomes |
| | `lat`, `lng` | `numeric(9,6)` | não | centroide do município (IBGE) |

- **Migração `00NN_municipios_es`** (número no merge, depois da última da main):
  - cria a tabela e o seed dos 78 municípios;
  - `GRANT SELECT` ao `crm_app` e nada mais;
  - sem `tenant_id` e sem RLS, porque é dado público.
  - **Reversível:** o down faz `DROP TABLE`.
  - A região do corretor é derivada na consulta, sem coluna nova em `corretores`.
- **Nenhuma política RLS existente é alterada.** As consultas novas rodam como `crm_app` sob as políticas atuais de `producao_corretor`, `vinculos_producao` e `corretores`.

**Tabela de referência (anexo `docs/specs/041-municipios-es.csv`, dado público):**
- **Conteúdo:** 78 municípios. Contagem por microrregião: Caparaó 12, Centro-Oeste 10, Nordeste 9, Litoral Sul 8, Sudoeste Serrana 7, Central Sul 7, Noroeste 7, Metropolitana 7, Rio Doce 6 e Central Serrana 5. Por intermediária: Cachoeiro de Itapemirim 24, Vitória 21, Colatina 18 e São Mateus 15.
- **Fontes:**
  - código, nome e intermediária: [API de localidades do IBGE](https://servicodados.ibge.gov.br/api/v1/localidades/estados/32/municipios?view=nivelado), consultada em 21/12/2026;
  - microrregião: Lei 9.768/2011 com a alteração da Lei 11.174/2020 (Jerônimo Monteiro passou para Caparaó), conforme transcrita na [Portaria SESA 211-R/2021, §12](https://saude.es.gov.br/Media/sesa/coronavirus/Portarias/SESA%20-%20PORTARIA%20211-R%20COVID-19%20-%2023.10.2021%20-%20Altera%20Portaria%20171-R.pdf);
  - contagens conferidas com o [mapa do IDAF](https://idaf.es.gov.br/media/Acesso%20r%C3%A1pido/4.%20%C3%81rea%20de%20terras%20e%20cartografia/Mapas%20tem%C3%A1ticos/Microrregi%C3%B5es.pdf).
- **Grafias:** seguem o IBGE ("Baixo Guandu", "Atílio Vivácqua"). A intermediária é grafada "Cachoeiro de Itapemirim".
- **A conferir:** não abrimos o texto original da lei, nem alterações posteriores a 2021. A implementação confere com a página do IJSN, se ela estiver acessível.
- **Centroides:** lat e lng vêm na implementação, a partir da malha do IBGE.

## Contrato da API
Todas as rotas ficam no router de produção existente (`exige_papel("gestor","administrativo","comercial")`), então `corretor` recebe 403. Filtros comuns: `referencia: date?`, `periodo: mes|ano = mes`, `produto?`, `responsavel_id: uuid?`, `divisao: micro|intermediaria = micro`. A busca por nome fica só no cliente.

| Método | Rota | Permissão | Response | Erros |
|---|---|---|---|---|
| GET | `/producao/regioes` | interno (RLS por carteira) | `RegioesProducao` | 401, 403, 422 |
| GET | `/producao/regioes.xlsx` | interno (RLS por carteira) | xlsx (`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`) | 401, 403, 422 |

Para `comercial`, o filtro `responsavel_id` de outro usuário devolve tudo vazio (regiões, contagens, responsáveis e alertas), pelo filtro da regra 9. Não há erro nem 403, para não revelar ids.

`RegioesProducao`:
- `referencia`, `periodo`, `produto`, `divisao`, `escopo: grupo|carteira`.
- `kpis`:
  - `total: ValorComFonte`;
  - `variacao_mes_anterior: float?`;
  - `corretores_ativos: int` (realizado > 0);
  - `regiao_lider: str?`;
  - `cresc_total: float?`.
- `regioes[]`:
  - `codigo`: slug fixo por região, como `metropolitana` ou `cachoeiro-de-itapemirim`. É a mesma chave do GeoJSON da Entrega 2.
  - `nome`, `realizado`, `objetivo?`, `pct_real_obj?`, `objetivo_cobertura`, `cresc?`, `cobertura_cresc`, `n_corretores`.
    - `objetivo_cobertura` é a fração do realizado, somado em módulo, coberta por corretores com objetivo; abaixo de 1, o % da região é parcial e a tela avisa.
  - `por_responsavel[]` com `{responsavel_id, nome, cor, realizado}`;
  - `top[]`: até 5 `CorretorRegiao`.
- `corretores[]` (`CorretorRegiao`):
  - `id`, `nome`, `municipio`, `codigo_ibge?`, `microrregiao?`, `intermediaria?`, `lat?`, `lng?`;
  - `responsavel_id`, `responsavel_nome`, `cor`;
  - `realizado`, `objetivo?`, `pct_real_obj?`, `cresc?`;
  - `alerta: queda|sem_producao|null`.
  - **Sem CPF nem CNPJ.**
  - Lat e lng recebem um espalhamento determinístico, calculado a partir do `id`, com raio pequeno em torno do centroide.
- `responsaveis[]`: `{id, nome, cor, realizado, n_corretores}`.
- `faixas`:
  - `fora_es: {realizado, n_corretores}`;
  - `sem_localizacao: {nao_vinculado, sem_municipio, n_corretores, cidades_nao_reconhecidas: list[str]}`;
  - `diferenca_nao_discriminada: float?`, que é `null` para comercial.
  - `cidades_nao_reconhecidas` traz só nomes de cidade, deduplicados.

**Planilha:**
- **Abas:**
  - Resumo (KPIs e filtros usados);
  - Regiões (pela divisão escolhida);
  - Corretores (ranking dentro de cada região);
  - Sem localização.
- **Formatação:**
  - cabeçalho com as cores do CRM;
  - BRL `R$ #.##0,00` e `%`;
  - autofiltro, painel congelado e larguras ajustadas;
  - barras de dados no %.
- Sem CPF nem CNPJ.
- Nome do arquivo: `producao-regioes-<referencia>-<periodo>.xlsx`.

## Telas
- **Entrega 1:** aba **Regiões** em `/producao/regioes`, no `ProducaoSubnav`, oculta para `corretor`.
  - **Filtros:** `SeletorReferencia`, produto, responsável, alternância 4/10 regiões e busca por nome.
  - **Conteúdo:**
    - KPIs com contagem animada;
    - gráfico de barras ECharts por região, empilhado por responsável;
    - tabela de regiões, expansível para os top corretores;
    - comparação lado a lado dos responsáveis;
    - lista de alertas (em queda / sem produção);
    - faixas Fora do ES, Sem localização (com link para `/producao/nao-vinculados`) e Diferença não discriminada (só gestão);
    - botão **Baixar planilha**.
  - **Estados:** carregando (esqueleto), vazio ("Sem produção nesta referência") e erro (mensagem com nova tentativa). Tema do CRM, contraste AA e `prefers-reduced-motion` desliga a contagem.
- **Entrega 2:** mapa MapLibre GL na mesma aba, sobre a mesma API (escopo do brief, seção 6).
  - **Mapa:**
    - `fill-extrusion` por produção;
    - troca entre 4 e 10 regiões por zoom, com botão de fixar a divisão;
    - clique numa região faz `flyTo` e abre o ranking dela.
  - **Pontos:** um por corretor, coloridos pelo responsável, com cluster por município.
  - **Recursos:** tooltip, legenda, busca e exportação em PNG.
  - **Modo apresentação:** tela cheia, tema escuro e tour animado.
  - **Restrições técnicas:**
    - geometrias estáticas no repositório, com menos de 500 KB;
    - sem mapa de ruas de terceiros;
    - worker servido pela própria origem;
    - **CSP inalterada**.
  - **Acessibilidade:** navegável por teclado, e a lista de regiões é a alternativa ao mapa.

## Casos de borda
- Município com nome diferente do oficial (sem acento, apóstrofo, "Muniz Freire" vs "Muniz Freire ") → casa depois da normalização. Grafia realmente diferente vai para Sem localização e para `cidades_nao_reconhecidas`.
- Corretor com UF `ES` e município de outro estado → Sem localização (não casa).
- `municipio_receita` presente mas `uf_receita` vazio → usa `cidade`/`uf`.
- Referência sem `producao_grupo` → total = soma das linhas e diferença = 0, com fonte indicada.
- Diferença negativa (soma das linhas maior que o oficial) → mostrada com o sinal, nunca escondida.
- Região sem corretor → aparece com 0, para o mapa ter todas.
- Comercial sem carteira → resposta vazia, sem erro.
- `periodo=ano` → mesmas regras sobre as linhas de período ano.

## Permissões
- `gestor`, `administrativo`: tudo do tenant. `comercial`: só a própria carteira, pela RLS atual da produção (spec 007). `corretor`: 403 em todas as rotas novas e item oculto no menu.
- RLS entre tenants e entre carteiras é provada por teste em `/producao/regioes` e `/producao/regioes.xlsx`.
- `municipios_es`: só `SELECT` para `crm_app`.

## Dados pessoais envolvidos
- Nome do corretor, município, responsável e produção. Finalidade: gestão comercial interna.
- Sem CPF ou CNPJ na tela, no JSON ou na planilha. Nada de documento nem nome de corretor em log.
- Fixtures e testes só com corretores e CNPJs fictícios.
- Script de cobertura (`app/cli.py regioes-cobertura --tenant`): imprime só contagens e nomes de cidade não reconhecidos, nunca nome de corretor nem documento. O Enzo roda contra o banco real.

## Fonte de dados
- `producao_corretor`, `producao_grupo`, `vinculos_producao` e `corretores`, todos já existentes.
- `municipios_es`, com fontes oficiais citadas no seed:
  - IBGE, API de localidades (código e intermediária 2017);
  - IJSN e Lei 9.768/2011 com as alterações (microrregião);
  - centroides do IBGE.
- Entrega 2: malha municipal do ES do IBGE (API de malhas, dado público), simplificada e dissolvida, versionada como GeoJSON ou TopoJSON estático.

## Critérios de aceite
- **Tabela:** dado o seed, quando contamos, então são 78 municípios, 10 microrregiões e 4 intermediárias, com os nomes da regra 7. Cada município está em exatamente 1 de cada, e Nova Venécia e Mantenópolis ficam em Noroeste.
- **Invariante de gestão:** dado um gestor e uma referência com corretores no ES, fora do ES, sem município e não vinculados, quando chama `/producao/regioes` para cada produto e período, então a soma das regiões e das faixas é igual ao total da Visão Geral, ao centavo.
- **Invariante do comercial:** dado um comercial, quando chama `/producao/regioes`, então só aparecem corretores da carteira dele, não há faixa de não vinculados nem de diferença, e a soma das regiões e faixas é igual à soma da carteira.
- **Isolamento entre tenants:** dado o tenant B, quando chama as rotas novas, então não vê nenhum dado do tenant A.
- **Papel corretor:** dado o papel `corretor`, quando chama as rotas novas, então recebe 403.
- **Crescimento da região:** dado o crescimento por corretor, quando a região agrega, então o valor segue a fórmula da regra 5 e o teste tem números fictícios conferidos à mão.
- **Planilha:** dado o xlsx, quando aberto com openpyxl, então tem as 4 abas, formato BRL e %, autofiltro e painel congelado. Nenhuma célula nem o JSON (inclusive `cidades_nao_reconhecidas`) tem CPF ou CNPJ, o que um teste por regex confere.
- **Carteira do comercial:** dado o comercial A, quando filtra pelo `responsavel_id` de B, então regiões, contagens, responsáveis, alertas e "sem produção" vêm vazios.
- **Grupo sem realizado:** dada uma referência com `producao_grupo` de realizado nulo, quando a gestão consulta, então o total e a diferença são `null`, iguais à Visão Geral.
- **Cidade com UF no nome:** dado o município "Vitória - ES" ou "Vitória/ES", quando casa, então cai em Vitória/Metropolitana.
- **Telas:** dados fictícios, a aba Regiões mostra KPIs, gráfico, tabela, alternância 4/10 e o download, com screenshots na PR.
- **Mapa (Entrega 2):**
  - troca 4↔10 por zoom e pelo botão;
  - clique dá zoom e filtra o ranking;
  - o modo apresentação roda em tela cheia;
  - `prefers-reduced-motion` desliga o tour;
  - nenhum erro de CSP no console;
  - `main.py` com a CSP igual à da main.
- **Qualidade:**
  - nenhuma política RLS alterada: `git diff` das migrações sem `ALTER/CREATE/DROP POLICY` em tabela existente;
  - lint, typecheck, testes, migração up e down, e `gitleaks`.

## Fora do escopo
- Sugestão automática de divisão da carteira: issue com a ideia da seção 4.4 do brief.
- v2: linha do tempo mês a mês, mapa de calor de áreas sem corretor e mapa de ruas PMTiles (uma issue cada).
- Geocodificação por endereço: a precisão é o município.
