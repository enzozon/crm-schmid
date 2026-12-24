# Spec 055 — Produção Youse

- **Status:** implementada em branch; homologação da coleta pendente
- **Issue:** a abrir
- **Tamanho (/maestro):** crítica
- **Data:** 2026-12-22

## Objetivo
Mostrar no CRM os números mensais da Youse, sem abrir o portal, e guardar cada coleta com os relatórios que a sustentam.

## Regras de negócio
1. **Origem.** O pacote `bots/youse` (repositório e revisão em `origem.json`) entra no portal, lê os 9 indicadores de cada mês, baixa os relatórios de vendas e de cancelamentos e grava um ZIP por coleta. Só leitura no portal.
2. **Granularidade.** Total da assessoria por mês, sem quebra por corretora. O número publicado é o do indicador do portal; os relatórios servem para conferir.
3. **O CRM não confia no pacote.** Confere nomes, tamanhos e SHA-256 e refaz a conferência de cada mês. Diferença recusa o pacote inteiro, sem gravar nada. Também recusa relatório fora do formato conhecido, que poderia trazer dado pessoal; mês fechado que não vai até o último dia; período posterior à coleta; e valor fora dos limites do banco.
4. **Mês que confere** vira o ativo da competência e substitui o anterior, que fica no histórico. **Mês que não confere** entra como prévia, o ativo continua valendo e a tela mostra o motivo.
5. **Ordem.** Coleta mais antiga que a ativa é catalogada, mas não substitui. Coleta que vai até um dia anterior ao do mês ativo (parcial depois do fechado) também não substitui. Coleta com data futura é recusada.
6. **Repetição.** O mesmo lote importado de novo não grava nada.
7. **Conta errada.** Pacote de assessoria diferente da já importada é recusado.
8. **Guarda.** O portal só devolve cerca de seis meses. Os relatórios originais ficam guardados por 5 anos a partir da coleta. Antes disso o banco recusa a exclusão, inclusive do dono. Depois, ela é permitida e registrada na própria linha: quando e quem, ou qual papel do banco, sem o conteúdo apagado. Indicadores e catálogo não têm prazo, e o banco recusa `DELETE` e `TRUNCATE` nas três tabelas. Nada é excluído sozinho: não há rotina de exclusão nesta entrega. A cópia na máquina do coletor segue os mesmos 5 anos.
9. **Só gestor.** Os números são da assessoria inteira, sem divisão por corretora. Tela, API e RLS ficam fechadas para comercial e administrativo.
10. **Ano.** Soma dos meses ativos. Apólices ativas é estoque: vale o último mês.
11. **Metas.** Estes números não entram em Metas nem em comissão.

## Modelo de dados
| Tabela | Conteúdo | Quem lê | Quem grava |
|---|---|---|---|
| `producao_youse_coletas` | uma linha por lote: SHA-256, data da coleta, assessoria, quem importou | gestor | gestor |
| `producao_youse_mensal` | os 9 indicadores por coleta e competência, conferência, avisos e situação (`previa`, `ativo`, `substituido`); um ativo por competência | gestor | gestor |
| `producao_youse_relatorios` | o CSV original, chave (tenant, coleta, SHA-256), e o registro da exclusão | gestor | gestor |

Todas com `ENABLE` e `FORCE` RLS por tenant. Migração 0092, reversível; a descida recusa com dados, salvo `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`.

## Contrato da API
| Método | Rota | Permissão | Resposta | Erros |
|---|---|---|---|---|
| GET | `/producao/youse` | gestor | meses ativos, acumulado por ano, prévias pendentes | — |
| POST | `/producao/youse/coletas` | gestor | resultado por mês | 409 assessoria diferente; 413; 422 pacote inválido |
| GET | `/producao/youse/conferencia` | gestor | segundo cálculo, por mês ativo e medida | — |
| GET | `/producao/youse/coletas` | gestor | catálogo de coletas | — |
| GET | `/producao/youse/meses/{id}/{tipo}.csv` | gestor | relatório original; auditado | 404 inexistente ou já excluído |

Operador: `python -m app.cli importar-youse PACOTE.zip --tenant T`. Sai 0 (publicado), 5 (repetido), 6 (algum mês em prévia), 1 (recusado) ou 2 (configuração).

## Segundo cálculo
`GET /producao/youse/conferencia` refaz os indicadores de cada mês ativo a partir dos CSVs guardados e compara com o número publicado. O código (`producao/youse_conferencia.py`) não usa nada do bot nem do leitor de pacote. Nada é gravado, e a resposta traz só números, situação e código do motivo.

