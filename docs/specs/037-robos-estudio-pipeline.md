# Spec 037 — Robôs: Estúdio 3D e pipeline de etapas

- **Status:** aprovada (protótipo 1 "Estúdio 3D" escolhido pelo Enzo em 2026-12-16)
- **Issue:** #354
- **Tamanho (/maestro):** média (só frontend; nenhuma rota, permissão ou migração nova)
- **Autor / data:** orquestrador — 2026-12-16

## Objetivo
A tela `/robos` atual continua sendo a principal. Ela ganha uma segunda visão, o Estúdio 3D, para ver os robôs trabalhando. As duas mostram as mesmas informações. Ao clicar numa etapa, a equipe vê todos os pedidos do robô num pipeline de página inteira, e não mais numa gaveta lateral.

## Abordagens consideradas
- **A. Duas rotas novas sobre a API atual (escolhida):** `/robos/estudio` e `/robos/pedidos`. O 3D carrega só quando a pessoa abre o Estúdio.
- **B. Trocar a tela atual pela 3D:** recusada pelo Enzo.
- **C. Pipeline em janela sobre a tela:** pouco espaço, sem endereço próprio para voltar ou compartilhar.

## Regras
1. **Mesma fonte de dados.** As três telas usam a consulta que já existe (`lerVisao`, 30 s; 5 s com disparo em andamento). Nenhuma chamada nova além da que traz as rodadas do robô, já usada em `/robos/:robo`.
2. **Alternador "Painel | Estúdio 3D"** no topo das duas visões. `/robos` abre sempre no Painel.
3. **Estúdio 3D**, a partir do protótipo: um robô por seguradora e as rotinas em segundo plano. Cada robô mostra:
   - se está ativo, parado, pausado, com erro ou trabalhando agora (por texto, nunca só por cor ou movimento);
   - o que está fazendo agora e quantos pedidos tem em cada etapa.
   O robô só se mexe como "trabalhando" quando há execução `rodando`. Parado ou pausado fica imóvel.
4. **Ao clicar num robô:** a câmera se aproxima e abre a ficha com tudo do cartão do Painel (estado, versão, envio real, etapas, 7 dias, última falha e o que fazer), as 3 últimas rodadas, e os botões "Disparar" (a janela que já existe), "Ver pedidos" (pipeline) e "Ver robô".
5. **Pipeline** em `/robos/pedidos?robo=<robo|todos>&etapa=<etapa>`: página inteira, 4 colunas na ordem Falta dado, Pronto, Prévia, Esperando, cada uma com total e rolagem própria. Seletor de robô no topo. A etapa clicada recebe o foco e fica destacada.
6. **Cartão do pipeline:** as mesmas informações e ações da gaveta (o que falta, abrir pedido, gerar link com confirmação, última falha). Na visão "todos", mostra o nome do robô.
7. **Sem arrastar.** A etapa é calculada pelo servidor; a tela não muda etapa nem aprova prévia.
8. A gaveta sai: todos os cliques em etapa das telas passam a abrir o pipeline. O código que sobrar sem uso é apagado.

## Desempenho e acessibilidade
- `three` entra como dependência e só é baixado ao abrir o Estúdio (importação sob demanda). O pacote inicial não cresce.
- Sem WebGL, com erro no 3D ou com a pessoa usando leitor de tela: a lista dos robôs em HTML traz a mesma informação e as mesmas ações. Ela existe sempre; o desenho é complemento (`aria-hidden`).
- `prefers-reduced-motion`: cena parada, sem viagem de câmera. Aba escondida: a animação para. Ao sair, a cena é descartada (sem vazamento de contexto WebGL).
- Teclado em tudo, Esc fecha a ficha e devolve o foco, alvos de 44 px, sem rolagem lateral da página de 320 a 1440 px. No celular, o pipeline mostra uma coluna por vez, com as etapas como abas.
- Tema claro e escuro, com as cores e a fonte do CRM.

## Estados
Carregando, vazio (por coluna) e erro com "Tentar de novo", inclusive quando só um robô falha. Parâmetro de endereço inválido: cai em `todos` e `falta_dado`.

## Dados pessoais
Os mesmos da tela atual. O link gerado fica só na memória da página e nunca vai para o endereço, armazenamento ou log. Testes só com dados fictícios.

## Critérios de aceite
- As duas visões mostram os mesmos números para a mesma resposta da API.
- Clicar numa etapa, no Painel ou no Estúdio, abre o pipeline no robô e na etapa certos; voltar do navegador retorna à tela anterior.
- A soma das colunas é igual ao total da fila.
- Com WebGL indisponível, todas as ações continuam possíveis.
- O trecho do `three` não entra no pacote inicial.

## Fora do escopo
Arrastar cartões, som, novos dados no servidor, 3D no portal do corretor.
