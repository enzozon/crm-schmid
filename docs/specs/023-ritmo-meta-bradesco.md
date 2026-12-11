# Spec 023 — Ritmo da meta do mês na Produção Bradesco

- **Status:** implementada
- **Issue:** #259
- **Tamanho (/maestro):** média
- **Autor / data:** orquestrador (decisões do Enzo) — 2026-12-11

## Objetivo
Mostrar no dashboard da Produção se o grupo está à frente ou atrás da meta do mês e quanto falta por dia útil e por semana, para gestor, administrativo e comercial.

## Regras de negócio
1. Fonte: `producao_grupo` com período `mes` (produtos total, auto, residencial, demais_re) da importação da referência ("Dados até"). Só o mês, mesmo com a tela no período `ano`.
2. Data de corte = referência da tela ("Dados até"), nunca hoje.
3. Dias úteis = seg–sex sem os feriados de `app.base_corretores.dias_uteis.feriados` (nacionais + ES + Vitória). O `dias_uteis()` de `indicadores.py` (regra da #93, só nacionais) não muda.
4. Por linha: realizado, objetivo, % atingido; esperado = objetivo × dias úteis do 1º até a ref (inclusive) ÷ dias úteis do mês; diferença = realizado − esperado, em R$ e em % do esperado; selo "à frente" (diferença ≥ 0) ou "atrás".
5. Falta por dia útil = max(objetivo − realizado, 0) ÷ dias úteis depois da ref até o fim do mês. Falta por semana: o saldo repartido pelas semanas (seg–sex) restantes na proporção dos seus dias úteis; a semana atual conta só os dias depois da ref.
6. Realizado ≥ objetivo → selo "meta atingida", sem falta. Sem dias úteis restantes → sem falta por dia nem semanas (sem divisão por zero).
7. Objetivo ausente ou ≤ 0 → a linha não aparece; sem a linha Total, o ritmo não aparece.
8. Itens só como informação (não entram).

## Modelo de dados
Nenhuma tabela nem migração nova.

## Contrato da API
| Método | Rota | Permissão | Response | Erros |
|---|---|---|---|---|
| GET | `/producao/visao-geral` | gestor, administrativo, comercial | campo novo opcional `ritmo_meta` | os atuais |

## Telas
- Visão geral da Produção: card "Ritmo da meta" perto dos KPIs: Total grande com selo, Auto/Residencial/Demais RE menores, "Dados até dd/mm — X de Y dias úteis" e semanas restantes com data e valor. Some sem dados.

## Casos de borda
- Ref no último dia útil → sem restantes, sem falta por dia. Ref em fim de semana/feriado → conta só os úteis até ela.
- Escopo carteira vê o ritmo do grupo (a meta é do grupo, não da carteira).

## Permissões
- Mesmas da visão geral (`_interno`); sem RLS nova (leitura de `producao_grupo` já protegida).

## Dados pessoais envolvidos
- Nenhum (totais do grupo).

## Fonte de dados
- Mapa de Produção/BI já importados. Testes só com dados fictícios.

## Critérios de aceite
- **Dado** objetivo e realizado do mês **quando** abre a visão geral **então** vê esperado, diferença, selo, falta por dia e por semana.
- **Dado** meta batida **quando** abre **então** vê "meta atingida" sem falta.

## Fora do escopo
- Previsão/projeção de fechamento, alertas, período ano.
