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

## Cadastro de corretoras

O preparo abre `/corretoras/cadastro` numa aba da sessão da vistoria. O CNPJ consulta a disponibilidade. O robô preenche os campos, marca e confere as caixas de aceite do site (`term` e `policy`), lê os valores de volta (registrando os aceites na prévia) e guarda as imagens da prévia. A guarda de rede só deixa sair consultas GraphQL e a renovação da sessão sem outros dados; mutações, uploads e qualquer outro POST ou PUT são bloqueados nessa etapa. Qualquer outro termo desconhecido exige revisão manual com o motivo `termo_na_tela`. A equipe cuida do login e de desafios de captcha. Envio real segue bloqueado.

O botão PRÓXIMO cria o cadastro. O envio real aguarda homologação. Na página simulada, a finalização cria o cadastro uma vez e anexa cartão CNPJ, certificado SUSEP e contrato social. Em caso de falha parcial, o robô guarda o identificador da corretora e os arquivos confirmados. Uma nova tentativa de anexar usa o mesmo cadastro. Em um resultado incerto, o robô consulta o CNPJ, percorre todas as páginas da lista e nunca reenvia. Se a corretora não aparecer, a equipe confere no portal e reconcilia.
