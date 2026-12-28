# 062: Tela "Conferência de valores"

**Para quem:** gestor e administrativo, para saber em segundos se o que o CRM e as Metas mostram é o que está nos portais.
**Modelo aprovado em 26/12/2026.** Esta spec define o contrato entre a API e a tela. Usa as conferências que já existem (specs 046, 053, 055 e 058); não cria outra conta.

## Regras

1. Cada seguradora fica em um estado no mês:
   - `bate`: portal, CRM e segundo cálculo iguais, e Metas iguais quando o valor vai para as Metas.
   - `nao_bate`: há diferença provada em qualquer ponto do caminho.
   - `falta_conferir`: há valor, mas falta a segunda leitura ou outra prova.
   - `fora`: mês incompleto na origem ou seguradora sem dado.
2. Percentual = valor de `bate` ÷ valor de (`bate` + `nao_bate` + `falta_conferir`). `fora` não entra. Sem valor a dividir, o percentual é nulo, nunca zero.
3. Seguradora com diferença sai inteira do que bate, mesmo que a diferença seja de uma corretora.
4. Justos com portal igual ao CRM e mês não publicado nas Metas conta como `bate`, com `nao_enviado_metas`.
5. Nada é estimado. Valor desconhecido é nulo, com motivo.
6. A soma das diferenças por corretora é igual à diferença da seguradora. Se não fechar, a lista por corretora vem nula, com motivo: a tela nunca mostra uma lista que não soma.
7. Quem não pode ler o valor das Metas recebe o motivo, não o valor, como no fechamento mensal.
8. O valor da Youse é o prêmio líquido, sem o IOF, como nas outras seguradoras.

## API

`GET /producao/conferencia?mes=AAAA-MM-01` (mesmos papéis do fechamento mensal)

| Campo | Significado |
|---|---|
| `mes`, `percentual`, `conferido_em` | mês, regra 2, e a conferência mais antiga entre as que contam |
| `valor_total`, `valor_batendo` | os dois lados da regra 2 |
| `seguradoras[]` | `seguradora`, `estado`, `valor`, `portal`, `crm`, `metas`, `onde` (`crm`, `metas` ou nulo), `falta`, `motivo`, `dados_de`, `nao_enviado_metas`, `acao` (`atualizar_metas`, `ler_portal` ou nulo) |

`GET /producao/conferencia/{seguradora}?mes=`: o detalhe. `corretoras[]` só com as que têm diferença (`corretor_id`, `nome`, `portal`, `crm`, `metas`, `falta`), `corretoras_batem` e `motivo_sem_corretoras`.

`GET /producao/conferencia/{seguradora}/metas?mes=`: a prévia do botão. Antes e depois por corretora, total antes e depois, e `versao`.
- `meses[]`: todo mês que a publicação muda ou fecha, com `antes`, `depois` e `fecha`. O mês que só fecha aparece, mesmo com o valor igual.
- `reativa_automatica`: verdadeiro quando o envio religa a publicação automática da coleta.
- `versao` cobre a posição, os valores e o fechamento de cada mês, a abertura e `reativa_automatica`.
- Cada mês de `meses[]` precisa de prova: a líquida em `confere`, na conferência da posição que vai ser publicada, e `depois` igual ao `crm` da tela. `falta_conferir` não vai às Metas, por nenhum motivo.
- A prévia cobre a produção, que é o que vai às Metas. Se a mesma publicação mudar só a comissão de outro mês, ele não aparece em `meses[]`.
- Sem posição visível no mês, a conferência gravada não vale: `fora`, `sem_dado`.
- Um mês sem prova trava o envio inteiro: 409 com o mês e o que falta, na prévia e no envio, e `acao` nula. A lista usa a mesma função da prévia.

`POST /producao/conferencia/{seguradora}/metas` com `mes` e `versao`: grava.
- Só quem já pode publicar nas Metas; os outros recebem 403.
- Usa a publicação que já existe da seguradora, com a auditoria dela: quem fez e quando.
- 409 se a versão mudou depois da prévia, e nada é gravado.
- 409 se o mês está fechado. Mês fechado não tem `acao`.

`POST /producao/conferencia/{seguradora}/leitura`: pede a leitura do portal pela coleta que já existe. Sem coleta liberada, 409, e `acao` nunca é `ler_portal`. Com o portal do Bradesco em manutenção, `acao` também não é `ler_portal`.

## Fora desta etapa
Mudar mês fechado, valor publicado ou regra de cálculo. Estimativa. Segunda leitura automática de seguradora que ainda não tem.
