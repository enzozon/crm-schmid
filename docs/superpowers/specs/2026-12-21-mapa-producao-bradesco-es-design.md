# Mapa interativo da produção Bradesco no ES — brief para o orquestrador

> Resultado do alinhamento (grilling + brainstorming) de 2026-12-21. Decisões abaixo são do usuário salvo quando marcadas **(decisão do Claude)**. Não reabrir o que está decidido; dúvida real de regra de negócio → perguntar.

## 1. Intenção

Tela permanente dentro de **Produção Bradesco** que mostra, no mapa do Espírito Santo, onde estão as corretoras parceiras e quanto cada região produz, com ranking por região e divisão da carteira entre os responsáveis. Uso diário pela equipe e **apresentação ao gestor** (precisa impressionar: moderno, corporativo, animado, mas legível).

Sucesso = o gestor entende em 10 segundos qual região produz mais, quem são os top corretores de cada região e como a carteira se divide entre os responsáveis; o total do mapa sempre bate com o total da Visão Geral.

Anti-objetivos: mapa bonito com números que não batem; enviar dado de cliente a serviço externo; animação que atrapalha leitura; dependência paga/chave de API.

## 2. Entregas (2 PRs, nesta ordem)

1. **Entrega 1 — dados + lista (antes do mapa):** backend de regiões/ranking, planilha xlsx estilizada, aba "Regiões" com KPIs, tabela por região, ranking de corretores por região e gráfico (ECharts, já instalado). Serve para o usuário conferir os dados reais antes do mapa.
2. **Entrega 2 — mapa 3D interativo:** MapLibre GL na mesma aba, consumindo a mesma API.

Ambas são **críticas** no maestro (migração, permissões, dependência nova): PORTÃO 1 (spec) e PORTÃO 2 (merge) valem.

## 3. Estado atual do código (levantado)

- Frontend: React 19 + Vite 8 + TS, router próprio (`frontend/src/router.tsx`, rotas em `frontend/src/App.tsx:223-267`), CSS puro com `src/styles/tokens.css` + `global.css` (WCAG 2.2 AA), ECharts via `src/components/producao/EChart.tsx`. Sem lib de mapa nem de animação. Cliente tipado gerado por openapi-typescript (`src/api/schema.d.ts`), chamadas em `frontend/src/api/producao.ts`. Abas em `src/components/producao/ProducaoSubnav.tsx`.
- Backend produção: `backend/app/producao/rotas.py`; modelo em `backend/alembic/versions/0004_producao.py` (+ `0047`, `0048`). `producao_corretor` = corretor × produto × período com `realizado`, `objetivo`, `pct_real_obj`, `itens`, `pct_cresc_*`; ligação ao corretor via `vinculos_producao` (`corretor_id` pode ser nulo = não vinculado). Já existem `variacao`/`mes_anterior`, export CSV (`/producao/corretoras.csv`).
- Corretores (`0003_carteira.py`, `0008_base_corretores.py`): `cidade`, `uf`, `municipio_receita`, `uf_receita` (preenchidos via BrasilAPI/ReceitaWS em `backend/app/base_corretores/receita.py`), `responsavel_id` NOT NULL → `usuarios`. **Sem lat/lng, sem código IBGE, sem conceito de região.**
- Papéis: `gestor`, `administrativo`, `comercial`, `corretor`.
- CSP atual em `backend/app/main.py:198`: `default-src 'self'; frame-ancestors 'none'`.
- xlsx: openpyxl já é dependência; há geradores estilizados em `backend/app/base_corretores/` (`gerar_cruzamento_xlsx` em `relatorios.py`, `gerar_revisao_xlsx`), mas são CLIs com conexão de dono e caminho de saída — reaproveitar só o estilo; o endpoint HTTP (conexão `crm_app`, RLS) é trabalho novo.
- Specs vão até `032`; esta é `docs/specs/033-mapa-producao-bradesco-es.md`.

## 4. Regras de negócio decididas

### 4.1 Métrica
- Padrão: **realizado** de `producao_corretor` (mesma fonte da Visão Geral), com objetivo e % de atingimento. Seletor de produto (Auto, Residencial, demais RE, Total — padrão Total, que na API é `produto` ausente, como hoje) e de referência/período (mês | ano), reaproveitando o `SeletorReferencia` existente.

### 4.2 Localização (sem serviço novo de geocodificação)
- Precisão = **município**. Município do corretor = `municipio_receita`/`uf_receita`; se vazio, `cidade`/`uf`. Casar pelo nome normalizado (reusar a normalização existente) com a tabela de referência dos 78 municípios do ES.
- Ponto do corretor = centroide do município, com espalhamento determinístico (jitter estável por id) ou cluster quando houver vários no mesmo município.
- Corretor PF (CPF): nunca consultar API externa; usa só o município cadastrado.
- **Só sede no ES entra no mapa.** Os de fora do ES entram numa faixa **"Fora do ES"** com o total.
- Faixa **"Sem localização"** = produção não vinculada (link para `/producao/nao-vinculados`) + corretores sem município reconhecido.
- **Total de referência:** para gestão (`gestor`/`administrativo`) o número do topo é o **total oficial** da Visão Geral (`producao_grupo`, Mapa antes de BI — ver `backend/app/producao/indicadores.py:199-203`). Como ele pode diferir da soma dos corretores, existe a faixa **"Diferença não discriminada"** = total oficial − soma das linhas de corretor. Invariante testada: `soma(regiões) + fora_es + sem_localizacao + diferenca_nao_discriminada = total da Visão Geral` para a mesma referência/produto/período.
- Para `comercial` o total é a soma da própria carteira; ele não enxerga produção não vinculada (RLS exige `corretor_id IS NOT NULL`), então essa parte e a "Diferença não discriminada" não aparecem para ele.

