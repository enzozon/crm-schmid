# Baseline de desempenho — Redesign do portal

Medição coletada **antes** de qualquer alteração da Tarefa 1, sobre o build estático (`pnpm build`, Next.js 16.5.0 Turbopack, `output: "export"`) no commit base `bfab031` (`feat/redesign-portal`).

## Página inicial (`/`, `portal/out/index.html`)

| Métrica | Bruto | Gzip (nível 9) |
| --- | ---: | ---: |
| **JS total carregado pela home (9 chunks)** | **618,24 KB** (633.079 B) | **193,15 KB** (197.789 B) |
| CSS carregado pela home (1 arquivo) | 41,67 KB (42.671 B) | 8,16 KB (8.360 B) |
| HTML (`out/index.html`) | 78,21 KB (80.088 B) | 12,46 KB (12.754 B) |

### Detalhamento dos chunks JS da home (`/`)

| Arquivo | Bruto | Gzip |
| --- | ---: | ---: |
| `/_next/static/chunks/426j54nkn5e5p.js` | 223,94 KB | 70,33 KB |
| `/_next/static/chunks/1wq8u-6tadfu_.js` | 158,45 KB | 44,37 KB |
| `/_next/static/chunks/0cz1d0mv5g_q7.js` | 109,96 KB | 38,59 KB |
| `/_next/static/chunks/1xuda6gfjl_4h.js` | 34,14 KB | 10,96 KB |
| `/_next/static/chunks/0rbdk1ek4jl-1.js` | 25,48 KB | 9,67 KB |
| `/_next/static/chunks/03da6b3xde4jz.js` | 29,40 KB | 8,09 KB |
| `/_next/static/chunks/turbopack-2lihmh2pdnr2x.js` | 10,30 KB | 4,07 KB |
| `/_next/static/chunks/24sptii03xac6.js` | 13,14 KB | 3,65 KB |
| `/_next/static/chunks/1ze0s14ghjb60.js` | 13,43 KB | 3,43 KB |

## Orçamento de desempenho (spec)

- **JS da home:** no máximo `+150 KB` gzip acima do baseline → **teto: 343,15 KB gzip** (351.389 B).
- **LCP (4G celular):** < 2,5 s.
- **CLS:** < 0,05.
- **INP:** < 200 ms.

## Como repetir a medição

Dentro de `portal/`, após `pnpm build`, somar o tamanho bruto e `zlib.gzipSync(buf, { level: 9 })` de todos os `<script src="/_next/static/...">` e `<link rel="preload" href="/_next/static/...js">` presentes em `out/index.html`.

## Tarefa 6 — medição final (2026-12-08)

Build estático (`pnpm build`, `output: "export"`), mesmo método de medição acima.

| Página | JS (chunks) | Bruto | Gzip (nível 9) | Δ gzip vs baseline |
| --- | ---: | ---: | ---: | ---: |
| `/` | 12 | 707,53 KB | **218,72 KB** | +25,57 KB (teto: 343,15 KB) |
| `/cadastro` | 12 | 815,22 KB | 257,33 KB | — |

Cortes feitos na T6: `Revelar` e `SpotlightCard` trocaram o Motion por CSS + `IntersectionObserver`
(−37 KB gzip na home), o painel da seguradora (Radix Dialog) passou a carregar só no primeiro
clique (`next/dynamic`, −13 KB) e o passo do cadastro usa `LazyMotion` + `m`.

### Lighthouse 12 (celular, simulado), contra o build estático servido com gzip

Mediana de 5 execuções na home e 3 no cadastro (Chromium 1255 headless; máquina de desenvolvimento).

| Página | Desempenho | Acessibilidade | FCP | LCP | CLS | TBT |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `/` | **95** (92–95) | **100** | 0,9 s | 2,8 s | 0 | 180 ms |
| `/cadastro` | **95** (93–98) | **100** | 0,8 s | 2,9 s | 0 | 90 ms |

Observação: o LCP simulado (2,8 s) passa do orçamento de 2,5 s da spec. Ele é o `h1` da abertura e
o atraso vem da hidratação, que o Lantern soma ao LCP; o LCP observado ficou em ~180 ms. Vale
confirmar com dados de campo (CrUX/RUM) depois do deploy.
