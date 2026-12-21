# Spec 039 — Perguntas novas do formulário, para todas as corretoras

- **Status:** aprovada (Enzo, 2026-12-16)
- **Issue:** #355 (vem antes do robô da Youse)
- **Tamanho (/maestro):** crítica (dado pessoal de terceiro + migração)
- **Autor / data:** orquestrador — 2026-12-16

## Objetivo
Os robôs da Youse (spec 038) e da Zurich (spec 036) precisam de respostas que o pedido não tinha. O formulário passa a perguntar a todas as corretoras, e os pedidos já abertos podem ser completados pela equipe ou pela corretora.

## Regras de negócio
1. Perguntas, todas obrigatórias no formulário do portal:
   - relacionamento com funcionário da Youse ou da CNP; com "sim", tipo, nome e área do funcionário;
   - produção anual na Zurich, em reais (0 = ainda não produz) — rótulo "Quanto a corretora produz por ano na Zurich (R$)" no portal e "Produção anual na Zurich" no CRM; a coluna segue `producao_zurich`;
   - ranking de seguradoras: de 1 a 10 linhas com seguradora e percentual, sem repetir (caixa, acento e espaço não diferenciam), somando 100%; ou a declaração de que ainda não tem produção para informar;
   - patrimônio líquido, em reais, zero ou maior (a validação da Zurich recusa valor negativo);
   - principal linha de negócio na Zurich (#368): lista fixa das 15 opções do portal da Zurich, coluna `linha_negocio_zurich` (migração 0065). Vira o `produto` do robô da Zurich; sem resposta, `campo_ausente` produto.
   - PEP (#368): "você ou algum sócio se enquadra como PEP (pessoa politicamente exposta)?", sim/não, coluna `pep` (migração 0065), obrigatória no portal. O robô da Zurich leva em "Enquadra-se como PEP"; o "Código da Natureza da prestação de serviços (Lei 116/2003)" é fixo `10.01` no robô, sem pergunta. No portal da Zurich os dois campos só habilitam depois do pré-cadastro aprovado: ficam prontos no snapshot (`pep`, `codigo_natureza_servico`) e entram na prévia; ainda não são obrigatórios.
   - Regime tributário (#368): Simples Nacional, Lucro Presumido ou Lucro Real, coluna `regime_tributario` (migração 0065), obrigatória no portal. Um gatilho do banco mantém `simples` coerente (Simples Nacional = true; os outros = false); pedido antigo com `simples=true` vira Simples Nacional. O robô da Zurich usa a resposta em `tributacao`; sem resposta e sem Simples, `campo_ausente` tributacao.
   - *(Decisão do produto: dispensa judicial é sempre "Não", não é perguntada no portal nem no CRM e não tem coluna no banco; o robô da Zurich preenche `"Não"` fixo.)*
2. Na API são opcionais, porque portal e API sobem separados. Sem resposta é "não respondida", nunca "não". "Ainda não tem ranking" é uma resposta e é gravada como lista vazia.
3. Nos pedidos abertos, a equipe responde na página do pedido, em parte ou tudo, sem abrir os dados dos sócios.
4. O link "completar" pede só as perguntas em aberto, todas de uma vez, sem reabrir os sócios. Resposta já dada não é trocada pelo link. Pedido com todos os pares encerrados não pede nada.
5. Cada resposta entra só no snapshot da seguradora que usa: relacionamento na Youse, as outras três na Zurich. Assim as prévias prontas das demais não caem.
6. Erro de validação diz qual campo está errado, com a linha quando é item de lista (`socios.1.cpf`, `ranking_seguradoras.0.percentual`), e nunca repete o valor digitado. A mensagem em cada campo da tela "Sócios e dados do cadastro" é da #357.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| pedidos_cadastro | `relacao_youse` | boolean | sim | nulo = não respondida |
| pedidos_cadastro | `relacao_youse_tipo`, `_nome`, `_area` | text (até 200) | sim | só com `relacao_youse` verdadeiro |
| pedidos_cadastro | `producao_zurich`, `patrimonio_liquido` | numeric(15,2) ≥ 0 | sim | |
| pedidos_cadastro | `ranking_seguradoras` | jsonb (lista) | sim | `[{seguradora, percentual}]`; `[]` = ainda não tem |

Migração 0063, reversível. Com respostas gravadas, o downgrade é recusado sem `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1`. `crm_app` só lê as colunas; a gravação passa pelas funções `SECURITY DEFINER`. Funções novas, só para `crm_publico`: `publico_completar_perguntas_faltando` e `publico_completar_perguntas`.

## Contrato da API
| Método | Rota | Permissão | Mudança |
|---|---|---|---|
| POST | `/publico/pedidos` e `/publico/completar/dados` | portal | aceitam os campos novos, opcionais |
| POST | `/publico/completar/ler` | token | devolve `perguntas`: nomes das perguntas em aberto, nunca as respostas |
| POST | `/publico/completar/perguntas` | token + Turnstile | responde as perguntas em aberto; 204, ou 422 com `campo` (`ja_preenchido`, `token` ou o nome do campo) |
| GET | `/cadastros/pedidos/{id}` | como hoje | devolve os campos novos |
| PUT | `/cadastros/pedidos/{id}/complemento` | gestor, administrativo | sócios, `retem_inss` e `outra_corretora` viram opcionais em conjunto; chave ausente ou nula nas perguntas novas não muda nada |

Campo de item de lista sai com o índice: `socios.1.cpf`, `ranking_seguradoras.0.percentual`.

## Telas
- **Formulário do portal, etapa 3:** as perguntas vêm depois das da spec 026, com a soma do ranking ao vivo.
- **Link "completar":** bloco "Enviar respostas" só com o que falta.
- **Página do pedido:** cartão "Perguntas do cadastro" ("Não respondida" quando em aberto) e o diálogo "Responder perguntas".

## Dados pessoais envolvidos
- Nome do funcionário da Youse ou da CNP: dado de terceiro. Finalidade: declaração exigida pela Youse. Fica fora de log e auditoria (a auditoria só guarda nomes de campos) e é apagado no expurgo dos sócios, mesmo em pedido sem sócios. Na leitura do pedido (`GET /cadastros/pedidos/{id}`), pode ser visto pelo papel `comercial` (decisão registrada após implementação).
- As respostas não vão para o rascunho da spec 020.

## Critérios de aceite
- **Dado** um pedido aberto antes desta spec **quando** a corretora abre o link **então** vê só as perguntas em aberto, e os sócios não mudam.
- **Dado** um ranking que soma 90% **quando** é enviado **então** 422 em `ranking_seguradoras` e nada é gravado.
- **Dado** o portal antigo **quando** envia um pedido sem os campos **então** o pedido é criado e as perguntas ficam em aberto.
- **Dado** um usuário de outro tenant ou comercial **quando** tenta responder **então** recebe 404 ou 403 e nada é gravado.
- **Dado** um percentual inválido na segunda linha do ranking **quando** a equipe salva **então** a tela aponta a linha 2.

## Ordem de publicação
API antes do portal: a API anterior recusa campos que não conhece.

## Fora do escopo
Usar as respostas nos robôs (specs 036 e 038) e trocar resposta já dada pelo link.
