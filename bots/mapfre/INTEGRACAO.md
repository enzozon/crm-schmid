# Integração MAPFRE para o Enzo

## Decisões confirmadas

O bot é independente e começa com a MAPFRE. A identidade de trabalho é o par, correlacionado ao tenant. O protocolo visual é compartilhado por seguradoras de um pedido. O remetente corporativo definido é hevelyn@tschmid.com.br. O modelo de e-mail pede razão social, CNPJ e SUSEP da corretora, nome, CPF, e-mail e telefone do sócio. Os quatro anexos são formulário MAPFRE, contrato social, cartão CNPJ e cartão SUSEP.

## Fatos do CRM revisado

Base da análise 4c3e858f71d4c1b38d55d96542f212841e9da67b. Links relativos à raiz do módulo.

| Fonte atual | Contrato e implicação |
|---|---|
| ../../backend/app/cadastros/rotas.py | GET /cadastros/pares e GET /cadastros/pedidos/{pedido_id} usam sessão interna. A API existente de detalhe recebe pedido_id. A rota GET por par da demonstração é um contrato fictício. |
| ../../backend/app/cadastros/schemas.py | ItemPar contém par_id e pedido_id. Pedido contém contato_nome/email/telefone, sem CPF próprio do sócio. O contato precisa de confirmação explícita antes do mapeamento para sócio. |
| ../../backend/app/cadastros/consultas.py | Metadados de documento incluem id, tipo, MIME, tamanho, SHA-256 e situação. Configurações por seguradora são versionadas. |
| ../../backend/app/cadastros/rotas.py | POST /documentos/{id}/link e o download exigem gestor ou administrativo. Link ligado à sessão, com uso único e prazo curto. |
| ../../backend/app/auth/deps.py | Identidade humana por cookie e tenant. Um serviço externo precisa de contrato próprio para autenticação de máquina. |
| ../../backend/app/robos/rotas.py | Saúde dos robôs tem catálogo fechado. A atualização da spec 022 também oferece diagnóstico e avisos de robôs. Incluir MAPFRE nesse catálogo e nos avisos requer adaptação própria. |
| ../../backend/alembic/versions/0029_robo_excelsior.py | cadastro_disparar_robo recusa seguradoras diferentes de Excelsior. |
| ../../backend/alembic/versions/0017_cadastro_seguradoras.py | Status enviado e envio_indeterminado são reservados ao fluxo de robô. O POST /status da demonstração não autoriza essa escrita no CRM existente. |

## Adaptador de leitura entregue

LeituraCRM.consultar_par(tenant_id, par_id) deve produzir ParCRM, obtido por consulta autenticada do par e detalhe do pedido correspondente. O adaptador deve checar as identidades em cada leitura e recusar divergências. versao deve mudar a cada alteração relevante do pedido, documentos ou consentimento. preparar_pedido relê o snapshot após os downloads.

SocioMapfre exige os quatro campos do sócio. CNPJ, CPF e SUSEP demonstrativos são deliberadamente fictícios. A homologação precisa definir as validações cadastrais e como resolver múltiplos sócios. O adaptador não infere CPF de PIX e não extrai automaticamente CPF de documentos.

DocumentoCRM.nome usa os nomes canônicos abaixo. O adaptador traduz os tipos persistidos no CRM.

| Tipo de origem | Nome canônico |
|---|---|
| cartao_cnpj | cartao_cnpj.pdf |
| comprovante_susep | cartao_susep.pdf |
| contrato_social | contrato_social.pdf |
| A definir com Hevelyn e Enzo | formulario_mapfre.pdf |

Aceita-se um PDF aprovado por tipo. Havendo várias versões, múltiplos contratos ou links legados, o adaptador precisa de regra explícita de seleção ou consolidação com revisão humana. O formulário oficial ainda precisa ser disponibilizado e ter sua regra de preenchimento definida.

## Contrato proposto de execução

1. O CRM publica cadastro.par.pronto_para_envio com schema_version, evento_id, tenant_id, par_id e versão do snapshot por uma outbox gravada na mesma transação do estado elegível. O receptor valida assinatura e prazo do evento.
2. O consumidor lê o snapshot autenticado, chama preparar_pedido e reserva atomicamente o par na versão esperada. Eventos repetidos consultam a execução existente.
3. O executor registra a intenção durável antes da chamada externa e usa a mesma chave mapfre:tenant:par para idempotência no provedor. Dois processos usam a mesma fonte de exclusão.
4. O provedor usa autenticação delegada/aprovada para enviar por hevelyn@tschmid.com.br. A conta, o provedor e o destinatário operacional são validados pela equipe. O endereço de Ana Paula mencionado na conversa precisa ser reconfirmado para homologação.
5. Aceite confirmado grava enviado, referência verificável do provedor e histórico origem robo. Timeout após a intenção grava envio_indeterminado e exige reconciliação.
6. A consulta ao provedor deve distinguir aceite confirmado, ausência definitiva de aceite e resultado inconclusivo. Só a ausência definitiva libera nova tentativa. A reconciliação tem fila durável e confirmação pelo CRM.
7. Registrar saúde, métricas e códigos de erro. Logs carregam identificadores de execução, sem CPF, telefone, corpo de e-mail ou PDFs.

Esses endpoints de escrita, a reserva, a outbox e o transporte corporativo são contratos a implementar em homologação. A parte entregue permite validar o preparo com adaptadores injetáveis e simular o ciclo completo local.

## Critérios antes da operação real

- Validar dados e documentos concretos do formulário do site, os aceites e a regra de duplicidade.
- Definir a fonte dos quatro campos do sócio e a versão oficial do formulário MAPFRE.
- Homologar autenticação de máquina, tenant/RLS e leitura auditada de documentos.
- Homologar reserva de versão, idempotência compartilhada, retomada e reconciliação com evidência do provedor.
- Definir autorização de envio pela Hevelyn, destinatário e política de aprovação da mensagem.
- Executar teste com conta e destinatário controlados, com revisão humana antes da habilitação operacional.
