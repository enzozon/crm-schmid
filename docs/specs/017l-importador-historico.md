# Spec 017l — Importador do histórico (Forms + planilha de acompanhamento) (F6)

- **Status:** rascunho (detalha a fase F6 e as regras 3, 4 e 14 da spec 017, aprovada no PORTÃO 1 em 2026-12-07)
- **Issue:** #109 (fase F6 — issue própria a abrir)
- **Tamanho (/maestro):** crítica (carga de base histórica real, LGPD, dedupe, procedência, bloqueio de robô)
- **Autor / data:** agy — 2026-12-08
- **Depende de:** F1a (`017a`), F1b (`017b`), F1c (`017d`), F2b2 (link "completar cadastro" e registro de aceite), F4a/F4b (trava de aceite no robô)

## Objetivo

Fornecer um importador idempotente em linha de comando para migrar o histórico legado de pedidos de cadastro (exportação do Google Forms e planilha de acompanhamento) para as tabelas da spec 017, preservando a procedência de cada registro, aplicando a política de dedupe da regra 4 e garantindo que nenhum par importado possa ser disparado pelo robô (nem enviado à IA) antes de um novo aceite expresso pelo link "completar cadastro". O desenvolvimento e os testes usam apenas fixtures fictícias; a execução sobre os arquivos reais é feita exclusivamente pelo usuário.

## Regras de negócio

1. **Sem aceite — bloqueado para o robô e para a IA (regra 14 da spec 017):**
   - O importador **nunca** cria registros em `pedido_aceites` (o histórico legado não contém os novos itens de aceite da regra 14 nem a ciência individual por seguradora exigida para `#termos`).
   - Todo pedido criado pelo importador recebe `pedidos_cadastro.origem = 'importado'` (valor já previsto na `0017`).
   - Todo par cujo pedido não possua linha em `pedido_aceites` com a seguradora em `seguradoras_ciencia` fica **bloqueado para o robô** (nem `preparar` da F4a nem `finalizar` da F4b podem ser iniciados) e bloqueado para envio à API de IA (fase F3).
   - **Desbloqueio:** a equipe interna gera o link "completar cadastro" para o pedido (fase F2b2, regra 5) e envia ao corretor por fora (decisão D8). Quando o corretor concluir o complemento marcando o termo vigente e a ciência das seguradoras escolhidas, o pedido ganha registro válido em `pedido_aceites` e os pares cobertos passam a ficar elegíveis ao fluxo normal.

2. **Política de dedupe da regra 4 e idempotência da regra 3:**
   - **CNPJ canônico:** apenas dígitos, com preenchimento à esquerda para 14 dígitos quando vier de planilha numérica (`zfill(14)`), validado por `cnpj_valido`. Linhas sem CNPJ ou com CNPJ inválido **não entram** em `pedidos_cadastro`; são registradas no relatório de rejeitados do lote com número da linha e motivo (sem interromper o restante da carga).
   - **Nunca alterar pedido existente (regra 4):** se já existir no banco qualquer pedido com par ativo (`status NOT IN ('concluido', 'recusado', 'cancelado')`) para o mesmo `(tenant, cnpj)` — vindo do portal ou de uma carga anterior —, o importador **não modifica** nenhum campo, documento, aceite nem dado bancário do pedido antigo.
   - **Criação de duplicado e pares faltantes (regra 4):** quando já houver par ativo para o CNPJ, a nova entrada do Forms gera um pedido marcado com `duplicado_de` apontando para o pedido com o par ativo mais antigo e cria pares em `pedido_seguradoras` **apenas** para as seguradoras que ainda não possuem par ativo naquele `(tenant, cnpj)`. Para seguradoras que já têm par ativo, nenhum segundo par é criado (garantido também pelo índice único parcial `pedido_seguradoras_ativo`).
   - **Ordem cronológica dentro do lote:** linhas do Forms são ordenadas por `enviado_em` crescente antes do processamento. Múltiplos envios do mesmo CNPJ dentro do mesmo arquivo seguem exatamente a regra 4 acima.
   - **Cruzamento Forms × Planilha de acompanhamento:** o casamento entre as duas fontes usa exclusivamente **CNPJ canônico (14 dígitos)** + **código canônico da seguradora** (conforme tabela de correspondência aprovada pelo usuário na F1, regra 6). Nunca há casamento automático por nome sem CNPJ.
   - **Idempotência de reexecução:** cada item de entrada gera uma chave determinística de origem (`chave_externa_hash` = SHA-256 de `fonte + chave_logica_linha + cnpj + seguradora`). Reexecutar o importador com o mesmo arquivo (ou com delta mais novo) ignora itens já importados (`situacao = 'ignorado_existente'`) e **nunca** sobrescreve alterações feitas manualmente no CRM após a carga.

