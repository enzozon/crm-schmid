# Youse — portal de parcerias

Levantado em 2026-12-01 (sem dados reais neste documento).

- Tela: `https://parcerias.youse.com.br/corretoras?page=1` (login do Enzo; SPA).
- Dados vêm de GraphQL autenticado (`partner-gw-api.youse.com.br/v1/portal/graphql`) com token; **não usado** (não manipulamos token). A extração lê a tabela renderizada.
- Tabela: colunas `Corretora`, `SUSEP`, `CNPJ` (formatado `99.999.999/9999-99`), `Responsável`, `STATUS`, `AÇÕES`; 10 linhas por página + 1 linha auxiliar sem dados; ~163 itens em 17 páginas.
- Paginação: links numerados `01..17` (o parâmetro `?page=` da URL é ignorado pelo SPA; é preciso clicar). Sem botão de exportação.
- Status observados: `Ativo`, `Aguardando de acordo`.
- Mapeamento proposto: `Ativo` → `cadastrado`; `Aguardando de acordo` → `em_processo`; outro → desconhecido (vai para revisão).
- Extração (só leitura): script na página clica página a página (espera a tabela mudar, pausa 1,2 s), deduplica por CNPJ e baixa `youse_<data>.csv` com `codigo;nome;cnpj;status_no_portal;data_coleta;susep;responsavel` (`codigo` = SUSEP). Devolve ao modelo só contagens.
- Coleta 2026-12-01: 17 páginas, 163 registros, 0 falhas.
