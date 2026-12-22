# Assinaturas, documentos e provisionamento — T5

Esta etapa é local e não faz upload ou envio de mensagem. Mantém o fluxo:
formulário gerado → rascunho de provisionamento; em paralelo, assinaturas → conferência documental.

## Snapshot e manifesto

O snapshot usado na geração fica congelado. Não adicione os novos arquivos assinados ao snapshot original: isso mudaria seu hash. Use ManifestoDocumentos separado, com:

- tenant_id, par_id e pedido_id iguais aos do snapshot;
- snapshot_hash: hash original aprovado, também persistido no diário;
- protocolo: número confirmado pela MetLife;
- original_pdf_sha256: SHA-256 do PDF gerado, igual ao diário;
- optou_contribuicao_sindical: true/false explícito; null gera pendência;
- documentos: lista de ArquivoDocumento.

ArquivoDocumento contém id, tipo, arquivo, mime, tamanho, sha256 e situacao. O comprovante bancário também exige titular_cnpj. Use nomes opacos simples como doc_01.pdf; nomes com caminhos, espaços e extensões diferentes são recusados. Guarde uma pasta privada por par, separada do Git. A CLI não move nem copia documentos.

Tipos: formulario_assinado, comprovante_endereco, comprovante_bancario, contrato_social, ultima_alteracao, declaracao_sindical, declaracao_sindicato e comprovante_sindical. Um arquivo por tipo, sem IDs repetidos; versões conflitantes exigem resolução pelo operador.

LeitorLocal implementa LeitorDocumentos.ler(documento, limite). O adaptador futuro CRM deve conferir tenant/pedido/documento em cada download, usar links de curta duração e não reutilizar sessão humana. O padrão de MIME/tamanho/hash/aprovação vem do contrato MAPFRE do CRM; implementação independente, sem copiar sua lista de anexos.

## Conferência e revogação de assinaturas

O operador deve revisar o formulário assinado e declarar que TODOS os representantes listados no snapshot assinaram. A lista de signatários é numerada de 1 a N, na ordem dos controladores. Não inferimos quais sócios são controladores: essa correspondência deve estar correta no cadastro e na conferência humana.

A confirmação registra UUID do revisor e horário, ID da operação, hash do snapshot, hash do PDF original, hash do arquivo assinado e lista completa dos signatários. O PDF assinado precisa ser aprovado, legível, íntegro e diferente do original. Não há validação criptográfica, OCR nem comprovação automática da identidade de quem assinou.

Cada nova confirmação substitui a anterior, preservando o histórico revogado. É possível revogar a confirmação atual. A troca do hash do PDF original por registrar_pdf ou publicar_pdf revoga automaticamente as confirmações ativas na mesma transação, com motivo sistema:pdf_original_alterado. Restaurar o PDF original não ressuscita a confirmação anterior.

Um formulário assinado com outro hash fica pendente até nova conferência. Alteração de identidade/snapshot/protocolo ou divergência do original bloqueia o pacote. O diário é o mesmo da geração, compartilhado pelos processos locais; não recrie o banco para contornar uma pendência.

Exemplo de comando (UUIDs e diretórios devem ser reais no ambiente do operador):

```powershell
uv run python -m metlife_bot.cli confirmar-assinaturas snapshot.json --diario privado/diario.sqlite --manifesto manifesto.json --pasta-documentos privado/documentos --confirmar-conferencia --revisor-id UUID_DO_REVISOR --signatarios 1 2
uv run python -m metlife_bot.cli revogar-assinatura snapshot.json --diario privado/diario.sqlite --registro-assinatura UUID_DO_REGISTRO --revisor-id UUID_DO_REVISOR
```

São atestes de operador local. Na integração CRM, o UUID do revisor precisa vir da identidade autenticada e autorizada, nunca de um campo livre da API.

## Requisitos documentais

RequisitosDocumentais é um JSON separado, versionado. Seu homologado é false por padrão, bloqueando documentação pronta. A homologação é uma decisão operacional: preencher true não comprova que a MetLife aceitou os documentos.

