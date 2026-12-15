# Ezze — Portal do Corretor (perfil assessoria)

Levantado em 2026-12-01 (sem dados reais neste documento).

- Não há tela de "corretores vinculados". A lista aparece no campo "Nome corretor(a)" da tela `#/apolices` (`https://portal.ezzeseguros.com.br/PortalCorretorNovo/#/apolices`).
- A tela chama `bus.ezzeseguros.com.br/BarramentoAPI/api/Corretor/obter-corretores-assessoria` com autenticação própria do app (fetch direto do navegador falha por CORS/token; não manipulamos token).
- Resposta: `{mensagemRetorno, objetoRetorno, codigoHttp}`; `objetoRetorno` traz a lista com `NomePessoa`, `CodigoPessoa`, `Ativo` (booleano), `NumeroCpfCnpj`.
- Extração (só leitura): no console da página, interceptar XHR/fetch dessa rota, navegar `#/home` → `#/apolices` para o app refazer a chamada, e gerar `ezze_<data>.csv` com `codigo;nome;cnpj;status_no_portal;data_coleta` (`status` = `Ativo`/`Inativo`, comparação exata com `true`).
- Leitura de 2026-12-01: 177 corretoras (99 ativas, 78 inativas), todas com documento de 14 dígitos. **Arquivo ainda não salvo** (download bloqueado; sessão expirou depois) — refazer após login.
- Sessão expira rápido: o Enzo precisa logar antes de cada coleta.

## Coleta pelo CRM

Com o Portal do Corretor aberto no Chrome dedicado, rode
`crm listas ezze --tenant <nome-ou-uuid> [--dry-run]`. A coleta confere a resposta completa
do portal e a unicidade dos códigos. O CSV da coleta tem `codigo;nome;cnpj;status_no_portal`.