### 4.2.1 Variação e alertas
- Por corretor e por região: **crescimento oficial contra o mesmo período do ano anterior** (`pct_cresc_real`; na região, agregar de forma correta — ex. média ponderada pelo realizado do ano anterior implícito — e documentar na spec).
- Comparação com o mês anterior: só no KPI de total do topo (helpers `variacao`/`mes_anterior`).
- Alerta "em queda" = crescimento oficial negativo; "sem produção" = realizado zero na referência.

### 4.3 Regionalização
- Duas divisões oficiais:
  - **IBGE — 4 Regiões Geográficas Intermediárias (2017):** Vitória, São Mateus, Colatina, Cachoeiro de Itapemirim.
  - **Governo do ES — 10 microrregiões de planejamento (Lei Estadual 9.768/2011 e alterações; fonte IJSN):** Metropolitana, Central Serrana, Sudoeste Serrana, Litoral Sul, Central Sul, Caparaó, Rio Doce, Centro-Oeste, Nordeste, Noroeste.
- A tabela município → microrregião → intermediária vem da **fonte oficial** (IJSN / texto da lei vigente / DTB IBGE), registrada na spec com link. **Não usar a lista informal do pedido** (ela tinha erros: "Mantena" é MG — o município do ES é Mantenópolis; Nova Venécia é **Noroeste**, não Nordeste).
- Testes da tabela: 78 municípios, cada um em exatamente 1 microrregião e 1 intermediária; 10 microrregiões e 4 intermediárias com os nomes acima; Nova Venécia e Mantenópolis → Noroeste.
- Interação: zoom afastado mostra as 4 intermediárias; zoom próximo, as 10 microrregiões (troca automática por zoom) + **botão para fixar a divisão** + **clique na região = zoom nela e abre o ranking dela**.

### 4.4 Responsáveis (os "2 funcionários")
- Divisão da carteira = `corretores.responsavel_id` (já existe; correções são feitas no cadastro, sem campo novo). A tela funciona com N responsáveis; cada um tem uma cor fixa; comparação lado a lado.
- **Sugestão automática de divisão: fora do escopo (adiada pelo usuário).** A regra ainda será decidida; a ideia atual é um responsável ficar com as ~70-80 corretoras mais produtivas e o outro com as demais, cruzando com proximidade geográfica. Abrir issue com essa ideia; não implementar.

### 4.5 Permissões
- `gestor` e `administrativo`: veem tudo. `comercial`: **só a própria carteira** (RLS atual da produção, `backend/app/producao/consultas.py:23`, spec 007 — **não afrouxar nenhuma política existente**). `corretor`: sem acesso (403 no backend, item oculto no menu).
- RLS por tenant e por carteira como no resto da produção; testes provam que tenant B não vê dados do tenant A e que um comercial não vê a carteira de outro, em todas as rotas novas.

### 4.6 Dados pessoais (LGPD)
- A planilha e a tela mostram nome do corretor, município, responsável e produção; **sem CPF/CNPJ** (se precisar identificar, mascarado). Nada de documento em log.
- Tabela de municípios = dado público, sem tenant, sem RLS; `crm_app` só com SELECT.

## 5. Entrega 1 — escopo

- Migração: tabela de referência `municipios_es` (código IBGE, nome, nome normalizado, microrregião, região intermediária, lat/lng do centroide) com seed oficial; up e down testados. **(decisão do Claude)** Região do corretor é derivada na consulta (sem coluna nova em `corretores`); se o builder achar necessário materializar, justificar na spec.
- API (schemas no OpenAPI, cliente regenerado):
  - `GET /producao/regioes?referencia&periodo&produto&responsavel_id&divisao=micro|intermediaria` → KPIs (total, corretores ativos, região líder, variação), lista de regiões (realizado, objetivo, %, crescimento, nº corretores, top corretores), corretores com município/lat/lng/responsável/realizado/%/crescimento, faixas `fora_es`, `sem_localizacao` e `diferenca_nao_discriminada` (esta só para gestão).
  - `GET /producao/regioes.xlsx` (mesmos filtros) — **planilha estilizada**: aba Resumo (KPIs), aba por divisão (ranking de regiões), aba Corretores (ranking dentro de cada região), aba Sem localização; cabeçalho com cores do CRM, formato moeda BRL, %, filtros automáticos, painéis congelados, larguras ajustadas, barras de dados/formatação condicional no %. Sem CPF/CNPJ.
