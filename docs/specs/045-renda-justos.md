# Spec 045 — Renda Justos

- Status: implementação em branch; homologação econômica pendente.
- Issue: #393. Autor/data: Codex, 21/12/2026. Regras de publicação decididas pelo dono em 22/12/2026.

## Objetivo

Receber o artefato agregado do bot externo, mostrar o prêmio integral por emissão nas Metas e dar mês/ano, movimentação e comissão em painel próprio. O padrão Bradesco não pode transformar parcelas Justos em vendas novas.

## Regras

1. Histórico desde janeiro/2026; titular escolhido explicitamente pelo editor, sem presumir usuário nem conceder permissões. O pacote é da conta inteira da assessoria.
2. Contrato JSON v1 estrito: só agregados diários/mensais em centavos inteiros e hashes. Sem PDFs, nomes/CPFs de segurados, credenciais ou sessão. Prêmio entre zero e R$ 100 milhões por dia ou mês; ajustes, movimentação e comissão dentro do mesmo teto, com sinal. Datas só em `AAAA-MM-DD`.
3. `generated_at` (data e hora da coleta, com fuso) é obrigatório. Coleta mais antiga que qualquer posição vigente do tenant é recusada, assim como data futura e cobertura reduzida. Artefato idêntico é idempotente.
4. Endossos/substituições sem prova ficam pendentes. A conferência aparece separada nas Metas e não altera realizado/comissão oficiais.
5. Publicação exige pacote homologado, sem bloqueios, e ação explícita do editor.
6. **Uma publicação por tenant e competência**, seja qual for o titular. A mesma trava por tenant vale para importar, publicar, despublicar e lançar manual Justos. Mês já publicado para outro titular exige despublicar antes; o mesmo titular troca a versão direto.
7. **Competência fechada nunca muda.** Vale o conceito de Metas: aberta é a competência corrente e, no dia 1, também a anterior ("Em fechamento"). Publicar e despublicar só mexem nas abertas; realizado, comissão e desafios de mês fechado ficam como estavam, inclusive se o mês nunca foi publicado. O pacote continua consultável e a tela diz quais meses fechados a posição não altera. Se o último corte publicado for anterior ao fim do mês, a tela avisa que o mês fecha com ele.
8. **Manual e publicação não convivem** na mesma competência em todo o tenant, nos dois sentidos: venda ou acumulado manual Justos de qualquer comercial impede publicar, e o mês publicado recusa lançamento manual de qualquer comercial, já na prévia e com 409 ao confirmar.
9. **A comissão da assessoria só aparece para quem edita Metas.** O comercial titular recebe o resto sem ela, na API e na tela. O filtro é da API: a RLS protege por linha e deixa o titular ler a própria posição inteira, com a comissão; quem consultar a tabela direto como `crm_app` precisa aplicar o mesmo filtro.
10. Despublicar é só do editor, auditado, vale também para titular desativado e permite publicar de novo o mesmo arquivo ou passá-lo a outro titular.
11. A tela mostra a posição oficial (por competência) e a vigente em conferência.

## Dados e API

Migração 0082, reversível:

- `justos_renda_importacoes`: versões, hash, `gerado_em`, titular e payload agregado; uma vigente por titular. Leitura do titular ou editor; escrita só do editor.
- `justos_renda_competencias`: a posição oficial de cada competência, chave (tenant, competência). O app só lê; gravam as funções `justos_renda_publicar` e `justos_renda_despublicar`, que registram em `auditoria_metas`.
- Gatilho em `metas_vendas` e `metas_acumulados` para a regra 8.
- A descida recusa se houver posição importada, salvo `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`.

Rotas em [docs/api/renda-justos.md](../api/renda-justos.md).

## Aceite e validação

Contrato recusa floats, texto/bool, prêmio negativo ou acima do teto, meses/dias repetidos, datas fora do corte e totais divergentes. API/SQL comprovam cada regra acima, isolamento de dois tenants, concorrência entre publicações e com lançamento manual, limite de 2 MiB e descida com dados. Só dados fictícios.

## Limites

Ficaram para a [issue #430](https://github.com/enzozon/crm-schmid/issues/430): excluir lançamento manual Justos em mês aberto, publicar mês a mês na virada e o lembrete de último corte antes do fim do mês.

Documentos substituídos, endossos e contratos ausentes do inventário ainda dependem de documentação: não declarar a base economicamente homologada. Agendamento/OTP, cadastro de usuários e rollout de produção ficam fora. O bot permanece em repositório externo e precisa passar a enviar `generated_at`.
