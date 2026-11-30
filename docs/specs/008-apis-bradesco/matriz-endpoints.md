# Matriz de endpoints Bradesco — spike #37

Avaliação para aprovação do Enzo. **Integrar** indica prioridade para validar o acesso e a utilidade no CRM. A implantação depende do resultado do nível 3.

- **N1** verifica o contrato OpenAPI. Os adapters cobertos usam respostas JSON sintéticas. Para uma rota N1, o erro sem token fica desconhecido.
- **N2** acrescenta sondagem em DSV com POST vazio sem token. As oito consultas sondadas devolveram HTTP 400 com JSON `Result`, sem `WWW-Authenticate`. O resultado não distingue erro de corpo de falha de autenticação. O TLS completou sem certificado de cliente nessa sondagem.
- **N3** ainda pendente para todas as rotas. HML ainda sem sondagem. As colunas de resposta descrevem o sucesso previsto no Swagger, sem amostra autenticada.
- Evidências locais em [contratos.md](contratos.md), [sondagem.md](sondagem.md), [política de credenciais](politica-credenciais.md) e [Swaggers](swaggers/).

## Auto Individual

Rotas POST sob `/V2/`. Na tabela, `Carteira` representa `WSBL-GerenciaCarteiraCsp/service` e `CSP` representa `WSBL-CotacaoCSP/service`. **Provedor** indica bearer do gateway e os identificadores da consulta. **Corretor** indica o bloco `autenticacao` com `provedor`, `usuario` e `senha`; prever também bearer no gateway, a confirmar para `lista-endossos`, cujo Swagger omite o esquema bearer. A chave da apólice reúne sucursal da apólice, número e item.

| Rota | Nível / erro sem token | Autenticação / filtros | JSON de sucesso e granularidade | Chave para o Mapa | Decisão e uso no CRM |
|---|---|---|---|---|---|
| `Carteira/apolicesRenovar` | N2 / 400 `Result` | Corretor. Sucursal, segurado, placa, chassi, período de vigência e situação | `apolices`, por apólice/item, com fim de vigência e situação | CPF/CNPJ do corretor no envelope, CPD no item | **Talvez (depende de acesso)**. Agenda de renovações em 30 dias e campanhas de renovação dependem de acesso autorizado |
| `Carteira/parcelas` | N2 / 400 `Result` | Provedor. `cnpjProvedor`, CPF/CNPJ do corretor, chave da apólice e `featureToggle` | `parcelas` e contagem, por parcela/item, com vencimento, prazo e criticidade | CPF/CNPJ da consulta. Confirmar código de corretor na resposta | **Integrar**. Agenda de parcelas críticas, alertas e ficha da corretora |
| `Carteira/pendentes` | N2 / 400 `Result` | Provedor. `cnpjProvedor`, CPF/CNPJ do corretor e `featureToggle` no DTO | `propostas`, por proposta, com críticas e situações operacionais | CPF/CNPJ da consulta. Sucursal e número identificam a proposta | **Integrar**. Agenda e acompanhamento de pendências pela equipe comercial |
| `CSP/historicoApolices` | N2 / 400 `Result` | Corretor. CPD/sucursal, chave da apólice, emissão, início de vigência, situação, produto, proposta, segurado, veículo, identificação e flag de endosso | `historicoApolices` e contagem, por apólice/item, com endosso opcional | CPF/CNPJ e CPD do corretor no resultado | **Talvez (depende de acesso)**. Carteira e situação das apólices na ficha |
| `CSP/parcelas-abertas` | N2 / 400 `Result` | Corretor. Chave da apólice | `boletoParcelasAbertas`, por parcela, com valor e vencimento | CPF/CNPJ e CPD do objeto `corretor` | **Talvez (depende de acesso)**. Consulta de parcelas a vencer na ficha por apólice |
| `CSP/listarParcelasApolice` | N2 / 400 `Result` | Corretor. Chave da apólice | `boletoParcelas`, por parcela, com situação e dados do pagamento | CPF/CNPJ e CPD do objeto `corretor` | **Talvez (depende de acesso)**. Extrato de parcelas e conciliação pontual na ficha |
| `CSP/historicoApoliceCompleto` | N2 / 400 `Result` | Corretor. Chave da apólice | `apoliceAuto`, por apólice/item, com coberturas, cobrança, prêmio e endossos | Chave da apólice ligada ao histórico | **Talvez (depende de acesso)**. Detalhe pontual da ficha se houver necessidade de campos adicionais e acesso autorizado |
| `Carteira/lista-endossos` | N2 / 400 `Result` | Corretor. Chave da apólice | `endosso`, por endosso, com datas, tipo e alterações | Chave da apólice ligada ao histórico | **Talvez (depende de acesso)**. Auditoria pontual de alterações na ficha |
| `CSP/v2/recuperarCalculo` | N1 / desconhecido | Corretor. CPF/CNPJ, CPD, sucursal, modalidade, cotação e item | `RecuperarCotacaoRetornoVo`, por cotação/item | CPF/CNPJ da consulta, CPD/sucursal a confirmar | **Não faz sentido**. Recupera uma cotação conhecida, sem aplicação no painel ou na agenda |
| `CSP/consultarSaldo` (DCE) | N1 / desconhecido | Corretor. Campanha, CPF/CNPJ e sucursal | `Saldo`, por campanha/corretor, com situação e disponibilidade | CPF/CNPJ da consulta | **Não faz sentido**. Saldo de verba DCE depende de uma campanha conhecida e não mede produção ou elegibilidade para recompensas do CRM |

