# Spec 026 — Sócios, perguntas novas e dados da Receita no cadastro

- **Status:** aprovada (decisões do Enzo de 12/12/2026, spec pré-aprovada)
- **Issue:** #285
- **Tamanho (/maestro):** crítica (dados pessoais de sócios, migração, endpoint público)
- **Autor / data:** executor (Claude) — 2026-12-12
- **Depende de:** 017a/017f/017g (pedido, link "completar", upload), 017m (edição no CRM),
  020 (rascunho), 012 (logs mascarados)
- **Usado por:** 027 (robô Suhai) e 028 (robô Bradesco)

## Objetivo
Os sites da Suhai e do Bradesco pedem dados que o CRM não coleta: sócios completos (tipo, CPF,
RG, nascimento, quota, contatos, endereço, SUSEP pessoa física), data de fundação, capital
social, nome fantasia, retenção de INSS, outra corretora e declarações fiscais. Esta spec cria a
base de dados, as telas do portal e do CRM e as regras. Os robôs ficam nas specs 027 e 028.

## Regras de negócio
1. **Sem pergunta por seguradora.** Todas as perguntas e documentos novos valem para todo pedido
   novo do portal, qualquer que seja a seguradora escolhida. Não dependem de
   `seguradora_config.requisitos`.
2. **Dados da Receita sem perguntar ao corretor:**
   - na criação do pedido, o backend grava `data_fundacao` (data de abertura), `capital_social`
     e `nome_fantasia` a partir da mesma consulta de CNPJ do portal (`app.publico.cnpj.consultar`,
     que usa o cache de 24 h da busca já feita na etapa 1);
   - sem nome fantasia na Receita, vale a razão social da Receita;
   - o provedor não trouxe o dado, ou a consulta falhou: o campo fica nulo. O pedido segue, e o
     robô trata (revisão manual);
   - o corretor nunca manda esses campos: `PedidoEntrada` recusa a chave (`extra=forbid`);
   - a equipe pode corrigir os três no CRM.
3. **Sócios (todo pedido novo do portal):** de 1 a 10 sócios. Por sócio:
   - obrigatórios: `tipo` (`sem_susep`, `com_susep`, `responsavel_tecnico`), `cpf`, `nome`,
     `nascimento`, `rg`, `rg_orgao`, `rg_uf`, `rg_emissao`, `quota`, `celular`, `email`, `cep`,
     `logradouro`, `numero`, `bairro`, `cidade`, `uf`;
   - opcionais: `telefone_fixo`, `complemento`;
   - `susep` (pessoa física) obrigatória para `com_susep` e `responsavel_tecnico`; para
     `sem_susep` fica nula;
   - exatamente um sócio com `responsavel = true` (vira o usuário master da Suhai).
4. **Composição:**
   - pelo menos um sócio `com_susep` ou `responsavel_tecnico`;
   - CPF válido e sem repetição no pedido;
   - `quota` > 0 para `sem_susep` e `com_susep`; ≥ 0 para `responsavel_tecnico` (o Bradesco
     dispensa quota do responsável técnico);
   - **soma das quotas = `capital_social`** (tolerância de R$ 0,01). Capital nulo (Receita sem
     dado) não bloqueia: a soma não é conferida, e o CRM mostra "capital não informado pela
     Receita; soma das quotas não conferida".
5. **Perguntas novas (todo pedido novo):**
   - "Retém INSS em outra seguradora?" (`retem_inss`, sim/não). Se sim: `retem_inss_seguradora`
     (nome) e `retem_inss_cnpj` (CNPJ válido). Se não: os dois ficam nulos;
   - "Possui outra corretora cadastrada nas seguradoras escolhidas?" (`outra_corretora`, sim/não).
     Se sim: de 1 a 3 CNPJs válidos, distintos e diferentes do CNPJ do pedido
     (`outras_corretoras_cnpj`). Se não: lista vazia.
6. **Documentos novos** (somados aos da matriz em `cadastro_documento_tipos`, para todo pedido):
   - `declaracao_simples` (1 arquivo): obrigatória quando `simples = true`, em qualquer cidade;
   - `declaracao_isencoes` (1 arquivo): opcional;
   - `socio_rg` (até 2 arquivos por sócio: frente e verso) e `socio_cpf` (1 por sócio), sempre
     ligados a um sócio (`pedido_documentos.socio_id`). O upload diz o sócio pela ordem
     (`socio=1..10`);
   - `socio_susep` (habilitação SUSEP pessoa física, 1 por sócio), obrigatório para sócio
     `com_susep` e `responsavel_tecnico`; recusado (`socio`) para sócio `sem_susep`.
   - O tipo antigo `documento_socios` continua válido para pedidos antigos e para a matriz de
     quem ainda o exige. Os robôs 027/028 usam só `socio_rg`/`socio_cpf`.
   - A cota por pedido passa de 20 para 40 arquivos (o limite de 60 MB continua).