| Medida | O que soma |
|---|---|
| Vendas novas (R$) | `Valor da parcela` das linhas `Venda nova` |
| Prêmio emitido | `Valor total` das linhas `Venda nova` |
| Prêmio líquido | `Prêmio líquido` das linhas `Venda nova` |
| Vendas realizadas | número de linhas `Venda nova` |
| Renovações | número de linhas `Renovação` |
| Cancelamento (R$) | `Valor total` dos cancelamentos |
| Cancelamentos (qtde) | número de linhas de cancelamentos |
| Apólices ativas, Cotações realizadas | **não dá para refazer**: nenhum dos dois relatórios traz o dado. Sempre `sem_prova` |

- **Confere:** diferença zero, em dinheiro e em quantidade. É mais rígido que o centavo por linha da spec 053: os valores da Youse têm 2 casas e a importação já exige igualdade exata.
- **Parcial:** o relatório tem linhas que o indicador não conta, e tirar linhas inteiras explica a diferença exata, em quantidade e em valor. Em vendas só pode sair apólice cancelada no mesmo período, e as mesmas linhas têm que explicar as quatro medidas. Em cancelamentos pode sair qualquer linha. Em renovações, nenhuma. Medida com diferença zero continua `confere`.
- **Diverge:** qualquer outra diferença, inclusive a que exigiria testar mais de 10 mil combinações de linhas.
- **Sem prova:** relatório ausente, excluído, com SHA-256 diferente, ilegível (inclusive coluna repetida ou faltando e apólice repetida) ou com linha fora do período do mês.
- **Limite:** prova que o CRM reproduz o relatório guardado, não que o portal está completo nem que o relatório está certo.

## Telas
- **Produção → Youse:** indicadores do ano, gráfico mensal, tabela por mês e data dos dados. Traz também a importação do pacote, os relatórios, o catálogo e os meses que não conferem. Os outros papéis não veem o link e recebem "Acesso restrito".

## Casos de borda
- Mês sem venda → publica zeros.
- Linhas do relatório que o portal deixa fora do indicador → o mês confere se a diferença for explicada por linhas inteiras; a tela mostra um aviso.
- Portal muda as colunas do relatório → o pacote é recusado até o bot ser ajustado; a cópia fica só na máquina do coletor.
- Mês corrente → aparece como parcial, com a data do corte.

## Dados pessoais envolvidos
Os indicadores são agregados. Os relatórios têm número de apólice, sem nome nem documento de segurado: só gestor baixa, com registro de auditoria. Nada do conteúdo vai para log ou mensagem de erro. Testes só com dados fictícios.

## Critérios de aceite
- **Dado** um pacote que confere **quando** o gestor importa **então** os meses aparecem na tela.
- **Dado** um pacote já importado **quando** importa de novo **então** nada é gravado.
- **Dado** um mês que não confere **então** o ativo anterior continua e o motivo aparece.
- **Dado** um relatório alterado **então** o pacote é recusado e nada é gravado.
- **Dado** outro tenant ou um corretor **então** não vê nada.
- **Dado** qualquer papel, inclusive o dono do banco, **quando** tenta apagar uma linha, ou um relatório com menos de 5 anos, **então** o banco recusa.
- **Dado** um relatório com mais de 5 anos **quando** é excluído **então** a linha guarda quando e quem, e os números do painel continuam.
- **Dado** comercial ou administrativo **quando** abre a tela ou a API **então** o acesso é negado.

## A decidir
- **Login do coletor.** O bot lê a senha de um arquivo de segredos e a digita. As specs 016 e 043 proíbem isso nos robôs do CRM. A proposta é rodar na sessão da Youse que a vistoria e o cadastro já mantêm (specs 030 e 038, mesmo portal), com a mesma trava do Chrome. Falta confirmar que essa conta vê os relatórios da assessoria.
- **Código por e-mail.** O portal pede um código quando a sessão expira. A duração da sessão ainda não foi medida.
- **Agenda.** Timer, botão "Atualizar agora" e aviso de falha dependem das duas decisões acima. Até lá, o pacote é importado pela tela ou pelo comando.
- **Histórico.** O portal não devolve janeiro a junho de 2026. Falta obter os relatórios com a Youse.
- **Diferença de contagem.** Em alguns meses o indicador conta menos linhas que o relatório. Falta confirmar com a Youse qual é o oficial.

## Fora do escopo
Quebra por corretora ou comercial, metas da Youse e qualquer escrita no portal.
