# Redesign do portal público (hero.tschmid.com.br)

Data: 08/12/2026. Situação: aprovado pelo usuário em conversa; este documento registra a direção para a construção.

## Intenção

O corretor de seguros que entra no site deve ficar impressionado e passar a ver a Schmid Assessoria de Seguros (Vitória/ES, atende todo o Brasil) como referência **tecnológica e humana**. O site atual funciona, mas é plano e estático e tem cara de template: fundo branco, blocos empilhados, bordas finas.

O que conta como sucesso: aumentar a **taxa de cadastros concluídos** e o número de cadastros iniciados. A comparação é de 30 dias antes com 30 dias depois, medida pelos eventos de funil que o portal já registra (dashboard F5, spec 017k).

## Objetivos
- Visual de agência premiada, com autoridade institucional, sofisticação e tecnologia.
- Interação em toda a página: a rolagem revela o conteúdo, há micro-interações e efeitos de hover.
- Um cadastro rápido, claro e que impressione.

## Não objetivos
- Não muda a lógica do cadastro nem o backend. Continuam iguais: Turnstile, CNPJ/SUSEP e CEP pela API pública com limites, upload com cotas, aceite, link "completar", nomes de campo e contratos da API.
- Não troca o framework nem a hospedagem: continuam Next.js 16 em `output: "export"`, Tailwind 4 e Cloudflare Pages.
- Não cria área logada nem portal do corretor (isso é a spec 010).

## Antiobjetivos (falha mesmo que funcione)
- O site ficar lento ou pesado no celular. Orçamento: LCP < 2,5 s em 4G no celular médio, CLS < 0,05, INP < 200 ms e JS da página inicial ≤ 150 KB gzip a mais que hoje.
- Animação que atrapalha a leitura ou o formulário, ou que ignora `prefers-reduced-motion`.
- Visual "genérico de IA": gradiente roxo, glassmorphism sem motivo, ícones aleatórios, texto vazio de marketing.
- Guardar dado pessoal do cadastro no navegador. Continua proibido `localStorage`, `sessionStorage`, IndexedDB e cookies com dados do formulário. O e2e atual prova isso e precisa continuar verde.
- Publicar número, depoimento ou cliente inventado como real.

## Decisões do usuário

1. **Escopo por fases.** A fase 1 cobre a página inicial e o cadastro (`/cadastro` e `/cadastro/completar`). A fase 2 cobre corretores, seguradoras, sobre, contato, privacidade e guias, reaproveitando o sistema visual da fase 1.
2. **Protótipos antigos** (`prototipos/hero-v2`): servem só de referência. O nº 5 (premium escuro) é o mais próximo.
3. **Modos claro e escuro.**
   - O site abre no modo do aparelho (`prefers-color-scheme`) e tem um botão sol/lua no topo.
   - A escolha fica gravada só como `tema=claro|escuro`, em `localStorage`. É a única chave permitida, e o teste de não-armazenamento deve aceitá-la explicitamente.
   - A abertura (hero) e a faixa das seguradoras ficam **escuras nos dois modos**. As seções de leitura e o formulário seguem o modo escolhido.
4. **Cores.**
   - Ação: `#FCC400`, do logo. O hover vem do token atual.
   - Um dourado mais fechado aparece só em brilhos, bordas iluminadas e detalhes. O construtor define o tom, com contraste AA.
   - O fundo escuro é quase preto com um toque azul, mais profundo que o `#1E2430` atual.
5. **Tipografia.** Fonte escolhida: **Bricolage Grotesque** (opção A). O usuário delegou a escolha ao orquestrador em 08/12, que optou por ela porque combina tecnologia e calor humano, enquanto a Fraunces puxa para o institucional clássico. A Fraunces e o seletor `?fonte=` saem na Tarefa 6.
   
   - O texto continua em Public Sans.
   - O título troca por uma fonte display com mais personalidade, gratuita e via `next/font`. Duas opções vão lado a lado na prévia, e o usuário escolhe.
