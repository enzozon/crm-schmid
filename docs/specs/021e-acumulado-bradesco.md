# Spec 021e — C5 · Acumulado Bradesco pela coleta existente

Rascunho crítico da #33 · Codex · 09/12/2026. Depende da C4, do serviço de acumulados da C2 e da [coleta 016](016-coleta-bradesco.md). Executor CRM integra; operador acompanha coletas e gestor confere os totais.

## Origem e integração

A fila em `backend/app/producao/coletas.py` agenda um pedido por tenant; o operador da 016 coleta, normaliza e publica em Produção. O resumo da fila informa o resultado operacional. Para Metas, consumir os **dados do Mapa publicado**, com referência “Dados até”, período mês e realizado por produto. O tipo LinhaGrupo em `importadores/modelos.py` distingue mês/ano e linha Total. Validar que a fonte/segmentação cobre a Visão Assessoria do upload; mostrar divergência se um produto não tiver correspondência. Usar Total para conferência sem somá-lo aos produtos. Prêmio Aceito é outra fonte.

1. Vincular tenant, seguradora e comercial habilitado (inicialmente Bradesco/Lucas). Serviço com identidade técnica limitada ao vínculo registra ID da importação publicada, corte e origem. As permissões para disparar coleta continuam no módulo Produção.
2. Transformar publicação completa em leitura por data/produto. Usar regras da C2 para moeda, chave de produto, exclusão mútua, trava e substituição integral. Reprocessar a mesma publicação é idempotente. Revisão publicada para o mesmo corte substitui valores e recalcula os deltas afetados. Ordenar revisões para impedir que retry atrasado restaure valores antigos.
3. Prévia, coleta com falha, login pendente, referência ausente ou segmentos incompletos deixam vigente a última leitura confirmada e aparecem como pendência. Sem novidade não cria movimento.

## Conferência e ativação

Por uma semana completa, manter o upload manual como fonte ativa e comparar o automático em área de conferência, sem dupla contagem. Alinhar pela data de corte e competência; conferir centavos por produto, total, saldo inicial, movimentos líquidos e efeito na comissão. Se faltar contraparte para um corte ou a coluna mensal divergir, continuar no manual e repetir a conferência após corrigir o mapeamento.

**Pronto quando** a semana conciliada estiver documentada sem diferença inexplicada e o gestor validar a troca. Só então desligar o upload manual para o vínculo Bradesco validado. Preservar CSV/Excel das outras seguradoras. Ensaiar com dados fictícios reenvio, leitura tardia, queda do acumulado, mês novo e falha de coleta. Para voltar ao manual, pausar a alimentação automática e conferir o último corte publicado antes de aceitar novo arquivo.