7. **Pedidos antigos** (sem sócios) continuam válidos. O link "completar" mostra a seção nova
   enquanto o pedido não tiver sócios. Depois de enviada, ela some do link; correções só pela
   equipe no CRM. Os robôs 027/028 mandam pedido sem sócios para revisão manual com o motivo
   "faltam dados dos sócios".
8. **Dígito da agência:** `agencia_digito` opcional (um caractere, 0–9 ou X) nos dados
   bancários, no portal e no CRM. O Bradesco exige para Banco do Brasil (001), Bradesco (237) e
   Banrisul (041); o portal mostra o campo para todos e destaca esses três. A agência continua
   como está.
9. **Edição no CRM** (gestor e administrativo): a equipe vê e edita sócios, perguntas novas e os
   três dados da Receita. Mesmas validações do portal. Bloqueada com o robô rodando (409, como na
   017m).

## Modelo de dados
Migração **0053** (`down_revision` 0052).

| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| `pedidos_cadastro` | `data_fundacao` | date | sim | Receita (`data_abertura`) |
| | `capital_social` | numeric(15,2) | sim | Receita; `CHECK ≥ 0` |
| | `nome_fantasia` | text | sim | Receita; sem fantasia → razão social |
| | `retem_inss` | boolean | sim | nulo = pedido antigo |
| | `retem_inss_seguradora` | text | sim | só com `retem_inss` |
| | `retem_inss_cnpj` | text | sim | 14 dígitos, `cnpj_valido`; só com `retem_inss` |
| | `outra_corretora` | boolean | sim | nulo = pedido antigo |
| | `outras_corretoras_cnpj` | text[] | não | `DEFAULT '{}'`, até 3, vazia sem `outra_corretora` |
| `pedido_socios` (nova) | `id`, `tenant_id`, `pedido_id` | uuid | não | FK `(tenant_id, pedido_id)`; `UNIQUE (tenant_id, id)` |
| | `ordem` | smallint | não | 1..10; `UNIQUE (tenant_id, pedido_id, ordem)` adiável |
| | `tipo` | text | não | `sem_susep`, `com_susep`, `responsavel_tecnico` |
| | `responsavel` | boolean | não | índice único parcial: um por pedido |
| | `cpf` | text | não | 11 dígitos, `cpf_valido`; `UNIQUE (tenant_id, pedido_id, cpf)` |
| | `nome`, `rg`, `rg_orgao` | text | não | |
| | `nascimento`, `rg_emissao` | date | não | no passado |
| | `rg_uf`, `uf` | text | não | `^[A-Z]{2}$` |
| | `quota` | numeric(15,2) | não | `≥ 0`; `> 0` fora do responsável técnico |
| | `celular`, `email` | text | não | |
| | `telefone_fixo`, `complemento` | text | sim | |
| | `cep` | text | não | 8 dígitos |
| | `logradouro`, `numero`, `bairro`, `cidade` | text | não | |
| | `susep` | text | sim | `CHECK (tipo = 'sem_susep') = (susep IS NULL)` |
| | `criado_em`, `atualizado_em` | timestamptz | não | |
| `pedido_dados_bancarios` | `agencia_digito` | text | sim | `^[0-9X]$`; gravado pela `publico_criar_pedido` e pela `cadastro_editar_bancarios`, lido pelas duas leituras de bancários |
| `pedido_documentos` | `socio_id` | uuid | sim | FK `(tenant_id, socio_id)` → `pedido_socios` `ON DELETE SET NULL (socio_id)`; `CHECK` tipos `socio_*` |

**Funções novas** (`SECURITY DEFINER`, `search_path` fixo; falha = P0001 `pedido_invalido` com
`DETAIL` só com o nome do campo):
- `cadastro_gravar_complemento(tenant, pedido, dados jsonb, modo text)`: interna (sem `EXECUTE`
  para ninguém). Valida e grava sócios, perguntas e (fora do modo `completar`) os dados da
  Receita. Chave ausente não muda; `socios` presente substitui a lista inteira (por `id` no modo
  `interno`). Ao fim confere composição e soma das quotas.
- `publico_criar_pedido(jsonb, bytea, bytea)`: mesma assinatura da 0036 (`CREATE OR REPLACE`);
  depois de criar o pedido chama `cadastro_gravar_complemento(..., 'criar')`.
