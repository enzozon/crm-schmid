# Integração futura com o CRM — contrato e tarefas

Base conferida: [crm-schmid @ 010082a7ee78eef01dd4a8a282a3080d77971dde](https://github.com/enzozon/crm-schmid/tree/010082a7ee78eef01dd4a8a282a3080d77971dde). Esta PR só altera bot-metlife; não cria endpoints, permissões, banco ou worker no CRM.

## O que já existe e o que é proposto

O CRM já tem pedido/pares, documentos com aprovação/MIME/tamanho/SHA-256, dados bancários, leitura auditada de sócios, configuração versionada e robôs com prévia/intenção. Fontes:
- [cadastros/schemas.py](https://github.com/enzozon/crm-schmid/blob/010082a7ee78eef01dd4a8a282a3080d77971dde/backend/app/cadastros/schemas.py);
- [robos/fila.py](https://github.com/enzozon/crm-schmid/blob/010082a7ee78eef01dd4a8a282a3080d77971dde/backend/app/robos/fila.py);
- [robos/rotas.py](https://github.com/enzozon/crm-schmid/blob/010082a7ee78eef01dd4a8a282a3080d77971dde/backend/app/robos/rotas.py).

MetLife ainda não está no catálogo fechado desses robôs. As rotas internas existentes usam identidade/sessão humana e permissões próprias; não são um transporte de máquina pronto para o bot.

## Fronteira Python implementada neste repositório

src/metlife_bot/crm.py define um contrato proposto, sem HTTP, credenciais ou SQL do CRM:

```python
class LeituraCRM(Protocol):
    def ler_contexto(self, tenant_id: UUID, par_id: UUID) -> ContextoCRM: ...
    def baixar_documento(self, tenant_id: UUID, pedido_id: UUID, documento_id: UUID) -> bytes: ...
```

ContextoCRM tem schema_version=1, seguradora=metlife, status, duplicado, snapshot e manifesto opcional. Ele substitui o protótipo mínimo de ler_snapshot, que nunca teve transporte implementado. Não confundir schema_version do envelope com versões do pedido, perfil ou documentos.

A fonte futura deve:
- Derivar tenant e permissões da máquina autenticada e conferir os IDs em toda leitura/download.
- Exportar snapshot original completo e uma versão que mude a cada alteração relevante, sem máscaras de papel humano.
- Construir o manifesto após conferir propriedade e versão dos documentos; selecionar explicitamente as versões aprovadas.
- Aplicar limite de bytes durante o download/stream, conferir tamanho/MIME/hash e auditar o acesso.
- Nunca retornar senha, cookie, token de acesso ou credencial em ContextoCRM.

A autenticação/RLS precisa existir no serviço produtor. Passar UUID para uma função Python não autentica nem concede acesso. Os adaptadores daqui verificam a consistência do que a fonte entrega; não substituem controle de acesso do CRM.

preparar_crm() exige pronto_para_envio, não duplicado e aceite, calcula a prévia e relê o contexto. LeitorCRM aceita leitura documental apenas em em_analise, pronto_para_envio ou documentacao_incompleta. Outros estados são recusados antes do download. Mudança de status/contexto durante a leitura também aborta.

O leitor compara o documento pedido com uma cópia do manifesto autenticado, usa UUID para o download, confere bytes/tamanho/hash e relê o contexto após a chamada. O atributo arquivo do manifesto não vira caminho/URL de download. contexto retorna cópia independente.

O leitor é para o fluxo operacional do bot. Leitura histórica de documentos de pedidos concluídos/cancelados precisa de uma API de auditoria com permissões próprias. Para continuidade de operação, o coordenador futuro deve conferir os estados e versões novamente na transação que registra a intenção.

## Mapeamento parcial

mapear_campos_comuns() preenche somente strings presentes; não transforma o resultado em cadastro pronto.

| Origem do Pedido CRM | Campo MetLife |
|---|---|
| razao_social / cnpj / susep | PJ_razao_social / PJ_cnpj / PJ_codigo_susep |
| nome_fantasia / inscricao_municipal | PJ_nome_fantasia / PJ_ccm |
| cep / bairro / cidade / uf | PJ_cep / PJ_bairro / PJ_cidade / PJ_uf |
| telefone / whatsapp | PJ_telefone_1 / PJ_celular |
| email | PJ_email e confirmação com o mesmo valor |

Não são inferidos: patrimônio, faturamento mensal, emissão do documento PJ, estabelecimento/CADEMP, PEP, qualificação e quem é controlador/signatário. Os sócios do CRM não são automaticamente os controladores MetLife. Nome do banco, composição de agência/conta/DV e endereços completos precisam de tradução explícita e validação. Dados mascarados não devem ser exportados como se fossem originais.

## Mudanças necessárias no CRM

| Área | Trabalho futuro |
|---|---|
| Portal e pedido | Complemento MetLife com perguntas realmente faltantes; não criar padrões financeiros/PEP |
| Documentos e sócios | Fonte auditada e autorizada para máquina, com aprovação e revisão versionadas |
| Catálogo/fila/saúde | Incluir MetLife, falhas e execução; manter controle explícito de envio real |
| Banco | Migrações/RLS, reserva e intenção durável, versões e histórico por tenant/par/etapa |
| Artefatos | Armazenamento privado de PDFs, manifestos, assinaturas e evidências, com retenção definida |
| UI | Prévia, fases distintas, pendências, ateste/revogação e revisão manual de resultados incertos |
| Conciliação | Registrar evidência para resolver geração/upload indeterminado antes de liberar outra tentativa |
| Testes | Isolamento entre tenants, papéis, concorrência, expiração/revogação e alterações de dados/documentos |

Formulário gerado não é documentação enviada nem cadastro aprovado. Manter estado MetLife por etapa e definir a relação com os status globais existentes em migração própria.

## Execução e eventos propostos

Preferir um worker que consuma a fila do CRM, com outbox/transação do estado elegível e reserva por versão. O evento de trabalho deve conter schema_version, evento_id, tenant_id, par_id, etapa e versão esperada, sem dados pessoais. Estes nomes são proposta de contrato, não eventos já publicados.

A máquina deve reler o contexto autenticado, preparar a prévia/lote, receber confirmação do gestor conforme o fluxo existente e gravar a intenção em transação própria antes do efeito externo. Redelivery do evento consulta a mesma operação. Timeout após intenção permanece indeterminado: não há garantia de exatamente uma vez na rede.

SQLite é o backend local, não a solução multi-host. Na integração, implementar adaptadores PostgreSQL/fila compartilhada que preservem as invariantes verificadas nos testes. Não fornecer ao processo externo credenciais de dono do banco nem copiar cookies humanos. Seguir AGENTS.md e as regras RLS do CRM; migrações e permissões precisam de PR próprio lá.

A integração inicial não deve habilitar envio real por padrão. Começar com contrato de leitura e ensaio, depois homologar um caso autorizado e só então considerar operação assistida.

## Aceite da integração futura

- Um tenant não consegue ler, baixar ou operar par/documento de outro.
- Preparação recusa duplicidade, sem aceite e status inválido; troca de versão durante download invalida o preparo.
- Fonte fornece dados completos e documentos aprovados, com limite de bytes e sem valores presumidos.
- Geração e upload mantêm intenções separadas e não repetem efeitos incertos.
- UI diferencia geração, assinatura, documentação, envio e análise da seguradora.
- Acesso à observação bruta e documentos é restrito/auditado; console/log não carrega dados pessoais.
- Nenhum contrato ausente é substituído por uma rota fictícia ou por acesso administrativo genérico.

O código entrega testes com FonteFicticia e o ensaio local. Não foi conectado ao CRM de produção e não comprova autenticação, RLS ou escrita de status no serviço real.
