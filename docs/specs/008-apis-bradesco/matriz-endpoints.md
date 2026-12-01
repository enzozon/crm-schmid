# Matriz de endpoints Bradesco — spike #37

Avaliação para aprovação do Enzo. **Integrar (condicionado ao N3)** indica prioridade de validação. Cada rota só avança para implantação após cumprir os critérios do N3 abaixo.

- **N1** verifica o contrato OpenAPI. A coluna de mock indica cobertura por `httpx.MockTransport` com JSON sintético em [test_bradesco.py](../../../backend/tests/integracoes/test_bradesco.py).
- **N2** acrescenta sondagem em DSV com POST vazio sem token. As oito consultas sondadas devolveram HTTP 400 com JSON `Result`, sem `WWW-Authenticate`. O resultado não distingue erro de corpo de falha de autenticação. O TLS completou sem certificado de cliente nessa sondagem.
- **N3** ainda pendente para todas as rotas. HML ainda sem sondagem. As colunas de resposta descrevem o sucesso previsto no Swagger, sem amostra autenticada.
- Evidências locais em [contratos.md](contratos.md), [sondagem.md](sondagem.md), [política de credenciais](politica-credenciais.md) e [Swaggers](swaggers/).

Os limites são por rota. A janela indica a cobertura temporal efetivamente disponível. Contagens, filtros de data e blocos não estabelecem paginação, teto de registros ou retenção.

## Auto Individual

Rotas POST sob `/V2/`. Na tabela, `Carteira` representa `WSBL-GerenciaCarteiraCsp/service` e `CSP` representa `WSBL-CotacaoCSP/service`. **Provedor** indica bearer do gateway e os identificadores da consulta. **Corretor** indica o bloco `autenticacao` com `provedor`, `usuario` e `senha`; prever também bearer no gateway, a confirmar para `lista-endossos`, cujo Swagger omite o esquema bearer. A chave da apólice reúne sucursal da apólice, número e item.

