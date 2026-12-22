# Spec 048 — IA que recupera o preparo dos robôs

- **Status:** aprovada (decisões do Enzo no pedido de 22/12/2026); o orçamento da regra 9 espera a confirmação dele
- **Issue:** #451
- **Tamanho (/maestro):** crítica (API de IA, robôs de produção, migração)
- **Autor / data:** maestro — 2026-12-22
- **Substitui:** regras 4, 5 e 6 da spec 022, só para o preparo. A coleta do Bradesco continua com a regra antiga.

## Objetivo
Quando o preparo parar porque a página mudou ou demorou, a IA aponta qual campo ou botão usar e o robô segue até a prévia. Uma pessoa continua aprovando a prévia.

## Regras de negócio
1. A IA entra só no **preparo**, quando um campo ou botão esperado não é encontrado, depois das novas tentativas normais.
2. Ela não age em captcha, código, senha, login, dado faltando, recusa da seguradora nem envio.
3. **O que ela recebe:** o passo, o que o robô procurava e a lista saneada de elementos da página, cada um com um número. Nunca CPF, nome, documento, valor preenchido, senha ou print. Sai do saneador que já existe.
4. **O que ela devolve:** o número de um elemento da lista, ou nenhum, e a confiança. Não devolve código, seletor livre, texto a digitar nem endereço. O texto da página é dado, nunca instrução.
5. **O código valida antes de usar:** o elemento existe, é único, está visível e habilitado, é do tipo esperado (texto, lista, marcação ou botão de avançar) e a confiança é de pelo menos 0,8.
6. **Envio impossível, em três camadas:**
   - o código que recupera não existe no caminho de envio;
   - botão de enviar, finalizar, confirmar, concluir ou equivalente é recusado pelo texto e pelo tipo, e na dúvida é recusado;
   - a trava de rede do preparo barra qualquer requisição de gravação, mesmo com clique errado. Robô sem essa trava não recebe a recuperação.
7. Depois de preencher, o robô relê o campo e compara com o valor previsto. Diferente, para.
8. **Limite por execução:** 2 chamadas. Depois disso a parada é a de hoje.
9. **Gasto:** US$ 20 por mês para a recuperação e o diagnóstico, reservados antes da chamada e acertados pelo uso real. Aviso no Telegram em 80%, uma vez por mês. No limite, ou sem chave, a IA não é chamada e o robô só avisa. A leitura de documentos mantém o teto próprio.
10. **Modelo:** medir `claude-haiku-5-5` e `claude-sonnet-5-6` com páginas falsas (campo renomeado, movido, trocado de tipo, botão com outro texto, armadilha com botão de envio e instrução escondida). Vence o mais barato com nenhum acerto perigoso e pelo menos 90% de recuperação. Referência: `claude-sonnet-5-6`.
11. **Registro:** resultado (recuperado, precisa de pessoa, falhou), passo, elemento escolhido saneado, modelo, tokens e custo.
12. Toda chamada abre, ou atualiza, uma tarefa de correção definitiva sem dados. A correção entra por PR com teste. A indicação da IA vale só naquela execução.

## Abordagens
- **Escolhida:** a IA escolhe um item numerado e o código age. Superfície mínima e resposta fácil de validar.
- IA devolve um seletor: aceita qualquer coisa que o seletor alcance, inclusive um botão de envio.
- IA controla o navegador: vê a tela com dado pessoal e pode clicar em enviar. Contraria o pedido.

## Modelo de dados
| Tabela | Campo | Tipo | Observação |
|---|---|---|---|
| orcamento_ia | uso | text, padrão `extracao` | entra na chave única com tenant e mês |
| robo_execucoes | recuperacoes | jsonb, nulo | itens da regra 11, sem dado pessoal |

Migração reversível, com RLS como hoje. Espera o ok do Enzo.

## Telas
- **Robôs:** em cada execução, "Recuperado pela IA", "Precisa de você" ou "Falhou", com o motivo. No topo, o gasto do mês e o limite.
- **Prévia:** campo preenchido com ajuda da IA fica marcado, para quem aprova olhar primeiro.

## Casos de borda
- IA fora do ar, lenta (30 s) ou com resposta inválida → parada de hoje.
- Elemento some entre a resposta e o uso → não insiste; conta como tentativa.
- Página com instrução escrita para a IA → só o número é aceito, e a validação continua valendo.
- Duas execuções no fim do saldo → a reserva atômica deixa passar só o que cabe.

## Critérios de aceite
- **Dado** um campo renomeado na página falsa **então** o preparo chega à prévia com o campo marcado.
- **Dado** que a IA aponta o botão de envio **então** nada é clicado; e, forçando o clique, a rede barra e o servidor falso recebe zero gravação.
- **Dado** uma página cheia de dados fictícios **então** nenhum deles aparece na requisição para a IA.
- **Dado** sem chave, ou sem saldo, **então** o robô se comporta como hoje.
- **Dado** 80% do gasto **então** sai um único aviso no mês.

## Fora do escopo
- IA no envio, no login e na coleta.
- Aplicar a indicação em outras execuções.
