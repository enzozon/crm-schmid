# Spec 064 — Produção da MAPFRE pelo relatório mensal

- **Status:** aprovada; imagem da tela aprovada em 28/12/2026
- **Issue:** #632
- **Tamanho (/maestro):** crítica (dinheiro, dados pessoais no arquivo, migração)
- **Autor / data:** maestro — 2026-12-28

## Objetivo
Mostrar ao gestor a produção mensal da MAPFRE por corretora. O portal nega a tela de produção (403), mas a MAPFRE manda por e-mail um relatório por mês. O gestor envia o arquivo no CRM, confere a prévia e publica.

## Regras de negócio

### Leitura do arquivo
1. Aceita `.xlsx` e `.xls` de até 20 MB, um arquivo e um mês por vez. O mês vem sugerido pelo nome do arquivo; sem isso, é o primeiro mês que falta. O gestor pode trocar.
2. **Coluna pelo nome, nunca pela posição.** O número de colunas muda de mês para mês. A comparação ignora maiúsculas, acentos e espaços repetidos.
   - Obrigatórias: `Data Emissão`, `$ Premio Emitido Líquido`, `Código Corretor`, `Nome Corretor`. Faltou uma, ou veio repetida: recusa e diz qual.
   - `Número Apólice` e `Data Movto` faltam em alguns meses: só avisa. Com `Número Apólice` presente, linha sem ela é incompleta (regra 5); repetida, recusa. As demais são ignoradas.
3. **Aba:** lê a única aba que tem as colunas obrigatórias e não se chama `SEMANA n`. As semanais repetem os mesmos valores e não são somadas. Nenhuma ou mais de uma candidata: recusa.
4. **Mês certo:** toda `Data Emissão` tem de cair no mês escolhido. Se não cair, recusa e diz de que mês são as datas. É o caso real de um arquivo com o nome de um mês e os dados de outro.
5. **Linha de total:** tem valor, mas não tem código, nome, apólice nem data. Não é somada. Se o valor dela for diferente da soma, recusa. Linha com só parte desses campos, ou com valor ou data ilegível, recusa e informa o número da linha.
6. **Linhas vazias:** para depois de 200 seguidas (alguns arquivos têm milhares só com formatação).
7. Valor negativo (cancelamento, restituição) entra com o sinal. Conta em centavos inteiros.
8. "Lançamentos" é o número de linhas somadas. Não é chamado de apólices, porque inclui cancelamento e restituição.

### Corretora
9. A chave é o **código**, nunca o nome: há código que troca de nome entre meses, e o nome vem cortado em 30 letras. Nome diferente do último publicado para o código gera aviso.
10. A corretora é achada pelo código em `vinculos_seguradora` e, depois, em `aliases_seguradora` com revisão `auto` ou `aprovado` (seguradora `mapfre`), ignorando anonimizados. Código gerado (`nome-…`) não serve de chave. O código exato tem prioridade. Sem código exato, compare sem os zeros à esquerda e aceite apenas se houver uma única corretora entre vínculos e aliases elegíveis. No mesmo relatório, códigos que só diferem nos zeros à esquerda ficam em linhas separadas e geram aviso.
11. A ligação é resolvida **na consulta**: ligar um código uma vez vale para todos os meses já enviados.
12. Código sem corretora, ou com mais de uma, conta no total e aparece em "Ainda sem corretora no CRM", com atalho para ligar na Base de Corretores. O envio não cria corretora nem vínculo.

### Prévia e publicação
13. A prévia mostra total, lançamentos, valor por corretora, o que foi conferido e os avisos. **Nada é gravado antes de publicar**, nem o arquivo.
14. Publicar envia o arquivo de novo, com o SHA-256 da prévia e o relatório que ela disse substituir. O servidor relê e refaz a conferência. Se um dos dois mudou: 409, e o gestor refaz a prévia.
15. **Mesmo conteúdo de novo:** se mês e totais por código são iguais aos publicados, responde "já publicado" e não grava.
16. **Mês já publicado com outro conteúdo:** a prévia mostra o total atual, o novo e a diferença. Ao publicar, o novo passa a valer e o anterior fica no histórico.
17. Mês sem relatório entre o primeiro publicado e o último mês encerrado aparece como "falta". O total do ano diz quantos meses entraram.
18. Não entra em Metas nem em comissão, e não soma com outras seguradoras (spec 050).

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| `mapfre_relatorios` | id, mes (dia 1º), sha256, lancamentos, total_centavos, publicado_por, publicado_em, substituido_em | uuid, date, text, int, bigint, uuid, timestamptz | só `substituido_em` | índice único parcial (tenant, mes) onde `substituido_em` é nulo |
| `mapfre_totais` | relatorio_id, corretor_codigo, corretor_nome, lancamentos, valor_centavos | uuid, text, text, int, bigint | não | PK (tenant, relatorio_id, corretor_codigo) |

