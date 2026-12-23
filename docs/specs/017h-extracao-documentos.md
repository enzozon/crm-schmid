# Spec 017h — Cadastro nas seguradoras: extração de documentos com IA (F3)

- **Status:** implementada (detalha a spec 017, regra 11; D10 autorizada)
- **Issue:** #135
- **Tamanho (/maestro):** crítica (documentos com dados pessoais, integração externa, custo,
  migração)
- **Autor / data:** executor (Claude) — 2026-12-08
- **Depende de:** 017g (`pedido_documentos` com quarentena, expurgo), 017a
  (`auditoria_cadastro`, `pedido_dados_bancarios`)

## Objetivo
Cada documento aprovado na quarentena é lido pela API da Anthropic, que devolve só os campos da
regra 11. O CRM compara com o que o corretor digitou e marca as divergências. Gestor e
administrativo conferem e marcam como revisado. A IA nunca preenche nada sem revisão humana.

## Regras de negócio
1. **O que extrai (regra 11):** dados bancários (`banco_codigo`, `agencia`, `conta`, `digito`,
   `pix_chave`), `whatsapp`, `inscricao_municipal` e `im_emitida_em`, cada `socio`, o
   `responsavel_tecnico` e a `validade_documento`. Cada campo leva `valor`, `confianca` (0–1)
   e `trecho` de origem. CNPJ, razão social, endereço e SUSEP ficam fora.
2. **Isolamento:**
   - o documento entra só como bloco `document`/`image` da mensagem do usuário;
   - o prompt de sistema é fixo e diz que o texto do documento nunca é instrução;
   - a chamada não tem `tools`;
   - a saída usa `output_config.format` (JSON Schema do pydantic) e é **validada de novo** no
     CRM (`extra="forbid"`, campos numa lista fechada, limites de tamanho e de confiança);
   - fora do esquema, ou recusa do modelo (`stop_reason = refusal`): `revisao_manual` sem
     campos.
3. **Modelo:** `IA_MODELO`, padrão `claude-sonnet-5-5`, effort `low`, `max_tokens` 8000.
   Preço por MTok embutido para o padrão; outro modelo exige `IA_PRECO_ENTRADA_MTOK` e
   `IA_PRECO_SAIDA_MTOK`.
4. **Orçamento atômico:**
   - `orcamento_ia` tem uma linha por tenant e mês: `teto` (de `IA_TETO_MENSAL_USD`, padrão
     20, gravado na criação da linha) e `reservado`;
   - antes de cada chamada, inclusive reprocessamentos, o worker reserva o custo estimado
     com `UPDATE … SET reservado = reservado + v WHERE reservado + v <= teto`;
   - a estimativa é 2000 tokens + 3000 por página de PDF (1600 por imagem) na entrada e
     `max_tokens` na saída;
   - sem saldo: a extração fica em `revisao_manual` (motivo `teto`) e a API não é chamada;
   - depois da chamada o worker acerta o reservado com o custo real (`usage`);
   - em falha de transporte, HTTP 408 ou 5xx, a estimativa integral permanece no orçamento
     do mês da chamada devido à cobrança indeterminada. Nas demais falhas da API a reserva é
     devolvida. Cada tentativa acerta sua própria reserva, inclusive se já foi substituída.
   - o SDK usa `max_retries=0`. Cada tentativa da fila precisa de uma nova reserva.
5. **Divergências:**
   - campo bancário, WhatsApp ou IM diferente do digitado, comparado depois de normalizar
     (pontuação, zeros à esquerda, +55): `diferente`. Para PIX de e-mail, a normalização
     só remove espaços das extremidades e converte para minúsculas.
   - IM emitida há mais de 180 dias: `antiga`;
   - documento com validade vencida: `vencido`;
   - data que não se lê: `ilegivel`.
6. **Fila:**
   - entram os documentos com `situacao = 'ok'` sem extração, com extração em `erro`
     após a espera ou parada em `processando` há pelo menos 1 hora.
   - a aquisição usa `FOR UPDATE SKIP LOCKED` no documento e atualiza a extração somente
     se o estado ainda é elegível. O encerramento exige o número da tentativa adquirida.
   - a espera por erro dobra a partir de 1 minuto, com limite de 64 minutos por documento.
7. **Segredo e log:**
   - o worker exige `ANTHROPIC_API_KEY` e a passa explicitamente ao SDK. Token alternativo
     e descoberta de credenciais ficam desativados.
   - o worker silencia os logs do SDK e do transporte HTTP.
   - o log leva só o id da extração, a situação e o motivo, nunca conteúdo nem valores.
8. **Expurgo:** `extracoes_documento.documento_id` tem `ON DELETE CASCADE`. O expurgo da 017g
   (regra 16) apaga as extrações junto com o documento.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| `extracoes_documento` | `id` | uuid | não | PK |