- `publico_completar_situacao(bytea) → (socios int, faltam_dados bool, socios_susep int[])`: só contagem e as ordens dos sócios com SUSEP/RT, nunca os
  dados.
- `publico_completar_dados(bytea, jsonb)`: token válido (mesma trava do complemento), pedido sem
  sócios (senão `DETAIL 'ja_preenchido'`); exige `socios`, `retem_inss` e `outra_corretora`;
  grava uma linha de histórico por par (observação "dados dos sócios enviados pelo portal").
- `publico_registrar_documento(bytea, text, text, text, bigint, bytea, integer)`: a versão de 6
  argumentos (0022) fica interna; a nova liga o arquivo ao sócio da ordem dada, recusa `socio_*`
  sem sócio e sócio em tipo comum (`DETAIL 'socio'`) e confere a cota por sócio (`'cota'`).
- `cadastro_ler_socios(pedido)`: gestor e administrativo; devolve tudo e grava `ler_socios` em
  `auditoria_cadastro`.
- `cadastro_editar_complemento(pedido, jsonb)`: gestor e administrativo; trava como
  `cadastro_editar_pedido` (robô rodando → 409); grava `editar_complemento` com os nomes dos
  campos alterados.
- `cadastro_expurgar_socios(meses_abandono, meses_retencao)`: só o dono (`crm_owner`).
- `cadastro_documento_tipos` (`CREATE OR REPLACE`) soma os tipos da regra 6;
  `cadastro_documento_vaga` passa a cota de arquivos para 40.

**Reversível:** o downgrade recusa apagar sócios ou dados novos sem
`CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`; depois remove as funções novas, devolve as versões da
0022/0026/0036/0049, a tabela e as colunas.

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| POST | `/publico/pedidos` | como hoje | `PedidoEntrada` + `socios[]`, `retem_inss`, `retem_inss_seguradora`, `retem_inss_cnpj`, `outra_corretora`, `outras_corretoras_cnpj[]` | 201 `{protocolo, token}` | 422 `{campo}` |
| POST | `/publico/completar/ler` | token | `{token}` | `{expira_em, documentos[], socios, faltam_dados, socios_susep[]}` | 422 `token` |
| POST | `/publico/completar/dados` | token + Turnstile `completar` | `{token, socios[], retem_inss, …}` | 204 | 403, 422 (`ja_preenchido`, campos), 429 |
| POST | `/publico/documentos?tipo=&extensao=&socio=` | token + Turnstile | arquivo | 201 `{id}` | 422 `socio`, `cota` |
| GET | `/cadastros/pedidos/{id}` | interno | — | `Pedido` + campos novos; `socios` (resumo sem CPF/RG/nascimento) só para gestor/adm | 404 |
| GET | `/cadastros/pedidos/{id}/socios` | gestor, adm | — | `list[Socio]` completo (auditado) | 403, 404 |
| PUT | `/cadastros/pedidos/{id}/complemento` | gestor, adm | `EditarComplemento` (sócios com `id` opcional) | `{campos_alterados}` | 403, 404, 409, 422 |

Nome do campo no 422: `socios` (quantidade ou composição), `socios.responsavel`,
`socios.quota` (soma ≠ capital), `socios.<i>.<campo>` (i a partir de 0), `retem_inss*`,
`outra_corretora`, `outras_corretoras_cnpj`. Nunca o valor.

`CORPO_MAXIMO` do `/publico` passa de 8 KB para 16 KB (igual ao corte do Caddy): 10 sócios
completos não cabem em 8 KB.

## Telas
- **Portal, etapa 3 (Dados):** depois dos dados fiscais, a seção "Perguntas fiscais" (as duas
  perguntas da regra 5, com os campos condicionais) e a seção "Sócios":
  - um bloco por sócio, com "Adicionar sócio" (até 10) e "Remover" (mínimo 1);
  - tipo em rádio; SUSEP só aparece para com SUSEP e responsável técnico; "Este é o responsável
    pela conta (usuário master)" em rádio entre os sócios;
  - quando a Receita trouxe o capital, a seção mostra "Capital social na Receita: R$ X; soma das
    quotas: R$ Y" e avisa a diferença antes de avançar;
  - validação no front igual à do back (CPF, datas no passado, e-mail, telefone, CEP, UF);
  - o CEP do sócio não busca endereço (menos uma chamada; o corretor digita).
- **Portal, etapa 4 e envio de documentos:** a lista ganha a declaração do Simples (com Simples
  = sim), a declaração de isenções (opcional) e, por sócio, "RG (frente e verso)" e "CPF" com o
  nome do sócio digitado (só na página; nada vai ao servidor além da ordem).