As duas com `tenant_id`, `ENABLE` e `FORCE` RLS. `crm_app` com papel gestor lê e insere, e só atualiza `substituido_em`; ninguém apaga. Migração no próximo número livre, reversível; a descida recusa com dados, salvo `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`.

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| GET | `/producao/mapfre` | gestor | ano | meses (total, lançamentos, corretoras, sem corretora), meses que faltam, total do ano | 403 |
| POST | `/producao/mapfre/previa` | gestor | arquivo, mes | total, linhas por código, conferências, avisos, sha256, relatório que substitui | 403, 413, 422 com o motivo |
| POST | `/producao/mapfre/relatorios` | gestor | arquivo, mes, sha256, substitui | mês publicado, ou "já publicado" | 403, 409, 413, 422 |

## Telas
- **Produção → MAPFRE:** ano, gráfico dos meses que também escolhe o mês, total, ranking por corretora com o mês anterior ao lado e códigos sem corretora. Se o mês anterior não foi enviado, a coluna diz "não enviado", e não "sem produção". Vazio: convite para enviar o primeiro relatório.
- **Enviar relatório:** mês e arquivo, prévia, publicar ou descartar. Na recusa: o motivo, o que fazer e "Nada foi gravado".
- Celular: uma corretora por bloco, sem rolagem lateral. Entrada pela escolha de seguradora.

## Permissões
Só gestor vê e envia, na API e na RLS, como Suhai e Youse.

## Dados pessoais envolvidos
- O arquivo traz nome e CPF de segurado. O servidor o lê em memória e só extrai as colunas da regra 2; não guarda o arquivo, o nome dele nem o número da apólice.
- Mensagem de erro e log trazem só número de linha e nome de coluna, nunca o conteúdo da célula.
- O relatório original continua no e-mail e na pasta do gestor.
- Arquivo real nunca entra no repositório, em testes, em prompt ou para agente externo. Os testes geram planilhas fictícias.

## Partes
| # | Entrega | Aceite |
|---|---|---|
| 1 | Leitor puro e planilhas fictícias geradas no teste | Todas as variações da lista abaixo |
| 2 | Migração, prévia, publicação e consulta | RLS entre tenants e papéis; regras 10 a 17; sobe e desce |
| 3 | Tela, conforme a imagem aprovada | Claro e escuro, computador e celular |
| 4 | Ensaio local com os relatórios reais, sem gravar, pelo orquestrador | Total, linhas e corretoras de cada mês iguais à conferência manual; o arquivo com o mês errado é recusado |

**Planilhas fictícias da parte 1:** poucas e muitas colunas, em ordem trocada; `.xls`; `Ramo/Poduto` no lugar de `Ramo/Produto`; sem `Data Movto`; sem `Número Apólice` (aviso); sem `Código Corretor` (recusa); abas SEMANA 1 a 4; linha de total certa e errada; milhares de linhas vazias formatadas; valores negativos; código com dois nomes; datas de outro mês (recusa).

## Critérios de aceite
- **Dado** um relatório do mês certo **quando** o gestor publica **então** o total e os valores por corretora são iguais aos da prévia.
- **Dado** um arquivo com datas de outro mês **então** ele é recusado, a tela diz de que mês é e nada é gravado.
- **Dado** o mesmo relatório enviado de novo **então** nada é gravado nem somado duas vezes.
- **Dado** um mês já publicado **quando** chega um arquivo corrigido **então** a prévia mostra a diferença, e só um relatório vale para o mês.
- **Dado** um código ligado depois do envio **então** os meses antigos passam a mostrar a corretora.
- **Dado** administrativo, comercial, corretor ou outro tenant **então** o acesso é negado.

## Fora do escopo
Ler o e-mail sozinho; vários arquivos de uma vez; detalhe por apólice; "Gerenciamento 5%" e comissão; Metas; repetição da mesma apólice entre meses.
