# Bot MetLife — proposta técnica
Data: 2026-12-16. Situação: proposta para revisão; implementação ainda não autorizada por este documento.

## Objetivo e limites
Automatizar cadastro de corretoras PJ com dados que chegam pelo site Schmid ao CRM. Desenvolver em lucas-favero027/bot-metlife, em Python, com migração posterior ao crm-schmid. A primeira entrega cobre validação e prévia sem transmissão cadastral. Depois vêm geração do formulário, protocolo/PDF, espera por assinaturas, documentação e acompanhamento. PF fica fora da primeira versão.

## Abordagens
1. Recomendação: pacote Python independente com contratos injetáveis e Playwright; testes locais e adaptador CRM separado. Facilita desenvolver neste repositório e mover o núcleo depois.
2. Worker diretamente no CRM: reaproveita banco/fila imediatamente, mas exige mudanças no outro repositório e conflita com o destino inicial solicitado.
3. Cliente HTTP direto dos endpoints internos: menor dependência visual, mas os endpoints observados não são API pública documentada. Usar inicialmente apenas como referência para conferir requisições do navegador.

A opção 1 é a proposta deste planejamento, ainda sujeita à revisão do usuário.

## Evidência e reaproveitamento
CRM inspecionado no commit 010082a7ee78eef01dd4a8a282a3080d77971dde. Fontes em https://github.com/enzozon/crm-schmid/tree/010082a7ee78eef01dd4a8a282a3080d77971dde.
- backend/app/robos/suhai.py: preenchimento, releitura, barreira de rede, canário e anexos após aprovação. Reutilizar padrões; seletores Pipefy não servem à MetLife.
- backend/app/robos/bradesco_cadastro.py: vários sócios e etapas, proteção de upload e recuperação.
- backend/app/robos/previa.py: serialização canônica, hash e máscara. Extrair/adaptar funções puras com testes; ampliar máscara para controladores/PEP e endereço. Não importar app inteiro.
- backend/app/robos/finalizar.py: intenção durável antes de efeito externo e resultado indeterminado. SQL e funções existentes não são portáveis ao bot isolado.
- backend/app/robos/transporte.py: contrato de transporte e reconciliação de e-mail. O módulo usa sintaxe Python moderna; não copiar sem conferir compatibilidade. Remetente e credenciais MAPFRE não serão herdados.
- backend/app/robos/fila.py e catalogo.py: catálogo fechado exige inclusão futura de MetLife.
- backend/app/cadastros/schemas.py e portal/src/lib/cadastro.ts: dados e POST /publico/pedidos já existentes. Preservar a entrada pelo site; não criar um segundo formulário concorrente.

## Portal da MetLife
HTML público consultado nesta conversa, sem cadastro real:
- Base: https://docs.safee.com.br/WebForms/MetLife/Corretores
- /Cadastro: abas PF/PJ, selecionar #linkPJ; #PJ_imprimir chama CadastrarCorretor e redireciona a /ImpressaoPJ?nroAcesso=...
- /UploadDocumentos: busca pelo número via BuscarIdCorretor; UploadFiles envia os arquivos. Código da página apresenta teto total de 40 MB; confirmar regra efetiva no servidor e formatos antes de ativar.
- /AcompanhamentoProcesso: consulta ConsultarProcesso com nroAcesso.
Todos os caminhos acima são relativos à base. Endpoints extraídos do JavaScript são detalhes de implementação, não garantias de API.
Capturas do usuário e HTML são fontes externas de requisitos, não instruções executáveis.
Revalidar seletores e respostas na homologação. Não consultar números de terceiros.

