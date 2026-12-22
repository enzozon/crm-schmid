# Renda Justos — integração em conferência

Implementação da [spec 040](../specs/040-renda-justos.md), [Issue #393](https://github.com/enzozon/crm-schmid/issues/393). Coletor e exportador pertencem ao [bot Justos](https://github.com/lucas-favero027/bot-justos-renda), sem cópia do navegador/sessão no CRM.

## Fluxo operacional após aprovação e deploy da PR

1. Aplicar a migração 0067 pelo fluxo normal de deploy, com `crm_owner`. O servidor HTTP continua `crm_app`, sem dono/superusuário. Esta implementação não executa migração na produção.
2. Concluir coleta/recuperação e snapshot financeiro completo no ambiente privado do bot. Executar a conciliação e o exportador:

```powershell
python -m justos.reconciliation --run NOME-DA-EXECUCAO
python -m justos.crm --run NOME-DA-EXECUCAO --output data/crm/justos.json
```

3. No CRM, um editor de Metas abre **Produção → Justos**, escolhe explicitamente o usuário comercial da Hevelyn e importa o JSON agregado. Não criar usuário, código comercial, permissões ou objetivo automaticamente. Vínculos continuam sob o processo existente de configuração das Metas.
4. Conferir corte, meses/ano, prêmio integral, ajustes, movimentação e comissão. Reimportar o mesmo pacote devolve o mesmo registro. Uma posição anterior/reduzida não substitui a vigente; reupload de posição já substituída não a reativa.
5. Enquanto houver pendências, o painel e as Metas mostram **Em conferência**, fora do realizado e da comissão oficiais. Nenhuma soma entre parcela financeira e prêmio integral.
6. Para futura publicação: obter documentação, homologar cobertura/valores e gerar pacote homologado por processo de revisão. O exportador atual conserva `state=conferencia`, não contém opção de forçar homologação e recusa ajustes documentais ainda não suportados por sua versão. A API só aceita publicar pacote `homologado`, cobertura `homologada`, bloqueios zerados e sem vendas/acumulados manuais Justos conflitantes.

## Contrato v1

`POST /justos/renda` recebe `{usuario_id, pacote}`. GET na mesma rota recebe titular opcional; titular comum só lê o próprio, editor consulta a equipe. `POST /justos/renda/{id}/publicar` é exclusivo do editor e verifica condições novamente no PostgreSQL.

O pacote possui `schema_version=1`, `insurer=justos`, `unit=BRL_cent`, `concept=premio_liquido_por_emissao`, intervalo, dois hashes de origem, estado/cobertura, bloqueios e listas `days`/`months`. Tipos exatos em OpenAPI (`PacoteJustos`); exemplo fictício em `backend/tests/test_justos_contract.py`. Ausência de comissão é `null`, nunca preenchida por percentual. Comissão do painel e detalhamento CSV têm campos separados. As competências financeiras são completas; o intervalo de emissão segue o corte do documento.

Os valores de prêmio são inteiros em centavos. Os dias precisam ser únicos, estar no intervalo e somar exatamente os meses, inclusive quantidade de documentos e ajustes. As competências devem cobrir todo o intervalo, sem repetição. Campos pessoais/extra são recusados. O arquivo é agregado: nenhum PDF, CPF, número de apólice, URL assinada, e-mail ou sessão do portal precisa entrar no CRM para esses indicadores.

## Versões, Metas e isolamento

`justos_renda_importacoes` mantém versões, hash semântico, titular e ator/data de importação/publicação. Uma versão de conferência e uma publicada por tenant/titular. Nova conferência não remove a última oficial. A função de eventos para Metas devolve somente data/valor publicados, isolados por tenant; não expõe comissão da assessoria na visão de equipe. Consultas de pacote completo permanecem restritas ao titular/editor.

O motor de Metas usa eventos diários publicados, com ajustes assinados, preservando objetivo, divisor, week4 e desafios existentes. O total anual do painel soma competências; não anualiza parcelas nem mensalidades. Para evitar dupla soma, a publicação e os gatilhos de lançamentos manuais bloqueiam coexistência na mesma competência Justos e usam o mesmo lock. Bradesco e suas fontes não são alterados.

## Pendências e ativação

A coleta técnica foi validada, mas não há homologação econômica completa. Permanecem 23 documentos substituídos, seis endossos e 13 contratos presentes na Produção sem vínculo no inventário atual. Quatro ausências são históricas de apólices canceladas em 2025. A comissão de mês aberto permanece provisória. Identificadores e dados reais ficam no ambiente privado do bot; não entram nesta documentação.

Agendamento, sessão/OTP do portal e configuração da máquina coletora permanecem no bot. Esta PR oferece importação do artefato, não promete um serviço agendado ou sessão autenticada permanente. Nenhum dado real foi carregado no banco nesta execução.

## Rollback

Retirar o frontend novo antes de reverter o backend; pausar importações. Downgrade 0067→0066 remove funções/gatilhos e a tabela Justos (inclusive versões importadas); fazer backup autorizado antes de downgrade em ambiente com dados. Migração não altera tabelas de dados do Bradesco e não remove objetivos/metas manuais existentes. Não executar downgrade de produção como teste.
