# Spec 067 — Produção do Bradesco pela Consulta Expressa Assessoria

- **Status:** rascunho (partes 1 a 3 implementadas; a coleta nasce desligada)
- **Issue:** #660
- **Tamanho (/maestro):** crítica (dinheiro, dados pessoais, migração, integração externa)
- **Autor / data:** claude2 (t150c) — 2026-12-29

## Objetivo
Guardar a produção emitida do Bradesco por corretora a partir da Consulta Expressa Assessoria (Seguros Emitidos, opção TODOS). O portal só mostra 180 dias: o que não for guardado se perde, um dia por dia.

## Regras de negócio
1. Produção = soma do **Líquido** das linhas que contam, em `Decimal`.
2. Sai, nesta ordem (cada linha num só motivo): corretora da lista de códigos fora (configuração, nunca nome no código; zeros à esquerda ignorados; código vazio não tira ninguém); endosso diferente de zero; itens de frota.
3. **Frota** = mesma corretora, Cia, Ramo, Apólice e Endosso com item 0: conta só o item 0, que já é a soma. Dois ou mais itens sem item 0 (o portal às vezes lista só os itens): contam todos, porque o item 0 seria a soma deles, e o resumo diz quantas frotas são. Linha única conta, qualquer que seja o item.
4. O resumo traz soma crua, frota, endosso, corretoras fora e produção; produção = crua − as três.
5. A página é recusada inteira em: cabeçalho diferente; tabela sem corretora ou corretora sem tabela; número de colunas errado; Líquido, Total, data, item ou endosso inválidos; nenhum bloco; linha repetida (corretora, Cia, Ramo, Apólice, Item, Endosso); valor fora da tabela de dados; tabela dentro da tabela de dados; página cortada. Na repetição e na frota, o código da corretora é comparado sem os zeros à esquerda. Bloco "Não existem" é válido e vazio.
6. O nome do segurado é descartado na leitura: não é devolvido, guardado nem logado.

## Modelo de dados (proposto, parte 2)
| Tabela | Campo | Tipo | Nulo? | Observação (FK, índice, RLS) |
|---|---|---|---|---|
| `bradesco_consulta_leituras` | id, mes, lida_em, lida_de, lida_ate, parcial, resumo, substituida_em | uuid, date, timestamptz, date, date, boolean, jsonb, timestamptz | só `substituida_em` | único (tenant_id, id); índice único parcial (tenant_id, mes) onde `substituida_em` é nulo; `CHECK` de `mes` no dia 1º e de `lida_de <= lida_ate`, as duas dentro do mês |
| `bradesco_consulta_linhas` | leitura_id, corretor_codigo, corretor_nome, cia, ramo, apolice, item, endosso, emissao, liquido, total, fora | …, numeric(14,2), text | só `fora` | chave primária (tenant_id, leitura_id, corretor_codigo, cia, ramo, apolice, item, endosso); FK (tenant_id, leitura_id); `fora` só aceita corretora, endosso ou frota; `corretor_codigo` só dígitos, gravado sem zeros à esquerda |

As duas com `tenant_id`, `ENABLE` e `FORCE` RLS, teste de isolamento. Permissões iguais às da produção da Suhai (migração 0123): o `crm_app` só tem `SELECT`, com política de leitura só para o gestor do próprio tenant; quem grava e marca `substituida_em` é o gravador, como `crm_owner`; `crm_robo` e os outros papéis não têm acesso. O gravador nunca apaga. `mes` é o da Data de Emissão. Sem coluna de segurado. Migração reversível; a descida recusa com dados.