- **Portal, link completar:** com `faltam_dados`, mostra as perguntas e os sócios, com botão
  próprio ("Enviar dados dos sócios"). Depois do envio, a lista de documentos é relida e ganha
  os documentos por sócio.
- **CRM, detalhe do pedido:** o card "Perfil e fiscal" ganha data de fundação, capital social,
  nome fantasia, retenção de INSS e outras corretoras. Card novo "Sócios" (gestor/adm): nome,
  tipo, responsável, quota e SUSEP, sem CPF/RG/nascimento; soma das quotas × capital. Botão
  "Ver e editar sócios" abre o diálogo com a leitura completa (auditada) e a edição. Documentos
  `socio_*` mostram o nome do sócio. Pedido sem sócios mostra "Faltam dados dos sócios".

## Casos de borda
- Receita fora do ar na criação → campos da Receita nulos, pedido criado, soma não conferida.
- Soma das quotas ≠ capital → 422 `socios.quota`, nada gravado.
- Nenhum sócio com SUSEP/RT, dois responsáveis, CPF repetido → 422, nada gravado.
- Link completar em pedido que já tem sócios → 422 `ja_preenchido`.
- Equipe remove um sócio que tinha documentos → os arquivos ficam no pedido, sem sócio
  (`socio_id` nulo), visíveis como "sócio removido".
- Upload `socio_rg` sem `socio`, ou com ordem inexistente → 422 `socio`; terceiro RG do mesmo
  sócio → 422 `cota`.
- Pedido criado direto pela função SQL sem a chave `socios` (testes antigos, importador) → segue
  sem sócios, como pedido antigo.

## Permissões
- `pedido_socios`: `ENABLE` + `FORCE RLS`; política do dono; `crm_app` lê **só** as colunas
  `id, pedido_id, ordem, tipo, responsavel, nome, quota, susep, criado_em, atualizado_em`, só no
  tenant da sessão e só gestor/administrativo. CPF, RG, nascimento, contatos e endereço só por
  `cadastro_ler_socios` (auditada). Escrita só pelas funções. `crm_publico`: nada na tabela.
- Comercial não vê sócios (como documentos e aceite, D4).

## Dados pessoais envolvidos
- CPF, RG (número, órgão, UF, emissão), nascimento, celular, telefone, e-mail e endereço dos
  sócios. Finalidade: cadastro nas seguradoras escolhidas (aceite `envio_seguradoras` já
  existente). Acesso: equipe interna (gestor/adm), leitura auditada.
- **Log:** `app.logs` passa a omitir `rg`, `rg_orgao`, `rg_emissao`, `nascimento` e mascarar
  `telefone_fixo` (CPF, e-mail e celular já eram mascarados). Nenhuma rota loga corpo.
- **Tela:** o detail mostra o resumo sem CPF/RG/nascimento; os dados completos só no diálogo de
  edição.
- **Rascunho (spec 020):** sócios, perguntas novas e documentos **não** vão para o rascunho. O
  aviso do rascunho fala só dos dados cadastrais da corretora; sócio é dado de terceiro. A lista
  fechada do rascunho já recusa as chaves novas (422 `dados`), e o portal não as manda. Quem
  retoma pelo link "continuar" preenche os sócios de novo.
- **Expurgo:** `cadastro_expurgar_socios(6, 12)` no `app.cadastros.expurgo`: apaga os sócios do
  pedido abandonado há 6 meses (mesma regra D9 dos documentos) e do pedido cujos pares são todos
  finais há 12 meses (regra 16, como `robo_expurgar_execucoes`). Idempotente.
- Testes só com dados fictícios (CPF gerado, `@exemplo.com`).

## Fonte de dados
- Receita: a consulta pública de CNPJ do portal (BrasilAPI/ReceitaWS, 017e), em memória.

## Critérios de aceite
- **Dado** um pedido do portal com 2 sócios válidos e quotas somando o capital da Receita
  **quando** enviado **então** o pedido grava os sócios, as perguntas e os três dados da Receita.
- **Dado** quotas que não somam o capital **então** 422 `socios.quota` e nada gravado.
- **Dado** capital nulo na Receita **então** o pedido passa sem conferir a soma.
- **Dado** um usuário do tenant B **quando** lê `pedido_socios` **então** não vê os sócios do
  tenant A; comercial não vê nenhum; `crm_app` não lê a coluna `cpf`; `crm_publico` não lê nada.
- **Dado** gestor **quando** abre os sócios completos **então** recebe os dados e grava
  `ler_socios` na auditoria.
