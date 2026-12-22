# Spec 040 — Renda Justos

- Status: implementação em branch para revisão; homologação econômica pendente.
- Issue: #393. Autor/data: Codex, 21/12/2026.

## Objetivo

Receber o artefato agregado do bot externo, mostrar prêmio integral por emissão nas Metas e disponibilizar mês/ano, movimentação e comissão em painel próprio. O padrão Bradesco não pode transformar parcelas Justos em vendas novas.

## Regras e desenho aprovado na conversa

1. Histórico desde janeiro/2026; titular escolhido explicitamente pelo editor (Hevelyn na operação, sem presumir UUID ou conceder permissões).
2. Contrato JSON v1 estrito, só agregados diários/mensais em centavos inteiros e hashes. Sem PDFs, nomes/CPFs de segurados, credenciais ou sessão.
3. Artefato idêntico é idempotente. Nova posição substitui a conferência anterior e preserva a última publicada. Recortes menores/antigos não substituem posições mais completas.
4. Endossos/substituições sem prova ficam pendentes. Conferência aparece separada nas Metas e não altera realizado/comissão oficiais. Mês financeiro aberto preserva provisoriedade.
5. Publicação exige pacote homologado sem bloqueios e ação explícita do editor. Recusar mistura com vendas/acumulados manuais Justos na mesma competência, nos dois sentidos. Bradesco inalterado.
6. Nenhuma migração, importação ou ativação em produção nesta execução; PR sem merge.

## Dados e API

Migração 0067 reversível: `justos_renda_importacoes`, append de versões, hashes, flags de conferência/publicação e payload agregado. FORCE RLS por tenant, leitor titular ou editor; escrita de conferência só editor. Publicação por função restrita e auditada com ator/data. Uma versão de conferência e uma publicada por tenant/titular.

GET/POST `/justos/renda`: consultar posição/importar pacote. POST `/justos/renda/{id}/publicar`: promover posição homologada. GET aceita titular explícito; leitor comum só o próprio, editor pode consultar a equipe. Autenticação/CSRF do CRM.

Produção → Justos: upload JSON pelo editor, escolha do titular, corte/estado, meses e soma anual; prêmio integral e ajustes discriminados de movimentos/comissão. Metas: valor conhecido em conferência e link ao painel; eventos diários publicados alimentam o motor existente sem substituir objetivos/divisor/week4.

## Aceite e validação

Contrato recusa floats, valores como texto/bool, centavos inseguros para JS, meses/dias repetidos, datas fora do corte e totais diários/mensais divergentes. API/SQL comprovam isolamento de dois tenants, titular/sem permissão, reupload sem dupla soma, troca de posição e preservação de publicado. Publicação com pendências ou conflito manual falha. Tests só fictícios; UI verifica separação emissão/financeiro e rótulo de conferência. Rodar lint, typecheck, testes, migrações sobe/desce e CI.

## Limites

23 substituídos + seis endossos e 13 contratos ausentes do inventário ainda dependem de documentação. Não declarar a base economicamente homologada. Agendamento/OTP, cadastro de usuários e rollout de produção não fazem parte desta PR. Bot permanece no repositório externo, com exportador/contrato e referência desta integração catalogados lá.
