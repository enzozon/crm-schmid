# Integração e origem das regras

Base consultada: enzozon/crm-schmid, commit 010082a7ee78eef01dd4a8a282a3080d77971dde.

Reaproveitamento conceitual de app/robos/previa.py: JSON canônico e SHA-256 sobre snapshot e campos. Implementação própria; nenhum trecho de código/licença do outro repositório foi copiado. A máscara operacional é mais restrita: não mostra valores.

Suhai/Bradesco inspiram preencher/reler, bloquear rede antes de efeitos e separar preparo de envio. Não são importados: dependem de app, banco, SQL e seletores próprios. O diário local, geração/PDF, upload e consulta pontual já foram implementados; fila PostgreSQL e reconciliação no CRM permanecem futuros.

LeituraCRM é um Protocol proposto. Não existe transporte autenticado implementado. O adaptador futuro deverá preservar tenant/par/pedido e conferir identidade em cada leitura, metadados e bytes de documentos, versão/config/aceite. O bot não usa cookie humano ou credenciais do banco.

A preparação de homologação adiciona ContextoCRM, preparar_crm(), LeitorCRM e o mapeamento parcial. Consulte integracao-crm-planejada.md para os contratos atuais, estados permitidos e tarefas futuras no CRM.

MVP aceita dados_pj com IDs observados MetLife. O adaptador futuro deverá traduzir os nomes do pedido do CRM e complementar campos específicos. Sócios não são automaticamente controladores. Órgão/data/país de emissão PJ requerem definição operacional.

O perfil config.requisitos adiciona campos obrigatórios à base razão social/CNPJ. Esta versão não afirma validar integralmente os requisitos cadastrais da MetLife nem validade jurídica/documental, CPF/CNPJ/SUSEP ou assinatura. Um snapshot parcial pode ser uma prévia técnica. Geração real exige os controles documentados em geracao-formulario-pdf.md e homologação dos requisitos completos.

Prévia local: só IP literal loopback HTTP, sem credenciais/query/fragment e só GET do documento exato. O adaptador de geração tem política própria e modo real desligado por padrão; veja geracao-formulario-pdf.md. Uploads, WebSockets e Service Workers permanecem bloqueados.

T5 reaproveita os padrões de bots/mapfre/contrato_crm.py (aprovação, MIME/tamanho/hash e identidade) e backend/app/robos/mapfre_email.py (EmailMessage e leitura de PDF), por implementação independente. Não herda remetente, anexos ou regras da MAPFRE.
O manifesto MetLife é separado do snapshot original, preservando hashes de gerações existentes. O futuro adaptador deve associar documentos a tenant/pedido, obter revisão humana do titular bancário e do conteúdo, traduzir os requisitos versionados e usar a identidade autenticada como revisor. Nenhuma rota fictícia é apresentada como API já disponível no CRM.

Interfaces futuras no CRM: catálogo/fila/configuração versionada, acesso auditado aos documentos/sócios, RLS, estados MetLife separados dos status globais, nova prévia para mudanças em documentos/dados/aceite.
