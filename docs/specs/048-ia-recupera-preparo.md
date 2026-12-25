# Spec 048 — IA que aponta o campo ou o botão quando o preparo para

- **Status:** aprovada. Desenho novo decidido pelo Enzo em 24/12/2026: a IA só aponta, uma pessoa clica
- **Issue:** #451
- **Tamanho (/maestro):** crítica (API de IA, robôs de produção, migração)
- **Autor / data:** maestro — 2026-12-24
- **Substitui:** a versão de 22/12/2026 desta spec, em que a IA escolhia o elemento e o robô o usava. Vale junto com a spec 022.

## Por que mudou
A versão anterior dependia de um filtro que reconhecesse todo botão perigoso. Três revisões seguidas acharam variações novas que passavam. Agora a garantia é de estrutura: não existe código que use a indicação para agir na página.

## Objetivo
Quando o preparo parar porque a página mudou, o aviso de erro diz qual campo ou botão é o provável, em português. Uma pessoa confere no portal e clica.

## Regras de negócio
1. A IA **nunca clica, preenche, marca, navega nem envia**. O robô para como hoje, e a indicação não muda o que ele faz, nem nesta execução nem em outra.
2. **Garantia de estrutura:** o módulo que chama a IA não importa Playwright e não recebe página, frame, elemento nem função. Recebe texto e devolve só dados. Nenhum robô lê a indicação de volta. Um teste confere isso no código.
3. **O que ela recebe:** o passo, o código do erro, o que o robô procurava e o retrato saneado da página, só com o vocabulário conhecido (#526). Nunca CPF, nome, documento, valor preenchido, senha ou print. O texto da página é dado, nunca instrução.
4. **O que ela devolve:** o diagnóstico da spec 022 e o número de um elemento do retrato, ou nenhum, com a confiança. O nome e o tipo mostrados saem do retrato, pelo número; texto livre da IA não vira nome de botão.
5. A indicação só aparece com confiança de pelo menos 0,7 e número que existe no retrato. Sem isso, o aviso é o de hoje.
6. **O texto não manda clicar.** Diz "Provável: botão «Continuar»" e "Confira no portal antes de clicar". Se o elemento parecer de envio (enviar, finalizar, confirmar, concluir, transmitir, salvar, gravar, ou "próximo" num botão `type="submit"`, que na Youse cria a corretora), acrescenta "pode enviar a proposta". Esse alerta é só ajuda: a segurança não depende dele.
7. Não há chamada em captcha, código, senha, login, dado faltando nem recusa da seguradora.
8. **Uma chamada por execução**, a mesma do diagnóstico. Sem o raciocínio do modelo, que gastaria o limite de saída e cortaria a resposta.
9. **Gasto:** US$ 20 por mês, reservados antes da chamada e acertados pelo uso real. Aviso no Telegram em 80%, uma vez por mês. No limite, sem chave ou com erro, o aviso é o de hoje. A leitura de documentos mantém o teto próprio.

## Modelo de dados
| Tabela | Campo | Tipo | Observação |
|---|---|---|---|
| orcamento_ia | uso | text, padrão `extracao` | entra na chave única com tenant e mês |
| robo_execucoes | diagnostico (existente) | jsonb | ganha `elemento_provavel`: nome, tipo e alerta de envio, ou nulo |

Migração 0098, reversível, com RLS como hoje.

## Telas
No aviso de erro da execução (pedido e tela de robôs), junto da análise automática. Quem vê o diagnóstico vê a indicação.

## Casos de borda
- IA fora do ar, lenta (30 s) ou com resposta inválida → aviso de hoje.
- Número fora do retrato, ou elemento sem nome no vocabulário → sem indicação.
- Página com instrução escrita para a IA → no pior caso, uma sugestão errada que uma pessoa confere.
- Execução antiga, sem o campo → a tela não muda.

## Onde vale
- Preparo da Excelsior, da Suhai, do Bradesco e da Youse, quando o motivo é campo ou botão não encontrado (`seletor`, `formulario_mudou`, `campo_nao_apareceu`, `botao_inesperado`). Nos outros motivos técnicos a Excelsior mantém o diagnóstico da spec 022, sem indicação.
- Zurich e MAPFRE ficam de fora: o preparo delas monta os dados e não abre página do portal, então não há retrato.

## Critérios de aceite
- **Dado** um campo renomeado na página falsa **então** o robô para, e o aviso mostra o campo provável.
- **Dado** que a IA aponta o botão de envio **então** nada é clicado, o servidor falso recebe zero gravação e o aviso traz o alerta.
- **Dado** o módulo da IA **quando** alguém importar Playwright nele, ou passar página ou elemento, **então** um teste falha.
- **Dado** uma página cheia de dados fictícios **então** nenhum deles aparece na requisição para a IA.
- **Dado** sem chave, ou sem saldo, **então** o robô e o aviso ficam como hoje.
- **Dado** 80% do gasto **então** sai um único aviso no mês.

## Fora do escopo
- Qualquer ação da IA na página.
- IA no envio, no login e na coleta.