## Coleta (parte 3)
- Mensal (dia 2, `crm-bradesco-consulta.timer`), **desligada ao nascer**: sem `CRM_BRADESCO_CONSULTA=1` em `~/.config/crm/bradesco.env`, o script sai em silêncio e não abre o portal; só o ensaio roda. O gestor liga depois do ensaio.
- `CRM_BRADESCO_CONSULTA_FORA` (códigos separados por vírgula) é obrigatória, também no ensaio: sem a lista, recusa.
- Comandos: `bradesco.sh consulta --ensaio` (lê e confere, não grava) e `bradesco.sh consulta`.
- Só leitura, na sessão já aberta, sem nenhuma tentativa de login, e só pelo menu (o endereço direto dá "Acesso Proibido"): corretor TODOS, Seguros Emitidos. Sessão caída, sessão sem vínculo escolhido (a consulta não escolhe), manutenção, captcha ou tela estranha: para. Os meses já lidos inteiros são gravados.
- A resposta aceita é a da pesquisa disparada, no frame do formulário, e a página devolvida confere período, tipo e corretor. `alert` é aceito; qualquer outro diálogo é dispensado e a leitura para.
- Na consulta não há print nem HTML guardado, e o erro sai só como código fixo. A saída do coletor fora do formato não grava nada.
- Lê do mês corrente (até ontem) para trás, em metades (1 a 15, 16 ao fim), os meses cujo dia 1º cabe nos 180 dias, e o mês parcial da ponta (a partir de 179 dias atrás). Confere que o período devolvido é o pedido.
- Um mês é gravado de uma vez, numa transação, com todas as páginas: contíguas, sem buraco nem sobreposição; emissão dentro do período da própria página; linha repetida entre páginas recusa. Frota e resumo são do mês junto. Mês recusado não impede os outros.
- Relê os meses cujo dia 1º ainda está dentro dos 180 dias, inclusive o corrente. A primeira coleta pega tudo o que a janela alcança.
- As páginas ficam em pasta 0700, arquivos 0600, e são apagadas sempre (sucesso, erro, SIGTERM). A saída leva só mês, motivo, contagens e totais.
- Não entra no batimento nem no histórico do Bradesco: falha aqui não muda o resultado de Mapa e Prêmio Aceito. Falha fora do ensaio avisa e deixa a unit em "failed".
- Mês que já não cabe inteiro na janela **nunca é substituído**: vale a última leitura. `parcial` = `lida_de` depois do dia 1º, por causa da janela. Leitura parcial só entra se o mês ainda não tiver nenhuma; nunca substitui outra.
- Releitura substitui o mês e mantém o anterior no histórico. Releitura que termina antes da vigente (`lida_ate` menor) é recusada: página antiga não apaga o fim do mês. Releitura sem nenhuma linha sobre mês que tem linhas também é recusada, e vale por página: metade vazia onde a vigente tem linhas recusa o mês. Portal com defeito pode responder vazio. Página recusada não grava nada. Data de Emissão fora do período pedido: recusa.
- A janela conta de hoje (São Paulo): o mês cabe se o dia 1º for de até 180 dias atrás.
- Gravação manual (parte 2): `bradesco-consulta-gravar <pagina.html> --tenant <id> --de <data> --ate <data> [--fora <código>]... [--dry-run]`. Os códigos fora vêm em `--fora` a cada gravação. Outra página do mesmo mês: `--mais <pagina.html> <de> <ate>` (repetível).
- A página salva tem dado pessoal: ler e apagar; nunca vai para o repositório nem para log.

## Comparação (parte 4)
| Fonte | O que mede | Diferença esperada |
|---|---|---|
| Consulta Expressa | emissão, por corretora | sem endosso |
| Mapa de Produção | produção do portal | inclui endosso e negativos |
| Prêmio Aceito | parcelas pagas | outra data e outro valor: não bate mês a mês |

Mostrar as três lado a lado, sem somar. A fonte exibida e as Metas **só mudam depois de o Enzo ver os números**.

## Contrato da API
Aprovado pelo Enzo em 30/12/2026, junto com a imagem.

`GET /producao/bradesco/fontes?mes=AAAA-MM-01` — só gestor, só leitura, só o próprio tenant (vem da sessão; não há parâmetro de tenant; RLS vale). Calculado na hora, sem gravar.

| Parâmetro | Regra |
|---|---|
| `mes` | opcional; dia 1º; não pode ser futuro. Sem ele: o último mês encerrado |

Resposta 200. Dinheiro é `Decimal` em texto; o que não existe é `null`, nunca zero.

