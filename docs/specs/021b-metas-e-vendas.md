# Spec 021b — C2 · Metas, atividades, importação e comissão

Rascunho crítico da #33 · Codex · 09/12/2026. Depende da C1. Executor CRM implementa cálculos e importação. Claude entrega as cinco telas de Metas.

## Entrega

1. Aplicar a matriz de paridade da [021](021-metas-e-ponto.md) no serviço. Persistir revisões de metas por mês, atividades e desafios com prazo. Edição própria e gestão por editor respeitam competência e autoria. Expor relatório filtrável com detalhe por produto, consolidado de equipe e histórico.
2. Adaptar leitura e normalização de arquivos em `backend/app/producao/importadores/`. Os leitores BI XLSX, Mapa PDF e prêmio aceito XLS têm contratos específicos. Acrescentar adaptador para CSV/Excel de vendas com seleção de aba, linha de cabeçalho e colunas. Reaproveitar o fluxo prévia/confirmação de `importacoes.py`, preservando escopo comercial próprio sem abrir as rotas administrativas de Produção.
3. Aceitar CSV de até 1 MiB e 5.000 vendas, IDs textuais de até 120 caracteres, zeros à esquerda, datas ISO e valor decimal positivo. No Excel contar linhas com dados além do limite antes de gerar prévia. Uma prévia inválida não grava venda. Em conflito de titular não revelar o registro alheio. Revalidar o período mesmo se o mês virar entre prévia e confirmação.
4. Para o acumulado manual, aceitar data, seguradora, comercial, produto e acumulado. Validar lista completa da data (1–100 produtos), valor com sinal em centavos e chave canônica única. Conferir total e coluna mensal quando a fonte é o Mapa. Manter a exclusão mútua com venda individual sob a mesma trava do importador. Na substituição de um corte, recalcular os deltas seguintes da competência.
5. Calcular comissão de metas em centavos após o somatório mensal. Manter “Em fechamento” no dia 1, fechado no dia 2. Consulta indisponível oferece nova tentativa. Histórico e agregados são consultados por período no backend.

## Critério de pronto

Portar os três casos do teste de modelo legado e testar cada linha da matriz 021. Exercitar reenvio e correção com layout antigo, corrida entre fontes, ID repetido no lote, acesso por outro tenant, mudança de mês, valor 1,005, colisão de acento e cada extremo de tamanho do Excel. Comparar totais de tela e API com dados fictícios. CSV de integração preserva texto de IDs e produtos; nas exportações para leitura humana, testar texto de entrada como célula literal. O editor remove desafios sem apagar a trilha de atividades.