| Rota | Evidência | Mock | Paginação | Limite | Janela | Nível / erro sem token | Autenticação / filtros | JSON de sucesso e granularidade | Chave para o Mapa | Decisão e uso no CRM |
|---|---|---|---|---|---|---|---|---|---|---|
| `Carteira/apolicesRenovar` | [Swagger](swaggers/API-ApolicesARenovar.json), [DSV](sondagem.md) | Coberto | desconhecido | desconhecido | desconhecido | N2 / 400 `Result` | Corretor. Sucursal, segurado, placa, chassi, período de vigência e situação | `apolices`, por apólice/item, com fim de vigência e situação | CPF/CNPJ do corretor no envelope, CPD no item | **Talvez (depende de acesso)**. Agenda de renovações em 30 dias e campanhas de renovação dependem de acesso autorizado |
| `Carteira/parcelas` | [Swagger](swaggers/API-ParcelasEmAtraso.json), [DSV](sondagem.md) | Coberto | desconhecido | desconhecido | desconhecido | N2 / 400 `Result` | Provedor. `cnpjProvedor`, CPF/CNPJ do corretor, chave da apólice e `featureToggle` | `parcelas` e contagem, por parcela/item, com vencimento, prazo e criticidade | CPF/CNPJ da consulta. Confirmar código de corretor na resposta | **Integrar (condicionado ao N3)**. Agenda de parcelas críticas, alertas e ficha da corretora |
| `Carteira/pendentes` | [Swagger](swaggers/API-PropostaPendente.json), [DSV](sondagem.md) | Coberto | desconhecido | desconhecido | desconhecido | N2 / 400 `Result` | Provedor. `cnpjProvedor`, CPF/CNPJ do corretor e `featureToggle` no DTO | `propostas`, por proposta, com críticas e situações operacionais | CPF/CNPJ da consulta. Sucursal e número identificam a proposta | **Integrar (condicionado ao N3)**. Agenda e acompanhamento de pendências pela equipe comercial |
| `CSP/historicoApolices` | [Swagger](swaggers/API-ListarApolices-v.json), [DSV](sondagem.md) | Coberto | desconhecido | desconhecido | desconhecido | N2 / 400 `Result` | Corretor. CPD/sucursal, chave da apólice, emissão, início de vigência, situação, produto, proposta, segurado, veículo, identificação e flag de endosso | `historicoApolices` e contagem, por apólice/item, com endosso opcional | CPF/CNPJ e CPD do corretor no resultado | **Talvez (depende de acesso)**. Carteira e situação das apólices na ficha |
| `CSP/parcelas-abertas` | [Swagger](swaggers/API-ParcelasEmAberto.json), [DSV](sondagem.md) | Coberto | desconhecido | desconhecido | desconhecido | N2 / 400 `Result` | Corretor. Chave da apólice | `boletoParcelasAbertas`, por parcela, com valor e vencimento | CPF/CNPJ e CPD do objeto `corretor` | **Talvez (depende de acesso)**. Consulta de parcelas a vencer na ficha por apólice |
| `CSP/listarParcelasApolice` | [Swagger](swaggers/API-ParcelasPorApolice.json), [DSV](sondagem.md) | Coberto | desconhecido | desconhecido | desconhecido | N2 / 400 `Result` | Corretor. Chave da apólice | `boletoParcelas`, por parcela, com situação e dados do pagamento | CPF/CNPJ e CPD do objeto `corretor` | **Talvez (depende de acesso)**. Extrato de parcelas e conciliação pontual na ficha |
| `CSP/historicoApoliceCompleto` | [Swagger](swaggers/API-DetalhesDaApolice2.json), [DSV](sondagem.md) | Coberto | desconhecido | desconhecido | desconhecido | N2 / 400 `Result` | Corretor. Chave da apólice | `apoliceAuto`, por apólice/item, com coberturas, cobrança, prêmio e endossos | Chave da apólice ligada ao histórico | **Talvez (depende de acesso)**. Detalhe pontual da ficha se houver necessidade de campos adicionais e acesso autorizado |
| `Carteira/lista-endossos` | [Swagger](swaggers/API-ListaEndosso2.json), [DSV](sondagem.md) | Coberto | desconhecido | desconhecido | desconhecido | N2 / 400 `Result` | Corretor. Chave da apólice | `endosso`, por endosso, com datas, tipo e alterações | Chave da apólice ligada ao histórico | **Talvez (depende de acesso)**. Auditoria pontual de alterações na ficha |
| `CSP/v2/recuperarCalculo` | [Swagger](swaggers/API-RecuperaCotacaoCSP-v2.json) | Coberto | desconhecido | desconhecido | desconhecido | N1 / desconhecido | Corretor. CPF/CNPJ, CPD, sucursal, modalidade, cotação e item | `RecuperarCotacaoRetornoVo`, por cotação/item | CPF/CNPJ da consulta, CPD/sucursal a confirmar | **Não faz sentido**. Recupera uma cotação conhecida, sem aplicação no painel ou na agenda |
| `CSP/consultarSaldo` (DCE) | [Swagger](swaggers/API-ConsultarSaldoDCE.json) | Coberto | desconhecido | desconhecido | desconhecido | N1 / desconhecido | Corretor. Campanha, CPF/CNPJ e sucursal | `Saldo`, por campanha/corretor, com situação e disponibilidade | CPF/CNPJ da consulta | **Não faz sentido**. Saldo de verba DCE depende de uma campanha conhecida e não mede produção ou elegibilidade para recompensas do CRM |

`POST /V2/Auth` dá suporte à matriz. [Swagger](swaggers/API-Autenticacao.json) e [sondagem DSV](sondagem.md), N2 com HTTP 500 e JSON `Result` para corpo vazio. Mock do adapter sem cobertura para essa rota. Paginação e janela de consulta não se aplicam à emissão do token. Limite desconhecido. O contrato prevê `client_id`, `client_secret`, `scope`, `grant_type` e um campo obrigatório `token` a esclarecer. O sucesso prevê `access_token`, `token_type` e `expires_in`.

## RE parceiros

Rotas GET sob `/re/v1/seguro/`. Todas estão em **N1**, com erro sem token desconhecido. Os Swaggers publicam hosts de DSV e HML, mas omitem esquema de segurança. O adapter usa bearer por hipótese. Confirmar token próprio ou compartilhado, mTLS e vínculo de `idParceiro` com a assessoria. Os contratos não indicam login de corretor nem `cnpjProvedor` para RE. CPF/CNPJ do documento filtrado pertence ao segurado.