| Campo | Conteúdo |
|---|---|
| `mes`, `meses[]` | mês pedido; meses com alguma fonte, cada um com `consulta`: `inteiro`, `parcial` ou `sem_leitura` |
| `consulta` | `situacao` (os três acima), `lida_em`, `lida_de`, `lida_ate`, `total`, `soma_crua`, `frota`, `endosso`, `corretoras_fora`, `frotas_sem_item_0`. Só a leitura vigente (`substituida_em` nulo) |
| `mapa` | `origem` (`mapa_pdf` ou `bi_xlsx`, a que a Produção mostra, spec 007), `corte`, `total` |
| `premio_aceito` | `competencia`, `total` |
| `sem_diferenca_mapa`, `sem_diferenca_premio_aceito` | `null` quando comparável; senão `sem_consulta`, `sem_fonte` ou `periodo_diferente` (Consulta parcial, mês incompleto ou corte diferente de `lida_ate`) |
| `corretoras[]` | `nome`, `fora` (bool), `consulta`, `mapa`, `premio_aceito`, `dif_mapa`, `dif_premio_aceito` |

- Diferença = fonte menos Consulta; `null` se o mês não é comparável, a corretora está fora ou falta um dos lados.
- Casamento da corretora: pelo vínculo (`corretor_id`); sem vínculo, pela chave do nome (`producao_chave`, 32 caracteres). Chave repetida não casa: cada linha sai separada.
- Nenhum total soma fontes diferentes. Segurado e número de apólice nunca saem.
- Mês sem nenhuma fonte: 200, com as três vazias.
- Erros: 401 sem sessão; 403 não gestor; 422 `mes` inválido, fora do dia 1º ou futuro.

## Telas
Imagem aprovada pelo Enzo em 30/12/2026. Protótipo fora do repositório, só com dados fictícios.

**Onde:** aba "Fontes" na Produção · Bradesco (`/producao/bradesco/fontes`), só para gestor. Não vai na Conferência de valores, porque lá a Consulta não vale como prova (spec 066, regra 2); nem dentro da Visão geral, cujos filtros de período e produto não se aplicam. Reaproveita cabeçalho, abas, seletor de mês e cores.

De cima para baixo:
1. Mês (abre no último encerrado).
2. Aviso de mês parcial ou sem leitura, quando for o caso.
3. Três quadros lado a lado (empilhados no celular): valor, o que mede em linguagem simples, data da leitura ou corte. Sem soma entre eles. O quadro do Mapa avisa que o total dele inclui as corretoras fora.
4. Texto fixo: Prêmio Aceito usa outra data e não bate mês a mês; nada muda as Metas.
5. "O que a Consulta deixou de fora": listado, menos frota, endosso e corretoras fora.
6. Diferença por corretora, maior diferença do Mapa primeiro; no celular, um bloco por corretora. Sem vermelho nem "bate/não bate": é comparação, não conferência.

| Estado | O que aparece |
|---|---|
| Consulta parcial | aviso com o primeiro dia lido; valores sim, diferenças "período diferente" |
| Mês sem leitura | "Sem leitura" na Consulta; o quadro de fora some; Mapa e Prêmio Aceito continuam |
| Mapa ou Prêmio Aceito ausente | "Sem arquivo" no quadro; diferenças "sem arquivo" |
| Carregando e erro | os estados da Produção que já existem |

## Permissões
Só gestor, no próprio tenant.

## Dados pessoais envolvidos
- A página traz nome do segurado (descartado) e número de apólice (guardado para achar repetição). Erros trazem só bloco, linha e coluna. Testes só com dados fictícios.

## Limites conhecidos
- Só 180 dias para trás: mês perdido não se recupera.
- Ensaio com as páginas de 03/07 a 28/12/2026, sem gravar: os seis meses bateram ao centavo com a conferência feita à parte.
- Cancelamento e endosso não abatem a produção.
- A coluna Prestação não é lida.

## Partes
| # | Entrega |
|---|---|
| 1 | Leitor puro e testes |
| 2 | Migração, RLS e gravação |
| 3 | Coleta mensal, desligada, e ensaio local sem gravar |
| 4 | Comparação para o Enzo; depois, se aprovado, tela, fonte exibida e Metas |

## Critérios de aceite
- **Dado** uma página válida **então** produção = soma crua − frota − endosso − corretoras fora.
- **Dado** qualquer caso da regra 5 **então** a página é recusada, sem linhas parciais.

## Fora do escopo
Comissão; troca automática da fonte exibida.
