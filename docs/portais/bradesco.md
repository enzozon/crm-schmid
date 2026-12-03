# Bradesco — Portal de Negócios

Levantado em 2026-12-02 (sem dados reais neste documento).

- Tela: lista de corretores vinculados, alcançada pela área "alterar vínculo" do Portal de Negócios (login do Enzo; captcha/2FA feitos por ele). **Só leitura**: nunca clicar em alterar, salvar ou confirmar.
- A lista é paginada e o componente se redesenha a cada troca de página. O script na página precisa esperar o estado "pronto" (lista renderizada e diferente da anterior) antes de ler a página seguinte.
- Há PJ (CNPJ) e algumas PF (CPF). O documento vem na mesma coluna.
- Status do portal: `VINCULADO` → `cadastrado`; outro valor → desconhecido (vai para revisão).
- Extração (só leitura): script na página percorre as páginas com pausa, deduplica e baixa `bradesco_<data>.csv` direto para o disco. Devolve ao modelo só contagens.
- CSV: `codigo;nome;cnpj;status_no_portal;data_coleta;documento` (separador `;`). Adapter: `backend/app/base_corretores/adapters/bradesco_csv.py` (lê a coluna `documento`).
- PF: o adapter nunca usa o CPF como código; o código vira `pf-` + 12 primeiros hex do sha256 do CPF.
- Coleta 2026-12-02: 277 linhas.
- Arquivo em `dados-reais/portais/bradesco_<data>.csv` (nunca commitado). Depois: `python -m app.cli base-corretores cruzar bradesco <arquivo> --tenant <id>`.
