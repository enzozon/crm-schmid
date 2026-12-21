# Spec 042 — Corretoras que não aparecem na produção do Bradesco

- **Status:** aprovada (decisões do dono em 21/12/2026)
- **Issue:** #384
- **Tamanho (/maestro):** crítica
- **Autor / data:** orquestrador — 2026-12-21

## Objetivo
Toda corretora que produziu no ano aparece nas telas de produção, é encontrada por qualquer um dos seus nomes e fica numa linha só. Falha de coleta deixa de passar por sucesso.

## Regras de negócio
1. **Nome.** A API devolve `nome` (cadastro, como hoje) e `nome_bradesco` (o `nome_origem` mais recente do BI; sem BI, o nome do prêmio aceito), só quando a chave normalizada difere da do cadastro. A tela mostra "PATRIA CORRETORA… (Bradesco: VIXLOG …)".
2. **Busca.** Procura, sem acento e sem diferença de maiúsculas, em nome do cadastro, fantasia, razão social e fantasia da Receita e nome no Bradesco. Vale em Visão Geral, Corretoras, Comparativo, CSVs, Não vinculados e Carteira (`/corretores`). A Carteira mantém documento e SUSEP.
3. **Quem aparece.** Só quem produziu no ano da referência: `realizado` do ano no BI/Mapa diferente de nulo e de zero, **ou** soma do prêmio aceito do ano diferente de zero, até a competência escolhida. Valor negativo conta. Os totais do grupo não mudam.
4. **Abertura.** Visão Geral e Corretoras abrem em "Ano". Um período já presente na URL prevalece.
5. **Selo.** `fora_pel` só para quem não está no Mapa/BI da referência em nenhum período. Quem está, com o mês nulo, recebe `sem_mes` ("Sem produção no mês").
6. **Só prêmio aceito.** Quem só tem prêmio aceito de meses anteriores aparece, com a coluna nova `premio_aceito_ano` (soma do ano até a competência).
7. **Casamento do BI.** Continua exato; nunca por semelhança. Aos candidatos atuais (nome do cadastro; documento do prêmio aceito) somam-se: alias do Bradesco com `status_revisao` `auto` ou `aprovado` e corretor preenchido, comparado por `producao_chave`; e, no prêmio aceito, `codigo_na_seguradora` do vínculo Bradesco igual ao documento. Mais de um candidato continua `ambiguo`. Anonimizado nunca é candidato.
8. **Vínculo vale para todas as referências.** Vincular um nome liga as linhas da mesma chave em todas as importações ativas do Bradesco, inclusive 2025. Conferir o que `producao_vincular` já faz antes de mudar.
9. **Coleta parcial.** Mapa com erro e prêmio aceito certo (ou o contrário) grava `situacao = 'parcial'`. Não conta como recuperação no aviso; o Telegram avisa uma vez por dia enquanto durar.
10. **Sem coleta.** Aviso quando passar 1 dia útil sem Mapa novo ou sem coleta concluída.
11. **Pendências.** Publicação automática com corretora sem vínculo gera aviso com a contagem e o link de Não vinculados, só quando a contagem mudar. O aviso não leva nome nem documento.
12. **Filtro do Power BI.** A importação guarda em `resumo.filtros_bi` o texto de "Filtros aplicados". Se mudar em relação à importação ativa anterior, a coleta automática fica como prévia e avisa.
13. **Issue automática.** O serviço acha o `gh`; se falhar, registra no log.
14. **Portal, ano cheio.** Usa a mesma regra interna (BI de 30/12 em diante).

## Modelo de dados
Uma migração: `situacao` de `coletas_bradesco` aceita `parcial`; `producao_preparar_previa` ganha os candidatos da regra 7. Downgrade: recria a função anterior e converte `parcial` em `erro`. Sem mudança de RLS.

## Contrato da API
| Rota | Mudança |
|---|---|
| `GET /producao/corretoras`, `/producao/visao-geral`, CSV | `nome_bradesco: str \| null`, `premio_aceito_ano: float \| null`, status `sem_mes` |
| `GET /producao/comparativo`, `/producao/nao-vinculadas` | busca da regra 2 |
| `GET /corretores?busca=` | busca da regra 2 |

## Casos de borda
- Fantasia vazia ou igual ao nome → não repetir o nome.
- Corretora com BI zerado e sem prêmio aceito no ano → não aparece.
- Dois cadastros com o mesmo alias → `ambiguo`, decisão humana.
- Referência de 30/12/2025 → "ano" é 2025.

## Permissões e dados pessoais
RLS intacta: comercial vê só a própria carteira, e a busca não revela corretora alheia. Nenhum nome ou documento em log ou aviso.