Exemplo de perfil a revisar pela equipe:

```json
{
  "versao": "metlife-pj-v1",
  "homologado": false,
  "max_total_bytes": 41943040,
  "exigir_ultima_alteracao": true,
  "exigir_comprovante_sindical": false
}
```

Obrigatórios: formulário assinado, endereço, comprovante bancário da PJ, contrato social e declaração de opção sindical. Última alteração é obrigatória por padrão; a equipe só pode dispensá-la por perfil homologado. Se optou pela contribuição, exigir declaração do sindicato e, conforme o perfil, comprovante de recolhimento.

A orientação recebida e o texto do portal têm divergências sobre contribuição sindical/Simples. O bot não interpreta isenção legal nem inventa o modelo da declaração que não foi anexado. A equipe define o perfil antes da operação real.

Conferimos aprovação, tamanho declarado e real, SHA-256 e estrutura PDF (pelo menos uma página, sem criptografia), além de comparar o CNPJ informado do titular bancário com o da empresa. A indicação situacao=ok e o titular_cnpj devem vir de conferência humana/CRM. Não extraímos automaticamente titularidade ou autenticidade do conteúdo.

O teto total é 40 MiB, ou um limite menor do perfil. Esta implementação aceita apenas application/pdf. Imagens precisam ser convertidas e conferidas antes, sem alterar silenciosamente PDFs assinados.

```powershell
uv run python -m metlife_bot.cli conferir-documentos snapshot.json --diario privado/diario.sqlite --manifesto manifesto.json --requisitos requisitos.json --pasta-documentos privado/documentos
```

Saída JSON: documentacao_pronta ou documentacao_pendente e códigos por tipo documental. Retorno 0 significa pronto; 2 significa pendente/erro. Essa é uma conferência do estado atual, não autorização de upload: a próxima etapa deve repetir a conferência e usar exatamente os bytes verificados.

## Rascunho do provisionamento

Pode ser criado após o protocolo confirmado, mesmo antes das assinaturas e dos demais documentos. Usa razão social, CNPJ, SUSEP quando informada e número do formulário. Não inclui CPF dos representantes, dados bancários nem anexos.

```powershell
uv run python -m metlife_bot.cli rascunho-provisionamento snapshot.json --diario privado/diario.sqlite --remetente operacao@example.invalid --destinatario provisionamento@exemplo.invalid --saida-eml privado/provisionamento.eml
```

O remetente é fornecido explicitamente; o destinatário também. No CRM ele vem de `seguradora_config.valores_fixos.destinatario_provisionamento` da `metlife`; sem valor válido, a ação para com `destinatario_provisionamento_pendente` e nenhum arquivo é criado. O contato real nunca entra no repositório. O arquivo tem X-Unsent: 1 e Message-ID estável para snapshot/protocolo/remetente/destinatário. Cabeçalhos com múltiplos destinatários ou caracteres de controle são recusados.

Criar o arquivo não significa enviar o e-mail nem concluir o provisionamento. Não há SMTP/IMAP/Graph, login ou chamadas de rede neste módulo. O operador revisa o .eml no cliente corporativo e realiza o envio pelo processo aprovado.

A gravação é exclusiva: não sobrescreve arquivos existentes. Use pasta privada. Modo 0600 em Unix; no Windows configure ACL privada da pasta. O conteúdo do e-mail e dos PDFs nunca deve entrar no Git ou em logs.

## Compatibilidade e próximos passos

Os campos de SnapshotMetlife e Documento do MVP não foram alterados; os hashes de gerações anteriores continuam compatíveis. A tabela assinaturas é criada sob demanda no diário existente, sem apagar operações. PDFs são lidos pela dependência de runtime pypdf; fixtures são fictícias.

Próxima etapa: upload e acompanhamento (T6), com reconferência, intenção durável e tratamento de resultado incerto. Integração efetiva ao CRM exige autenticação, auditoria, vínculo dos documentos e RLS; este repositório entrega contratos locais e regras testáveis.
