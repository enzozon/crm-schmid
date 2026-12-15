# Spec 032 — Anexar documento pelo CRM em pedido já criado

- **Status:** aprovada (Enzo, 2026-12-15)
- **Issue:** #336
- **Tamanho (/maestro):** crítica (documento pessoal + migração)
- **Autor / data:** orquestrador — 2026-12-15

## Objetivo
Hoje só a corretora anexa documentos, pelo link que sai uma única vez no envio do formulário. Pedido importado, ou com link perdido ou vencido, fica travado. Gestor e administrativo passam a anexar na tela do pedido.

## Regras de negócio
1. Botão "Anexar documento" no bloco Documentos do pedido, para gestor e administrativo.
2. Um arquivo por vez: PDF, JPG ou PNG, até 10 MB. Valem a conferência do tipo real, a quarentena e a cota por tipo e por pedido do envio público.
3. Tipos oferecidos: os que as seguradoras do pedido exigem (`cadastro_documento_tipos`), com os que faltam primeiro. Tipo cheio aparece desabilitado.
4. Documento de sócio (`socio_rg`, `socio_cpf`, `socio_susep`) pede a escolha do sócio. Pedido sem sócios informados não oferece esses tipos.
5. Anexar não muda o status de nenhum par. Grava uma linha no histórico dos pares e uma em `auditoria_cadastro` (quem, quando, tipo), sem nome de arquivo.
6. Pedido com todos os pares em estado final (concluído, recusado, cancelado) ou com documentos expurgados não aceita anexo.
7. O pedido não ganha link público novo e o link existente continua valendo.

## Modelo de dados
Sem tabela nova. Migração com a função `SECURITY DEFINER` `cadastro_anexar_documento(pedido, tipo, chave, mime, tamanho, sha256, socio)`, que confere papel e tenant da sessão, trava o pedido e aplica tipo e cota. A regra de cota sai de `cadastro_documento_vaga` para uma função interna usada pelos dois caminhos. Reversível: o downgrade apaga a função e restaura a anterior; os documentos anexados ficam. A coluna `pedidos_cadastro.documentos_expurgados_em` marca o expurgo (regra 6); com marca gravada, o downgrade é recusado sem `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`. `socio` é o `id` do sócio, porque a ordem muda quando a lista é editada.

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| GET | `/cadastros/pedidos/{id}/documentos/tipos` | gestor, administrativo | | `[{tipo, max, usados}]` | 404 |
| POST | `/cadastros/pedidos/{id}/documentos?tipo&extensao&socio` | gestor, administrativo | o arquivo é o corpo | `{id}` (201) | 403, 404, 408, 409 pedido encerrado, 413, 422, 503 |

## Telas
- **/cadastros/pedidos/:id:** diálogo com tipo, sócio (quando preciso) e arquivo; barra "Enviando…"; erro em português no próprio diálogo. Ao concluir, a lista de documentos atualiza e o leitor de tela é avisado.

## Casos de borda
- Dois envios ao mesmo tempo do último espaço da cota → o segundo recebe 422 e nada fica no disco.
- Extensão diferente do conteúdo, ou arquivo vazio → 422, nada gravado.
- Falha depois de publicar o arquivo → o arquivo é apagado.

## Permissões
- Gestor e administrativo do tenant. Comercial recebe 403; pedido de outro tenant, 404. RLS de `pedido_documentos` não muda.

## Dados pessoais envolvidos
- Documentos da corretora e dos sócios. Finalidade: cadastro nas seguradoras. Mesmo acesso, auditoria e expurgo dos documentos enviados pelo portal. Log só com ids e códigos.

## Critérios de aceite
- **Dado** um pedido importado sem link **quando** o administrativo anexa o comprovante SUSEP em PDF **então** o documento aparece na lista, pode ser baixado e há registro de auditoria.
- **Dado** um usuário comercial ou de outro tenant **quando** tenta anexar **então** recebe 403 ou 404 e nada é gravado.
- **Dado** um PDF renomeado para .png **quando** é enviado **então** 422 e nada fica no disco.
- **Dado** o envio público **quando** a migração sobe e desce **então** ele continua funcionando com a mesma cota.

## Fora do escopo
Apagar ou trocar documento pelo CRM, vários arquivos de uma vez e gerar link novo para a corretora.
