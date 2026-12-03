# Mapfre — Negócios / Portal do Corretor

Levantado em 2026-12-02 (sem dados reais neste documento).

- Fonte em massa: exportação CSV "Valores distribuídos" (login do Enzo; só leitura). Baixada pelo botão oficial, sem script.
- CSV: separador `;`, UTF-8 com BOM e caractere de largura zero no início da linha. Cabeçalho `Hierarquia;Saldo Creditado;Saldo Utilizado;Saldo Disponível`. `Hierarquia` = `<código> - <nome>`, com o nome cortado em 30 caracteres.
- Adapter: `backend/app/base_corretores/adapters/mapfre_csv.py` (remove o caractere invisível, separa código e nome, marca truncamento em 30). Os saldos são ignorados.
- Não há CNPJ nem status: o CNPJ é resolvido por nome (spec 011, Q29, truncamento 30).
- Por corretor, `gestao-corretora` → "Dados da corretora" mostra CPF/CNPJ e SUSEP, e a API interna usa a raiz do CNPJ (8 dígitos) como código. Mas trocar de corretor exige o fluxo de seleção do próprio portal; automatizar pelo token de autenticação da página foi bloqueado por política. **Não usado.**
- Historicamente fonte parcial (Q19). Hoje, ausência de um nome não resolvido vai para revisão.
- Coleta 2026-12-02: 301 linhas.
- Arquivo em `dados-reais/mapfre/` (nunca commitado). Depois: `python -m app.cli base-corretores cruzar mapfre <arquivo> --tenant <id>` (`--sem-resolver` desliga o resolvedor de nomes).