3. **Procedência e rastreabilidade:**
   - Cada execução real cria um registro em `cadastro_importacoes` (lote) com fonte, `arquivo_sha256`, operador e resumo numérico (sem dados pessoais).
   - Cada linha/par processado gera um registro de procedência em `cadastro_importacao_itens`, ligando a `chave_externa_hash`, a fonte lógica (`forms` ou `planilha_acompanhamento`) e o número da linha de origem ao `pedido_id` / `par_id` criado ou ignorado.
   - Cada par importado nasce com entrada inicial em `pedido_historico` com `de = NULL`, `para = <status mapeado>`, `usuario_id = NULL`, `origem = 'importacao'` e observação padronizada apenas com identificador do lote (ex.: `"Importado do histórico (lote <id_curto>)"`, sem dados pessoais).
   - **Proteção da carteira existente (spec `011` e `017c`):** a carga histórica não sobrescreve `corretores`, `procedencia_campos` nem `vinculos_seguradora` existentes. Comportamento para pares já `concluido` na planilha fica sujeito à decisão D-F6-3.

4. **Mapeamento externo e validação estrita (sem adivinhação):**
   - Os nomes reais das colunas dos arquivos do usuário, a correspondência de nomes de seguradoras e o dicionário de status legado → `status_pedido_seguradora` são fornecidos pelo operador em um arquivo de mapeamento JSON (`--mapa`) fora do git (com exemplo fictício no repositório). Nenhum cabeçalho ou dado real é embutido no código.
   - Seguradora fora do catálogo `seguradoras`, status legado fora do dicionário de mapeamento ou valor fora das restrições da `0017` (ex.: UF inválida, alíquota ISS fora de `0,01..5`, produção negativa) não são adivinhados: o registro afetado vai para o relatório de rejeitados com motivo claro.
   - Campos opcionais ausentes no histórico entram como `NULL`.
   - **Dados bancários (se habilitado em D-F6-4):** só gravam em `pedido_dados_bancarios` quando atendem integralmente ao `CHECK` da `0017` (conta completa ou PIX completo). Dados bancários parciais/inválidos não bloqueiam o pedido: o pedido entra sem linha bancária e o lote registra contagem em `avisos_bancarios` + linha no relatório local (sem ecoar o número da conta ou chave PIX).

5. **Simulação obrigatória (`--dry-run`) e execução pelo usuário:**
   - O importador suporta `--dry-run`, rodando todas as validações, normalizações, dedupe e checagens contra o banco atual sem gravar nada, devolvendo contagens e relatório local de rejeitados/avisos.
   - **Proibição de acesso a dados reais por agentes:** agentes nunca leem, listam nem inspecionam `dados-reais/`. Toda validação de desenvolvimento usa exclusivamente fixtures fictícias em `backend/tests/fixtures/importador_historico/`. O usuário executa o comando localmente apontando para seus arquivos em `dados-reais/`.

## Formato de entrada (colunas genéricas)

O arquivo `--mapa <mapeamento.json>` mapeia os cabeçalhos dos arquivos do operador para as colunas genéricas abaixo, além do dicionário `mapa_seguradoras` e `mapa_status`.

