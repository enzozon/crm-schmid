# Design — Schmid Assessoria de Seguros (portal)

Registro do sistema construído na reformulação de 12/2026 (#111). Fonte de verdade: `src/app/globals.css` (`@theme`).

## Direção
Prospecto corporativo: fundo branco, tinta grafite, amarelo do monograma só em blocos sólidos (botão principal, faixa de chamada final, números dos passos). Fotos reais da equipe e do escritório no lugar de ornamento. Sem hero escuro, sem carrossel de logos, sem animação de rolagem.

## Cores
| Token | Valor | Uso |
| --- | --- | --- |
| ink | #1E2430 | texto, botão escuro, rodapé |
| ink-2 | #3D4655 | texto corrido (9,5:1) |
| muted | #5A6472 | rótulos secundários (6:1) |
| line | #DCE0E5 | divisórias |
| field | #8A939F | borda de campo (3,1:1) |
| mist | #F3F4F6 | faixas alternadas |
| brand | #FCC400 | botão principal e faixa final (ink sobre brand 9,65:1) |
| brand-hover | #FFD43D | hover do botão principal |
| brand-ink | #6E5300 | texto amarelo-escuro sobre branco (7,2:1) |
| on-dark | #B9C0CA | texto secundário no rodapé |
| danger | #B42318 | erros de formulário |

## Tipografia
Archivo (títulos, `font-stretch: 92%`, `letter-spacing: -0.02em`) e Public Sans (texto), `next/font`, subset latin, `display: swap`. Escala única: `.t-display`, `.t-h1`, `.t-h2`, `.t-h3`, `.t-lead`, `.t-body`.

## Componentes
Button (primary, dark, outline, outline-light, ghost; alvo mínimo 44 px), PageHero, SectionHeading, Steps, PartnersWall (grade estática), TeamGrid, Faq (`details`), CtaBand, formulários com `fieldClass`. Raio 2 px.

## Movimento
Único momento: a foto do hero se revela de baixo para cima (clip-path, 1,1 s). Hover: foto aproxima 1,025 dentro da moldura, sublinhado amarelo engrossa, botão desce 1 px ao clicar. `prefers-reduced-motion` desliga tudo.

## Acessibilidade
Foco visível em ink (brand no fundo escuro), link para pular ao conteúdo, um H1 por página, alvos de pelo menos 24 px, erros inline com `aria-invalid`/`aria-describedby` e resumo focado no envio do cadastro.