| Rota | Evidência | Mock | Paginação | Limite | Janela | Filtros | JSON de sucesso e granularidade | Chave para o Mapa | Decisão e uso no CRM |
|---|---|---|---|---|---|---|---|---|---|
| `certificado` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | `idParceiro`, tipo/número de documento, bloco, status e header `env` opcional | `requestStatus` e `documentos`, por documento do parceiro | Nenhuma direta. Confirmar associação parceiro–corretora | **Talvez (depende de acesso)**. Carteira RE na ficha se houver cobertura e atribuição por corretora |
| `certificado/parcelas` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Certificado, versão, bloco, status e header `env` opcional | `requestStatus` e `parcelas`, por parcela do certificado | Certificado/versão na carteira RE, se houver atribuição | **Talvez (depende de acesso)**. Parcelas RE na ficha e na agenda se houver atribuição e informação de vencimento útil |
| `parceiro/{idParceiro}/certificado/idCertificado={idCertificado}/produto/idTipoRisco={idTipoRisco}` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Parceiro, certificado, tipo de risco e header `env` opcional | `requestStatus` e `certificado`, por proposta efetivada/certificado | Certificado ligado à carteira RE, se houver atribuição | **Talvez (depende de acesso)**. Detalhe pontual da ficha RE. A rota consulta proposta efetivada |

### Tabelas de referência RE

Sufixos de `/re/v1/seguro/tabelas/`. Valem o nível, o erro sem token e a autenticação da seção RE para cada rota. Todas retornam dados de referência, sem chave para o Mapa. O Swagger indica JSON sem schema onde não consta envelope. A avaliação exclui Análise Comercial RE.

| Rota | Evidência | Mock | Paginação | Limite | Janela | Filtro / formato | Decisão e uso no CRM |
|---|---|---|---|---|---|---|---|
| `classe-empresarial` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / `requestStatus` e `capitalizacao` a confirmar | **Talvez (depende de acesso)**. Decodificar classe empresarial na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `contatos` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Não faz sentido**. Domínio cadastral ou operacional sem uso nas funções previstas. |
| `dados-classificacao-produtos` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar classificação de produto na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `dados-classificacao-risco-produtos` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar classificação de risco na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `dados-cobranca` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar códigos de cobrança na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `dados-pagamento-cobranca` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar códigos de pagamento na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `dados-pessoais` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Não faz sentido**. Domínio cadastral ou operacional sem uso nas funções previstas. |
| `dados-pet` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / `requestStatus` e `capitalizacao` a confirmar | **Não faz sentido**. Domínio cadastral ou operacional sem uso nas funções previstas. |
| `dados-socio` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Não faz sentido**. Domínio cadastral ou operacional sem uso nas funções previstas. |
| `documentos` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar tipos de documento na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `imovel` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar tipos de imóvel na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `mensagens` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Não faz sentido**. Domínio cadastral ou operacional sem uso nas funções previstas. |
| `motivo-cancelamento` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Header `codigoParceiro` obrigatório / JSON | **Talvez (depende de acesso)**. Decodificar motivos de cancelamento na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `objeto-segurado` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar objetos segurados na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `objetos-risco` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar objetos de risco na ficha se a carteira RE for integrada e a resposta usar esses códigos. |
| `profissao` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Não faz sentido**. Domínio cadastral ou operacional sem uso nas funções previstas. |
| `renda` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Não faz sentido**. Domínio cadastral ou operacional sem uso nas funções previstas. |
| `status-parcela` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar situações de parcelas na ficha e agenda se a carteira RE for integrada e a resposta usar esses códigos. |
| `status-parcela-cancelamento` | [Swagger](swaggers/API_RE_v2_3_22.json) | Coberto | desconhecido | desconhecido | desconhecido | Sem filtro / JSON | **Talvez (depende de acesso)**. Decodificar situações de parcelas canceladas na ficha se a carteira RE for integrada e a resposta usar esses códigos. |

## Funções do CRM e fontes

PDF do Mapa é a fonte oficial de produção, objetivos, itens e crescimento por corretora, produto e competência. BI complementa, com divergência conhecida no acumulado anual. PremioAceito fornece parcelas por ramo com segurado para a ficha. Para cruzar fontes, priorizar CPF/CNPJ textual do corretor, com zeros à esquerda. Validar CPD com sucursal do corretor antes do uso. Nome truncado a 32 caracteres no PDF/BI é só fallback. A cobertura de API abaixo se restringe às rotas avaliadas neste spike.