### Fonte A — Exportação do Forms (`.csv` UTF-8 ou `.xlsx`)
| Coluna genérica | Obrigatória? | Formato / normalização |
|---|---|---|
| `enviado_em` | sim | Data/hora ISO ou `dd/mm/aaaa hh:mm:ss` (fuso `America/Sao_Paulo`) |
| `cnpj` | sim | Dígitos extraídos + `zfill(14)` + `cnpj_valido` |
| `razao_social` | sim | Texto aparado, não vazio |
| `seguradoras` | sim | Lista separada por `,` ou `;`, mapeada para `seguradoras.codigo` |
| `susep` | não | Texto/dígitos aparados |
| `cep`, `logradouro`, `numero`, `complemento`, `bairro`, `cidade`, `uf` | não | `cep` normalizado para 8 dígitos; `uf` 2 letras maiúsculas |
| `contato_nome`, `email`, `telefone`, `whatsapp` | não | `email` minúsculo validado; telefones normalizados (10–13 dígitos) |
| `multicalculo`, `foco` | não | Listas de texto separadas por `,` ou `;` |
| `producao_ano` | não | Numérico `>= 0` (aceita formato pt-BR `1.234,56`) |
| `simples`, `aliquota_iss`, `inscricao_municipal` | não | `simples` booleano (`sim`/`não`); `aliquota_iss` `0.01..5` (só quando `simples = true`, D7) |
| `banco_codigo`, `agencia`, `conta`, `digito`, `pix_tipo`, `pix_chave` | não | Conforme D-F6-4 e `CHECK` de `pedido_dados_bancarios` |

### Fonte B — Planilha de acompanhamento (`.csv` UTF-8 ou `.xlsx`)
Suporta formato longo (1 linha por par) ou matriz (1 linha por corretora com 1 coluna por seguradora), definido em `--mapa` (confirmar em D-F6-1):

| Coluna genérica | Obrigatória? | Formato / normalização |
|---|---|---|
| `cnpj` | sim | 14 dígitos canônicos + `cnpj_valido` |
| `razao_social` | condicional | Usada se permitida criação sem Forms (D-F6-2) |
| `seguradora` *(ou colunas de seguradora na matriz)* | sim | Mapeada para `seguradoras.codigo` |
| `status_legado` | sim | Mapeado pelo dicionário `mapa_status` para `status_pedido_seguradora` |
| `atualizado_em` | não | Data/hora do último andamento (fallback: `enviado_em` ou data da carga) |
| `protocolo_seguradora` | não | Texto aparado |
| `corretor_avisado_em` | não | Data/hora do último aviso ao corretor |

## Modelo de dados

Migração própria da F6 (sobre a migração anterior disponível). Todas as tabelas novas têm `tenant_id`, FKs compostas, `ENABLE` e `FORCE ROW LEVEL SECURITY` e política para `crm_owner`.

| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| `cadastro_importacoes` *(nova)* | `id` | `uuid` | não | PK, default `gen_random_uuid()` |
| | `tenant_id` | `uuid` | não | FK `inquilinos (id)` |
| | `fonte` | `text` | não | `CHECK (fonte IN ('forms', 'planilha', 'combinado'))` |
| | `arquivo_forms_sha256` | `bytea` | sim | `CHECK (octet_length(...) = 32)` |
| | `arquivo_planilha_sha256` | `bytea` | sim | `CHECK (octet_length(...) = 32)` |
| | `executado_por` | `uuid` | sim | FK `(tenant_id, executado_por)` para `usuarios` (`NULL` = CLI operador) |
| | `resumo` | `jsonb` | não | apenas contagens (`lidos`, `criados`, `duplicados`, `ignorados`, `rejeitados`, `avisos_bancarios`) |
| | `executado_em` | `timestamptz` | não | default `now()` |
| `cadastro_importacao_itens` *(nova)* | `id` | `bigint` | não | `GENERATED ALWAYS AS IDENTITY PRIMARY KEY` |
| | `tenant_id` | `uuid` | não | FK `inquilinos (id)` |
| | `importacao_id` | `uuid` | não | FK `(tenant_id, importacao_id)` para `cadastro_importacoes` |
| | `chave_externa_hash` | `bytea` | não | `CHECK (octet_length(chave_externa_hash) = 32)` (SHA-256 determinístico da procedência) |
| | `fonte_origem` | `text` | não | `CHECK (fonte_origem IN ('forms', 'planilha'))` |
| | `linha_origem` | `integer` | não | `CHECK (linha_origem >= 1)` |
| | `pedido_id` | `uuid` | sim | FK `(tenant_id, pedido_id)` para `pedidos_cadastro` |
| | `par_id` | `uuid` | sim | FK `(tenant_id, par_id)` para `pedido_seguradoras` |
| | `situacao` | `text` | não | `CHECK (situacao IN ('criado', 'duplicado', 'ignorado_existente', 'rejeitado'))` |
| | `motivo` | `text` | sim | código de motivo (ex.: `cnpj_invalido`, `seguradora_desconhecida`, `status_desconhecido`, `par_ativo_existente`); nunca dado pessoal |
| | `criado_em` | `timestamptz` | não | default `now()` |
| `auditoria_cadastro` *(alteração)* | `acao` | `text` | não | `CHECK` ampliado com `'importar_historico'` |

**Índice de idempotência:**
- `CREATE UNIQUE INDEX cadastro_importacao_itens_chave ON cadastro_importacao_itens (tenant_id, chave_externa_hash) WHERE situacao IN ('criado', 'duplicado');`

**Tabelas existentes utilizadas sem alteração de estrutura:** `pedidos_cadastro` (`origem = 'importado'`, `duplicado_de`, `protocolo`), `pedido_dados_bancarios` (opcional conforme D-F6-4), `pedido_seguradoras` (respeitando `pedido_seguradoras_ativo`), `pedido_historico` (`origem = 'importacao'`), `pedido_aceites` (**nunca preenchida pelo importador**).

**Migração:** reversível (`downgrade` remove `cadastro_importacao_itens`, `cadastro_importacoes` e volta o `CHECK` de `auditoria_cadastro`; com guarda `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1` se houver lotes registrados).

## Contrato da API e CLI

Não há rota HTTP de upload de histórico na F6 (a execução real é local pelo usuário via CLI de operador, como em `011` e `016`).

### Contrato da CLI de operador (`python -m app.cli`, conexão `crm_owner` com `app.current_tenant`)

```
python -m app.cli cadastros importar-historico \
  --tenant <slug|uuid> \
  --mapa <caminho/mapa.json> \
  [--forms <caminho/forms.csv|xlsx>] \
  [--planilha <caminho/acompanhamento.csv|xlsx>] \
  [--dry-run] \
  [--relatorio <caminho/relatorio.json|xlsx>]
```

- **Pré-condição:** ao menos um entre `--forms` e `--planilha` deve ser informado.
- **Saída (`stdout`, JSON de uma linha — sem dados pessoais):**
  ```json
  {
    "importacao_id": "uuid | null (em dry-run)",
    "dry_run": false,
    "lidos_forms": 0,
    "lidos_planilha": 0,
    "pedidos_criados": 0,
    "pedidos_duplicados": 0,
    "pares_criados": 0,
    "pares_ignorados_par_ativo": 0,
    "ignorados_idempotente": 0,
    "rejeitados": 0,
    "avisos_bancarios": 0
  }
  ```
- **Relatório local (`--relatorio`, gerado fora do git quando rodado com dados reais):** contém apenas linha de origem, código do erro/motivo, fonte e hash/identificador da linha (mascarado) para o usuário corrigir ou revisar na origem.
- **Códigos de saída:** `0` concluído (mesmo com rejeitados parciais registrados no relatório); `2` argumentos, arquivo ou `--mapa` inválidos (nada gravado); `3` tenant inexistente; `4` erro de banco/transação (rollback completo do lote).

