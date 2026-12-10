# Metas: configuração

### GET /metas/configuracao

Retorna a configuração funcional de Metas e Ponto do tenant: pessoas internas com código comercial e indicação de editor, catálogo de seguradoras, vigências de ponto, acumulado e carteira de produtos (com histórico completo), aliases de seguradora para a importação e datas do programa (todas as versões; a vigente é a mais recente por chave).

**Acesso.** Usuário interno com `editor_metas_ponto` ou com código comercial ativo. Os demais recebem `403`.

**Resposta.** `200` · `Configuracao` com `editor`, `codigo_comercial` (da própria sessão), `pessoas`, `seguradoras`, `vigencias`, `aliases` (`do_tenant = false` indica alias global) e `datas`.

### PATCH /metas/configuracao

O editor encerra vigências (`vigencias_encerrar`: `id` e `active_until`), cria vigências (`vigencias_novas`: `tipo` `ponto`, `acumulado` ou `produto`, `usuario_id`, `seguradora_codigo`, `produto`, `active_from` e `active_until` opcional), remove ou cria aliases (`aliases_novos`: o alias é normalizado sem acento, minúsculo e só com letras e dígitos) e acrescenta datas do programa (`datas`: `inicio_programa`, `inicio_ponto`, `referencia_recorrencia`). Tudo ocorre numa transação, e a resposta traz a configuração atualizada.

**Acesso.** Somente `editor_metas_ponto` (`403` para os demais). `editor_metas_ponto`, `codigo_comercial` e `comercial_ativo` não são editáveis pela API: campos fora do contrato recebem `422`. A concessão é feita só pelo operador com `python -m app.cli metas-vincular-usuario`.

**Erros.**
- `404` · Vigência ou alias inexistente ou de outro tenant.
- `409` · Vigência sobreposta para a mesma pessoa e chave, alteração de período já encerrado no passado ou alias repetido.
- `422` · Pessoa de outro tenant, seguradora fora do catálogo, combinação inválida de tipo e campos, acumulado ou produto para quem não tem código comercial ativo.

**Efeitos.** Vigências guardam autor e data. Ao encerrar uma vigência, o servidor registra quem encerrou. Nada é apagado: desabilitar uma pessoa preserva os períodos anteriores.

**Exemplo fictício de requisição.**

```http
PATCH /api/metas/configuracao HTTP/1.1
Host: crm.tschmid.com.br
Origin: https://crm.tschmid.com.br
X-Requested-With: crm
Cookie: __Host-crm_sessao=<sessão fictícia>
Content-Type: application/json

{"vigencias_novas": [{"tipo": "ponto", "usuario_id": "11111111-1111-4111-8111-111111111111", "active_from": "2026-11-01"}], "datas": {"inicio_programa": "2026-11-01"}}
```

## Regras de negócio

Um usuário é responsável de carteira quando está ativo, não pendente, não é de sistema e tem código comercial ativo, seja qual for o papel. Na transição, o papel `comercial` sem vínculo de metas também é aceito; com vínculo, vale só o código ativo. O sentinela "A distribuir" continua como fallback na promoção do cadastro.

Specs do módulo.

- [021 · Metas e Ponto](../specs/021-metas-e-ponto.md)
- [021a · Modelo e acesso](../specs/021a-modelo-e-acesso.md)

## Metas e produção

Os valores financeiros das metas e do relatório são inteiros em centavos. A data de referência segue o relógio do banco em São Paulo. As consultas aceitam `competencia` (primeiro dia do mês), `data`, `periodo` (`dia`, `semana` ou `mes`). Um marco semanal financeiro acumula do início do mês até a data consultada.

### GET /metas/minhas

Metas, produção por produto, recorrências e desafios do titular na competência atual por padrão. Exige código comercial ativo.

### GET /metas/equipe

Resultados por titular na competência atual, com filtros opcionais de `usuario_id` e `seguradora`. `comissao` contém o valor mensal na linha do titular e em todas as linhas para o editor. Nas demais linhas o campo vale `null`.

### GET /metas/historico

Consulta os mesmos resultados e filtros da equipe em uma data de referência. A resposta inclui a competência e seu estado.

### GET /metas/relatorio

Abre no mês anterior e aceita os filtros da equipe. No primeiro dia do mês o anterior está em fechamento. O realizado inclui estornos. A comissão tem piso zero e usa o total mensal do titular antes do filtro por seguradora.

### POST /metas/metas

O editor cria a revisão de um titular e seguradora com competência aberta ou futura, valor mensal e divisor diário. A resposta contém o identificador da revisão. O alvo do quarto marco assume o valor mensal por padrão.

### PATCH /metas/metas/{id}

O titular ou editor altera os valores da revisão aberta. Para editar uma meta herdada, envie a `competencia` aberta no corpo. O servidor cria uma revisão nesse mês e preserva a anterior. Alterar diretamente uma revisão encerrada retorna `409`.

### DELETE /metas/metas/{id}

O editor inativa a revisão aberta. Para inativar uma meta herdada, informe a `competencia` aberta na query. A inativação interrompe a herança dessa meta nos meses seguintes.

### POST /metas/desafios

O editor informa titular, tipo, alvo e janela inclusiva. Desafios de venda usam centavos e descontam o saldo inicial tardio do progresso.

### PATCH /metas/desafios/{id}

O editor altera prazo e alvo. A trilha conserva antes, depois, ator e instante. A consulta recalcula o progresso na nova janela.

### DELETE /metas/desafios/{id}

O editor cancela o desafio e preserva os eventos. Novos eventos recebem `409`.

### POST /metas/atividades

O comercial lança atividade própria entre o início do mês e hoje. Contatos e visitas exigem corretora. Para um desafio, envie também `desafio_id`. O servidor verifica tipo, titular e prazo.

### DELETE /metas/atividades/{id}

Exclui uma atividade própria do mês aberto. Datas encerradas retornam `409`.

### GET /metas/importacoes/modelo

Entrega um CSV estático de exemplo em UTF-8, separado por ponto e vírgula.

### POST /metas/importacoes

Envie multipart com `arquivo` e, opcionalmente, `aba`, `cabecalho` (linha a partir de 1) e `colunas` (objeto JSON do nome canônico para o título de origem). CSV admite 1 MiB e XLSX admite 5 MiB. A prévia comporta de 1 a 5.000 vendas e expira após uma hora. O modelo antigo de cinco colunas preserva o produto na atualização.

### POST /metas/acumulados

Abre prévia de uma fotografia de produção. Informe seguradora, data e objeto `produtos` com 1 a 100 pares de nome e valor decimal em reais. Para `origem=mapa` inclua `total_mapa`. Exige vigência de acumulado na data do corte.

### POST /metas/importacoes/{id}/confirmar

Confirma o lote do próprio usuário em uma transação e devolve contagens de novos, alterados e iguais. Prévia expirada ou alheia retorna `404`. Na virada do mês apenas hoje e ontem estão abertos para vendas e acumulado. A confirmação revalida a data anterior de vendas alteradas e a exclusividade de origem por mês, titular e seguradora.
