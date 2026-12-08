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