### Contrato HTTP existente (ajustes mínimos de leitura, sem quebra)

| Método | Rota | Permissão | Observação |
|---|---|---|---|
| `GET` | `/api/cadastros/pedidos/{id}` *(já existe, `017b`)* | todos os internos | Já devolve `origem: "importado"` e `aceite: null`; nenhuma alteração de contrato necessária |
| `GET` | `/api/cadastros/importacoes` *(opcional, somente leitura)* | `gestor`, `administrativo` | Lista os lotes de `cadastro_importacoes` (`id`, `fonte`, `resumo`, `executado_em`) para conferência operacional; sem dados pessoais |

## Telas

- **Sem tela nova de importação.**
- **Ajustes pontuais nas telas existentes de Cadastros (F1c):**
  - Na lista `/cadastros`: selo discreto `Importado` nos pares cujo pedido tem `origem = 'importado'` (e filtro opcional por origem, integrado ao dashboard da F5).
  - No detalhe do pedido `/cadastros/pedidos/{id}`: quando `origem = 'importado'` e `aceite == null`, exibir banner de alerta **"Pedido importado sem aceite — robô e IA bloqueados até o corretor concluir o link 'completar cadastro'"**, com atalho para emitir o link "completar" (fase F2b2, para `gestor` e `administrativo`).
  - Nos cartões de par sem aceite: botões de disparo do robô (F4a/F4b) permanecem desabilitados com tooltip explicando o bloqueio por falta de aceite.

## Casos de borda

- Arquivo vazio (só cabeçalho) → conclui com saída `0`, tudo zerado e nenhum registro gravado.
- Arquivo com BOM UTF-8, espaços extras ou CNPJ numérico formatado em notação científica/float sem zeros à esquerda → normalizado antes de validar `cnpj_valido`.
- CNPJ já tem pedido ativo vindo do portal (ex.: para `excelsior`) e o arquivo histórico traz o mesmo CNPJ para `excelsior` e `bradesco` → pedido antigo do portal fica intacto; nasce pedido `importado` com `duplicado_de` apontando para o antigo e cria **apenas** o par `bradesco` (regra 4).
- Mesmo CNPJ aparece duas vezes no arquivo do Forms → processado em ordem cronológica; o segundo envio vira `duplicado_de` do primeiro e só abre seguradoras ainda sem par ativo.
- Reexecução da CLI sobre os mesmos arquivos → 0 pedidos novos, 0 pares novos, tudo contabilizado em `ignorados_idempotente`; alterações manuais feitas no CRM depois da 1ª carga permanecem intocadas.
- Status na planilha de acompanhamento não consta em `mapa_status` ou seguradora não consta em `mapa_seguradoras` → par rejeitado e listado no relatório, sem gravar valor inventado.
- Dados bancários incompletos no Forms (ex.: banco sem dígito e sem PIX) → pedido entra normalmente sem linha em `pedido_dados_bancarios` e contabiliza em `avisos_bancarios`.
- Tentativa de disparar robô (F4a/F4b) ou extração de IA (F3) em par importado antes de novo aceite → servidor e worker recusam (`409 sem_aceite_seguradora`).
- Corretor acessa o link "completar cadastro" (F2b2) de um pedido importado e aceita o termo + ciência das seguradoras → cria registro em `pedido_aceites` e desbloqueia o par para o robô; nenhum dado antigo do pedido é devolvido na página pública (regra 5).
- Falha inesperada de banco no meio do lote → transação do lote sofre rollback integral (sem meia carga) e CLI sai com código `4`.

## Permissões

- **Execução da importação:** somente operador autorizado via CLI local (conexão `crm_owner` com `--tenant` explícito), nunca pela API pública nem por `crm_publico`.
- **Leitura de `cadastro_importacoes` e `cadastro_importacao_itens`:** `gestor` e `administrativo` sob RLS (`FORCE ROW LEVEL SECURITY`); `comercial` e `crm_publico` sem acesso.
- **Emissão do link "completar" para desbloquear pedido importado:** conforme permissões da fase F2b2 (`gestor` e `administrativo`).

