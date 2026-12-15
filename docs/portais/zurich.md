# Zurich — Espaço Parceiros

Levantado em 2026-12-02 (sem dados reais neste documento).

- Tela: lista de corretores da assessoria no Espaço Parceiros (login do Enzo; captcha/2FA feitos por ele). Só leitura.
- A lista traz só código e nome: sem CNPJ e sem status. Estar na lista = `cadastrado`. Nomes podem vir abreviados (ex.: "ADM").
- Extração (só leitura): script na página lê a lista e baixa `zurich_<data>.csv` direto para o disco. Devolve ao modelo só contagens.
- CSV: `codigo;nome;cnpj;status_no_portal;data_coleta`, com `cnpj` e `status_no_portal` vazios. Adapter: `backend/app/base_corretores/adapters/zurich_csv.py` (sem status).
- CNPJ resolvido por nome (spec 011, Q29: base + busca pública de nomes na SUSEP).
- "Dados cadastrais" mostra o CNPJ de um corretor (o campo rotulado "CPF" guarda o CNPJ), mas só trocando o contexto para cada corretor. **Não usado** na coleta em massa.
- Coleta 2026-12-02: 198 linhas.
- Arquivo em `dados-reais/portais/zurich_<data>.csv` (nunca commitado). Depois: `python -m app.cli base-corretores cruzar zurich <arquivo> --tenant <id>` (resolvedor de nomes ligado por padrão; `--sem-resolver` desliga).

## Coleta pelo CRM

Com a lista da assessoria aberta na primeira página do Chrome dedicado, rode
`crm listas zurich --tenant <nome-ou-uuid> [--dry-run]`. A coleta usa 50 itens por página e
confere o paginador, o tamanho das páginas intermediárias e a unicidade dos códigos.
O CSV da coleta tem `codigo;nome;cnpj;status_no_portal`. A última página pode ter de 1 a 50
registros, conforme a paginação do portal.
