# Spec 029 — Baixar do Google Drive os documentos dos pedidos importados

- **Status:** rascunho
- **Issue:** #311
- **Tamanho (/maestro):** crítica (integração externa, dados pessoais)
- **Autor / data:** orquestrador — 2026-12-14

## Objetivo
Os pedidos importados da planilha antiga (Microsoft Forms) guardam os documentos só como links
do Google Drive (`pedido_documentos_legados`). Os robôs (Excelsior, Suhai, Bradesco, MAPFRE)
leem `pedido_documentos`, então esses pedidos param em `documento_ausente`. A spec traz os
arquivos do Drive para o armazenamento do CRM, sem o gestor baixar e subir à mão.

## Regras de negócio
1. **Origem:** só os links já gravados em `pedido_documentos_legados` (domínios
   `drive.google.com`/`docs.google.com`, validados na importação). Nunca outra URL.
2. **Acesso ao Drive (D1):** conta de serviço do Google Cloud, escopo
   `https://www.googleapis.com/auth/drive.readonly`, com a pasta das respostas do Forms
   compartilhada com ela em modo leitor. A chave JSON fica fora do repositório
   (`~/.config/secrets/`, caminho em `DRIVE_CREDENCIAIS`). Sem credencial, a função responde
   `drive_desligado` e nada muda.
3. **Download:** pelo id do arquivo (`?id=` ou `/d/<id>/`), pela API do Drive (`files.get` com
   `alt=media`); arquivo do Google (Docs/Sheets) exportado em PDF. Teto de 10 MB, igual ao portal.
4. **Validação igual ao upload do portal:** tipo real pelo conteúdo (`mime_real`), só os mimes
   aceitos hoje, sha256, gravação pelo mesmo caminho de `app.publico.documentos` (reserva de
   disco, pasta do tenant). Arquivo recusado não entra; o motivo fica no resultado.
5. **Tipos:** o tipo do legado vira o mesmo tipo em `pedido_documentos` (`cartao_cnpj`,
   `contrato_social`, `comprovante_bancario`, `comprovante_endereco`, `inscricao_municipal`,
   `documentos_adicionais`). `documento_socios` do legado entra sem `socio_id` (D3): a planilha
   não diz de qual sócio é.
6. **Idempotência:** o mesmo link nunca é baixado duas vezes. Coluna nova no legado com o
   resultado (`baixado_em`, `documento_id`, `erro`). Mesmo sha256 já no pedido = só marca.
7. **Disparo (D2):** botão **Baixar do Drive** no pedido (gestor), que baixa os links do
   pedido; e um comando de lote (`crm documentos-legados baixar`) para todos os pendentes,
   com limite por execução e pausa entre arquivos.
8. **Nunca** em log: nome do arquivo, URL completa ou conteúdo. O log leva o id do legado e o
   motivo da falha.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| pedido_documentos_legados | baixado_em | timestamptz | sim | preenchido no sucesso |
| pedido_documentos_legados | documento_id | uuid | sim | FK `pedido_documentos(tenant_id, id)` ON DELETE SET NULL |
| pedido_documentos_legados | erro | text | sim | código curto (`nao_encontrado`, `sem_acesso`, `grande_demais`, `tipo_recusado`, `drive_fora`) |

Migração: 3 colunas novas, reversível (drop columns). RLS da tabela não muda.

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| POST | /cadastros/pedidos/{id}/documentos-legados/baixar | gestor | — | `{baixados, ja_existiam, falhas: [{tipo, erro}]}` | 404, 409 `drive_desligado` |

## Telas
- Pedido (gestor): na seção Documentos, se houver legado pendente, botão **Baixar do Drive**
  com o total; depois, o resultado (baixados, falhas por tipo). Estados carregando/erro.

## Casos de borda
- Link sem acesso para a conta de serviço → `sem_acesso`, os outros seguem.
- Arquivo apagado no Drive → `nao_encontrado`.
- Drive fora/timeout → `drive_fora`, pode tentar de novo depois.
- Pedido apagado/expurgado → nada baixa.

## Permissões
- Só gestor dispara (rota e botão). O lote roda como `crm_owner` pela CLI, no servidor.

## Dados pessoais envolvidos
- Documentos da corretora e dos sócios (RG, CPF, contrato social, comprovantes): mesma
  finalidade e retenção dos enviados pelo portal; mesma pasta e expurgo.
- A conta de serviço só lê; nenhum dado sai do CRM para o Google além do pedido do arquivo.
- Testes com Drive falso em memória e arquivos fictícios; nunca a planilha real.

## Fonte de dados
- `pedido_documentos_legados` (importação da planilha antiga, PR do importador).

## Estratégia de teste
- Cliente do Drive injetável; casos: sucesso PDF, Google Doc exportado, 404, 403, >10 MB, mime
  recusado, timeout, link repetido, sha repetido. Teste de RLS da rota (só gestor).

## Critérios de aceite
- Com a credencial e a pasta compartilhada, o botão traz os arquivos e os robôs deixam de
  parar em `documento_ausente` por eles.
- Sem credencial, nada muda e a tela diz por quê.

## Decisões do Enzo (a aprovar)
- **D1.** Conta de serviço com a pasta do Forms compartilhada em leitura (recomendado), ou
  login OAuth de uma conta (a dona do Forms) com escopo só leitura?
- **D2.** Botão por pedido **e** lote para todos os importados (recomendado), ou só um deles?
- **D3.** `documento_socios` sem dizer de qual sócio: entra sem vínculo (recomendado; o robô
  que exige RG por sócio continua pedindo), ou fica de fora?
- **D4.** Quem é dono da pasta das respostas do Forms no Drive (para compartilhar com a conta
  de serviço)?