## Dados pessoais envolvidos

- **Campos presentes nos arquivos reais (rodados só pelo usuário):** CNPJ, razão social, endereço, contato (nome, e-mail, telefone, WhatsApp), Inscrição Municipal e eventualmente dados bancários/PIX.
- **Finalidade:** migração do histórico operacional de pedidos de cadastro já recebidos pela assessoria antes da entrada do portal novo.
- **Restrição LGPD (regra 14):** sem aceite atualizado, os dados importados não podem ser enviados automaticamente a seguradoras pelo robô nem enviados à API de IA (Anthropic).
- **Sigilo absoluto de `dados-reais/`:**
  - Arquivos reais ficam exclusivamente em `dados-reais/` (fora do git) na máquina do usuário e **nunca** são lidos, copiados ou referenciados por agentes, testes, fixtures ou commits.
  - `stdout`, `stderr`, `cadastro_importacoes.resumo`, `cadastro_importacao_itens.motivo` e logs de aplicação gravam apenas contagens, códigos de erro e hashes — nunca CPF, CNPJ, razão social, e-mail, telefone, conta bancária ou chave PIX.
- **Fixtures fictícias:** exemplos de CSV/XLSX e `mapa.json` em `backend/tests/fixtures/importador_historico/` usam apenas CNPJs gerados fictícios, nomes fictícios e e-mails `@exemplo.com`.

## Fonte de dados

- Exportação histórica do Google Forms (`.csv`/`.xlsx`) e planilha de acompanhamento (`.csv`/`.xlsx`) fornecidas pelo usuário em tempo de execução local (fora do repositório).
- Fixtures fictícias anonimizadas em `backend/tests/fixtures/importador_historico/` (`forms_ficticio.csv`, `acompanhamento_ficticio.xlsx`, `mapa_ficticio.json`).

## Critérios de aceite

- **Dado** fixtures fictícias do Forms e da planilha de acompanhamento **quando** rodo `cadastros importar-historico --dry-run` **então** a CLI retorna código `0` com o resumo JSON esperado e nenhuma linha é gravada nas tabelas do banco.
- **Dado** fixtures fictícias válidas **quando** rodo a importação real **então** os pedidos entram com `origem = 'importado'`, nenhuma linha é criada em `pedido_aceites`, os pares entram com histórico de origem `importacao` e a procedência fica registrada em `cadastro_importacoes` e `cadastro_importacao_itens`.
- **Dado** um par importado (sem aceite) **quando** alguém tenta disparar o robô (`preparar` na F4a ou `confirmar` na F4b) **então** é recusado (`sem_aceite_seguradora`); **quando** o corretor conclui o aceite pelo link "completar cadastro" (F2b2) com a ciência daquela seguradora **então** o par passa a ser aceito pelo fluxo do robô.
- **Dado** um CNPJ que já tem par ativo vindo do portal para `excelsior` **quando** o importador processa uma linha histórica do mesmo CNPJ para `excelsior` e `bradesco` **então** o pedido antigo do portal e seus dados bancários permanecem intactos, nasce um pedido `importado` com `duplicado_de` apontando para o antigo e cria-se par novo **apenas** para `bradesco` (regra 4).
- **Dado** uma importação concluída **quando** rodo a CLI novamente com os mesmos arquivos **então** nenhum pedido ou par novo é criado, alterações feitas no CRM após a 1ª carga são preservadas e o resumo contabiliza os itens em `ignorados_idempotente`.
- **Dado** linhas com CNPJ inválido, seguradora desconhecida ou status fora do mapa **quando** rodo a importação **então** essas linhas são rejeitadas sem interromper as válidas e aparecem no relatório com linha e motivo.
- **Dado** uma execução completa com dados fictícios (incluindo e-mail, telefone e dados bancários) **quando** capturo `stdout`, `stderr`, logs e `cadastro_importacoes.resumo` **então** nenhum dado pessoal aparece em nenhum deles.
- **Dado** dois tenants A e B **quando** importo para A **então** B não vê nenhum lote, item, pedido ou par de A (teste de RLS).
- Migração `upgrade` → `downgrade` → `upgrade` limpa; `gitleaks`, `ruff` e `pytest` verdes.

