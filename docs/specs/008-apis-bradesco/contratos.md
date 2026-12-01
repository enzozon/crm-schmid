# Contratos de consulta Bradesco — spike #37, nível 1

Contratos públicos OpenAPI 3.0 validados com `uv run --with openapi-spec-validator`.
Os 13 arquivos em [swaggers/](swaggers/) vieram do diretório público
[dist do portal](https://www.bradescoseguros.com.br/portalapis/Portal/dist/).
O índice de [apólices Auto](https://www.bradescoseguros.com.br/portalapis/Portal/api/auto/apolices.html)
usa o nome `API-DetalhesDaApolice2.json`. Ambos ele e
`API-ListaEndosso2.json` responderam HTTP 200 com YAML, convertido para JSON.
Três arquivos tinham BOM UTF-8. A URL tentativa `API-Auth.json` devolveu 404.
O [índice de autenticação](https://www.bradescoseguros.com.br/portalapis/Portal/api/auto/autenticacao.html)
aponta para `API-Autenticacao.json`. Os índices
[RE Consultas](https://www.bradescoseguros.com.br/portalapis/Portal/api/residencial/consulta.html)
e [RE completo](https://www.bradescoseguros.com.br/portalapis/Portal/api/residencial/apiscompletas.html)
apontam para `Consultas_v2_3_4.json` e `API_RE_v2_3_22.json`.

Os testes exercitam somente consultas via `httpx.MockTransport`, com dados gerados
do schema. As respostas Pydantic tipam o envelope e preservam objetos internos
como JSON. O cliente recebe origem HTTPS e bearer token, aplica uma lista de hosts
não produtivos e desativa redirects. Use uma origem sem path, como
`https://sauto.hml.bradescoseguros.com.br`. RE publica `parceiros.tu.digiseg.com.br`
(DSV) e `parceiros.th.digiseg.com.br` (HML), os únicos hosts aceitos para RE. Os contratos RE incluem `env` opcional
em alguns GETs. O spike usa o host para selecionar o ambiente e omite o header.

## Campos dos contratos

| Rota | Filtros e parâmetros publicados | Resposta 200 |
|---|---|---|
| `/V2/WSBL-GerenciaCarteiraCsp/service/apolicesRenovar` | autenticacao (provedor, usuario, senha); filtros (sucursal, nomeSegurado, cpfCnpjSegurado, placa, chassi, periodoVigencia, situacaoApolice) | cpfCnpjCorretor; apolices (sucursalApolice, ramoApolice, ciaApolice, numeroApolice, itemApolice, corretor, dataFimVigencia, veiculo, situacaoRenovacao, segurado); mensagemErro (cdErro, dsErro, cdSQLCode, dsPrograma) |
| `/V2/WSBL-GerenciaCarteiraCsp/service/parcelas` | cnpjProvedor; cpfCnpjCorretor; featureToggle; chaveApolice (sucursalApolice, numeroApolice, itemApolice) | parcelas (corretor, segurado, idParcela, sucursal, apolice, item, endosso, prestacao, pagamento, premio, vencimento, dataLimite, vigAjustada, criticidade, ramoSeguro, companhiaSeguradora, parcSistemaCobranca, dvParcSistemaCobranca, modalidade, agenciaProdutora, historicoEmail, outrasParcelas, sinistro, apoliceEmCancelamento); qtdeParcelas; situacaoSistemas (sistemasDisponiveis, mensagem); mensagemErro (cdErro, dsErro, cdSQLCode, dsPrograma) |
| `/V2/WSBL-GerenciaCarteiraCsp/service/pendentes` | propostasPendentesRequestDTO (cnpjProvedor, cpfCnpjCorretor, featureToggle) | propostas (proponente, vigencia, sucursal, agencia, numProposta, tpProposta, origem, modalidade, veiculo, vencimento, cartao, debito, criticas, statusVistoria, statusRastreador, statusRetificacao, statusLivelo); mensagemErro (cdErro, dsErro, cdSQLCode, dsPrograma) |
| `/V2/WSBL-CotacaoCSP/service/historicoApolices` | autenticacao (provedor, usuario, senha); filtros (flagEndosso, nomeSegurado, cpfCnpjSegurado, placaVeiculo, chassiVeiculo, chaveApolice, corretor, periodoEmissao, periodoInicioVigencia, codigoIdentificacao, situacaoApolice, codigoProduto, proposta) | qtdApolices (qtdApolices, mensagem); historicoApolices (flagEndosso, placaVeiculo, sucursalApolice, ciaApolice, ramoApolice, numeroApolice, itemApolice, proposta, dataEmissao, dataInicioVigencia, dataFimVigencia, codigoCpdCorretor, nomeSegurado, chassiVeiculo, cpfCnpjSegurado, cpfCnpjCorretor, codigoIdentificacao, statusApolice, codigoProduto, nomeProduto, descricaoStatusApolice, motivoEncerramento); mensagemErro (cdErro, dsErro) |
| `/V2/WSBL-CotacaoCSP/service/parcelas-abertas` | autenticacao (provedor, usuario, senha); chaveApolice (sucursalApolice, numeroApolice, itemApolice) | segurado (nomeSegurado, cpfCnpjSegurado, email, telefones); corretor (cpdCorretor, nomeCorretor, cpfCnpjCorretor, email, telefones); apolice (numeroProposta, codigoSucursal, cia, ramo, numeroApolice, numeroItem, especie, placaVeiculo); boletoParcelasAbertas (numeroDaParcela, valorTotalParcela, dataGeracao, dataVencimento, dgRef) |
| `/V2/WSBL-CotacaoCSP/service/listarParcelasApolice` | autenticacao (provedor, usuario, senha); chaveApolice (sucursalApolice, numeroApolice, itemApolice) | segurado (nomeSegurado, cpfCnpjSegurado, email, telefones); corretor (cpdCorretor, nomeCorretor, cpfCnpjCorretor, email, telefones); apolice (numeroProposta, codigoSucursal, cia, ramo, numeroApolice, numeroItem, especie, placaVeiculo); boletoParcelas (numeroDaParcela, valorTotalParcela, dataGeracao, dataVencimento, dataPagamento, valorPagamento, codigoSituacao, descSituacao, formaPagto, codigoBoleto); mensagemErro (cdErro, dsErro) |
| `/V2/WSBL-CotacaoCSP/service/historicoApoliceCompleto` | autenticacao (provedor, usuario, senha); chaveApolice (sucursalApolice, numeroApolice, itemApolice) | apoliceAuto (codigoCia, codigoSucursal, codigoRamo, numeroApolice, numeroItem, numeroProposta, codigoModalidade, descricaoTipoSeguro, dataInicioVigencia, dataFimVigencia, dataVigenciaAjustada, dataEmissao, indicadorAutoResidencial, indicadorFuncionario, numeroProcessoSusep, situacaoApolice, segurado, proprietario, condutor, veiculo, risco, coberturas, clausulas, cobranca, renovacao, demonstrativoPremio, endossos); mensagemErro (cdErro, dsErro) |
| `/V2/WSBL-GerenciaCarteiraCsp/service/lista-endossos` | autenticacao (provedor, usuario, senha); apolice (codigoSucursal, numero, item) | codSucursal; numero; item; endosso (numero, dataInicioVigencia, dataRealizada, alteracoes, numeroProposta, dataEfetivacaoProposta, tipoEndosso, descricaoTipoEndosso) |
| `/V2/WSBL-CotacaoCSP/service/v2/recuperarCalculo` | autenticacao (provedor, usuario, senha); buscaCotacaoVo (cdCorretor, nuCpfCnpjCorretor, cdModalidade, cdSucursal, nuCotacao, cdItem) | RecuperarCotacaoRetornoVo (listaMensagemErroVo, cotacao, mensagens) |
| `/V2/WSBL-CotacaoCSP/service/consultarSaldo` | autenticacao (provedor, usuario, senha); consulta (codigoCampanha, cpfCnpjCorretor, codigoSucursal) | Saldo (valor, situacao, isDisponivel, tipoAcaoVendaEnum, errors) |
| `/re/v1/seguro/certificado` | env, idParceiro, tipoDocumento, numeroDocumento, numeroBloco, status | requestStatus, documentos |
| `/re/v1/seguro/certificado/parcelas` | env, idCertificado, versaoDocumento, numeroBloco, status | requestStatus, parcelas |
| `/re/v1/seguro/parceiro/{idParceiro}/certificado/idCertificado={idCertificado}/produto/idTipoRisco={idTipoRisco}` | idParceiro, idCertificado, idTipoRisco, env | requestStatus, certificado |

## Granularidade, chaves e uso no CRM

Os contratos de consulta acima não publicam cursor, número de página, tamanho
máximo de lote ou rate limit. `qtdeParcelas` e `qtdApolices` são contagens de
resposta. Confirmar truncamento, escopo dos resultados, limites e atualização com a TI.

| Consulta | Granularidade | Chave candidata para o Mapa e decisão para a matriz |
|---|---|---|
| Apólices a renovar | Apólice/item | `cpfCnpjCorretor` no envelope e CPD no item. Útil para agenda e renovação não cotada. O Swagger exige autenticação do corretor e oferece sucursal, vigência e situação. |
| Parcelas em atraso | Parcela/item | `cpfCnpjCorretor` da consulta e `parcelas[].corretor.codigo` a confirmar. Serve a alertas de cobrança por corretora. Depende de vínculo provedor–corretora. |
| Propostas pendentes | Proposta | CPF/CNPJ do corretor vem do filtro. Usar sucursal e número para identificar a proposta. Serve a follow-up do comercial, com vínculo provedor–corretora. |
| Histórico de apólices | Apólice/item, com endosso opcional | CPF/CNPJ do corretor e CPD no resultado. O filtro aceita CPD + sucursal do corretor e intervalo de emissão ou início de vigência. Pode medir carteira ativa e cancelamentos. |
| Parcelas em aberto | Parcela de apólice/item | CPF/CNPJ e CPD no objeto `corretor`. Complementa a ficha da corretora. A sucursal da apólice identifica a apólice. |
| Parcelas por apólice | Parcela de apólice/item | CPF/CNPJ e CPD no objeto `corretor`. Inclui situação, pagamento e vencimento para a ficha da corretora. |
| Detalhes da apólice | Apólice/item | Relacionar pela chave da apólice obtida no histórico. O envelope de detalhes não fornece chave direta de corretor. Preferir o histórico para formar carteira e limitar dados pessoais acessados. |
| Lista de endossos | Endosso da apólice/item | Relacionar ao histórico por sucursal, apólice e item. A URL base publicada já termina em `lista-endossos`; o adapter usa o segmento uma vez. Útil para auditoria pontual. |
| Recuperar cálculo | Cotação/item | Filtro com número da cotação, CPF/CNPJ, CPD e sucursal. Consulta pontual com pouca utilidade para a matriz. |
| Saldo DCE | Saldo da campanha para o corretor | Identificado por campanha, CPF/CNPJ e sucursal na requisição. Baixa prioridade para a assessoria. |
| Certificados RE | Documento do parceiro | `idParceiro` delimita o parceiro. Documento usado no filtro refere-se ao segurado. Sem chave direta de corretora. |
| Parcelas de certificado RE | Parcela do certificado | Chave indireta pelos identificadores do certificado e versão. Sem chave direta de corretora. |
| Detalhe de proposta RE efetivada | Certificado/proposta efetivada | Parceiro + certificado + tipo de risco. Sem chave direta de corretora. |
| Tabelas RE | Domínio de referência | Sem vínculo com o Mapa. Podem decodificar dados se houver integração RE. |

Normalizar CPF/CNPJ como identificador textual, preservando zeros à esquerda.
Confirmar a correspondência de CPD com sucursal do **corretor**, pois a sucursal
da apólice tem função própria. CPF/CNPJ de segurado ou de proponente tem
finalidade distinta. Estes endpoints não publicam realizado, objetivo nem
crescimento por corretora. A fonte candidata do Mapa continua sendo o BFF
`bspn-bff-cockpit-assessoria`, sujeito à publicação e ao escopo da assessoria.

## Tabelas RE por rota

Todos os nomes abaixo são sufixos de `GET /re/v1/seguro/tabelas/`.
Nenhuma dessas rotas publica filtro de período, paginação ou limites.
O envelope é JSON sem schema salvo quando indicado.

| Tabela | Campos/estrutura publicados | Filtro |
|---|---|---|
| `classe-empresarial` | `CapitalizacaoResponse` (`requestStatus`, `capitalizacao`), confirmar com TI | Nenhum |
| `contatos` | JSON sem schema | Nenhum |
| `dados-classificacao-produtos` | JSON sem schema | Nenhum |
| `dados-classificacao-risco-produtos` | JSON sem schema | Nenhum |
| `dados-cobranca` | JSON sem schema | Nenhum |
| `dados-pagamento-cobranca` | JSON sem schema | Nenhum |
| `dados-pessoais` | JSON sem schema | Nenhum |
| `dados-pet` | `CapitalizacaoResponse` (`requestStatus`, `capitalizacao`), confirmar com TI | Nenhum |
| `dados-socio` | JSON sem schema | Nenhum |
| `documentos` | JSON sem schema | Nenhum |
| `imovel` | JSON sem schema | Nenhum |
| `mensagens` | JSON sem schema | Nenhum |
| `motivo-cancelamento` | JSON sem schema | codigoParceiro (header obrigatório) |
| `objeto-segurado` | JSON sem schema | Nenhum |
| `objetos-risco` | JSON sem schema | Nenhum |
| `profissao` | JSON sem schema | Nenhum |
| `renda` | JSON sem schema | Nenhum |
| `status-parcela` | JSON sem schema | Nenhum |
| `status-parcela-cancelamento` | JSON sem schema | Nenhum |

## Autenticação Auto

`POST /V2/Auth` está documentado para obtenção do bearer token. O schema público
marca `grant_type`, `scope`, `client_id`, `client_secret` e `token` como obrigatórios.
O sucesso retorna `access_token`, `token_type` e `expires_in`. Confirmar o papel do
campo `token` e o fluxo de credenciais no onboarding. A aquisição de token fica
fora do adapter de consulta.

## Exemplos sintéticos nos Swaggers

| Arquivo | Valores substituídos |
|---|---:|
| `API-ApolicesARenovar.json` | 7 |
| `API-Autenticacao.json` | 0 |
| `API-ConsultarSaldoDCE.json` | 1 |
| `API-DetalhesDaApolice2.json` | 13 |
| `API-ListaEndosso2.json` | 0 |
| `API-ListarApolices-v.json` | 7 |
| `API-ParcelasEmAberto.json` | 9 |
| `API-ParcelasEmAtraso.json` | 7 |
| `API-ParcelasPorApolice.json` | 9 |
| `API-PropostaPendente.json` | 5 |
| `API-RecuperaCotacaoCSP-v2.json` | 14 |
| `API_RE_v2_3_22.json` | 99 |
| `Consultas_v2_3_4.json` | 11 |