- **Dado** um pedido antigo **quando** o link completar é lido **então** `faltam_dados = true`;
  **quando** os dados são enviados **então** os sócios entram e um segundo envio dá 422
  `ja_preenchido`.
- **Dado** um RG de sócio **quando** enviado com `socio=1` **então** o documento fica ligado ao
  sócio 1; sem `socio` dá 422.
- **Dado** um pedido abandonado há 6 meses **quando** o expurgo roda **então** os sócios somem.
- **Dado** um rascunho com a chave `socios` **então** 422 `dados`.
- **Dado** um log com `rg` ou `nascimento` **então** o valor sai omitido.
- Migração: `upgrade`, `downgrade base` e `upgrade` de novo funcionam.

## Fora do escopo
- Robôs 027 (Suhai) e 028 (Bradesco), inclusive o snapshot (`robo_snapshot`) com os sócios.
- Sócio pessoa jurídica (o Bradesco aceita; só "sem SUSEP").
- Foto 3x4 e habilitação SUSEP do sócio (Bradesco REDE).
- Backfill dos dados da Receita em pedidos antigos (a equipe preenche no CRM, se precisar).
- Busca de CEP no endereço do sócio.

## Decisões tomadas pelo agente
- **Leitura do sócio por coluna:** o `crm_app` lê só o resumo; CPF/RG/nascimento/contatos só pela
  função auditada (padrão dos bancários, 017m). Assim a máscara na tela vem do banco, não do
  front.
- **SQL valida só o que vem:** a função pública exige a lista completa quando a chave `socios`
  vem, mas aceita pedido sem a chave (testes de banco e importador). A obrigatoriedade para o
  corretor fica no `PedidoEntrada` (todos os campos novos obrigatórios).
- **Quota do responsável técnico pode ser 0** (Bradesco dispensa); dos demais tipos, > 0.
- **Completar só uma vez:** o link completar grava os sócios só se o pedido não tiver nenhum;
  correção depois disso é da equipe (evita sobrescrever o que a equipe já conferiu).
- **Upload por ordem do sócio** (`socio=1..10`), não por `id`: o portal não recebe ids nem dado
  de volta (a resposta do pedido continua `{protocolo, token}`).
- **Dados da Receita no link completar:** não são buscados (a rota não conhece o CNPJ do token);
  ficam nulos no pedido antigo até a equipe preencher.
- **Cota de arquivos 40:** 10 sócios × 3 arquivos não cabem na cota de 20.
- **`CORPO_MAXIMO` 16 KB** (antes 8 KB), igual ao Caddy.
- **Do orquestrador (vindo da spec 028):** documento `socio_susep` por sócio com SUSEP/RT (sem
  ele todo envio do Bradesco pararia) e `agencia_digito` opcional nos bancários.
- **Prévia pronta do robô:** `robo_snapshot` usa `to_jsonb` do pedido e dos bancários; as colunas
  novas mudam o hash, e uma prévia pronta antes do deploy precisa ser preparada de novo.

- **`socios_susep` no link completar:** a leitura do link devolve as ordens dos sócios com SUSEP
  ou RT (sem nome nem CPF), para o portal mostrar a vaga da habilitação SUSEP só desses sócios.
- **Sócio `sem_susep` com SUSEP preenchida:** a SUSEP é descartada (fica nula), não é erro.
- **Portal:** as regras dos sócios rodam na etapa 3 e no envio do link completar; o servidor
  confere tudo de novo. O dígito da agência é opcional em todos os bancos; para 001, 237 e 041
  o portal avisa que o Bradesco pede.
- **Schema `SocioCompleto`** na leitura auditada do CRM, para não mudar o nome do `Socio` da
  consulta de CNPJ no OpenAPI.
- **Revisão da PR #290:**
  - O complemento é opcional no `POST /publico/pedidos`, porque o portal (Pages) e a API sobem
    separados. Um corpo sem nenhuma das chaves cria o pedido com `faltam_dados`, e o link
    "completar" pede os dados depois. Um corpo com só parte das chaves é recusado com 422. Uma
    chave desconhecida continua sendo recusada.
  - Data de fundação, capital e fantasia do pedido vêm só do cache da consulta da etapa 1. O
    envio não faz consulta externa nova; sem cache, os campos ficam nulos.
  - O expurgo dos sócios apaga também os documentos `socio_*` dos pedidos-alvo (banco e disco).
    Ele marca `socios_expurgados_em`, e esse pedido não aceita completar de novo: o link
    responde 422 `expurgado`.
  - No CRM, o `PUT .../complemento` sem a chave de data de fundação, capital ou fantasia não
    muda o valor gravado.