## Plano de tarefas

| ID | Responsável | Arquivos | Critério de pronto |
|---|---|---|---|
| `F6-1` | codex | `backend/alembic/versions/<rev>_importador_historico.py`, `backend/tests/test_importador_historico_db.py` | Migração up/down/up limpa para `cadastro_importacoes`, `cadastro_importacao_itens`, índice de idempotência e `auditoria_cadastro`; testes de RLS e isolamento por tenant verdes. |
| `F6-2` | codex | `backend/app/cadastros/importador.py`, `backend/app/cli.py`, `backend/tests/fixtures/importador_historico/*`, `backend/tests/test_importador_historico.py` | Parser CSV/XLSX por colunas genéricas + `--mapa`, normalização, dedupe da regra 4, procedência, idempotência, `--dry-run`, relatório sem vazamento em log e prova de bloqueio de robô até novo aceite via link "completar"; todos os testes verdes com fixtures fictícias. |
| `F6-3` | codex (ou claude) | `backend/app/cadastros/rotas.py`, `frontend/src/pages/cadastros/`, `backend/openapi.json`, `frontend/src/api/schema.d.ts` | Selo `Importado` + banner de bloqueio sem aceite no detalhe do pedido (com atalho para emitir link "completar") e rota opcional `GET /api/cadastros/importacoes`; testes e `test_openapi` verdes. |
| `F6-4` | usuário | Execução local fora do git (`dados-reais/`) | Usuário escreve seu `mapa.json`, roda `--dry-run`, confere o relatório local, executa a carga real em produção e valida as contagens no CRM. |

## Decisões do usuário (08/12/2026)

**Fonte única.** A "planilha de acompanhamento" é a própria planilha de respostas do Forms (Google Sheets), com **1 linha por corretora**. As respostas originais do Forms são apagadas aos poucos conforme os cadastros são feitos, então a planilha é a fonte de verdade. Não há fonte B separada: a Fonte B desta spec fica sem uso.

Cabeçalhos reais (só nomes de coluna; os dados nunca entram no repositório):
`Carimbo de data/hora`, `Razão Social`, `CNPJ`, `SUSEP da Corretora`, `Endereço Completo`, `A corretora utiliza multicálculo? Se sim, qual?`, `Telefone da Corretora`, `E-mail da Corretora`, `Qual o foco da corretora?`, `Produção da corretora no último ano`, `Quais seguradoras deseja cadastrar?`, `Optante pelo Simples? Se sim, informar a alíquota.`, `Comprovante de Endereço`, `Contrato Social`, `Cartão CNPJ`, `Comprovante de Dados Bancários`, `Inscrição Municipal`, `Documento do Responsável Técnico e Sócios`, `Informativo sobre a LGPD e Termo de Consentimento` (texto longo), `Documentos e declarações adicionais`, `RETORNO HEVELYN`.
O mapeamento de cabeçalho é por nome normalizado (sem acento, espaços e pontuação extra), tolerante a variações como o "IInformativo" duplicado.

1. **D-F6-1:** 1 linha por corretora. Os pares saem de `Quais seguradoras deseja cadastrar?` (lista separada por vírgula, mapeada pelo dicionário de seguradoras).
2. **D-F6-2:** toda linha da planilha vira pedido `origem = 'importado'`, mesmo sem outra fonte.
3. **D-F6-3 e status:** `RETORNO HEVELYN` é **texto livre** (ex.: "Cadastrada na Zurich, Youse e Justos", "enviado 22/10", pendências). Não há coluna de status por seguradora. O importador:
   - cria todos os pares em `solicitado` e guarda o texto como **nota interna** do pedido (histórico `origem = 'importacao'`);
   - gera um **relatório de conferência** listando, por pedido, o texto e as seguradoras citadas nele, para a equipe ajustar o status na tela de acompanhamento;
   - quando a equipe marca um par como `concluido`, vale a regra 17 (promoção para a carteira) normalmente — decisão do usuário: concluído entra na carteira.
   Sugestão automática de status a partir do texto (IA da F3, com confirmação humana) fica para depois.
