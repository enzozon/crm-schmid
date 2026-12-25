# Spec 045 — Renda Justos

- Status: implementação em branch; homologação econômica pendente.
- Issues: #393 e #430 (exclusão de manual e publicação mês a mês). Autor/data: Codex, 21/12/2026. Regras de publicação decididas pelo dono em 22/12/2026.

## Objetivo

Receber o artefato agregado do bot externo, mostrar o prêmio integral por emissão nas Metas e dar mês/ano, movimentação e comissão em painel próprio. O padrão Bradesco não pode transformar parcelas Justos em vendas novas.

## Regras

1. Histórico desde janeiro/2026; titular escolhido explicitamente pelo editor, sem presumir usuário nem conceder permissões. O pacote é da conta inteira da assessoria.
2. Contrato JSON v1 estrito: só agregados diários/mensais em centavos inteiros e hashes. Sem PDFs, nomes/CPFs de segurados, credenciais ou sessão. Prêmio entre zero e R$ 100 milhões por dia ou mês; ajustes, movimentação e comissão dentro do mesmo teto, com sinal. Datas só em `AAAA-MM-DD`.
3. `generated_at` (data e hora da coleta, com fuso) é obrigatório. Coleta mais antiga que qualquer posição vigente do tenant é recusada, assim como data futura e cobertura reduzida. Artefato idêntico é idempotente.
4. Endossos/substituições sem prova ficam pendentes. A conferência aparece separada nas Metas e não altera realizado/comissão oficiais.
5. Publicação exige pacote homologado, sem bloqueios, e ação explícita do editor.
6. **Uma publicação por tenant e competência**, seja qual for o titular. A mesma trava por tenant vale para importar, publicar, despublicar e lançar manual Justos. Mês já publicado para outro titular fica de fora até ser despublicado; o mesmo titular troca a versão direto.
7. **Competência fechada nunca muda.** A competência corrente é sempre aberta. A anterior aceita atualização até a **primeira posição conferida, lida no primeiro dia útil do mês seguinte ou depois** e publicada nas Metas (pela automática ou pelo editor), e só então fecha (#488; dezembro/2026: 04/01/2027). Ela leva só as emissões com data do próprio mês; cancelamento com dia do mês novo desconta no mês novo. Dia útil é segunda a sexta fora dos feriados nacionais, com Carnaval e Corpus Christi como feriado. Sem coleta conferida o mês segue aberto, com o motivo na tela. Também não fecha o mês com venda mensal a conferir por causa de mês antigo ilegível (spec 046, regra 15, #556). A coleta automática também não fecha enquanto algum mês a fechar não tiver publicação (a de valor zero conta) nem lançamento manual. Havendo apólice guardada (spec 052), só fecha o mês cuja posição saiu delas: não fecham a coleta sem o segredo, o arquivo importado e o mês que outro titular deixou publicado por leitura sem conferência (despublicar e publicar a última resolve). Sem nenhuma apólice guardada, qualquer posição homologada fecha. Regra só da Justos: as outras seguradoras seguem fechando ao fim do dia 1. Publicar e despublicar só mexem nas abertas; realizado, comissão e desafios de mês fechado ficam como estavam, inclusive se o mês nunca foi publicado. O pacote continua consultável e a tela diz quais meses fechados a posição não altera. Se o último corte publicado for anterior ao fim do mês, a tela avisa e diz quando o mês fecha.
8. **Manual e publicação não convivem** na mesma competência em todo o tenant, nos dois sentidos: venda ou acumulado manual Justos de qualquer comercial impede publicar aquele mês, e o mês publicado recusa lançamento manual de qualquer comercial, já na prévia e com 409 ao confirmar.
9. **A comissão da assessoria só aparece para quem edita Metas.** O comercial titular recebe o resto sem ela, na API e na tela. O filtro é da API: a RLS protege por linha e deixa o titular ler a própria posição inteira, com a comissão; quem consultar a tabela direto como `crm_app` precisa aplicar o mesmo filtro.
10. Despublicar é só do editor, auditado, vale também para titular desativado e permite publicar de novo o mesmo arquivo ou passá-lo a outro titular.
11. A tela mostra a posição oficial (por competência) e a vigente: em conferência, publicada em parte (com os meses publicados e os que faltam) ou publicada.
12. **Publicar é mês a mês.** Publicar grava os meses abertos sem conflito e pula os que têm lançamento manual ou estão publicados para outro titular. A resposta, a tela e a auditoria dizem quais ficaram de fora e por quê. Se nenhum mês servir, 409 citando cada mês e o motivo. A auditoria lista só os meses gravados naquela publicação. Publicar de novo depois de resolver o conflito completa os que faltavam.
13. **O editor de Metas exclui lançamento manual Justos** (venda ou acumulado) de qualquer comercial do tenant, inclusive desativado, só em competência aberta. A tela lista os lançamentos dos meses abertos e pede confirmação com data, tipo, titular e valor. Se data ou valor mudaram desde a leitura, 409 e nada é apagado. Excluir um acumulado faz o total do mês voltar ao corte anterior, se houver. O registro antigo inteiro vai para `auditoria_metas`. As outras seguradoras não têm exclusão, e o `crm_app` continua sem DELETE nas tabelas.

14. **Cancelamento** (posição do portal, [spec 052](052-justos-cancelamentos.md)): `premium_cents` é a emitida original e `adjustment_cents` o desconto, no mês em que o cancelamento aparece.

## Dados e API

Migração 0082, reversível:

- `justos_renda_importacoes`: versões, hash, `gerado_em`, titular e payload agregado; uma vigente por titular. Leitura do titular ou editor; escrita só do editor.
- `justos_renda_competencias`: a posição oficial de cada competência, chave (tenant, competência). O app só lê; gravam as funções `justos_renda_publicar` e `justos_renda_despublicar`, que registram em `auditoria_metas`.
- Gatilho em `metas_vendas` e `metas_acumulados` para a regra 8.
- A descida recusa se houver posição importada, salvo `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`.

Migração 0083, reversível:

- `justos_manual_excluir(tipo, id, data, valor)`: regra 13. Travas na ordem do lançamento manual: venda, competência (as duas pela API) e a do tenant, dentro da função.
- `justos_renda_publicar` passa a devolver os meses pulados com o motivo (regra 12). A descida restaura a função da 0082.

Migração 0091, reversível:

- `justos_fechamentos`: a primeira competência aberta de cada tenant (regra 7). O app só lê. A subida guarda a abertura da regra antiga: mês já fechado não reabre.
- `justos_fechar`: avança a abertura, dentro da publicação, e registra `justos_fechada` em `auditoria_metas`.

### Quem decide que o mês fechou

| Onde | O que faz |
|---|---|
| `justos_fechar` (0091), chamada por `justos_renda_publicar_meses` | único lugar que fecha |
| `justos_abertura` (0091) | única leitura da abertura; sem posição no tenant, vale o calendário |
| `justos_renda_publicar_meses`, `justos_renda_despublicar`, `justos_manual_excluir` | recusam mexer antes da abertura |
| `justos/rotas.py` (`_abertura`) | pendentes, fechadas, lançamentos manuais e conferência nas Metas |
| `justos/coleta.py` e `justos/corretoras.py` | desconto sem os originais, detalhe por corretora e aviso de falha |
| `justos/configuracao.py` | `fechamento_pendente`: meses que seguem abertos e o motivo |
| `metas/motor.py` (`janela_venda`), `metas/importar.py`, `metas/coleta.py`, `metas/relatorio.py` | regra das outras seguradoras e do lançamento manual; **não mudou** |

No relatório de Metas o estado da competência continua o geral: dezembro aparece "Fechado" a partir do dia 2, embora o valor da Justos ainda possa subir até o primeiro dia útil.

Rotas em [docs/api/renda-justos.md](../api/renda-justos.md).

## Aceite e validação

Contrato recusa floats, texto/bool, prêmio negativo ou acima do teto, meses/dias repetidos, datas fora do corte e totais divergentes. API/SQL comprovam cada regra acima, isolamento de dois tenants, concorrência entre publicar, excluir e lançar manual, limite de 2 MiB e descida com dados. Só dados fictícios.

## Limites

Ficou para a [issue #430](https://github.com/enzozon/crm-schmid/issues/430) decidir o lembrete de último corte antes do fim do mês.

Documentos substituídos, endossos e contratos ausentes do inventário ainda dependem de documentação: não declarar a base economicamente homologada. Agendamento/OTP, cadastro de usuários e rollout de produção ficam fora. O bot permanece em repositório externo e precisa passar a enviar `generated_at`.
