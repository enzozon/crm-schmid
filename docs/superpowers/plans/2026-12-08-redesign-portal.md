# Redesign do portal (fase 1) — plano de implementação

> **Para executores:** cada tarefa abaixo vira um pedido do orquestrador (`.orq/tarefas/<id>.md`) e um PR interno para `feat/redesign-portal`. Os passos usam checkbox (`- [ ]`).

**Objetivo:** trocar o sistema visual e as telas da página inicial e do cadastro do portal, sem mudar a lógica nem a API.

**Arquitetura:** o projeto continua o mesmo (`portal/`, Next.js 16 com export estático e Tailwind 4). Muda o seguinte:
- tokens novos em `globals.css` para os modos claro e escuro;
- componentes de efeito próprios em `src/components/fx/`;
- seções da home em `src/components/home/`;
- cadastro reorganizado em um assistente de 5 etapas. A lógica atual de `src/lib/cadastro.ts` e `src/lib/publico.ts` é reaproveitada sem mudança.

**Stack:** Next.js 16, React 19, Tailwind 4, Radix, `motion` (novo) e `gsap` (novo, carregado sob demanda e só se a Tarefa 4 exigir).

**Spec:** `docs/superpowers/specs/2026-12-08-redesign-portal-design.md`. Leia junto com este plano.

## Restrições globais
- Não mude `src/lib/publico.ts`, os nomes de campo e o payload enviado à API. As chamadas `/publico/*` continuam iguais e na mesma ordem: o funil do dashboard depende delas.
- O único item permitido no `localStorage` é `tema` (`"claro"` | `"escuro"`). Nenhum cookie e nenhum `sessionStorage`.
- Os `<form>` mantêm `method="dialog"` e `<noscript>`, e os e2e com e sem JS continuam verdes.
- Com `prefers-reduced-motion: reduce` não há animação nenhuma, e o conteúdo final fica visível de imediato.
- Efeitos pesados (spotlight de cursor, tilt e a rede completa) só rodam com `(hover: hover) and (pointer: fine)`.
- Orçamento de desempenho:
  - LCP < 2,5 s em 4G no celular;
  - CLS < 0,05;
  - INP < 200 ms;
  - JS da home no máximo 150 KB gzip acima do baseline medido na Tarefa 1.
- Contraste mínimo AA nos dois modos. A abertura e a faixa de seguradoras ficam escuras nos dois modos (classe `.secao-escura`).
- Textos factuais vêm de `src/data/*`. Use dados fictícios em demonstrações e simulações, marcados como "ilustrativo".
- Validação de cada tarefa: em `portal/`, `pnpm lint && pnpm typecheck && pnpm test && pnpm build && pnpm e2e`.

## Foco de revisão (casos que nenhum teste óbvio cobre)
1. **Tema sem flash (FOUC):** a página carrega no modo escuro por preferência e não pode piscar em claro. Coberto por um script inline no `<head>` (Tarefa 1) e por um e2e com `colorScheme: 'dark'`.
2. **Trocar de etapa e voltar:** o que foi digitado, as seguradoras escolhidas e os arquivos já enviados continuam lá. Coberto por um e2e na Tarefa 5.
3. **Teclado no marquee e nos cards:** Tab para no item, Enter abre o painel, Esc fecha e o foco volta ao item. Coberto por um e2e na Tarefa 3.
4. **Celular com 390 px:** nada estoura a largura e não há rolagem horizontal. Coberto por um e2e com viewport 390, que confere `scrollWidth <= clientWidth` na home e no cadastro (Tarefa 6).
5. **Movimento reduzido:** nenhum elemento fica com `opacity: 0` à espera de animação. Coberto por um e2e com `reducedMotion: 'reduce'` que verifica a visibilidade dos títulos de todas as seções (Tarefa 6).

---

### Tarefa 1: Base — tokens, tema, fontes e baseline
**Arquivos:**
- Modificar: `src/app/globals.css` e `src/app/layout.tsx`.
- Criar:
  - `src/components/layout/theme-toggle.tsx`;
  - `src/lib/tema.ts`;
  - `src/lib/tema.test.ts`.
- Modificar: `src/components/layout/header.tsx`.
- Modificar: `e2e/formularios.spec.ts`. Em `verificarSemArmazenamento`, permita só a chave `tema`.

**Interfaces que esta tarefa produz:**
- `type Tema = "claro" | "escuro"`;
- `lerTema(): Tema | null`;
- `gravarTema(t: Tema): void`;
- `temaInicial(prefereEscuro: boolean, salvo: Tema | null): Tema`;
- o atributo `data-tema` no `<html>`;
- as classes de token `bg-fundo`, `bg-superficie`, `text-tinta`, `text-tinta-2`, `border-linha`, `text-acao`, `bg-acao` e `text-dourado`, mais a classe utilitária `.secao-escura`.

