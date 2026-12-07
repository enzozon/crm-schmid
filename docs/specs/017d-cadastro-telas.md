# Spec 017d — Cadastro nas seguradoras: telas internas (F1c)

- **Status:** aprovada (detalha a spec 017, aprovada no PORTÃO 1 em 2026-12-07)
- **Issue:** #121
- **Tamanho (/maestro):** crítica (dados pessoais e bancários, permissões)
- **Autor / data:** executor (Claude) — 2026-12-07
- **Depende de:** 017b (rotas `/api/cadastros/*`, F1b, #117)

## Objetivo
Dar à equipe interna as telas para acompanhar os pedidos de cadastro nas seguradoras: ver o que chegou, abrir o pedido, mudar o status de cada par e manter a configuração por seguradora. Só consome as rotas da 017b; o backend não muda.

## Regras de negócio
1. A tela oferece só as transições válidas da regra 2 da 017, iguais às de `cadastro_mudar_status`:
   - `pendente` → `documentacao_incompleta`, `em_analise`, `cancelado`;
   - `documentacao_incompleta` → `em_analise`, `cancelado`;
   - `em_analise` → `documentacao_incompleta`, `pronto_para_envio`, `recusado`, `cancelado`;
   - `pronto_para_envio` → `em_analise`, `cancelado`;
   - `enviado` → `concluido`, `recusado`;
   - `envio_indeterminado` → `pronto_para_envio`, com observação obrigatória (o que foi visto na seguradora);
   - `concluido`, `recusado`, `cancelado`: finais, sem ação.
   `enviado` e `envio_indeterminado` são do robô (F4) e nunca aparecem como destino.
2. O servidor continua sendo a autoridade: 409 (`transicao_invalida`) mostra "o status mudou por outra pessoa" e recarrega o pedido; 403 mostra "sem permissão" sem esconder a tela.
3. Pedido marcado como duplicado (`duplicado` na lista, `duplicado_de` no detalhe) aparece com o selo "Duplicado — revisar".
4. "Ver dados bancários" abre um diálogo que avisa, antes de ler, que a leitura fica registrada na auditoria. Os dados só são buscados depois da confirmação, ficam só na memória do componente e somem ao fechar.
5. Documentos: só metadados (tipo, tamanho, situação, data). O download é da F2b3.

## Modelo de dados
Sem mudança (F1a/0017).

## Contrato da API
Sem mudança: usa as rotas da 017b (`GET /cadastros/pares`, `GET /cadastros/pedidos/{id}`, `GET /cadastros/pedidos/{id}/bancarios`, `POST /cadastros/pares/{id}/status`, `POST /cadastros/pares/{id}/aviso`, `GET /cadastros/config`, `PUT /cadastros/config/{seguradora}`), com os tipos de `frontend/src/api/schema.d.ts`.

## Telas
- **Pedidos recebidos** (`/cadastros`): tabela de pares (protocolo, corretora + CNPJ, seguradora, status, atualizado em, corretor avisado). Filtros: status, seguradora, período de atualização ("Atualizado de" / "Atualizado até", filtra `atualizado_em`) e busca por CNPJ, razão social ou protocolo; 50 por página. Estados: carregando, vazio (com e sem filtro), erro com "Tentar novamente".
- **Detalhe do pedido** (`/cadastros/pedidos/{id}`):
  - cabeçalho com razão social, CNPJ, protocolo, origem e selos (duplicado, autopreenchimento falhou);
  - dados da corretora (identificação, endereço, contato, fiscal);
  - aceite e documentos (metadados) para gestor e administrativo; para o comercial, aviso de que não tem acesso;
  - um cartão por seguradora com status, protocolo da seguradora, "corretor avisado em" e o histórico (de → para, origem, observação, data);
  - ações por par (gestor/administrativo): "Mudar status" (diálogo com as transições válidas e observação) e "Registrar aviso" (data/hora e observação);
  - "Ver dados bancários" (gestor/administrativo).
- **Configuração** (`/cadastros/configuracao`): uma seção por seguradora com versão, disparo automático e envio real (só leitura), requisitos (campos e documentos com limite) e valores fixos. Gestor edita requisitos e valores fixos e salva (nova versão); demais papéis só leem e não veem os valores fixos.
- **Navegação:** item "Cadastros" no grupo "Portal" do `AppShell`, para papéis internos; subnavegação Pedidos / Configuração.

## Casos de borda
- Pedido inexistente ou de outro tenant (404) → "Pedido não encontrado", com link para a lista.
- 401 em qualquer chamada → limpa a sessão e vai para `/entrar`.
- 409 ao mudar status → mensagem e recarga do pedido; o diálogo continua aberto para nova escolha.
- 422 no aviso ou na config → mostra o rótulo do campo inválido (`detail.campo` ou `loc`), nunca o valor; o campo recebe foco e `aria-invalid`.
- Falha ao recarregar com o pedido na tela → alerta com "Tentar novamente"; 404/403 na recarga → "não encontrado".
- Par em status final → sem botão "Mudar status".
- JSON inválido nos valores fixos → erro no campo, sem enviar.

## Permissões
| Ação na tela | gestor | administrativo | comercial |
|---|---|---|---|
| Ver lista, detalhe e configuração (requisitos) | sim | sim | sim |
| Ver aceite e documentos | sim | sim | não (a API manda `null`) |
| Botão "Ver dados bancários" | sim | sim | não |
| Mudar status / registrar aviso | sim | sim | não |
| Ver e editar valores fixos; editar requisitos | sim | não | não |

A tela esconde o que o papel não pode; RLS e funções da 0017 continuam a decidir.

## Dados pessoais envolvidos
- CNPJ, razão social, contato (nome, e-mail, telefone, WhatsApp), endereço, dados bancários e aceite. Finalidade: análise do cadastro.
- Dados bancários só sob demanda, com aviso de auditoria; nada vai para `localStorage`, cache de consulta ou log do navegador.
- Testes só com dados fictícios.

## Fonte de dados
N/A (rotas internas da 017b).

## Critérios de aceite
- **Dado** o comercial **quando** abre o detalhe **então** não vê "Ver dados bancários", "Mudar status", "Registrar aviso" nem a edição da configuração.
- **Dado** um par `em_analise` **quando** o gestor abre "Mudar status" **então** só vê `documentacao_incompleta`, `pronto_para_envio`, `recusado` e `cancelado`.
- **Dado** um par `envio_indeterminado` **quando** tenta confirmar sem observação **então** a tela exige a observação.
- **Dado** uma resposta 409 **quando** muda o status **então** aparece a mensagem de conflito e o pedido é recarregado.
- **Dado** uma resposta 403 **quando** muda o status ou salva a config **então** aparece "sem permissão".
- **Dado** o administrativo **quando** confirma o aviso de auditoria **então** os dados bancários aparecem; sem confirmar, nada é pedido à API.
- `pnpm lint`, `pnpm typecheck` e `pnpm test` verdes.

## Fora do escopo
- Download de documentos (F2b3), matriz de situação e "Disparar cadastro" (F4), dashboard (F5), atribuir responsável, revisão da IA.
