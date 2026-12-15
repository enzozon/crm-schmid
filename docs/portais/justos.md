# Justos — portal de assessorias

Levantado em 2026-12-01 (sem dados reais neste documento).

- Tela: `https://assessorias.justos.com.br/relatorios` (login do Enzo). API por trás: `api.justos.com.br/consulting/brokerages` (não usada).
- **Exportação oficial**: botão "Baixar tabela (CSV)" (filtro "Todos os corretores"), que baixa `corretoras-schmid-<data>.csv` em lotes de 100 ("Baixando 100 de N…").
- CSV: separador `;`, UTF-8 com BOM, cabeçalho `Nome;CNPJ/CPF;Cotações;Apólices mensais;Apólices anuais;Adicionado em;Última cotação;Última venda;Estado;Email;Telefone;SUSEP;Já acessou`.
- Não há coluna de status do vínculo: estar na lista = corretora vinculada à assessoria (status `cadastrado`). `CNPJ/CPF` pode ser CPF (pessoa física).
- Coleta 2026-12-01: 174 linhas no arquivo (incluindo cabeçalho), salvo como `dados-reais/portais/justos_2026-12-01.csv`.
- Adapter deve ler o arquivo oficial diretamente (sem converter), mapear `Nome`, `CNPJ/CPF`, `SUSEP`; ignorar Email/Telefone (dados pessoais não necessários ao cruzamento).

## Coleta pelo CRM

Abra Relatórios com o filtro **Todos os corretores** e na primeira página.
`crm listas justos --tenant <nome-ou-uuid> [--dry-run]` lê nome, documento e SUSEP na tabela
e confere a quantidade com o total exibido. A coleta navega pelo botão da próxima página.
O CSV oficial não é baixado, pois inclui contato. O CSV da coleta tem apenas
`codigo;nome;cnpj;status_no_portal`, com o status vazio. CPF não vai para o CSV.
