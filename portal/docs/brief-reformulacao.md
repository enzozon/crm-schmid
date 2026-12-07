# Brief — reformulação do site institucional (spec 017, F2a)

## Objetivo
Deixar o site da Schmid Assessoria de Seguros (Vitória/ES) **mais corporativo** e **focado em conversão**.
- **Conversão principal:** a corretora inicia o cadastro de parceria (`/cadastro`).
- **Conversão secundária:** contato ou pedido de cotação (`/contato`).
- **Origem do tráfego:** Instagram (`utm_source=instagram`, celular primeiro) e Google ("assessoria de seguros Vitória/ES").

## Público
1. **Dono ou gestor de corretora** que quer acesso a mais seguradoras, com apoio operacional e comercial.
2. **Empresa ou pessoa** que procura seguro e chega pelo diretório de seguradoras.

## O que manter (verdade do produto)
- Todo conteúdo factual atual:
  - seguradoras e diretório (busca, filtros, perfis);
  - guias da base de conhecimento;
  - equipe e fotos;
  - endereço e e-mails;
  - formulários e o comportamento deles.
- Não inventar números, depoimentos, prêmios nem prazos. Afirmações sem fonte no repo viram `[PREENCHER: ...]` e entram na lista final. Exemplo: "600 corretores" em `/sobre` entra como item para confirmar.
- O formulário de parceria continua com o envio atual. A integração com a API é da F2b2. Só o layout, o texto e a hierarquia mudam.

## Direção
- **Corporativo, sóbrio e confiável:**
  - paleta a partir da marca atual (monograma);
  - tipografia séria e legível;
  - muito espaço em branco;
  - grade consistente;
  - fotos reais da equipe e do escritório no lugar de ornamentos.
- **Home (modo Persuade):**
  1. Hero com proposta clara para corretoras e CTA principal "Quero ser parceira".
  2. Prova social real: marcas das seguradoras parceiras.
  3. Como funciona a parceria, em 3 passos.
  4. Benefícios concretos.
  5. Equipe.
  6. Perguntas frequentes.
  7. CTA final.
  - Secundário: "Preciso de um seguro".
- **Corretores e Sobre:** mesma linha. **Guias:** modo Read. **Cadastro:** modo Operate. A página do cadastro deve ficar curta de ler, com progresso claro e erros inline.
- **Sem banner de cookies, sem GA e sem Meta Pixel** (decisão D5).

## Técnico
- **Stack e build:**
  - pnpm (remover `package-lock.json`, `packageManager` no `package.json`);
  - Next com `output: "export"` (HTML estático) para o Cloudflare Pages;
  - remover `netlify.toml`;
  - redirecionamentos em `public/_redirects`.
- **Rotas:**
  - `/seja-parceiro` vira `/cadastro`, com `noindex` e `_redirects` 301 da rota antiga;
  - o caminho antigo `/contato?perfil=nova-parceria` também aponta para `/cadastro`.
- **SEO:**
  - base canônica `https://hero.tschmid.com.br`;
  - `title`/`description` por página (home: assessoria de seguros em Vitória/ES);
  - **um H1 por página**;
  - Open Graph;
  - JSON-LD `InsuranceAgency` (nome, endereço, área, `url`, `sameAs` → `[PREENCHER]`);
  - `sitemap.xml` e `robots.txt`, gerados no export.
- **Core Web Vitals no celular:**
  - imagens otimizadas (as fotos de 2 MB viram WebP/AVIF ≤ 200 KB, com dimensões explícitas);
  - imagem do LCP com prioridade;
  - fontes com `display: swap` e subset latino;
  - sem layout shift;
  - JS mínimo nas páginas de conteúdo, com animações (`motion`) leves e respeitando `prefers-reduced-motion`.
- **Acessibilidade WCAG 2.2 AA:** contraste, foco visível, rótulos, navegação por teclado e alvos ≥ 24 px.
- **Dependências:** nenhuma nova sem motivo forte.
- **CI:** job `portal` no `.github/workflows/ci.yml` com lint, typecheck e build.

## Skills, nesta ordem
1. `impeccable`: `init`/new-work (redesign = mundo visual novo; gravar `portal/DESIGN.md` e `portal/PRODUCT.md`).
2. `design-taste-frontend`.
3. `copywriting`.
4. `cro`.
5. `seo-audit`.
6. `core-web-vitals`.
7. `accessibility`.

Revisão final: `unslop-anything scan`, `web-design-guidelines` e `impeccable audit`. Conferir o resultado renderizado em 390 px e 1440 px (`impeccable shot`).