**Passos:**
- [ ] **Teste:** em `tema.test.ts`, `temaInicial(true, null) === "escuro"`, `temaInicial(false, null) === "claro"` e `temaInicial(true, "claro") === "claro"`.
- [ ] Implemente `tema.ts`. Ponha um script inline no `<head>` que aplica `data-tema` antes da pintura e mantenha a CSP compatível. Se houver CSP com hash, atualize o hash.
- [ ] **Tokens:** cor de ação `#FCC400`; um dourado-detalhe escolhido pelo construtor; fundo escuro quase preto azulado; tokens claros. Escreva-os como variáveis CSS em `[data-tema=claro]` e `[data-tema=escuro]`.
- [ ] **Fontes:** carregue 2 fontes display candidatas via `next/font` e exponha o seletor `?fonte=a|b`, só na prévia, para o usuário comparar. A Public Sans continua no texto.
- [ ] **Botão de tema:** sol/lua no header, com `aria-pressed` e rótulo "Ativar modo escuro"/"Ativar modo claro".
- [ ] **Baseline:** meça o tamanho do JS da home antes de mudar qualquer coisa e anote em `docs/superpowers/plans/baseline.md`.
- [ ] **e2e:**
  - com `colorScheme: 'dark'`, `html[data-tema=escuro]` aparece no primeiro paint (`page.goto` + checagem imediata);
  - clicar no botão de tema grava `tema` e nada mais.
- [ ] Rode a validação e faça commit.

### Tarefa 2: Componentes de efeito (`src/components/fx/`)
**Arquivos a criar:** `marquee.tsx`, `spotlight-card.tsx`, `border-beam.tsx`, `bento.tsx`, `contador.tsx`, `revelar.tsx` e `usar-movimento.ts`, cada um com um teste vitest em `fx.test.tsx`.

**Interfaces produzidas:**
- `usarMovimento(): { reduzido: boolean; ponteiroFino: boolean }`;
- `<Marquee itens velocidade pausarNoHover onSelecionar(id) />`, sempre pausável por foco;
- `<SpotlightCard>`, que só aplica o efeito quando `ponteiroFino`;
- `<BorderBeam ativo />`;
- `<Bento>` e `<Bento.Item>`;
- `<Contador ate={650} sufixo="+" />`, que mostra o valor final direto se `reduzido`;
- `<Revelar>`, que revela ao rolar com Motion `whileInView`, e com `reduzido` renderiza visível.

**Passos:**
- [ ] Instale `motion` com `pnpm add motion`.
- [ ] **Testes:**
  - com `matchMedia` de movimento reduzido, `Contador` mostra "650+" sem animar e `Revelar` não deixa opacidade 0;
  - o `Marquee` pausa no `focusin`;
  - cada item do `Marquee` é um `button` com nome acessível.
- [ ] Implemente os componentes. Escreva no estilo Aceternity/Magic UI, sem instalar os pacotes deles.
- [ ] Rode a validação e faça commit.

### Tarefa 3: Home, parte A — abertura, demonstração e seguradoras
**Arquivos:**
- Criar em `src/components/home/`: `abertura-rede.tsx`, `demo-cadastro.tsx`, `faixa-seguradoras.tsx` e `painel-seguradora.tsx`.
- Criar `src/data/seguradoras-ramos.ts`, com o rascunho e o campo `validado: false`.
- Modificar: `src/app/page.tsx`.

**Interfaces:** consome a Tarefa 2. Produz `ramosPorSeguradora: Record<string, { ramos: string[]; paraCotar: string[]; validado: boolean }>` e `especialistasDe(seguradoraId): Pessoa[]`, a partir de `team.ts` e da tabela da spec.

**Passos:**
- [ ] **Abertura (rede viva):** use canvas ou SVG, à escolha do construtor.
  - Com ponteiro grosso ou movimento reduzido, mostre uma versão estática.
  - O título e o CTA são texto HTML real, e o LCP é o título.
- [ ] **Demonstração:** CNPJ fictício `12.345.678/0001-95` (ou outro válido e inventado) digitado sozinho, e o card se monta com dados fictícios e o selo "ilustrativo". O CTA vai para `/cadastro`.
- [ ] **Faixa de seguradoras:** um marquee com os 14 logos de `public/partners`. Clicar abre o `PainelSeguradora`, um diálogo Radix com foco preso, que fecha com Esc e devolve o foco.
  - Com `validado: false`, o painel mostra só o especialista e o botão de WhatsApp.
  - Com `validado: true`, mostra também os ramos e o "para cotar".
- [ ] **Link de WhatsApp:** `https://wa.me/55DDDNUMERO?text=` com `encodeURIComponent("Olá, <Nome>! Vim pelo site da Schmid e quero saber sobre a <Seguradora>.")`.
- [ ] **e2e:**
  - teclado no marquee: Tab, Enter, Esc, e o foco volta;
  - o link do WhatsApp do painel da Bradesco contém o número do Lucas e o texto codificado;
  - com `validado: false`, os ramos não aparecem.
