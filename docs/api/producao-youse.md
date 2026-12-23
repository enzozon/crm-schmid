# Youse: produção mensal

Números mensais da assessoria no portal da Youse, conforme a [spec 055](../specs/055-producao-youse.md). O CRM não acessa o portal: recebe o pacote gerado pelo coletor em [`bots/youse`](../../bots/youse/README.md).

Valores em reais. Apólices ativas é estoque; no ano, vale o último mês. Só gestor acessa. Os números não têm prazo de guarda; os relatórios originais ficam por pelo menos 5 anos a partir da coleta.

### GET /producao/youse

Devolve `meses` (os ativos, em ordem), `anos` (acumulado, do mais novo ao mais antigo), `coletado_em` e `previas`: meses que não conferiram depois do último ativo, com os códigos em `regras_falhas`.

`avisos` traz códigos como `linhas_fora_do_card:vendas:1`: o portal contou menos linhas que o relatório e a diferença foi explicada por linhas inteiras.

### POST /producao/youse/coletas

Multipart, campo `arquivo`: o ZIP `pacotes/youse-AAAAMMDD-HHMMSS.zip` do coletor, até 10 MB. Confere os hashes e refaz a conferência antes de gravar. Tudo entra ou nada entra.

Devolve `repetida` e a situação de cada mês: `ativo`, `previa` (não conferiu) ou `substituido` (o mês em uso é mais novo ou mais completo). 409: pacote de outra assessoria. 413: arquivo acima de 10 MB. 422: pacote inválido, alterado, com data futura, acima de 32 MB descompactado ou com relatório fora do formato conhecido.

### GET /producao/youse/coletas

Catálogo de todas as coletas, da mais nova para a mais antiga, com quem importou e a situação de cada mês.

### GET /producao/youse/meses/{ident}/{tipo}.csv

O relatório original do portal, sem alteração; `tipo` é `vendas` ou `cancelamentos`. Tem número de apólice, por isso cada download fica na auditoria da produção. Relatório excluído depois do prazo: 404.

## Importar pelo operador

```bash
uv run python -m app.cli importar-youse youse-20261221-170904.zip --tenant <id>
```

Sai 0 (publicado), 5 (repetido), 6 (algum mês em prévia), 1 (recusado) ou 2 (configuração).
