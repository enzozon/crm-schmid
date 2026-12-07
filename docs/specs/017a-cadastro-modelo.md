# Spec 017a — Cadastro nas seguradoras: modelo de dados (F1a)

- **Status:** aprovada (detalha a spec 017, aprovada no PORTÃO 1 em 2026-12-07)
- **Issue:** #114
- **Tamanho (/maestro):** crítica (migração, RLS, papel de banco novo, dados pessoais e bancários)
- **Autor / data:** orquestrador (Claude) — 2026-12-07

## Objetivo

A migração `0017` cria as tabelas, a máquina de estados, as funções e as permissões de banco da spec 017. As fases seguintes ficam só com rotas e telas. Não há rota HTTP nem tela nesta fase.

## Regras de negócio

As regras e a numeração são as da spec 017.
- **Regra 2 (máquina de estados):** a função `cadastro_mudar_status` valida a transição e grava o histórico na mesma transação. Nenhum papel faz `UPDATE` direto na coluna `status`.
- **Regras 3 e 4 (idempotência e reenvio anônimo):** ver Modelo de dados.
- **Regra 6:** cada pedido guarda a versão da matriz de requisitos que valia no envio.
- **Regra 14:** o aceite é uma evidência própria do pedido, nunca `aceites_termo`.

## Modelo de dados

Todas as tabelas seguem o mesmo padrão:
- `tenant_id uuid NOT NULL REFERENCES inquilinos`;
- FKs compostas `(tenant_id, …)`;
- `ENABLE` e `FORCE ROW LEVEL SECURITY`;
- `REVOKE ALL … FROM crm_app`, porque o default privileges concede tudo; os grants mínimos são dados por coluna, como na 0016;
- uma política para `crm_owner` com `USING (true)`.

**Tipos:**
- `status_pedido_seguradora`: `pendente`, `documentacao_incompleta`, `em_analise`, `pronto_para_envio`, `enviado`, `envio_indeterminado`, `concluido`, `recusado`, `cancelado`.

**Tabelas:**
- **`seguradora_config`** (tenant × seguradora, uma linha): `valores_fixos jsonb`, `requisitos jsonb` (`{campos:[], documentos:[{tipo, max}]}`), `versao int`, `disparo_automatico bool DEFAULT false`, `envio_real_ativo bool DEFAULT false`.
  - Toda alteração passa por `cadastro_salvar_config(...)` (só gestor), que incrementa `versao` e grava a versão anterior em `seguradora_config_versoes` (append-only).
- **`portal_inquilino`** (uma linha): qual tenant o portal público usa. Só `crm_owner` escreve; as funções `publico_*` leem.
- **`pedidos_cadastro`:**
  - **Identificação:** `id`, `protocolo` (curto, único por tenant), `cnpj` (14 dígitos, `cnpj_valido`), `razao_social`, `susep`.
  - **Endereço em campos:** `cep`, `logradouro`, `numero`, `complemento`, `bairro`, `cidade`, `uf`.
  - **Contato:** `contato_nome`, `email`, `telefone`, `whatsapp`.
  - **Perfil da corretora:** `multicalculo text[]`, `foco text[]`, `producao_ano numeric`, `simples bool`, `aliquota_iss numeric CHECK (0.01–5)`, `inscricao_municipal`.
  - **Controle:**
    - `origem` (`portal` ou `importado`);
    - `duplicado_de uuid NULL` (regra 4);
    - `autopreenchimento_falhou bool`;
    - `requisitos_versao jsonb` (as versões por seguradora no envio);
    - `corretor_id NULL`, com FK para `corretores`;
    - `responsavel_id NULL`;
    - `token_hash bytea`, `token_expira_em` e `token_revogado_em`;
    - `criado_em`.
- **`pedido_aceites`:** `pedido_id`, `termo_versao`, `itens text[]`, `texto_sha256`, `seguradoras_ciencia text[]` e `aceito_em`.
- **`pedido_dados_bancarios`** (1:1 com o pedido): `banco_codigo`, `agencia`, `conta`, `digito`, `pix_tipo`, `pix_chave`.
  - `CHECK`: conta completa **ou** PIX completo.
  - **Leitura:** só pela função `cadastro_ler_bancarios(pedido)`, para gestor e administrativo. Cada leitura grava em `auditoria_cadastro` (padrão da spec 012).
- **`pedido_seguradoras`:** `pedido_id`, `seguradora_id` (FK para `seguradoras`), `cnpj` (copiado do pedido), `status DEFAULT 'pendente'`, `responsavel_id`, `protocolo_seguradora`, `corretor_avisado_em`, `corretor_avisado_obs`, `atualizado_em`.
  - **Índice único parcial:** `(tenant_id, cnpj, seguradora_id) WHERE status NOT IN ('concluido','recusado','cancelado')`.
