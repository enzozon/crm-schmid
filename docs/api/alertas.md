# Alertas comerciais Bradesco

O gestor e o administrativo consultam todos os alertas do tenant. O comercial consulta sua carteira. Alertas de corretoras sem responsável aparecem para a gestão. A sessão do corretor externo recebe 403.

### GET /alertas

Filtra por `situacao`, `tipo`, `urgencia`, `competencia` (primeiro dia do mês) e `responsavel_id` (gestor e administrativo). A paginação usa `limite` (padrão 50, máximo 200) e `offset` (padrão 0). Retorna `{itens, total}`; o total conta todos os registros filtrados. Os alertas de urgência alta vêm primeiro, com o vencimento mais próximo no topo. Cada item inclui a corretora e, se atribuído, o responsável com identificador e nome. O prêmio, a variação, a configuração aplicada e os códigos registrados acompanham a situação do alerta.

### GET /alertas/resumo

Retorna `{por_tipo, urgencia_alta}` com os alertas em situação `aberto` visíveis na sessão. Tipos com zero abertos ficam ausentes de `por_tipo`.

### PATCH /alertas/{id}

O gestor e o comercial responsável podem marcar um alerta aberto como `visto`. A partir de `visto`, podem marcar como `tratado`, com `acao` igual a `ligou`, `visitou`, `enviou_proposta` ou `outro`, ou como `descartado`, com `motivo` igual a `sazonal`, `ja_em_tratativa`, `corretora_encerrada`, `dado_errado` ou `outro`. Envie cada campo só na situação correspondente. Retorna o alerta atualizado. Um alerta fora da carteira recebe 404, transição inválida recebe 409 e campos inválidos recebem 422.

### GET /alertas/limiares

Retorna os limiares configurados para o tenant, inclusive os tipos desativados enquanto aguardam relatório.

### PUT /alertas/limiares/{tipo}

O gestor envia `ativo` e os campos de configuração que se aplicam ao tipo. Envie `janela_meses` de 1 a 24 para ativar parada, ou `limiar` (fração de 0 a 1) e `base_minima` não negativa para ativar queda. Campos omitidos conservam os valores atuais. Configuração inválida recebe 422. Ativar um tipo sem fonte recebe 409. A alteração devolve o limiar gravado e registra os valores anteriores e novos na auditoria.

### POST /alertas/recalcular

O gestor pode enviar `{"competencia":"AAAA-MM-01"}` ou omitir a competência para calcular o último mês fechado com Prêmio Aceito ativo. O mês fecha no dia 10 do mês seguinte, no fuso de São Paulo. A resposta informa `gerados`, `atualizados` e `resolvidos`. Cálculo simultâneo do mesmo tenant recebe 409. A publicação de produção também recalcula os alertas na transação de publicação.

O operador pode rodar `python -m app.cli alertas-gerar --tenant <id> [--competencia AAAA-MM]` no backend.
