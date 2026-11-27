# Revisão das telas com skills — 27/11/2026

Revisão **somente leitura** dos 5 protótipos (`prototipos/`, já com logo e paleta reais, PR #22) com as skills
`web-design-guidelines` (WDG) e `accessibility` (A11y, WCAG 2.2), e do `frontend/` com `vercel-react-best-practices`.
Nenhum protótipo foi reescrito; estas são sugestões para levar à implementação real.

**Direção escolhida pelo usuário: 02 Grafite Pro.** A seção "Para o CRM" no fim consolida o que vale levar.

| Protótipo | Revisor | Achados de prioridade alta |
|---|---|---|
| 01 Amarelo Editorial | claude | 2 |
| 02 Grafite Pro | agy | 3 |
| 03 Papel Quente | claude | 2 |
| 04 Vidro e Luz | agy | 3 |
| 05 Denso Operacional | claude | 2 |

## 01 Amarelo Editorial
1. **[alta]** Ticker da home anima em loop de 38 s sem botão de pausa → pausar no `:hover`/`:focus-within` ou botão pausar/retomar. *(A11y 2.2.2, WDG)*
2. **[alta]** A nota rápida tem `outline:none` e o foco só aparece num `border-bottom` de 1px → `:focus-visible{outline:3px solid var(--focus)}`. *(A11y 2.4.7)*
3. **[média]** A busca marca o foco com sublinhado dourado sobre fundo claro (≈1,7:1) → sublinhado em tinta no claro; dourado só no escuro. *(A11y 1.4.11)*
4. **[média]** Muito texto de 11–12px em caixa alta e cinza (`th`, `.attrs dt`, `.kbd` com `opacity:.85`) → mínimo de 12–13px, sem opacidade. *(WDG, A11y 1.4.3)*
5. **[baixa]** `#announcer` com `aria-live="assertive"` para avisos comuns → `polite`. *(A11y 4.1.3)*
6. **[baixa]** Filtros e ordenação de `#clientes` fora da URL → `#clientes?ramo=Auto&q=…`. *(WDG)*

- **WDG:** transições animam `width` (melhor `transform:scaleX`); falta `meta theme-color`/`color-scheme`; `user-select:none` no card do pipeline só durante o arraste.
- **A11y:** skip link, foco no `h1` na troca de rota e `:focus-visible` de 3px já estão bons.

## 02 Grafite Pro (escolhido)
1. **[alta]** Os modais (Ctrl+K e ações) não prendem nem devolvem o foco, e o combobox não tem ARIA → `<dialog>` nativo (`showModal()`) e `#cmdInput` com `role="combobox"` + `aria-activedescendant`. *(A11y 2.1.2, 2.4.3, 4.1.2)*
2. **[alta]** Linhas `<tr data-open-client>` não abrem por teclado; o rótulo da sidebar recolhida usa `display:none`; textarea e busca dos comandos têm `outline:none` → `<a href="#cliente/…">`, `.sr-only` e `:focus-within`. *(A11y 2.1.1, 4.1.2, 2.4.7)*
3. **[alta]** A busca, os filtros, as tarefas e as abas re-renderizam o `#viewport` inteiro, o que perde o foco e reanima a cascata → atualizar só o bloco alterado e guardar filtro/aba/período no hash. *(WDG, A11y)*
4. **[média]** `role="tablist"` incompleto no seletor de período e nas abas; chips sem `aria-pressed`; sem skip link; `aria-label` de "Comandos" diferente do texto visível → completar a ARIA e adicionar skip link. *(A11y 4.1.2, 2.4.1, 2.5.3)*
5. **[média]** `.deal-mini-btn` tem 22×22px; as bordas de input ficam em 1,4–1,6:1; os gráficos usam cores fixas que somem no tema claro → alvo de 28px, bordas ≥3:1 e cores de gráfico em tokens por tema. *(A11y 2.5.8, 1.4.11)*
6. **[baixa]** Atalhos de uma tecla (`[`, `g`) não podem ser desligados; modais sem `name`/`autocomplete`; `100vh` → checar modificadores, permitir desligar os atalhos e usar `100dvh`. *(A11y 2.1.4, WDG)*

- **WDG:** `outline:none` sem substituto; navegação por `div`/`tr` impede Ctrl+clique; cores fixas nos SVGs; atalho exibido de forma inconsistente (`Ctrl K` × `⌘K`).
- **A11y:** `document.title` não muda entre telas (2.4.2); falta `scroll-margin-top` sob o `thead` sticky (2.4.11).

## 03 Papel Quente
1. **[alta]** No pipeline, o card só muda de etapa arrastando (as setas funcionam, mas não há alternativa por clique ou toque) → botão "Mover para…" com menu de etapas. *(A11y 2.5.7, 4.1.2)*
2. **[alta]** `<main aria-live="polite">` lê a tela inteira a cada troca de rota → tirar o `aria-live` do `main` e usar `polite` no `#announcer`. *(A11y 4.1.3)*
3. **[média]** Sem skip link; a barra sticky no mobile pode cobrir o foco → skip link + `scroll-padding-top`. *(A11y 2.4.1, 2.4.11)*
4. **[média]** Bordas de campo em ≈1,4:1 e anel de foco dourado translúcido → borda `--g300` ou mais escura e `outline:2px solid var(--focus)`. *(A11y 1.4.11, 2.4.7)*
5. **[média]** O erro da nota vazia só aparece num toast → erro inline com `aria-invalid`/`aria-describedby`. *(WDG Forms, A11y 3.3.1)*
6. **[baixa]** `td{white-space:nowrap}` sem truncamento; falta `meta theme-color`. *(WDG)*

- **A11y:** a ilustração `.papers` flutua em loop sem pausa (2.2.2).
- **Pontos fortes:** `aria-sort` nos `th`, `caption`, paleta como combobox/listbox com volta do foco, tokens por tema.

## 04 Vidro e Luz
1. **[alta]** Contraste baixo no tema claro: fatias da rosca (1,65–2,75:1), bordas de campo (1,25:1) e texto branco sobre o brilho do hero (2,34:1) → cores de gráfico mais escuras no claro, bordas ≥3:1 e scrim mais forte no hero. *(A11y 1.4.11, 1.4.3)*
2. **[alta]** O header sticky de 73px encobre o foco; sem skip link → skip link + `scroll-margin-top:96px`. *(A11y 2.4.1, 2.4.11)*
3. **[alta]** Títulos pulam de `h1` para `h3` em `#dashboard`/`#pipeline`; há `aria-label` em `div` sem papel → `h2` e `<section>`/`role="region"`. *(A11y 1.3.1, 4.1.2)*
4. **[média]** 3 orbes com `blur(86px)` atrás de dezenas de camadas `backdrop-filter`, mais `pointermove` sem throttle → ambiente estático ou menos camadas; `requestAnimationFrame`. *(WDG, desempenho)*
5. **[média]** CTA de navegação feito com `<button>`; filtros fora da URL; tema não persiste → `<a href="#pipeline">`, filtros no hash e tema no `<head>`. *(WDG)*
6. **[média]** O formulário rápido não marca o erro no campo; botão "Salvar" genérico; `aria-expanded="true"` fixo → `aria-invalid` + foco, verbo específico e `aria-expanded` dinâmico. *(A11y 3.3.1, 4.1.2, WDG)*

- **WDG:** falta `preconnect` das fontes, `theme-color`, `text-wrap:balance`, `touch-action:manipulation` e `overscroll-behavior:contain`; `navigator.platform` está depreciado.
- **A11y:** o logo tem `alt="Schmid"` ao lado do texto "Schmid" (duplicado); o avatar só tem `title`.

## 05 Denso Operacional
1. **[alta]** O seletor de etapa do card só aparece no hover/foco; no toque não há como mudar a etapa → sempre visível ou botão "Mover…". *(A11y 2.5.7, WDG)*
2. **[alta]** Sem skip link (o `main` já tem `tabindex=-1`) → adicionar. *(A11y 2.4.1)*
3. **[média]** Foco `#82601A` sobre o hero grafite em ≈1,6:1 → no hero, usar `--gold-edge: var(--gold)`. *(A11y 2.4.11, 1.4.11)*
4. **[média]** A paleta Ctrl+K usa `button[aria-pressed]` como opção ativa → combobox/listbox com `aria-activedescendant`. *(A11y 4.1.2)*
5. **[média]** Os atalhos de uma tecla (`j k g / ?`) não podem ser desligados → opção no diálogo `?`. *(A11y 2.1.4)*
6. **[baixa]** Filtros, ordenação e tema não ficam na URL nem persistem. *(WDG)*

- **WDG:** `@import` das fontes dentro do `<style>` (bloqueante) → `<link rel="preconnect">` + `<link>`; placeholders sem "…"; falta `touch-action`.
- **A11y:** a tabela "Fila de trabalho" não tem `<th>` (1.3.1); o toast alterna `hidden` e pode não ser anunciado (4.1.3).

## Frontend (`vercel-react-best-practices`)
Detalhe em `docs/design/revisao-react.md`. **Aplicado:** JSX estático do cabeçalho içado para fora do componente (`rendering-hoist-jsx`).
**Adiado** (sem ganho com uma tela só): deduplicação da consulta `/health` (`client-swr-dedup`), *resource hints* e *dynamic imports*.

## O que já foi corrigido
- Logo e paleta reais em todos (PR #22). Nenhum dos achados acima foi aplicado aos protótipos: a revisão é só de sugestões.
- Antes desta revisão, o 02 já tinha recebido correções vindas da revisão do Codex no PR #20: re-render ao navegar para o hash atual e desfazer que só redesenha a tela ativa.

## Para o CRM (direção 02 Grafite Pro) — o que levar
**Corrigir no 02 ao virar tela real** (os itens altos do 02):
- Diálogos em `<dialog>` nativo; Ctrl+K como combobox/listbox com `aria-activedescendant` e foco devolvido.
- Linhas e cards navegam por `<a href>`; nada de `outline:none` sem substituto; skip link; `document.title` por tela.
- Atualização parcial: digitar na busca não re-renderiza a tela; estado de filtro/aba/período na URL.
- Tokens de cor por tema também nos gráficos; bordas de campo ≥3:1; alvos ≥24px (de preferência 28px).

**Trazer dos outros protótipos:**
- **03 e 01:** pipeline operável por teclado (←/→ + anúncio da etapa em região viva) **e** um botão "Mover para…" para clique e toque (2.5.7).
- **05:** tabela densa de clientes (cabeçalho sticky, `aria-sort`, chips `aria-pressed`, contador `role="status"`, `j/k` + Enter) e o diálogo `?` de atalhos, com a opção de desligar os atalhos de letra.
- **04:** `Intl.RelativeTimeFormat('pt-BR')` nas datas relativas; borda especular sutil (`mask-composite`) em cards-chave, **sem** orbes animados.
- **Todos:** `prefers-reduced-motion` global, `tabular-nums`, `Intl` para moeda e datas, `meta theme-color` + `color-scheme`.