- **`pedido_historico`** (append-only, escrita só por função): `par_id`, `de`, `para`, `usuario_id NULL` (`NULL` = portal ou robô), `origem` (`interno`, `portal`, `robo`, `importacao`), `observacao`, `criado_em`.
- **`pedido_documentos`:** `pedido_id`, `tipo`, `storage_chave` (aleatória), `mime`, `tamanho`, `sha256`, `situacao` (`quarentena`, `ok` ou `recusado`), `excluir_em`, `criado_em`. Nesta fase só a tabela; o upload é da F2b3.
- **`eventos_portal`:** `tipo` (`abriu_landing`, `comecou_cadastro`, `enviou_cadastro`), `utm_source`, `dia date`, `total int`, com UNIQUE `(tenant, tipo, utm, dia)`. Sem IP nem dado pessoal.
- **`auditoria_cadastro`:** escrita só por funções `SECURITY DEFINER`. Registra quem, o quê (`ler_bancarios`, `ler_documento`, `mudar_status`, `salvar_config`), o pedido ou par, e quando.

## Funções (`SECURITY DEFINER`, dono `crm_owner`, `SET search_path = pg_catalog, public, pg_temp`)

**Internas** (`crm_app`; o papel vem de `app_current_papel()`):
- `cadastro_mudar_status(par uuid, para status, obs text)`: valida a transição (regra 2) e o papel. `enviado` e `envio_indeterminado` são recusados aqui; o robô usa outra função na F4. Grava o histórico e a auditoria.
- `cadastro_registrar_aviso(par, em, obs)`: grava "corretor avisado" e o histórico.
- `cadastro_salvar_config(seguradora, valores_fixos, requisitos)`: só gestor.
- `cadastro_ler_bancarios(pedido)`: gestor e administrativo, com auditoria.

**Públicas** (só `crm_publico`; `REVOKE EXECUTE … FROM PUBLIC`):
- `publico_requisitos()`: seguradoras habilitadas e requisitos, **sem** `valores_fixos`.
- `publico_criar_pedido(dados jsonb, token_hash bytea)`:
  - O tenant vem de `portal_inquilino`.
  - Valida cada campo: CNPJ, faixas, conta ou PIX, aceite com Ciência de cada seguradora escolhida.
  - Cria o pedido, os dados bancários, o aceite e um par por seguradora sem par ativo.
  - Se já houver par ativo para o CNPJ, marca `duplicado_de` e não altera nada antigo.
  - Devolve só `protocolo`, sempre do mesmo formato. Em caso de concorrência, o índice único decide: o par perdedor é descartado e o pedido fica como duplicado.

## Papel `crm_publico`

- **Criação:**
  - É papel do cluster, criado fora das migrações, como o `crm_auth` (0005).
  - Na migração, `exige_papel('crm_publico')` falha cedo se ele não existir.
  - Login sem nenhuma membership.
  - **Atualizar junto:** `deploy/staging/provisionar.sh`, `deploy/local/comum.sh` (`GRANT CONNECT`), o CI (`ci.yml`, criação do papel) e o `wt-db`. O `wt-db` fica fora do repo: deixar a instrução no PR.
- **Permissões:**
  - Nenhum `SELECT`, `INSERT`, `UPDATE` ou `DELETE` em tabela.
  - Só `EXECUTE` nas funções `publico_*`.
  - Conferir, contra o ACL efetivo, que nenhuma função preexistente executável por `PUBLIC` vaza dados (ver 0009).
- **Produção:** o operador cria o papel antes do deploy. Deixar o comando no PR.

## Permissões RLS (D4)

| Tabela | gestor | administrativo | comercial |
|---|---|---|---|
| pedidos_cadastro, pedido_seguradoras, pedido_historico, seguradora_config | ler | ler | ler |
| pedido_aceites, pedido_documentos (metadados) | ler | ler | não |
| pedido_dados_bancarios | só pela função | só pela função | não |
| eventos_portal | ler | ler | ler |
| escrita | só pelas funções acima | só pelas funções acima | não |

## Critérios de aceite (testes em `backend/tests/test_cadastro_db.py`)

- **Migração:**
  - `alembic upgrade head` e `downgrade 0016` funcionam;
  - `upgrade` de novo funciona;
  - o `downgrade` remove tudo.
- **Isolamento por tenant:** em cada tabela, um tenant A não lê nem altera dados do tenant B.
- **Permissões de `crm_publico`:**
  - `SELECT` em qualquer uma das tabelas novas e nas antigas com dado de cliente dá erro de permissão;
  - `EXECUTE` só nas funções `publico_*`.
- **Criação de pedido:**
  - `publico_criar_pedido` para Excelsior e Bradesco gera 2 pares `pendente`, com 2 linhas de histórico de origem `portal`.
  - **Reenvio:** o mesmo CNPJ para a Excelsior gera um pedido `duplicado_de` e nenhum par novo para a Excelsior. O pedido e os dados bancários antigos ficam intactos, e o retorno tem o mesmo formato.
  - **Concorrência:** duas transações simultâneas com o mesmo CNPJ e a mesma seguradora resultam em um só par ativo.
  - Conta incompleta sem PIX, ISS fora da faixa, CNPJ inválido ou falta da Ciência de uma seguradora escolhida: erro, sem gravar nada.