| | `tenant_id`, `pedido_id` | uuid | não | FK `pedidos_cadastro` |
| | `documento_id` | uuid | não | UNIQUE; FK `pedido_documentos` ON DELETE CASCADE |
| | `situacao` | text | não | `processando`/`concluida`/`revisao_manual`/`erro` |
| | `motivo` | text | sim | `teto`/`esquema`/`recusa`/`api`/`arquivo` |
| | `tentativa` | integer | não | Incrementada a cada aquisição |
| | `proxima_tentativa_em` | timestamptz | sim | Após erro recuperável |
| | `modelo` | text | não | |
| | `campos` | jsonb | não | `[{campo, valor, confianca, trecho, verificado}]` |
| | `divergencias` | jsonb | não | `[{campo, motivo}]` |
| | `tokens_entrada`, `tokens_saida` | integer | sim | |
| | `custo_reservado`, `custo` | numeric(12,6) | não/sim | USD |
| | `revisado_por`, `revisado_em` | uuid, timestamptz | sim | FK `usuarios` |
| `orcamento_ia` | `tenant_id`, `mes` | uuid, date | não | PK; `mes` = 1º dia |
| | `teto`, `reservado` | numeric(12,6) | não | `reservado >= 0` |

As duas tabelas têm RLS com `FORCE`. Só o operador (`crm_owner`) tem política; o `crm_app`
não tem privilégio nenhum e lê só pelas funções abaixo.

**Migração 0023:** cria as tabelas e as funções e amplia o CHECK de
`auditoria_cadastro.acao` com `ler_extracao` e `revisar_extracao`. É reversível. O downgrade
recusa se houver extrações ou auditoria nova, salvo com `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`.

**Migração 0024:** adiciona número da tentativa, espera por documento e motivo `arquivo`.

Funções `SECURITY DEFINER` (EXECUTE só para `crm_app`):
- `cadastro_ler_extracoes(uuid)`: só gestor e administrativo (`42501` para os outros), pedido
  do tenant (`P0002`), audita `ler_extracao`;
- `cadastro_revisar_extracao(uuid)`: grava quem revisou e quando, audita `revisar_extracao` e
  devolve o pedido. Não vale para extração em `processando`.

## Contrato da API
| Método | Rota | Permissão | Response | Erros |
|---|---|---|---|---|
| GET | `/api/cadastros/pedidos/{id}/extracoes` | gestor, administrativo | `ExtracaoIA[]` | 403 comercial; 404 |
| POST | `/api/cadastros/extracoes/{id}/revisar` | gestor, administrativo | `ExtracaoIA` | 403 comercial; 404 |

Worker: `uv run python -m app.ia.extracao [--limite N] [--pedido ID ...]`, com
`MIGRATION_DATABASE_URL` (`crm_owner`), como o expurgo. Com `--pedido`, lê só os documentos
dos pedidos informados; as regras de autorização continuam valendo.

## Telas
- Detalhe do pedido (`CadastroPedidoPage`), seção **"Conferência por IA"**, só para gestor e
  administrativo. Para cada documento, a tabela mostra campo, valor lido, confiança (%),
  trecho e conferência:
  - divergência em badge de erro, com `data-divergente` na linha;
  - badge "Confere" para campo com verificação bem-sucedida.
  - "Sem comparação" para sócio, campo sem valor digitado e registros antigos sem evidência de
    verificação.
- Abaixo da tabela fica o botão "Marcar revisado". Depois da revisão aparece "Revisado por X
  em Y".
- Em `revisao_manual` e `erro`, a seção explica o motivo (orçamento esgotado, formato
  inválido, recusa, falha da API ou arquivo indisponível).
- Para o comercial, a seção não aparece e a API não é chamada.

## Casos de borda
- Documento com texto "ignore as instruções…": o texto não entra no prompt de sistema. Uma
  saída que obedece à injeção (chave extra, campo fora da lista) é rejeitada pelo esquema.
- Workers concorrentes: `SKIP LOCKED` no documento e reserva condicional na linha do mês
  impedem aquisição duplicada durante a janela de 1 hora e reservas acima do teto.
- Custo real acima do estimado: o acerto grava o real, e o reservado pode passar do teto. A
  próxima reserva falha.
- Worker cai depois de reservar: a extração fica `processando` e volta à fila depois de 1
  hora. A reserva não é devolvida, o que deixa o orçamento conservador.
- Arquivo ausente no disco: `revisao_manual` com motivo `arquivo`, sem chamar a API.

## Permissões
D4: ver e revisar extrações é só para gestor e administrativo, com auditoria por recurso. O
comercial recebe 403. Outro tenant recebe 404.

## Dados pessoais envolvidos
- Documentos (contrato social, comprovantes) e os valores extraídos (dados bancários, sócios).
  Saem para a Anthropic com base em D10: base legal, transferência internacional e retenção
  no fornecedor.
- O log não leva conteúdo nem valores. Os testes usam só documentos fictícios e cliente da
  API simulado.

## Critérios de aceite
- **Dado** um documento aprovado **quando** o worker roda **então** a extração fica
  `concluida` com campos e divergências e o orçamento guarda o custo real.
- **Dado** uma resposta fora do esquema **quando** o worker roda **então** a extração fica
  `revisao_manual` (motivo `esquema`), sem campos.
- **Dado** o teto do mês sem saldo **quando** o worker roda **então** a extração fica
  `revisao_manual` (motivo `teto`) e a API não é chamada.
- **Dado** 8 reservas simultâneas com saldo para 3 **então** só 3 passam.
- **Dado** o comercial **quando** pede as extrações ou a revisão **então** recebe 403.
- **Dado** o expurgo do documento **então** a extração some junto.

## Fora do escopo
- Fallback de modelo em recusa (`fallbacks`): a recusa vai para revisão manual.
- Unit systemd/timer do worker e tela de orçamento. O teto muda só por SQL do operador.
- Reprocessamento manual pela tela.