- Tela: nova aba **"Regiões"** em `/producao/regioes` no `ProducaoSubnav`, com filtros, KPIs animados (contagem), tabela de regiões, ranking por região (expandir região → top corretores), gráfico de barras ECharts, alternância 4/10 regiões, comparação lado a lado dos responsáveis, alerta de corretores em queda ou sem produção, busca por nome, botão xlsx.
- Script de **relatório de cobertura** (para o usuário rodar contra o banco real): imprime só contagens (corretores no ES, com município casado, sem município, fora do ES, produção não vinculada) e a lista de **nomes de cidade** não reconhecidos — nenhum nome de corretor, CPF ou CNPJ.

## 6. Entrega 2 — escopo (mapa)

- **MapLibre GL JS** (decisão do usuário: visual 3D). Regiões em `fill-extrusion` com altura e cor pela produção (transição animada da altura ao trocar filtro), câmera inclinada, `flyTo` ao clicar, troca 4↔10 por zoom + botão fixar, ranking lateral sincronizado (hover destaca região/ponto, clique dá zoom), pontos/colunas de corretores com tamanho pela produção e cor pelo responsável, cluster por município, tooltip rico, legenda, filtros da Entrega 1, busca, exportar PNG do mapa, **modo apresentação** (tela cheia, tema escuro, tour animado por região com KPIs).
- **(decisão do Claude)** Sem mapa de ruas de terceiros na v1: fundo escuro próprio + polígonos do ES e silhueta dos estados vizinhos/oceano. Mantém a CSP `'self'`, não depende de serviço externo e destaca os dados. Usar o bundle CSP do MapLibre com o worker servido pela própria origem (`setWorkerUrl`); `default-src 'self'` já cobre isso, então **não mexer na CSP** (worker em `blob:` é proibido). Rótulos via HTML/markers ou glyphs servidos localmente. Mapa de ruas (PMTiles auto-hospedado) fica para v2.
- Geometrias: malha municipal do ES do IBGE (API de malhas, dado público), simplificada (mapshaper) e dissolvida em microrregiões e intermediárias, versionada no repo como GeoJSON/TopoJSON estático (orçamento < 500 KB no total).
- Visual: tema do CRM (`tokens.css`) no uso diário; tema escuro "centro de comando" só no modo apresentação. Sem logotipo do Bradesco. Animações com CSS + MapLibre (sem GSAP salvo necessidade justificada); respeitar `prefers-reduced-motion`; contraste AA; navegável por teclado (lista de regiões é alternativa acessível ao mapa).
- v2 (fora do escopo, abrir issues): linha do tempo animada mês a mês; mapa de calor de áreas sem corretor; mapa de ruas PMTiles; sugestão automática de divisão da carteira (ver 4.4).

### Referências de design
- MapLibre — extrusão de polígonos: https://maplibre.org/maplibre-gl-js/docs/examples/extrude-polygons-for-3d-indoor-mapping/
- MapLibre — globo com fill-extrusion por propriedade: https://maplibre.org/maplibre-gl-js/docs/examples/display-a-globe-with-a-fill-extrusion-layer/
- MapTiler — coroplético 3D com altura por valor: https://docs.maptiler.com/sdk-js/examples/fill-extrusion/
- Vancouver property value (extrusão + fundo escuro): https://eodagmbh.github.io/py-maplibregl/examples/vancouver_blocks/
- MapTiler — coroplético com zoom a partir de GeoJSON: https://docs.maptiler.com/guides/maps-apis/maps-platform/zoomable-choropleth-map-from-geojson-with-maplibre
- Fontes oficiais das microrregiões: IJSN (https://ijsn.es.gov.br) e mapa do IDAF (https://idaf.es.gov.br/media/Acesso%20r%C3%A1pido/4.%20%C3%81rea%20de%20terras%20e%20cartografia/Mapas%20tem%C3%A1ticos/Microrregi%C3%B5es.pdf)

## 7. Critérios de aceite (resumo; detalhar na spec em dado/quando/então)
- Totais batem com a Visão Geral (invariante 4.2) para cada produto/período.
- Tabela de municípios passa nos testes de 4.3.
- `corretor` recebe 403; `comercial` vê só a própria carteira; RLS entre tenants e entre carteiras provada; nenhuma política existente alterada.
- xlsx abre no Excel com estilos, BRL e %; sem CPF/CNPJ.
- Mapa: troca 4↔10 por zoom e por botão; clique dá zoom e filtra ranking; modo apresentação funciona em tela cheia; `prefers-reduced-motion` desliga o tour animado; CSP inalterada e sem erro de CSP no console.
- Lint, typecheck, testes, migração up/down, `gitleaks`, screenshots da tela (fictícios) anexados ao PR.

## 8. Restrições
- AGENTS.md vale integralmente: agentes **não** leem dados reais (`dados-reais/`, `~/dados/ops-base-dados/`), nem `.env*`, nem segredos. Desenvolvimento e testes só com corretores/CNPJs fictícios e chamadas externas simuladas. Validação com dados reais = o usuário roda o app e o script de cobertura.
- Nenhuma chamada externa nova em tempo de execução para a tela.
