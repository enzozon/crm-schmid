# Spec 051 — Produção da Justos por corretora

- **Status:** aprovada pelo dono em 22/12/2026; backend implementado
- **Issue:** #455 (frente F7; atende a regra 13 da [spec 050](050-producao-por-seguradora.md))
- **Tamanho (/maestro):** crítica (dinheiro, migração, RLS)
- **Autor / data:** Claude — 2026-12-22

## Objetivo
Mostrar quanto cada corretora produziu na Justos por mês e por ano, ligada à nossa base, para o ranking da F5 e o mapa da F6.

## Regras de negócio
1. **Mesma produção das Metas** (specs 045 e 046): prêmio cheio na emissão, uma vez por apólice. Quantidade = emissões que entraram nas Metas. O valor vai para a corretora da linha de emissão. É a emitida: o desconto de cancelamento da [spec 052](052-justos-cancelamentos.md) não é dividido por corretora.
2. **Comissão** = soma da comissão das linhas da corretora no extrato do mês, com todas as parcelas e estornos. Nunca por percentual. Enquanto o portal marca o mês como provisório, ou se alguma linha vier sem comissão, ela fica nula por corretora, com o motivo.
3. **Conferência em centavos inteiros:** em cada mês, prêmio e quantidade das corretoras somam exatamente o total conferido. Qualquer divergência, ou linha de 2026 em diante com documento nulo ou fora do formato: **nada por corretora é gravado, em mês nenhum**, o motivo é registrado sem nome nem valor e a coleta total segue como hoje. Se só a comissão não somar exato, dentro da tolerância que a spec 046 já aceita, prêmio e quantidade são gravados e a comissão do mês fica vazia, com o motivo.
4. **Mês fechado não muda.** O detalhe por corretora de um mês fechado, uma vez gravado, é imutável. Se ainda não houver, é gravado uma única vez, se somar o total oficial do mês (ou o conferido, se nunca foi publicado). Sem total oficial, o que foi gravado com o mês ainda aberto não vale como fechado: a primeira coleta com o mês fechado o substitui. A comissão que faltava entra depois, uma vez, se a produção for a mesma e ela somar a oficial; se o portal a fechou e ela não bate, o motivo passa de `provisoria` para `diverge`. Comissão já gravada diferente da oficial é trocada pela que bate ou esvaziada com `diverge`. Mês que não soma o oficial fica sem detalhe (a sobra de quando estava aberto é descartada), os outros meses são gravados, `corretoras_falha` guarda o código e os meses, e sai um aviso só por conjunto de meses.
5. **Ligação pelo CNPJ** exato, 14 dígitos, com `corretores.documento` do mesmo tenant, sem anonimizados. Nunca por nome. Sem par, vai para não vinculados.
6. **Religação:** a ligação é calculada na leitura, pelo CNPJ gravado. Cadastro novo ou corrigido vale na consulta seguinte. A função do Bradesco (`producao_revincular_documento`) só atualiza as tabelas do prêmio aceito e depende de um clique; não serve aqui.
7. **Corretora pessoa física:** o CPF não é gravado. O valor entra em uma linha única "pessoa física", nos não vinculados.
8. Coleta repetida não duplica linhas.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| justos_corretoras_meses | tenant_id, competencia | uuid, date | não | chave; um registro por mês com detalhe |
| | atualizado_em | timestamptz | não | coleta que gravou o mês |
| | comissao_vazia | text | sim | `provisoria` ou `diverge` |
| | fechado | boolean | não | se o mês já estava fechado quando foi gravado |
| justos_corretoras | tenant_id, competencia | uuid, date | não | FK para o mês, apaga junto |
| | documento | text | sim | CNPJ com 14 dígitos; nulo só na linha de pessoa física; único no mês |
| | premio_centavos, quantidade | bigint, integer | não | |
| | comissao_centavos | bigint | sim | nula quando `comissao_vazia` |
| justos_coleta_config | corretoras_falha | text | sim | código do motivo da última coleta sem detalhe, com os meses; trocar o titular limpa |

Guarda só o detalhe atual de cada mês, sem uma cópia por versão da coleta. Migração 0088, reversível; com detalhe gravado a descida recusa, salvo `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`, porque o de um mês fechado pode não ser refeito.

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| GET | /justos/corretoras | gestor, administrativo, comercial, com acesso às Metas | `competencia`, `periodo=mes\|ano` | posição, corretora, prêmio, quantidade, comissão (só editor de Metas) | 403, 422 |
| GET | /justos/corretoras/nao-vinculadas | gestor, administrativo, com acesso às Metas | `competencia`, `periodo` | CNPJ, prêmio, quantidade, comissão (só editor de Metas) | 403, 422 |

## Telas
Nenhuma aqui. Ranking na F5 (#453) e mapa na F6 (#454).

## Casos de borda
- Corretora só com parcelas antigas no mês → prêmio e quantidade zero, comissão preenchida.
- Mesma apólice com corretoras diferentes → prêmio para a da emissão; comissão para a de cada linha.
- Ano com mês sem detalhe → a resposta diz quais meses faltam; o ano nunca parece completo sem estar.
- Comissão com fração de centavo → pode ficar vazia pela regra 3. `python -m app.justos.coletor --conferir` diz, por mês, se a comissão confere, só com contagens.

## Permissões
- RLS por tenant, como nas tabelas irmãs. `crm_app` só lê; quem grava é a coleta, como `crm_owner`.
- A comissão é filtrada na API: a RLS protege por linha, como na spec 045.
- Comercial: só linhas de corretoras da própria carteira, sem comissão, total geral, posição no ranking geral, contagem ou não vinculadas. A posição dele é dentro da própria carteira.

## Dados pessoais envolvidos
Nenhum gravado. Segurado, placa e CPF não saem da página do portal. O identificador da apólice fica só na memória da coleta.

## Fonte de dados
A mesma consulta da spec 046. Cada linha traz `partner.cpf_cnpj`, texto só com dígitos (conferido em 22/12/2026, só leitura, em 200 linhas de dois meses). O resto de `partner` não é lido. Exemplos só fictícios.

## Critérios de aceite
- **Dado** um mês em que as corretoras somam o total **quando** a coleta termina **então** cada uma fica gravada.
- **Dado** 1 centavo de diferença em um mês **então** nada por corretora é gravado, o motivo aparece e o total é gravado como hoje.
- **Dado** um mês fechado já detalhado **quando** a coleta traz outro valor **então** ele não muda.
- **Dado** um mês fechado que não soma o oficial **quando** a coleta termina **então** ele fica sem detalhe, o motivo aparece com o mês e o aviso sai uma vez.
- **Dado** um CNPJ sem cadastro **então** aparece em não vinculadas; depois do cadastro, sai de lá e entra no ranking.
- **Dado** um comercial **então** a resposta não tem comissão nem sinal de corretora alheia.
- **Dado** dois tenants **então** um não vê o outro.
- **Dado** a mesma coleta duas vezes **então** não há linha repetida. A migração sobe e desce.

## Fora do escopo
- Tela, mapa, produção anterior a 2026 e metas por corretora.
