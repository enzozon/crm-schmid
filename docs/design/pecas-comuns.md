# Peças comuns

Ficam em `frontend/src/components/comum/`, saíram da conferência de valores (#618) e não dependem de seguradora.
Cada peça importa `comum.css` sozinha e funciona fora de qualquer contêiner. Os tons (`Estado`) são `ok`, `ruim`, `espera` e `fora`.
A tradução do domínio para rótulo, tom e texto fica na pasta da tela (ex.: `producao/conferencia/BarraValor.tsx`).

## Numero: número que rola até o valor
- Use para o número principal da tela. Não use em tabela, em lista ou mais de uma vez por tela.
- `<Numero texto="45,4%" />` (o texto já vem formatado)
- Acessibilidade: o leitor de tela recebe só o valor final; os algarismos que rolam ficam escondidos dele.

## BarraValor: quanto do total está em cada situação
- Use para repartir um valor por situação. Não use como barra de progresso nem com valores negativos (ficam de fora).
- ```tsx
  <BarraValor titulo="Horas por projeto" coluna="Projeto" estados={[{ id: 'ok', rotulo: 'Entregue' }]}
    itens={[{ id: 'a', nome: 'Projeto Alfa', estado: 'ok', valor: 3, texto: '3 h' }]} />
  ```
- `valor` é inteiro (centavos, minutos); `estados` dá a ordem das barras e a legenda, e não aceita `fora` (a barra não desenha esse tom).
- Acessibilidade: a barra é escondida do leitor de tela, que recebe uma tabela com nome, situação e valor.
  Na tela, cada trecho só se liga à legenda pela cor, e o nome do item só aparece com mouse ou toque: mostre a
  mesma informação em texto visível ao lado (na conferência, as decisões e a sanfona).

## Decisoes: o que espera a pessoa
- Use quando cada item pede uma ação ou uma olhada. Não use como lista informativa nem histórico.
- ```tsx
  <Decisoes rotulo="Pendências" titulo="1 pendência" vazio="Nada na fila."
    itens={[{ id: '1', titulo: 'Relatório', texto: 'Sem assinatura.', acoes: <button type="button">Abrir</button> }]} />
  ```
- `vazio` só pode afirmar o que foi verificado. Os botões de `acoes` e o estilo deles são da tela; dê a cada um
  um nome que diga de qual item é (texto `sr-only`).
- Acessibilidade: seção com nome, título com `aria-live="polite"`, ícone decorativo escondido.

## Sanfona: grupos recolhidos, um aberto por vez
- Use para o que não pede ação e pode ficar recolhido. Não use para esconder erro ou algo que a pessoa precisa ver.
- ```tsx
  <Sanfona aberto={aberto} onAbrir={setAberto}
    itens={[{ id: 'ok', estado: 'ok', titulo: '3 certos', conteudo: <p>Projeto Alfa</p> }]} />
  ```
- Os títulos são `h2`. O `conteudo` vem sem estilo de texto próprio.
- Acessibilidade: botão com `aria-expanded` e `aria-controls`, painel com nome e `inert` quando fechado.

## Folha: detalhe que sobe do pé da tela
- Use em tela estreita, para o detalhe de um item. Não use no computador se couber um painel ao lado,
  nem para pedir confirmação (use `ModalDialog`).
- ```tsx
  <Folha aberta={!!item} rotulo="Detalhe do projeto" onFechar={() => setItem(null)}>{detalhe}</Folha>
  ```
- O conteúdo precisa ter um botão de fechar visível: o puxador e o fundo só servem a toque e mouse.
- Acessibilidade: `<dialog>` modal nativo (prende e devolve o foco), com nome; `Esc` fecha.

## Movimento
- Respeitar "reduzir movimento". A tela envolve as peças em `<MotionConfig reducedMotion="user">`: sem isso,
  `Numero` e `Folha` se movem mesmo com a preferência ligada. `Sanfona`, `Decisoes` e o CSS respeitam sozinhos.
- Passo animado só para etapa que aconteceu: o item sai, ou o número muda, depois da resposta do servidor.
- Sem progresso falso: enquanto lê, diga o que está lendo; não anime porcentagem nem etapa inventada.
- `motion` só entra com as telas que o usam: importe estas peças apenas de páginas carregadas com `lazyPage`.

## Licenças
Partes adaptadas do affectUI e do beUI (MIT). O aviso está em `comum/LICENCAS.md` e acompanha a peça se ela for copiada.