- [ ] Rode a validação e faça commit.

### Tarefa 4: Home, parte B — benefícios, equipe, números e CTA final
**Arquivos:**
- Criar em `src/components/home/`: `bento-beneficios.tsx`, `vitrine-equipe.tsx` e `numeros.tsx`.
- Modificar: `src/app/page.tsx` e `src/components/content/team-grid.tsx`. Aposente o `team-grid.tsx` se ele ficar sem uso.

**Passos:**
- [ ] **Bento de benefícios:** 5 blocos, com os textos da spec, item 7.3. As micro-simulações usam dados fictícios e o selo "ilustrativo".
- [ ] **Vitrine da equipe:** fotos de `public/about`.
  - No hover ou toque, aparecem a especialidade, as seguradoras e o botão "Falar com <nome>" (WhatsApp sem seguradora no texto).
  - O Thiago não tem botão.
- [ ] **Números:** `<Contador>` com 650+, 14 e "1 dia útil".
- [ ] **GSAP ScrollTrigger:** só se alguma seção exigir rolagem sincronizada. Carregue com `import()` dinâmico e justifique no PR.
- [ ] **e2e:**
  - os cards da equipe funcionam por toque/clique, além do hover;
  - o Thiago não tem link de WhatsApp.
- [ ] Rode a validação e faça commit.

### Tarefa 5: Cadastro em assistente de 5 etapas
**Arquivos:**
- Modificar: `src/components/forms/cadastro-form.tsx`, separando as etapas em `src/components/forms/cadastro/etapa-*.tsx` e `progresso.tsx`.
- Modificar: `src/components/forms/completar-form.tsx` e `envio-documentos.tsx`, só no visual.
- Testes: `forms.test.tsx` e `e2e/formularios.spec.ts`.

**Interfaces:** reaproveita sem mudança o estado, a validação e o envio de `src/lib/cadastro.ts`. Produz `<Progresso etapa={n} total={5} />`.

**Passos:**
- [ ] **Teste vitest:**
  - "Continuar" na etapa 1 sem CNPJ válido não avança e mostra o erro;
  - com CNPJ válido, avança e o foco vai para o título "Etapa 2 de 5";
  - "Voltar" preserva os valores.
- [ ] **Assistente:**
  - uma etapa por tela, com transição do Motion (sem animação quando o movimento é reduzido);
  - o estado fica só em memória React;
  - `aria-live="polite"` anuncia a etapa;
  - no início, o aviso "cerca de 3 minutos — tenha em mãos o cartão CNPJ e o comprovante bancário".
- [ ] **Etapa 1:** animação de busca e um card da corretora que se preenche com os dados da Receita, da SUSEP e do CEP, nos fluxos que já existem.
- [ ] **Etapa 2:** cards com logo e `BorderBeam` quando selecionados (`role="checkbox"` e `aria-checked`).
  - O filtro por ramo fica atrás de `FILTRO_RAMOS_ATIVO = false` em `src/data/seguradoras-ramos.ts`.
  - Não existe "selecionar todas".
- [ ] **Etapas 3 a 5:** mesmos campos e regras de hoje. No final, a mensagem sobre o link "completar".
- [ ] **e2e (com JS):**
  - fluxo completo com a API simulada;
  - voltar da etapa 4 para a 2 e de novo para a 4, sem perder seleção nem arquivos;
  - o funil chama `/publico/*` na mesma ordem do fluxo antigo (compare a lista de chamadas registradas com a atual);
  - `verificarSemArmazenamento` continua passando (só `tema` permitido).
- [ ] **e2e (sem JS):** aparece o aviso `<noscript>` e nenhum dado vai para a URL.
- [ ] Rode a validação e faça commit.

### Tarefa 6: Polimento, desempenho e prévia
**Passos:**
- [ ] **e2e de viewport 390:** home e cadastro sem rolagem horizontal.
- [ ] **e2e de movimento reduzido:** os títulos de todas as seções da home ficam visíveis.
- [ ] **Lighthouse no celular**, contra o build estático: desempenho ≥ 90 e acessibilidade ≥ 95. Compare o JS com o baseline e registre em `baseline.md`.
- [ ] **Prints** 1440 e 390 nos dois modos, da home e do cadastro, em `prototipos/redesign/prints/`.
- [ ] **Conteúdo:** confira se ficou algum `[PREENCHER]` e se a política de privacidade e o rodapé do PR #150 estão intactos.
- [ ] Faça commit e abra o PR final `feat/redesign-portal` → `main`.

## Ordem e paralelismo
- A Tarefa 1 vem antes de todas.
- A Tarefa 2 vem antes das 3, 4 e 5.
- As Tarefas 3 e 4 podem correr em paralelo, cada uma em seu worktree a partir de `feat/redesign-portal`, mas tocam `page.tsx` só para montar as seções; quem chegar depois faz o merge.
- A Tarefa 5 é independente da home.
- A Tarefa 6 vem por último.
