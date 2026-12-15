# Suhai — portal de cotação (Cadastro de Corretores)

Levantado em 2026-12-01 (sem dados reais neste documento).

- Tela: `https://suhaiseguradoracotacao.com.br/home/cadastro-produto/list-corretor/all/` (AngularJS; login do Enzo).
- Lista em cartões (Código, nome, CNPJ). Filtro padrão `Tipo de Pessoa = Jurídica`. "Total de Registros" no topo.
- API usada pela própria tela: `POST api/corretor/getAll` com corpo `{"RowsPage":10,"PageNumber":n,"cd_TipoPessoa":"J"}`. A API devolve 30 itens mesmo pedindo 10 e o paginador da tela se sobrepõe — **não usar a paginação da tela**.
- Extração (só leitura): `$http` do próprio AngularJS (interceptores/autenticação da aplicação; nenhum token manipulado), `RowsPage:100`, páginas até não haver novos ids, para `cd_TipoPessoa` `J` e `F`. Campos copiados: `id_Corretor` (codigo), `ds_NomeRazaoSocial`, `cd_Cnpj`/`cd_Cpf`, status (descrição via domínio `statusCorretorGetAll` presente no escopo), `cd_Susep`, `ds_TipoCorretor`.
- O registro completo do portal traz dados bancários, contatos e um segredo de cliente (`ds_ClientSecret`) — **nunca copiar**.
- Coleta 2026-12-01: J = 124 (= total do servidor), F = 0; todos com status `Ativo`.
- Mapeamento proposto: `Ativo` → `cadastrado`; demais → desconhecido (revisão).
- Pendência: confirmar se a lista inclui corretores inativos (o filtro de Status vazio parece trazer só ativos).

## Coleta pelo CRM

Com a lista de corretores aberta no Chrome dedicado, rode
`crm listas suhai --tenant <nome-ou-uuid> [--dry-run]`. A coleta compara a quantidade obtida
com o total exibido na tela, que no filtro padrão conta só pessoa jurídica. Só os campos `codigo;nome;cnpj;status_no_portal` saem da
página e vão para o CSV. CPF não vai para o CSV.