4. **D-F6-4:** **manter** os dados bancários para usar em outros cadastros. Na planilha eles vêm como **arquivo** (`Comprovante de Dados Bancários`), não por escrito: o importador guarda o link do arquivo como documento do pedido (tipo `comprovante_bancario`, situação "a conferir"), visível só a `gestor`/`administrativo`. Os dados por escrito são pedidos depois pelo link "completar".
   Os demais documentos (endereço, contrato social, cartão CNPJ, inscrição municipal, sócios) seguem o mesmo tratamento: link guardado, sem baixar o arquivo do Drive na importação.
5. **D-F6-5:** não há status legado estruturado; o `--mapa` de status fica opcional.
6. O termo LGPD da planilha (consentimento para compartilhar com seguradoras parceiras para credenciamento) é registrado como aceite histórico com `termo_versao = 'forms-legado'` e a data do carimbo.

## Fora do escopo

- Ler, inspecionar ou armazenar qualquer arquivo real do Forms ou da planilha de acompanhamento (`dados-reais/` é proibida para agentes).
- Importar anexos/documentos históricos do Google Drive (documentos faltantes são coletados via link "completar cadastro", fase F2b2/F2b3).
- Conectar diretamente à API do Google Sheets ou Google Forms.
- Liberar o robô ou a IA para pares importados sem novo aceite do corretor.

## Adendo (09/12/2026): conciliar com a base de corretores

`python -m app.cli cadastros conciliar-base --tenant <nome|uuid> [--dry-run]` (operador, `crm_owner`, uma transação) ajusta os pares que o importador deixou em `solicitado`:

- só pares em `solicitado` de pedidos com `origem = 'importado'`; o corretor é o de `corretores.documento = pedidos_cadastro.cnpj` no mesmo tenant, e a situação é `coalesce(status_verificado, status_planilha)` do vínculo da mesma seguradora;
- `cadastrado` → `concluido`; `em_processo` → `em_analise`; outra situação ou sem vínculo → nada muda;
- cada mudança grava `pedido_historico` (`origem = 'importacao'`, sem usuário, observação `conciliar_base:<situacao>`) e `auditoria_cadastro` com a ação `conciliar_base` (migração 0031);
- idempotente; `--dry-run` não grava; a saída é só o JSON de contagens (`concluidos`, `em_analise`, `sem_mudanca` por situação), sem dados de corretora.

## Adendo (09/12/2026): aceite do Forms legado vale para o cadastro (regra 14, migração 0032)

Decisão do usuário (registrada no #139): o termo LGPD do Forms autoriza "uso e compartilhamento ... com seguradoras parceiras, exclusivamente para fins de cadastro e credenciamento", e a corretora sabe que a Schmid vai cadastrá-la nas seguradoras escolhidas. Isso substitui o bloqueio da regra 1 só neste caso:

- o importador grava em `pedido_aceites` o aceite do Forms com `termo_versao = 'forms-legado'`, `itens = {termo}` e `seguradoras_ciencia` vazio;
- no pedido de `origem = 'importado'` cujo último aceite é `forms-legado` com o item `termo`, a Ciência vale para as seguradoras **do próprio pedido** (os pares dele). O robô pode preparar e finalizar, e a IA (F3) pode extrair e conferir os documentos;
- o `robo_snapshot` registra `aceite.ciencia_origem = 'forms-legado'` para auditoria;
- importado sem aceite, ou com `forms-legado` sem `termo`, segue bloqueado (`sem_aceite`) para robô e IA até o link "completar cadastro";
- pedido do portal segue exigindo a Ciência por seguradora; `forms-legado` não vale para ele.