`POST /V2/Auth` dá suporte à matriz. N2 em DSV com HTTP 500 e JSON `Result` para corpo vazio. O contrato prevê `client_id`, `client_secret`, `scope`, `grant_type` e um campo obrigatório `token` a esclarecer. O sucesso prevê `access_token`, `token_type` e `expires_in`.

## RE parceiros

Rotas GET sob `/re/v1/seguro/`. Todas estão em **N1**, com erro sem token desconhecido. Os Swaggers publicam hosts de DSV e HML, mas omitem esquema de segurança. O adapter usa bearer por hipótese. Confirmar token próprio ou compartilhado, mTLS e vínculo de `idParceiro` com a assessoria. Os contratos não indicam login de corretor nem `cnpjProvedor` para RE. CPF/CNPJ do documento filtrado pertence ao segurado.

| Rota | Filtros | JSON de sucesso e granularidade | Chave para o Mapa | Decisão e uso no CRM |
|---|---|---|---|---|
| `certificado` | `idParceiro`, tipo/número de documento, bloco, status e header `env` opcional | `requestStatus` e `documentos`, por documento do parceiro | Nenhuma direta. Confirmar associação parceiro–corretora | **Talvez (depende de acesso)**. Carteira RE na ficha se houver cobertura e atribuição por corretora |
| `certificado/parcelas` | Certificado, versão, bloco, status e header `env` opcional | `requestStatus` e `parcelas`, por parcela do certificado | Certificado/versão na carteira RE, se houver atribuição | **Talvez (depende de acesso)**. Parcelas RE na ficha e na agenda se houver atribuição e informação de vencimento útil |
| `parceiro/{idParceiro}/certificado/idCertificado={idCertificado}/produto/idTipoRisco={idTipoRisco}` | Parceiro, certificado, tipo de risco e header `env` opcional | `requestStatus` e `certificado`, por proposta efetivada/certificado | Certificado ligado à carteira RE, se houver atribuição | **Talvez (depende de acesso)**. Detalhe pontual da ficha RE. A rota consulta proposta efetivada |

### Tabelas de referência RE

Sufixos de `/re/v1/seguro/tabelas/`. Valem o nível, o erro sem token e a autenticação da seção RE para cada rota. Todas retornam dados de referência, sem chave para o Mapa. O Swagger indica JSON sem schema onde não consta envelope. A avaliação exclui Análise Comercial RE.

| Rota | Filtro / formato | Decisão e uso no CRM |
|---|---|---|
| `classe-empresarial` | Sem filtro / `requestStatus` e `capitalizacao` a confirmar | **Talvez (depende de acesso)**. Decodificar classe empresarial na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `contatos` | Sem filtro / JSON | **Não faz sentido**. Domínio cadastral ou operacional sem uso nas funções previstas. |
| `dados-classificacao-produtos` | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar classificação de produto na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `dados-classificacao-risco-produtos` | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar classificação de risco na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `dados-cobranca` | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar códigos de cobrança na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `dados-pagamento-cobranca` | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar códigos de pagamento na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `dados-pessoais` | Sem filtro / JSON | **Não faz sentido**. Domínio cadastral ou operacional sem uso nas funções previstas. |
| `dados-pet` | Sem filtro / `requestStatus` e `capitalizacao` a confirmar | **Não faz sentido**. Domínio cadastral ou operacional sem uso nas funções previstas. |
| `dados-socio` | Sem filtro / JSON | **Não faz sentido**. Domínio cadastral ou operacional sem uso nas funções previstas. |
| `documentos` | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar tipos de documento na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `imovel` | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar tipos de imóvel na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `mensagens` | Sem filtro / JSON | **Não faz sentido**. Domínio cadastral ou operacional sem uso nas funções previstas. |
| `motivo-cancelamento` | Header `codigoParceiro` obrigatório / JSON | **Talvez (depende de acesso)**. Decodificar motivos de cancelamento na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `objeto-segurado` | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar objetos segurados na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `objetos-risco` | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar objetos de risco na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `profissao` | Sem filtro / JSON | **Não faz sentido**. Domínio cadastral ou operacional sem uso nas funções previstas. |
| `renda` | Sem filtro / JSON | **Não faz sentido**. Domínio cadastral ou operacional sem uso nas funções previstas. |
| `status-parcela` | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar situações de parcelas na ficha e agenda se a carteira RE for integrada e a resposta usar esses códigos. |
| `status-parcela-cancelamento` | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar situações de parcelas canceladas na ficha se a carteira RE for integrada e a resposta usar esses códigos. |

