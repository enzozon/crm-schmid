# LGPD — retenção e registros

Fonte das regras: specs 006, 007, 010 e 012. Só política; nada de dado real aqui.

## Logs da aplicação (spec 012)
- **Retenção: 30 dias** (decisão do Enzo, 2026-12-02). Rotação e armazenamento físico vão com o
  deploy; nada de envio a serviço externo sem nova decisão.
- Formato: uma linha JSON por evento (`ts`, `nivel`, `logger`, `msg`, `request_id`; o acesso
  traz `metodo`, `rota` template, `status`, `duracao_ms`). Sem IP do cliente, sem query string,
  sem caminho bruto.
- Mascarados antes de sair: CPF, CNPJ, e-mail, telefone; omitidos: senhas, tokens, cookies,
  `Authorization`, segredos e nomes de segurado/cliente (por chave). Exceções saem só com
  classe, SQLSTATE e frames (sem mensagem, SQL, DETAIL ou variáveis).
- Vale para API, CLI (`python -m app.cli …`) e migrações (`alembic`).

## Logs do PostgreSQL (servidor)
Configuração recomendada no deploy, para o banco não registrar valores fora da aplicação:
`log_statement = 'none'`, `log_min_error_statement = panic`, `log_error_verbosity = terse`,
`log_min_duration_statement = -1`. Mesma retenção de 30 dias.

## Auditorias (tabelas `auditoria_*`)
| Tabela | O que guarda | Retenção |
|---|---|---|
| `auditoria_auth` | evento de autenticação, e-mail mascarado, IP truncado (/24 ou /48) | 5 anos |
| `auditoria_dados_bancarios` | leitura/gravação/anonimização de dados bancários do corretor | 5 anos |
| `auditoria_producao` | publicação, vínculo, leitura de parcelas, anonimização | 5 anos |
| `auditoria_portal` | rota, seguradora cadastrada e referência acessadas pelo corretor | 5 anos |
| `auditoria_revisao` | decisão, lote, desfazer e expiração de item da fila de revisão (tipo, decisão sem CPF, corretor, usuário), sem payload | 5 anos |

- Escrita só pelas funções `SECURITY DEFINER` do `crm_owner`; `crm_app`, `crm_auth` e `PUBLIC`
  não têm privilégio nas tabelas (migração 0009, com inventário da ACL; `auditoria_revisao`
  entra na 0010 e é escrita pelo gatilho `fila_revisao_auditar`).
- Expurgo: `uv run python -m app.cli expurgar-auditoria` (operador, `crm_owner`), a agendar no
  deploy (ex.: diário). Apaga o que tem mais de 5 anos nas cinco tabelas. *Decisão do
  orquestrador (o expurgo saiu do login e da requisição do corretor), confirmar com o Enzo.*

## Outras retenções já definidas
- Carteira (spec 006): `anonimizar-corretores` — 5 anos após o fim da parceria; 2 anos se perdido.
- Produção (spec 007): `anonimizar-producao` — segurado do prêmio aceito, 5 anos;
  `limpar-previas-producao` — prévias expiradas.
- Fila de revisão da base de corretores (spec 011b): `expurgar-fila-revisao` (operador,
  `crm_owner`) — estado do desfazer apagado 90 dias após a decisão; payload do item resolvido
  trocado por `{"expurgado": id}` após 2 anos; item aberto sem corretor com dado pessoal
  (`sem_cnpj`, `cnpj_invalido`, `contato_sem_corretor`, `duplicado`) expira em 1 ano. Itens
  ligados a corretor seguem a anonimização do corretor (inclusive pelo alias e pelos
  candidatos). Imprime só a contagem.
  Item `novo_no_portal` expirado volta na leitura seguinte se o corretor continua no portal.
- Acesso à fila (spec 011b, P2 — decisão do controlador, 02/12/2026): todos os papéis internos
  (gestor, comercial, administrativo) leem a fila com os dados sem máscara, porque todos
  trabalham a fila; decidir e desfazer só o gestor; portal/corretor externo sem acesso; logs
  continuam mascarados.

## Autenticação em dois fatores

O backend cifra os segredos TOTP ativos e pendentes. Configure o identificador da chave ativa
em `TOTP_ENCRYPTION_KEY_ID` e o chaveiro em `TOTP_ENCRYPTION_KEYS` no cofre do deploy.
Mantenha chaves anteriores durante a recifragem e o prazo de retenção dos backups.
Os códigos de recuperação são armazenados como hashes e removidos após o uso.
A auditoria do reset registra os identificadores internos do gestor e da conta afetada.

Agende `uv run python -m app.cli expurgar-2fa` a cada hora com `crm_owner` no deploy para
remover desafios expirados e tentativas antigas mesmo sem tráfego de login.
