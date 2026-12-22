# Spec 050 — Produção por seguradora e nova tela da Justos

- **Status:** aprovada (protótipo 1 escolhido pelo Enzo em 22/12/2026, com pedido de tela da Justos mais completa e com insights)
- **Issues:** #452, #453
- **Tamanho (/maestro):** média
- **Autor / data:** maestro — 2026-12-22

## Objetivo
Entrar em Produção escolhendo a seguradora e dar à Justos uma tela tão útil quanto a do Bradesco: o que aconteceu, para onde o mês vai e o que merece atenção.

## Regras: escolha da seguradora (#452)
1. **Produção** abre um cartão para o Bradesco e um para a Justos: logo, produção do mês e do ano, última atualização e o que o número representa.
2. Bradesco é o realizado do grupo no Power BI e no Mapa de Produção. Justos é o prêmio cheio na emissão. **Nunca são somadas nem comparadas.**
3. O Bradesco passa para `/producao/bradesco/...`, com menu próprio. A Justos fica em `/producao/justos`.
4. Endereço antigo do Bradesco redireciona e mantém os parâmetros. `/producao` sem parâmetro é a escolha; com parâmetro é um favorito antigo da visão geral e redireciona.
5. As permissões não mudam. Cada cartão carrega e falha sozinho. Sem acesso ou sem dado, o cartão diz isso.

## Regras: tela da Justos (#453)
6. Abas **Visão geral**, **Análise** e, só para quem edita Metas, **Configurar**. Nenhuma função atual some.
7. **Visão geral:** produção do mês, do ano e comissão; última coleta e situação; gráfico mês a mês; insights; tabela dos 12 meses recolhida.
8. A comissão, e tudo o que deriva dela, só aparece para quem edita Metas, na API e na tela.
9. **Análise**, calculada com os dados diários e mensais que a API já devolve:
   - apólices emitidas e prêmio médio por apólice, no mês e no ano;
   - mês atual comparado com o anterior **até o mesmo dia**;
   - acumulado dia a dia, com a linha do mês anterior;
   - projeção do mês: acumulado dividido pelos dias úteis passados e multiplicado pelos dias úteis do mês, sempre com o rótulo "projeção";
   - produção por dia da semana, melhor dia e melhor mês;
   - média dos 3 últimos meses fechados e distância do mês atual;
   - ajustes e cancelamentos sobre o prêmio;
   - comissão sobre o prêmio, só para quem edita Metas.
10. **Insights:** até 5 frases por regra fixa, sem IA, com o número e o período. Exemplos: "Até o dia 22, o mês está 12% acima do anterior" e "Um único dia respondeu por 30% do mês". Uma regra sem dado suficiente não gera frase.
11. Projeção e comparação exigem pelo menos 3 dias úteis no mês. Antes disso, a tela diz "cedo para projetar". Base zero não gera percentual.
12. Cálculo em centavos inteiros. O mês da tela é o da data de corte da coleta, não o do relógio.
13. **Por corretora** (ranking, concentração, em queda, sem produção e mapa por região) entra com a frente F7 (#455), que grava a produção por corretora, e com o mapa da F6 (#454). Até lá a tela não mostra bloco vazio nem promessa.

## Modelo de dados e API
Nenhuma mudança. Usa a visão geral do Bradesco e `GET /justos/renda`. Dias úteis usam os feriados que a API já expõe; sem essa informação no navegador, contam-se segunda a sexta e a tela informa isso.

## Casos de borda
- Sem publicação → mostra a posição coletada como "em conferência", como hoje.
- Primeiro mês da série → sem comparação.
- Mês anterior mais curto → compara até o último dia dele.
- Falha na coleta → mantém o último dado, com a data e o aviso.

## Dados pessoais envolvidos
Nenhum novo. Só totais.

## Critérios de aceite
- Cada endereço antigo do Bradesco abre a tela certa com os parâmetros.
- Nenhum elemento soma as duas seguradoras.
- Comercial não vê comissão nem Configurar, na tela e na resposta da API.
- Teste das contas: mesmo dia, mês mais curto, poucos dias, base zero, mês com ajuste negativo.
- Claro, escuro, 360 e 1200 px, teclado, sem rolagem lateral.

## Entregas
1. **t452:** escolha da seguradora e endereços do Bradesco.
2. **t453:** tela da Justos, depois da coleta automática (#434), por mexer nos mesmos arquivos.

## Fora do escopo
- Produção da Justos anterior a 2026, que o CRM não guarda.
- Metas próprias da Justos.
