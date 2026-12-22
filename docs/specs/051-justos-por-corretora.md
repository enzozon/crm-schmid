# Spec 051 — Produção da Justos por corretora

- **Status:** aprovada pelo dono em 22/12/2026; **implementação parada no bloqueio abaixo**
- **Issue:** #455 (frente F7; atende a regra 13 da [spec 050](050-producao-por-seguradora.md))
- **Tamanho (/maestro):** crítica (dinheiro, migração, RLS)
- **Autor / data:** Claude — 2026-12-22

## Objetivo
Mostrar quanto cada corretora produziu na Justos por mês e por ano, ligada à nossa base, para o ranking da F5 e o mapa da F6.

## Bloqueio
A coleta atual não identifica a corretora:
- `_LER_MES` (`backend/app/justos/coletor.py`) copia de cada linha só `leg`, `policy_uuid`, `signed_premium_base`, `commission`, `moved_at` e `installment`. `Linha` não tem campo de corretora.
- A linha simulada (`_item`, em `backend/tests/test_justos_coletor.py`) também não tem. O resumo do portal traz só o total do mês.
- A lista de corretoras da Justos traz nome e CNPJ, mas nada que ligue uma apólice a eles.

**Para destravar:** abrir a resposta de `consulting/production` no portal, só leitura, e anotar sem valores reais: caminho e tipo do campo da corretora e do CNPJ; se vem com pontuação; se pode ser nulo ou CPF; se aparece em todas as linhas, inclusive no mês provisório e nos estornos. Um levantamento anterior cita `partner` com CNPJ, mas não registra o formato. Nada é programado sobre esse nome sem a confirmação.

## Regras de negócio
1. **Mesma produção das Metas** (specs 045 e 046): prêmio cheio na emissão, uma vez por apólice. Quantidade = emissões que entraram nas Metas. O valor vai para a corretora da linha de emissão.
2. **Comissão** = soma da comissão das linhas da corretora no extrato do mês, com todas as parcelas e estornos. Nunca por percentual. No mês provisório o portal deixa a comissão vazia por linha: fica nula por corretora, e só prêmio e quantidade são conferidos.
3. **Conferência em centavos inteiros:** em cada mês, prêmio, quantidade e, quando houver, comissão das corretoras somam exatamente o total conferido. Qualquer divergência, ou linha sem corretora identificada: **nada por corretora é gravado, em mês nenhum**, o motivo é registrado sem nome nem valor e a coleta total segue como hoje.
4. **Mês fechado não muda.** O detalhe por corretora de um mês fechado, uma vez gravado, é imutável. Se ainda não houver, é gravado uma única vez, se somar o total que vale para aquele mês.
5. **Ligação pelo CNPJ** exato, 14 dígitos, com `corretores.documento` do mesmo tenant, sem anonimizados. Nunca por nome. Sem par, vai para não vinculados.
6. **Religação:** a ligação é calculada na leitura, pelo CNPJ gravado. Cadastro novo ou corrigido vale na consulta seguinte. A função do Bradesco (`producao_revincular_documento`) só atualiza as tabelas do prêmio aceito e depende de um clique; não serve aqui.
7. **Corretora pessoa física:** o CPF não é gravado. O valor entra em uma linha única "pessoa física", nos não vinculados.
8. Coleta repetida não duplica linhas.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| justos_renda_corretoras | tenant_id, importacao_id, competencia | uuid, uuid, date | não | FK para `justos_renda_importacoes`, no mesmo tenant |
| | documento | text | sim | CNPJ com 14 dígitos; nulo só na linha de pessoa física |
| | premio_centavos, quantidade | bigint, integer | não | únicos por importação, competência e documento |
| | comissao_centavos | bigint | sim | nula no mês provisório |

Motivo da última divergência: coluna nova em `justos_coleta_config`. Migração 0087, reversível, depois da 0086 (PR #459). Descida com dados recusa, como na 0082.

## Contrato da API
| Método | Rota | Permissão | Request | Response | Erros |
|---|---|---|---|---|---|
| GET | /justos/corretoras | gestor, administrativo, comercial | `competencia`, `periodo=mes\|ano` | posição, corretora, prêmio, quantidade, comissão (só editor de Metas) | 403, 422 |
| GET | /justos/corretoras/nao-vinculadas | gestor, administrativo | `competencia`, `periodo` | CNPJ, prêmio, quantidade, comissão (só editor de Metas) | 403, 422 |

## Telas
Nenhuma aqui. Ranking na F5 (#453) e mapa na F6 (#454).

## Casos de borda
- Corretora só com parcelas antigas no mês → prêmio e quantidade zero, comissão preenchida.
- Mesma apólice com corretoras diferentes → prêmio para a da emissão; comissão para a de cada linha.
- Ano com mês sem detalhe → a resposta diz quais meses faltam; o ano nunca parece completo sem estar.
- Comissão com fração de centavo → a conferência atual aceita até 1 centavo por linha entre linhas e resumo. A regra 3 é exata e pode recusar meses que hoje passam. Medir com `--conferir`, só com contagens, antes de ligar.

## Permissões
- RLS por tenant, como nas tabelas irmãs. `crm_app` só lê e insere, sem UPDATE nem DELETE.
- Comercial: só linhas de corretoras da própria carteira, sem comissão, total geral, posição no ranking geral, contagem ou não vinculadas. A posição dele é dentro da própria carteira.

## Dados pessoais envolvidos
Nenhum gravado. Segurado, placa e CPF não saem da página do portal. O identificador da apólice fica só na memória da coleta.

## Fonte de dados
A mesma consulta da spec 046, com o campo da corretora a confirmar. Exemplos só fictícios.

## Critérios de aceite
- **Dado** um mês em que as corretoras somam o total **quando** a coleta termina **então** cada uma fica gravada.
- **Dado** 1 centavo de diferença em um mês **então** nada por corretora é gravado, o motivo aparece e o total é gravado como hoje.
- **Dado** um mês fechado já detalhado **quando** a coleta traz outro valor **então** ele não muda.
- **Dado** um CNPJ sem cadastro **então** aparece em não vinculadas; depois do cadastro, sai de lá e entra no ranking.
- **Dado** um comercial **então** a resposta não tem comissão nem sinal de corretora alheia.
- **Dado** dois tenants **então** um não vê o outro.
- **Dado** a mesma coleta duas vezes **então** não há linha repetida. A migração sobe e desce.

## Fora do escopo
- Tela, mapa, produção anterior a 2026 e metas por corretora.
