# Spec 033 — Vistoria pelas listas das seguradoras

- **Status:** aprovada por Enzo em 15/12/2026 (D1 a D5: sim)
- **Issue:** #337
- **Tamanho (/maestro):** crítica (muda status de pedido em lote, lê portal logado)
- **Autor / data:** Claude (orquestrador) — 15/12/2026

## Objetivo

Encerrar sozinho os pedidos de cadastro que já estão resolvidos, cruzando os abertos com a lista
completa de cada seguradora. A Youse (spec 030) consulta corretora por corretora; aqui a seguradora
entrega a lista inteira de uma vez.

## O que a busca completa de 15/12 mostrou

| Seguradora | Na lista | Pedidos abertos | Abertos que estão na lista |
|---|---|---|---|
| Zurich | 198 (sem CNPJ, casa pelo nome) | 47 | 0 (10 nomes foram para revisão) |
| Ezze | 177 (99 ativas, 78 inativas) | 43 | 6, todas inativas |
| Suhai | 124 | 16 | 1 ativa |
| Justos | 174 | 15 | 0 |

As listas sozinhas fecham 1 pedido. O volume está no que a base **já sabe** e nenhum comando
fecha: dos 328 pedidos abertos, 21 são de corretora em outra assessoria, 28 de filial, 12 sem
interesse e 6 não aprovadas (67 no total).

## Regras

1. **Coleta:** `crm listas <zurich|ezze|suhai|justos> --tenant <nome|uuid>`. Lê a lista no Chrome
   dedicado (CDP 9224) em que o Enzo já entrou; só leitura. Passos por portal em `docs/portais/`.
   Sem login → para com `navegador_sem_login`. Captcha nunca é resolvido pelo robô.
2. **Conferência da coleta:** o total lido tem de bater com o total do portal (Suhai e Justos mostram
   o total; Zurich, o número de páginas; Ezze, a resposta inteira) e não pode ser menor que 80% da
   coleta anterior. Se falhar, nada é gravado.
3. **Base:** a lista passa pelo `base-corretores cruzar` que já existe (spec 011), sem regra nova.
4. **Excelsior, Pottencial e AXA:** o portal não tem lista. Vale a planilha que a seguradora manda,
   pelo mesmo `cruzar`, com os leitores que já existem.
5. **Fechamento:** `cadastros conciliar-base` passa a valer para pedidos de qualquer origem em
   `solicitado`, `pendente`, `em_analise` e `pronto_para_envio` (hoje só importado e `solicitado`).
   Pedido com execução de robô em andamento fica de fora, inclusive com envio clicado e ainda não
   reconciliado. O concluído liga o pedido ao corretor, que já existe na base, sem abrir itens na
   fila de revisão.

   | Situação na base | Pedido vira |
   |---|---|
   | cadastrado | concluído (como hoje) |
   | em processo | em análise, só a partir de solicitado (como hoje) |
   | outra assessoria | recusado, motivo "outra assessoria" (**D1**) |
   | filial | concluído (**D2**) |
   | não tem interesse | cancelado (**D3**) |
   | não aprovado | recusado, motivo "outro": "não aprovada pela seguradora" (**D4**) |
   | sem cadastro, não verificado, sem informação | continua aberto |

   **Na tela (#438):** gravar `cadastrado` ou `filial` na Base de Corretores (ficha ou decisão
   individual da fila de revisão) conclui, na mesma transação, o pedido aberto daquele corretor naquela
   seguradora, com o usuário no histórico (`interno`) e na auditoria. Vale para quem pode gravar a
   situação, inclusive o comercial nos seus; pedido de origem `equipe`, que o comercial não lê
   (spec 044), fica aberto e fora da resposta dele. Par com robô (execução ou ação da MetLife)
   continua aberto e a tela avisa. "Aprovar todos os pré-aprovados" não conclui: o casamento é por
   nome e concluído não tem volta. Outras situações e os processos automáticos não fecham nada por
   aqui; desfazer a decisão não reabre, e a tela diz isso.

6. **Inativa na Ezze** conta como sem cadastro (Q36 da spec 011): o pedido continua aberto.
7. **Marcação manual antiga × lista nova:** se a lista traz a corretora como cadastrada e a base tem
   uma marcação manual mais antiga de "sem cadastro", a lista vence e a troca fica na auditoria (**D5**).
   Nos outros casos a marcação manual continua valendo e vai para a fila de revisão. A data da lista
   é a do arquivo (ou a de `--data-lista AAAA-MM-DD`); o comando a mostra antes de gravar e é ela
   que fica como data da verificação. **Lista mais velha não sobrescreve:** vínculo (não manual)
   com `verificado_em` mais novo que a data da lista não muda e não gera divergência; entra na
   contagem `lista_mais_antiga`; faltar na lista mais velha também não gera divergência.
   `--data-lista` vale até o fim do dia informado e não aceita data futura. Data igual ou vínculo sem data: a lista grava; marcação sem data
   não é dada como mais antiga. A lista só vence com CNPJ dela própria ou alias aprovado: CNPJ
   deduzido pelo nome, ou corretora repetida na lista com status diferentes, vai para revisão. A troca vira item resolvido
   (`decisao_lote: D5`) na fila de revisão, com o antes e o depois, e linha em `auditoria_revisao`.
8. **Só pedidos anteriores à informação:** "não tem interesse" e "não aprovado" só fecham pedido
   criado antes da data dessa informação. Qualquer pedido do mesmo CNPJ posterior a ela, mesmo o
   duplicado que não gerou par, é um novo interesse e mantém o par aberto.
   Sem data de verificação, vale a data da carga da planilha: a última que gravou o corretor
   (`procedencia_campos`); sem nenhuma das duas, o pedido fica aberto. No importado, a data do
   pedido é a do Forms, não a da importação.
9. **Prévia primeiro:** `--dry-run` mostra as contagens por seguradora e situação (`mudou` e
   `sem_mudanca`). Cada mudança grava histórico e auditoria. Rodar de novo não muda nada.

## Decisões do Enzo (15/12/2026)

| # | Pergunta | Decisão |
|---|---|---|
| D1 | Outra assessoria fecha nas outras seguradoras como já fecha na Youse? | Sim |
| D2 | Filial conta como já cadastrada? | Sim |
| D3 | "Não tem interesse" cancela o pedido? | Sim |
| D4 | "Não aprovado" vira recusado? | Sim |
| D5 | Lista nova vence marcação manual antiga de "sem cadastro"? | Sim |

## Dados pessoais

Lista bruta só em `~/.local/state/crm/listas` (pasta 700, arquivo 600), apagada após 30 dias. E-mail e
telefone da Justos nunca são lidos; dados bancários e segredo da Suhai nunca são copiados. Saída e log
só com contagens. Testes só com dados fictícios.

## Permissões e modelo de dados

Operador (`crm_owner`), como os comandos atuais; `crm_app` não ganha nada. Sem tabela e sem migração:
`outra_assessoria` e `outro` já são motivos válidos e a ação `conciliar_base` já existe na auditoria.

## Critérios de aceite

- Cada linha da tabela da regra 5 tem teste com a situação, o status final, o histórico e a auditoria.
- `--dry-run` não grava e conta igual à execução real; a segunda execução muda zero.
- Coleta incompleta ou 20% menor que a anterior não grava nada.
- Leitores dos quatro portais testados com páginas falsas, inclusive sem login.
- Pedido de outro inquilino não muda.

## Fora do escopo

Sompo, MAPFRE, Bradesco, Darwin e MetLife (a regra 5 vale para elas, mas a coleta não); robôs que
cadastram; coleta agendada, porque o login desses portais expira.