## Critérios de aceite
- **Dado** um cadastro PATRIA com fantasia "(VIXLOG)" e BI "VIXLOG COR" **quando** o gestor busca "vixlog" em cada tela da regra 2 **então** acha uma linha, com os dois nomes.
- **Dado** uma corretora só com prêmio aceito de janeiro a abril **quando** abre a tela em novembro **então** ela aparece com o prêmio do ano.
- **Dado** mês nulo e ano preenchido no BI **então** o selo é "Sem produção no mês".
- **Dado** o alias "ORGASEG COR" ligado ao cadastro e o BI "ORGASEG COR" **quando** a prévia é preparada **então** a linha sai vinculada; com dois corretores no mesmo alias, sai `ambiguo`.
- **Dado** o comercial A **quando** busca o nome no Bradesco de uma corretora de B **então** não acha.
- **Dado** Mapa com erro e prêmio aceito certo **então** a coleta é `parcial` e não há aviso de "voltou".

## Fora do escopo
- De-para dos ramos RE do prêmio aceito: a tela já existe (`/ramos-internos`); falta a lista oficial do Bradesco.
- Coletar o Mapa em PDF. Calcular o fechamento de novembro (entra depois, com regra própria).

## Ajustes da revisão adversarial (21/12/2026) — prevalecem sobre o texto acima
1. **Nome vindo do prêmio aceito (R1):** `crm_app` não lê `premio_aceito_parcelas`. A migração cria função SECURITY DEFINER que devolve só `corretor_id` + nome mais recente do prêmio aceito ativo, com a mesma regra de carteira da RLS.
2. **Ordem do casamento (R7):** de-para manual vence tudo. Depois vêm nome do cadastro e documento, como hoje; alias e código só entram quando não há de-para manual. `producao_publicar` tem lista própria de candidatos (0015): a migração e o downgrade recriam as duas funções com as mesmas fontes.
3. **Código no prêmio aceito (R7):** documento primeiro. O código só vale se for único, de vínculo com status positivo e corretor não anonimizado. Mais de um candidato = sem vínculo, nunca erro. CPF não casa por código (`pf-<hash>`).
4. **Retroativo (R8):** só preenche linha com `corretor_id IS NULL` e chave não repetida naquela importação. Linha já ligada a outro corretor nunca muda sozinha: segue o fluxo atual de gestor, com o 409 mostrando o total de todas as referências. O servidor calcula a lista de importações.
5. **Reaplicar ao que já está publicado:** comando `producao-revincular` (CLI de operador), idempotente e com `--dry-run`, que reaplica a regra 7 às importações ativas, só onde não há corretor. O mesmo comando aceita `--arquivo <tsv>` (chave_origem, nome, corretor_id, nome do cadastro) com ligações aprovadas, grava como de-para manual e registra em `auditoria_producao`. A saída mostra só contagens e nomes de PJ.
6. **Busca (R2):** resolve primeiro o conjunto de corretores e chaves e filtra todas as referências por ele, para o Comparativo não criar "nova" ou "parou" falsos. Uma função só para as três telas.
7. **Quem aparece (R3):** vale em Visão Geral, Corretoras e CSVs. Não vale em Comparativo, Não vinculados e Ficha. O prêmio aceito conta só competências do ano da referência. Com filtro de produto, o critério usa o total do ano. `corretoras_total` conta só quem aparece.
8. **Abertura (R4):** criar o parâmetro `periodo` na URL; a tela sempre o envia; o padrão da API continua `mes`.
9. **Coleta parcial (R9):** tocar também `SituacaoColeta`, `choices` de `coleta-finalizar`, `robos_eventos()`, `RECENTES`/`REGISTRAR_BRADESCO` e `bradesco.sh`. Mapa certo + prêmio certo ou sem novidade = `concluida`; um certo e outro com erro = `parcial`; os dois com erro = `erro`; login = `precisa_login`. O aviso de parcial tem régua própria, de 1 por dia.
10. **Filtro do BI (R12):** comparar o texto sem as datas. Sem valor anterior, não bloqueia. A checagem fica em `_publicavel_automaticamente`; prévia confirmada por pessoa vira a nova base.
11. **Avisos (R10, R11):** o resumo da coleta guarda a última contagem avisada. Dia útil por `base_corretores/dias_uteis.py`. Quem verifica é o mesmo verificador de avisos atual; máquina desligada continua sem aviso (limite conhecido).
12. **Contrato:** a rota é `/producao/nao-vinculados`; ela e o Comparativo ganham `busca` e `nome_bradesco`.
13. **Comercial (R2):** o critério de isolamento vale para produção. Na Carteira, o nome no Bradesco só é pesquisado dentro da própria carteira.
14. **Portal (R14):** Mapa de 31/12; senão, a maior referência entre 30 e 31/12.
15. **Testes a mais:** de-para manual preservado; chave repetida; retroativo com linha de outro corretor; 409 com usuário do portal; filtro que muda só a data; prêmio por código; `parcial` nos dois sentidos; Comparativo com nome que mudou entre anos.