6. **Tom de voz.** Próximo e direto, como um colega de mercado. Frases curtas e nada de jargão. Exemplo: "A gente cadastra sua corretora em 14 seguradoras. Sem custo."
7. **Página inicial, de cima para baixo.**
   1. **Abertura ("rede viva").** Animação de mais de 650 corretoras ligadas às 14 seguradoras, com a Schmid no centro. O título é "Assessoria de seguros para corretoras em Vitória (ES) e todo Brasil", com o CTA "Cadastre sua corretora nas seguradoras parceiras".
   2. **Demonstração do cadastro.** Um CNPJ **fictício** é digitado e o card da corretora se monta sozinho, levando ao CTA.
   3. **Bento de benefícios** ("O que a corretora ganha com a Schmid"): acesso às 14 seguradoras, ajuda para cotar e negociar, riscos especiais com análise dedicada, sem custo e sem produção mínima, retorno em 1 dia útil.
      - Os blocos reagem ao cursor e trazem micro-simulações **ilustrativas com dados fictícios**, marcadas como "ilustrativo".
   4. **Faixa das 14 seguradoras.** Marquee infinito que pausa no hover ou no foco.
      - Clicar em uma seguradora abre um painel com os ramos fortes, "o que é preciso para cotar" e o especialista responsável.
      - Os textos de ramos e requisitos são um rascunho do construtor, feito com informação pública cruzada com a tabela da equipe abaixo. Só são publicados depois que a equipe valida.
      - Até lá, o painel mostra só o especialista e o botão de falar com ele.
   5. **Equipe.**
      - Fotos reais já em `public/about`. Os cards revelam no hover ou toque a especialidade, as seguradoras e o botão "Falar com <nome>".
      - O botão abre o WhatsApp com mensagem pré-escrita, por exemplo: "Olá, Lucas! Vim pelo site da Schmid e quero saber sobre a Bradesco." A seguradora entra quando o clique vem do painel de uma seguradora.
   6. Números: mais de 650 corretoras, 14 seguradoras, retorno em 1 dia útil. Depois o CTA final e o rodapé, já com o conteúdo do PR #150: CNPJ, endereço, redes e privacidade.
8. **Cadastro.**
   - **Início:** a tela avisa "cerca de 3 minutos — tenha em mãos o cartão CNPJ e o comprovante bancário". Uma barra de progresso por etapa dá um retorno visual satisfatório a cada etapa concluída. Não há contagem em segundos.
   - **Etapa 1 (CNPJ):** uma animação de busca no estilo fintech mostra o card da corretora se preenchendo com razão social, SUSEP e endereço vindos da Receita, da SUSEP e do CEP.
   - **Etapa 2 (seguradoras):** cards com os logos que acendem com borda dourada quando selecionados.
     - Cada card tem badges de ramo, e há filtro por ramo com o botão "selecionar as deste ramo".
     - **Não existe "selecionar todas":** cada seguradora vira trabalho para a equipe.
   - **Etapas 3–5:** dados, documentos e consentimento, com as transições do Motion entre as etapas.
   - **Uma etapa por tela** (decisão Q20), no formato de assistente com "Continuar" e "Voltar":
     - cada etapa valida os próprios campos antes de avançar;
     - voltar não perde nada do que foi preenchido;
     - ao trocar de etapa, o foco vai para o título da etapa e o leitor de tela anuncia "Etapa N de 5" (`aria-live`);
     - sem JavaScript continua só o aviso em `<noscript>`, porque o envio não funciona sem JS; os e2e com e sem JS continuam valendo.
   - **Filtro por ramo na etapa 2** (decisão Q21): só entra depois que a equipe validar a tabela seguradora → ramo.
     - Até lá, a etapa 2 mostra os cards sem filtro e sem "selecionar as deste ramo".
     - O construtor deixa o filtro pronto, desligado por um sinalizador em `portal/src/data`.
     - O rascunho da tabela vai para Hevelyn, Elder e Lucas numa planilha simples de conferir.
   - Continuar depois só pelo link "completar" (servidor). Texto: "Você pode enviar os documentos depois pelo link que mandamos por e-mail."
9. **Celular primeiro.**
   - Efeitos pesados (spotlight de cursor, tilt 3D, rede animada completa) só no desktop com ponteiro fino.
   - No celular, versões leves ou estáticas.
   - Com `prefers-reduced-motion`, não há animação nenhuma: o conteúdo já aparece completo.
10. **Bibliotecas.**
    - Entra **Motion** (`motion`) para transições, layout animations e micro-interações.
    - **GSAP + ScrollTrigger** só onde a rolagem sincronizada exigir, carregado sob demanda.
    - Os efeitos no estilo Aceternity e Magic UI (marquee, border beam, spotlight, bento, contador) são escritos como **componentes próprios** em `portal/src/components/ui`, como já é feito com o shadcn. Sem instalar pacotes deles.
11. **Aprovação.**
    - O trabalho fica na branch `feat/redesign-portal`, publicada pela Cloudflare Pages num **endereço de prévia**, com `noindex`.
    - O usuário navega no celular e no computador e pede ajustes.
    - O site oficial só muda quando a prévia inteira da fase 1 for aprovada.

## Equipe (dados aprovados e públicos)