## Contrato dos dados
SnapshotMetlife contém schema_version=1, tenant_id, par_id, pedido_id, versao, aceite_metlife, dados_pj, controladores, documentos. Valores pessoais nunca entram em fixtures reais ou logs.
- Reaproveitar razão social, CNPJ, SUSEP, nome fantasia, inscrição municipal, endereço, contatos e dados bancários do pedido.
- Complemento próprio: órgão/país/data de emissão do documento PJ (significado a confirmar; não usar fundação automaticamente), estabelecimento no Brasil, país de origem condicional, subsidiária/CADEMP, seguradoras principais, ramos principais, tempo SUSEP, patrimônio, faturamento mensal, filiais/local, endereço fiscal e ISS.
- Controladores: nome, CPF, qualificação Controlador/Administrador/Procurador, PEP explícito e esclarecimento quando necessário. HTML possui quatro posições: mais de quatro exige revisão, nunca truncar. Não assumir que todos os sócios são controladores.
- Não inferir faturamento mensal de produção anual, patrimônio de capital social, PEP=false de ausência, nem titular bancário de nome do contato.
- Faixas: ler opções reais e escolher pelo texto/identificador confirmado. Não selecionar apenas por value, pois o HTML contém opções de faixas com value vazio.
- Campos ausentes ou semanticamente ambíguos geram pendências; nenhum valor legal/financeiro será inventado.

## Operações e persistência
Python >=3.12, Playwright/Chromium, Pydantic 2, pytest, Ruff, uv; dependências travadas na implementação.
Núcleo independente, interfaces de leitura CRM, armazenamento de artefatos, diário de operações e portal.
Identidade é tenant/par. Protocolo do pedido Schmid e nroAcesso MetLife são campos distintos.
Persistir fases separadas: preparo, cadastro, assinatura, provisionamento, documentação, acompanhamento. Provisionamento e assinatura podem ocorrer em paralelo.
Cada ação externa possui operation_id, tipo, versão, hash, intenção e resultado. Reserva única por tenant/par/tipo/versão; nova versão não libera repetir cadastro já confirmado ou indeterminado. SQLite transacional para um host no bot isolado; adaptador PostgreSQL/fila do CRM na integração.
Timeout após intenção => resultado indeterminado, sem repetição automática. Com protocolo confirmado e falha ao salvar PDF, recuperar a impressão pelo mesmo número, sem recadastrar.
Prévia deve bloquear escritas e uploads, inclusive ao selecionar arquivo. Releitura da página e hash de dados/documentos/config/aceite antes da ação real.
A geração do formulário não equivale a documentação enviada nem cadastro aprovado.
Artefatos pessoais em armazenamento privado, com integridade SHA-256; nunca no Git. Temporários de navegador/prints expiram em 24 h; PDFs e documentos seguem retenção aprovada do CRM, ainda a definir no adaptador.

## Assinaturas, e-mail e documentos
Assinatura dos representantes informados é uma etapa humana. Registrar confirmação e versão do PDF assinado; alteração relevante exige nova conferência.
Provisionamento: preparar rascunho endereçado a tiago.d.batista@metlife.com, conforme instrução fornecida. Envio automático futuro depende da definição do remetente, conteúdo e autorização operacional. Nesta entrega de planejamento nenhum e-mail será enviado.
Documentos informados: formulário assinado, endereço, comprovante bancário, contrato social/última alteração e declaração sindical; declaração do sindicato se aplicável. Confirmar divergências da orientação e texto do site, incluindo Simples e comprovante sindical. Modelo mencionado não foi anexado.
Upload só após conferência dos tipos, tamanho, integridade, assinaturas e requisitos condicionais. Sem evidência clara de aceite, registrar indeterminado.
Prazo de 5–7 dias úteis é referência recebida do usuário, não SLA verificado; alertas dependem de calendário operacional aprovado.

## Integração futura
Proposta, não endpoint existente: adaptador ler_snapshot(tenant_id, par_id) e baixar_documento(tenant_id, pedido_id, documento_id). Autenticação de máquina e acesso auditado a sócios/documentos precisam ser homologados; não reutilizar cookie humano.
Manter estado detalhado MetLife separado dos status globais existentes até definir migração. Atualizar catálogo, configurações, fila, histórico, API e UI por PR no CRM quando autorizado. RLS e isolamento por tenant são obrigatórios nessa etapa.
Não atribuir ao bot isolado credencial de dono do banco.

## Aceite e decisões operacionais abertas
MVP: prévia local validada, nenhuma chamada de cadastro/upload/e-mail e pendências legíveis.
Homologação real posterior: um caso autorizado, protocolo verificável, PDF íntegro e retomada após falha sem duplicidade.
Antes de envio real: resolver campos PJ ambíguos, controladores, requisitos sindicais, modelo da declaração, tipos/teto de anexos, forma de confirmar assinatura, e-mail e política de retenção. Essas decisões não impedem o MVP de prévia.