- **Mudança de status:**
  - Transição inválida (ex.: `pendente` → `concluido`) dá erro.
  - `enviado` por `cadastro_mudar_status` dá erro.
  - O comercial não muda status.
- **Dados bancários:** `cadastro_ler_bancarios` pelo comercial dá erro. Pelo administrativo devolve os dados e grava a auditoria.
- **Configuração:** `cadastro_salvar_config` pelo administrativo dá erro. Pelo gestor, a versão sobe e a anterior fica em `seguradora_config_versoes`.
- **Dados de teste:** fixtures só com dados fictícios (CNPJ fictício válido, e-mails `@exemplo.com`).

## Fora do escopo

- Rotas HTTP (F1b).
- Upload e storage (F2b3).
- Funções de complemento por token (F2b2).
- Robô (F4).
- Extração de documentos por IA (F3).
- Promoção do pedido concluído para a carteira (regra 17), que entra na F1b junto com a rota.

## Desvios registrados na implementação (F1a)

- A coluna da seguradora se chama `seguradora` (texto, FK para `seguradoras.codigo`), como nas outras tabelas, e não `seguradora_id`: o catálogo não tem `id`.
- "Seguradora habilitada" = existe linha em `seguradora_config` no tenant. Desabilitar fica para a F1b (coluna nova ou remoção da linha).
- `seguradora_config_versoes` guarda quem substituiu a versão (`substituida_por`, `substituida_em`); a linha atual guarda `atualizado_por`.
- `auditoria_cadastro` tem a coluna `seguradora`, para registrar `salvar_config` (que não tem pedido nem par).
- O `crm_app` lê `pedidos_cadastro` por coluna, sem `token_hash`: `SELECT *` falha nessa tabela.
- `cadastro_mudar_status` só aceita `envio_indeterminado` → `pronto_para_envio` com observação; `envio_indeterminado` → `enviado` fica para a função do robô (F4).
- `cadastro_registrar_aviso` grava no histórico uma linha com `de = para` (status atual) e a observação do aviso.
- `conftest.py`: as tabelas novas entraram em `TABELAS_AUTH` (o `TRUNCATE` de `inquilinos` falharia sem elas).

## Decisões da revisão do PR #115 (F1a)

- **Itens do aceite (regra 14):** `aceite.itens` tem exatamente os códigos `termo` (termo atual do Forms), `ia_anthropic` (tratamento por IA), `envio_seguradoras` (envio dos dados às seguradoras escolhidas) e `exclusao_12_meses` (exclusão dos documentos em 12 meses). `aceite.seguradoras_ciencia` é exatamente o conjunto das seguradoras escolhidas. Item ou seguradora nulo, desconhecido ou faltando: erro.
- **Tipos e formatos** (`publico_criar_pedido`): o tipo JSON de cada campo é conferido com `jsonb_typeof` antes de converter. Texto é string; listas só têm strings; ISS e produção são números JSON (sempre finitos), produção ≥ 0; `simples` é booleano.
  - E-mail: `algo@dominio.tld`. Telefone e WhatsApp: só dígitos, espaço, `()`, `-` e `+` inicial, com 10 a 13 dígitos.
  - CEP opcional com oito dígitos e apenas pontos e hífens como separadores.
  - PIX: `cpf` 11 dígitos, `cnpj` 14, `email` como o e-mail, `telefone` como o telefone, `aleatoria` UUID. Chave sem tipo: erro.
- **Erros sem dados:** toda falha da função sai como `P0001`, `MESSAGE 'pedido_invalido'` e `DETAIL` só com o nome do campo (ex.: `email`, `pix_chave`, `aceite.itens`). Deadlock e serialização (classe `40`) saem com o SQLSTATE original e `MESSAGE 'pedido_repetir'`, para o cliente repetir.
- **Concorrência (regras 3 e 4):** `publico_criar_pedido` adquire uma trava transacional por inquilino e CNPJ com `pg_advisory_xact_lock(hashtextextended(format('cadastro:%s:%s', tenant, cnpj), 0))` antes de ler os pares ativos. `cadastro_mudar_status` adquire a mesma trava antes de travar a linha do par com `FOR UPDATE`. Um reenvio aponta `duplicado_de` para o pedido com o par ativo mais antigo, mesmo entre conjuntos disjuntos de seguradoras, e cria pares apenas para as seguradoras que ainda não têm par ativo. Se o último par ativo for finalizado antes da leitura, o reenvio cria seu próprio pedido sem `duplicado_de`. O índice único parcial continua como garantia por seguradora.
- **Inventário do `crm_publico`** (fim do upgrade): falha se o papel tiver `SUPERUSER`, `BYPASSRLS`, `CREATEROLE`, `CREATEDB`, `REPLICATION` ou membership. Confere privilégios em tabelas, colunas (inclusive `REFERENCES`), sequências e funções, além de `CREATE` em esquemas de usuário (fora de `pg_catalog`, `information_schema` e `pg_*`). As assinaturas permitidas são `public.publico_requisitos()` e `public.publico_criar_pedido(jsonb, bytea)`, além das funções de extensão (`pg_depend` tipo `e`, ex. pgvector).