| Pessoa | Especialidade | Seguradoras | WhatsApp | E-mail |
|---|---|---|---|---|
| Thiago Schmid | Fundador e diretor | — | — | — |
| Hevelyn Valério | Automóvel, Residencial e Vida Individual | Zurich, Mapfre, Youse, Justos | +55 27 99949-2496 | hevelyn@tschmid.com.br |
| Elder Cavassani | Riscos especiais / grandes riscos | AXA, Excelsior, EZZE, Pottencial, Sompo, Zurich, Darwin, MetLife | +55 27 99994-2824 | elder.cavassani@tschmid.com.br |
| Lucas Lyrio | Bradesco, Suhai, EZZE | Bradesco, Suhai, EZZE | +55 27 99511-7780 | lucas.lyrio@tschmid.com.br |

**Especialista da seguradora no painel.** Seguradoras que aparecem para mais de uma pessoa (Zurich, EZZE) mostram as duas pessoas, cada uma com a sua especialidade. Swiss Re não aparece na tabela: o painel dela mostra Elder (riscos especiais). Essa escolha é do construtor e o usuário pode revisar na prévia.

## Restrições técnicas
- Export estático: nada de API routes, middleware ou ISR. Toda interação acontece no cliente.
- **Envio sem JavaScript:** os `<form>` mantêm `method="dialog"` e `<noscript>` (correção do PR #146). Os e2e com e sem JS continuam verdes.
- Acessibilidade WCAG 2.2 AA:
  - foco visível;
  - o marquee é pausável e navegável por teclado;
  - cards de seleção com papel e estado corretos;
  - contraste AA nos dois modos.
- Turnstile, CSP e cabeçalhos atuais continuam como estão. Se precisar de origem nova, ela entra explicitamente.
- O conteúdo factual vem de `portal/src/data/*`, com os dados do PR #150. Os componentes não guardam texto fixo de dado.
- **O PR #150 é pré-requisito:** a branch do redesign parte da `main` depois do merge dele.

## Jeitos considerados
1. **Refazer dentro do portal atual (escolhido).** Mantém os formulários, as integrações e os testes, e troca o sistema visual e as telas em etapas numa branch com prévia. É o menor risco para a lógica sensível do cadastro.
2. **Projeto novo do zero (outro framework).** Dá mais liberdade, mas obriga a refazer e testar de novo Turnstile, upload, LGPD e o envio sem JS. É mais risco sem ganho para o corretor. Rejeitado.
3. **Trocar seção por seção direto em produção.** O site ficaria meio antigo, meio novo por semanas, o que quebra a sensação premium. Rejeitado.

## Etapas de construção (cada uma vira um commit/PR interno na branch de prévia)
1. **Base:** tokens de cor e tipografia nos dois modos, botão de tema, `motion` instalado, componentes base (marquee, spotlight, border beam, bento, contador, revelação ao rolar) e as 2 opções de fonte.
2. **Página inicial:** as seções 1 a 6.
3. **Cadastro:** etapas 1 a 5, a tela de completar e a barra de progresso.
4. **Polimento:** acessibilidade, desempenho (orçamento acima), e2e, prints 1440/390 nos dois modos.
5. Prévia para aprovação, depois merge na `main`.

## Decisões do orquestrador (revisáveis pelo usuário)
- **Eventos do funil:** os pontos de disparo atuais de `eventos_portal` (início, conclusão etc.) ficam **idênticos**, para a comparação 30/30 valer. Eventos novos só se somam, sem substituir os antigos.
- **Prévia e processo:**
  - Issue #154. A branch de integração é `feat/redesign-portal`, e cada etapa entra nela por PR interno, com CI e revisão.
  - No fim, sai um PR único para a `main`.
  - A Cloudflare Pages gera prévia por branch e já põe `X-Robots-Tag: noindex` nas URLs de prévia. Nada de `noindex` no build de produção.
- **PR #150:** a etapa 1 (tokens, fontes e componentes base) pode começar antes do merge dele. A branch traz a `main` quando o #150 entrar.
- **CSP do portal:** o construtor confere onde está (`public/_headers` ou a Cloudflare). Se precisar de origem nova, ela entra explícita.

## Fica a cargo do construtor
- A fonte display exata (2 candidatas), os tons exatos do dourado e do fundo escuro e as curvas e durações das animações.
- A implementação da rede animada (canvas, SVG ou WebGL leve), desde que respeite o orçamento e tenha versão estática.
- O texto do rascunho de cada seguradora, marcado como "não publicado" até a equipe validar.
- A divisão interna dos componentes.

## Validação
- `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build` e `pnpm e2e` verdes no `portal/`, incluindo os testes com e sem JS e o de não-armazenamento.
- Lighthouse no celular: desempenho ≥ 90 e acessibilidade ≥ 95.
- Revisão local (modelo de revisão de PR) e revisão do Codex na nuvem antes do merge.