## Funções do CRM e fontes

PDF do Mapa é a fonte oficial de produção, objetivos, itens e crescimento por corretora, produto e competência. BI complementa, com divergência conhecida no acumulado anual. PremioAceito fornece parcelas por ramo com segurado para a ficha. Para cruzar fontes, priorizar CPF/CNPJ textual do corretor, com zeros à esquerda. Validar CPD com sucursal do corretor antes do uso. Nome truncado a 32 caracteres no PDF/BI é só fallback. Nenhuma consulta avaliada entrega os agregados oficiais do Mapa.

| Função | Fontes e cobertura de API |
|---|---|
| Mapa de produção, ranking, evolução e comparativo | PDF oficial, BI complementar. **Sem API disponível** para realizado, objetivo, itens e crescimento oficial. |
| Segmentação P/M/G | Produção do PDF e regras internas. **Sem API de segmentação**. |
| Agenda inteligente | Renovação em 30 dias via `apolicesRenovar`, parcelas críticas via `parcelas`, pendências via `pendentes`, conforme acesso. Corretora em queda via PDF/BI, **sem API de produção**. |
| Insights com ação sugerida | Regras internas sobre PDF/BI e eventos da agenda. **Sem API de recomendação**. |
| Feedback de visitas | Registro interno. **Sem API Bradesco**. |
| Campanhas | Segmentação e gestão internas. Mapa e renovações podem subsidiar público e gatilhos. **Sem API de gestão de campanhas**. |
| Disparos automáticos | Eventos da agenda, produção e contatos do CRM. Envio à corretora, nunca ao segurado. **Sem API Bradesco de disparo**. |
| Programa de recompensa | Regras internas sobre produção oficial e, se necessário, parcelas por ramo do PremioAceito. **Sem API de recompensa**. |
| Atualização diária | Importar PDF/BI/PremioAceito enquanto a fonte de produção for por arquivo. Auto pode atualizar eventos operacionais conforme acesso e limites. **Sem API disponível para atualização diária do Mapa**. |

## Lacunas para a TI Bradesco

- Habilitar a Schmid como provedor e esclarecer o vínculo entre `cnpjProvedor` e corretoras, a gestão do vínculo e o escopo dos resultados por carteira. Confirmar correspondência de CPF/CNPJ, CPD e sucursal do corretor, inclusive em RE.
- Esclarecer escopo, audiência, expiração e obtenção de tokens por ambiente e produto, o campo `token` em `/V2/Auth` e mTLS após autenticação. Confirmar host, token e escopo do parceiro RE.
- Confirmar se as oito consultas Auto com `autenticacao.usuario/senha` admitem credencial delegada do provedor. Esclarecer erros de credencial, falta de vínculo, ausência de dados e falha funcional no envelope.
- Informar cotas, concorrência, comportamento de throttling e retry. Confirmar paginação, ordenação, tamanho máximo, truncamento e janelas de período. Contagens de resposta e filtro de bloco não documentam paginação.
- Informar horário e frequência de atualização por fonte, fuso, atraso esperado e data de referência para reconciliar snapshots com o Mapa.
- Publicar no gateway o BFF `bspn-bff-cockpit-assessoria` para o escopo da assessoria (`premio-aceito`, `valor-apurado`, `dados-performance`). Solicitar equivalentes RE e Vida e cobertura de objetivos, itens e percentuais oficiais.

## Próximo passo

Em DSV ou HML habilitado, após o Enzo configurar a credencial, validar o fluxo `/V2/Auth` e executar N3 em `parcelas` e `pendentes` com bearer do provedor, `cnpjProvedor` e identificador autorizado de uma corretora vinculada. Validar RE quando a TI confirmar credencial e parceiro. Registrar tipos, nulos, formato, volume e latência, com exemplos sintéticos.

As outras oito consultas Auto publicam `usuario/senha` no corpo. Priorizar renovações e histórico se a TI oferecer autenticação delegada. Qualquer uso de login de corretor depende de aprovação explícita do Enzo.