| Função | Fontes e cobertura de API |
|---|---|
| Mapa de produção, ranking, evolução de produção e comparativo | PDF oficial do Mapa, com BI complementar. As rotas avaliadas não fornecem realizado, objetivo, itens e crescimento oficiais. |
| Série de Prêmio Aceito (PA) por competência | XLS PremioAceito, com parcelas por ramo. A série tem fonte e métrica próprias. |
| Segmentação P/M/G | Produção do PDF e regras internas. |
| Agenda inteligente | Renovação em 30 dias via `apolicesRenovar`, parcelas críticas via `parcelas`, pendências via `pendentes`, conforme acesso e critérios do N3 para parcelas e pendências. Corretora em queda via PDF/BI. **sem API de produção**. |
| Insights com ação sugerida | Regras internas sobre PDF/BI e eventos da agenda. |
| Feedback de visitas | Registro interno. |
| Campanhas | Segmentação e gestão internas. Mapa e renovações podem subsidiar público e gatilhos. |
| Disparos automáticos | Eventos da agenda, produção e contatos do CRM. Envio à corretora, nunca ao segurado. |
| Programa de recompensa | Regras internas sobre produção oficial e, se necessário, parcelas por ramo do PremioAceito. |
| Atualização diária | Importar PDF/BI/PremioAceito enquanto a fonte de produção for por arquivo. Auto pode atualizar eventos operacionais conforme acesso e limites. |

## Lacunas para a TI Bradesco

- Habilitar a Schmid como provedor e esclarecer o vínculo entre `cnpjProvedor` e corretoras, a gestão do vínculo e o escopo dos resultados por carteira. Confirmar correspondência de CPF/CNPJ, CPD e sucursal do corretor, inclusive em RE.
- Esclarecer escopo, audiência, expiração e obtenção de tokens por ambiente e produto, o campo `token` em `/V2/Auth` e mTLS após autenticação. Confirmar host, token e escopo do parceiro RE.
- Confirmar se as oito consultas Auto com `autenticacao.usuario/senha` admitem credencial delegada do provedor. Esclarecer erros de credencial, falta de vínculo, ausência de dados e falha funcional no envelope.
- Informar cotas, concorrência, comportamento de throttling e retry. Confirmar paginação, ordenação, tamanho máximo, truncamento e janelas de período. Contagens de resposta e filtro de bloco não documentam paginação.
- Informar horário e frequência de atualização por fonte, fuso, atraso esperado e data de referência para reconciliar snapshots com o Mapa.
- Publicar no gateway o BFF `bspn-bff-cockpit-assessoria` para o escopo da assessoria (`premio-aceito`, `valor-apurado`, `dados-performance`). Solicitar equivalentes RE e Vida e cobertura de objetivos, itens e percentuais oficiais.

## Critérios do N3 para integração

- **Atribuição por corretora.** Usar duas corretoras de teste vinculadas, com registros distintos, e uma sem vínculo. Conferir a atribuição pelo identificador autorizado e verificar que as consultas não retornam registros de outra carteira. Se o identificador vier apenas do filtro da consulta, comprovar o isolamento pelo conjunto controlado e pela consulta sem vínculo.
- **Cobertura temporal.** Medir a janela disponível e a defasagem de atualização. Conferir os registros nas bordas do horizonte operacional da agenda, incluindo parcelas vencidas elegíveis e propostas ainda pendentes. A janela precisa cobrir esse horizonte, com critérios de vencimento e situação confirmados.
- **Completude sob limites.** Identificar paginação, ordenação e cotas e reconciliar identificadores e contagens com uma referência autorizada do mesmo recorte. Conferir resposta vazia, volume acima do tamanho de página ou teto e ausência de perdas, duplicatas ou truncamento silencioso. Em parcelas, validar vencimento e significado da criticidade. Em pendentes, validar situações e críticas acionáveis. Demonstrar que a coleta cabe nas cotas da frequência prevista.
- Registrar resultado e lacunas separadamente para cada rota, apenas com exemplos sintéticos. Manter a integração condicionada se algum critério ficar sem comprovação.

## Próximo passo

Em DSV ou HML habilitado, após o Enzo configurar a credencial, validar o fluxo `/V2/Auth` e executar N3 em `parcelas` e `pendentes` com bearer do provedor, `cnpjProvedor` e identificador autorizado de uma corretora vinculada. Validar RE quando a TI confirmar credencial e parceiro. Registrar tipos, nulos, formato, volume e latência, com exemplos sintéticos.

As outras oito consultas Auto publicam `usuario/senha` no corpo. Priorizar renovações e histórico se a TI oferecer autenticação delegada. Qualquer uso de login de corretor depende de aprovação explícita do Enzo.
