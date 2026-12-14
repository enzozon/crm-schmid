# Spec 030 — Vistoria dos cadastros pendentes nos sites das seguradoras (Youse primeiro)

- **Status:** aprovada (Enzo, 14/12/2026)
- **Issue:** #314
- **Tamanho (/maestro):** crítica (migração, dado de corretora, integração com portal logado, muda status de pedido em lote)
- **Autor / data:** Claude (orquestrador) — 14/12/2026

## Objetivo

A fila de cadastro tem 343 pares pendentes em 112 pedidos; 334 vieram do Forms antigo e estão em
`solicitado` sem saber a situação real. O Enzo quer encerrar o que já está resolvido conferindo
**no site de cada seguradora** se a corretora já tem cadastro. Os documentos antigos do Drive são
ignorados para isso. Sucesso = fila menor e cada par com a situação real comprovada pelo site.

## Decisões (Enzo, 14/12)

| # | Decisão |
|---|---|
| V1 | Já cadastrada em **outra assessoria** → o par fecha (não fica aberto para transferência). |
| V2 | Começar pela **Youse**, um robô de consulta por seguradora, um de cada vez. |
| V3 | Consulta em lote pelo navegador (como a carga da spec 029), não botão no pedido. |
| V4 | Cruzar com a lista das corretoras que já são nossas no portal da seguradora. |
| V5 | Na recusa por outra assessoria, marcar o vínculo na base e criar o corretor a partir do pedido se estiver ausente (Enzo, 14/12). |

## Regras

1. **Escopo:** pares da seguradora com status em `solicitado`, `em_analise`, `pendente` ou
   `pronto_para_envio`, de qualquer origem. Corretora identificada pelo `pedidos_cadastro.cnpj`.
2. **Lista "nossas" (Youse):** o script lê todas as páginas de
   `https://parcerias.youse.com.br/corretoras` (logado com a assessoria Schmid) e monta o
   conjunto de CNPJs. O script abre a lista e clica em sequência nos links da paginação
   (`02`, `03`, etc.), conferindo o número da página na requisição GraphQL.
   A lista também atualiza `vinculos_seguradora` da Youse (fonte `portal`,
   `status_verificado = cadastrado`, `verificado_em = agora`) pelo mesmo caminho da carga de portal da
   spec 011 (CSV `codigo;nome;cnpj;status_no_portal` + importador existente), sem regra nova.
3. **Consulta (Youse):** abre `https://parcerias.youse.com.br/corretoras/cadastro`, digita o CNPJ e
   lê a resposta. **Nunca** clica em "Continuar" nem envia nada. Resultado por par:
   - consulta válida e CNPJ na lista "nossas" → par `concluido` (regra 17 da carteira vale como hoje);
   - aviso "Já existe um cadastro com esse CNPJ" e fora da lista → par `recusado` com
     `motivo_recusa = 'outra_assessoria'`, histórico com a observação
     «já cadastrada em outra assessoria na Youse» e auditoria. Se o corretor estiver ausente,
     a vistoria cria o registro com os mesmos campos e a mesma procedência da promoção da
     carteira, atribui «A distribuir», audita com `criar_corretor_vistoria` e soma
     `corretor_criado`. Para um corretor existente, somente o vínculo na base é atualizado.
     Em ambos os casos o vínculo Youse recebe `status_verificado = outra_assessoria` e
     fonte `portal`, respeitando a regra de vínculo manual abaixo. Na recusa, o
     `corretor_id` do pedido permanece como estava;
   - sem aviso (formulário segue) → nada muda; o par segue para o cadastro;
   - qualquer outra coisa (erro do site, tela inesperada, timeout) → nada muda, conta como `falha`
     com motivo curto; o lote segue.

   Ao concluir ou recusar um par, a vistoria preserva vínculos de fonte `manual` e envia
   discordâncias para a fila com o tipo `divergencia_status`, como na carga de portal.
   Se já houver corretor anonimizado com o CNPJ, o par fecha com histórico e auditoria,
   sem promoção, criação de corretor ou gravação de vínculo. Cada par desse caso soma
   `corretor_anonimizado`.
4. Na lista "nossas" e consulta `livre` → par `concluido` (a lista manda,
   Q27 da spec 011) e a contagem `divergente` sobe para conferência. Erros de consulta contam em
   `falha` e mantêm o par aberto.
5. **Gravação:** cada mudança de par grava `pedido_historico` (observação da regra 3 na recusa,
   `vistoria:<seguradora>:<resultado>` na conclusão)
   e `auditoria_cadastro` com ação nova `vistoria`. Idempotente: rodar de novo não muda par já fechado.
   `--dry-run` não grava nada e usa os mesmos estados elegíveis do fechamento.
6. **Migração 0057:** `outra_assessoria` entra no CHECK de `motivo_recusa`; ação `vistoria` na auditoria
   e ação `criar_corretor_vistoria` entram no CHECK. O downgrade falha se houver recusa com
   o motivo novo ou auditoria com uma dessas ações.
7. **Navegador:** Chrome do Windows com o perfil dedicado da spec 029 (`chrome-drive`, CDP 9224),
   reaproveitando a abertura que já existe. Sem sessão na Youse (redireciona para login) → para com `navegador_sem_login`, nada gravado.
   Pausa de 2 s entre consultas (padrão; `--pausa`).
8. **Dados:** nenhum CNPJ, nome ou print vai para log, saída, commit ou modelo. A saída é só JSON de
   contagens: `nossas_no_portal`, `consultados`, `concluido`, `outra_assessoria`, `sem_cadastro`,
   `divergente`, `corretor_criado` (criações na recusa, uma por CNPJ), `corretor_anonimizado`
   (pares fechados com corretor anonimizado) e `falha` (por motivo). A prévia também calcula
   essas contagens. Lista "nossas" é lida em memória; o CSV temporário (se usado
   para o importador) fica fora do repositório com permissão 600 e é apagado no fim.
9. **CLI:** `crm vistoria <seguradora> --tenant <nome|uuid> [--dry-run] [--limite N] [--pausa S]`,
   operador (`crm_owner`). Cada seguradora é um adaptador com duas funções: `nossas() -> set[cnpj]` e
   `consultar(cnpj) -> 'ja_existe' | 'livre' | falha`. Só a Youse agora.

## Fora do escopo

- Robô de cadastro da Youse (a tela de documentos vem depois, em outra spec).
- As outras seguradoras (cada uma entra como adaptador novo, com o passo a passo do Enzo).
- Tela ou botão no CRM.

## Testes

- Adaptador Youse com páginas falsas (HTML fixo fictício): lista paginada, aviso "já existe", formulário
  livre, tela inesperada, redirecionamento para login.
- Lote com banco de teste: os quatro resultados, idempotência, `--dry-run`, histórico/auditoria, RLS
  (operador grava; `crm_app` não chama a função de gravação, se houver função).
- Migração 0057 para cima, para baixo e para cima.

## O que fica com o executor

Seletores da Youse (o orquestrador mapeia a estrutura da página logada sem ler dados e passa no pedido
da tarefa), formato interno do adaptador, se a gravação é por função SQL ou pelo ORM do operador.

## Respostas da leitura do construtor (decisões do orquestrador, salvo marcadas)

- CNPJ casado só pelos dígitos (`normalizar_documento`); par sem CNPJ válido → `falha:sem_cnpj`.
  Só pares que já existem mudam; corretora da lista "nossas" sem pedido só atualiza a base.
- `concluido` só vem da lista "nossas" (que traz o código); a consulta sozinha nunca conclui.
- Mudança de par usa o mesmo caminho de transição que a tela usa hoje (regras, gatilhos e cascata
  para o status do pedido iguais); se a transição `solicitado → recusado` não existir, o executor
  usa uma função SQL do operador com as mesmas gravações.
- `motivo_recusa` é CHECK (alterável e reversível); se `auditoria_cadastro.acao` for enum, a ação
  `vistoria` entra com `ADD VALUE` e o downgrade documenta que o valor fica.
- Commit por par; o lote retoma de onde parou ao rodar de novo.
- `--dry-run` não chama o importador da base: só conta.
