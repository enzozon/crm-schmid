# Spec 017c — Cadastro concluído vira corretora na carteira (F1b2, regra 17)

- **Status:** aprovada (detalha a regra 17 e a decisão D3 da spec 017)
- **Issue:** #118
- **Tamanho (/maestro):** crítica (migração, dados pessoais, procedência da carteira)
- **Autor / data:** executor (Claude) — 2026-12-07

## Objetivo

Quando um par (pedido × seguradora) vai para `concluido`, a corretora passa a existir na carteira e o vínculo com aquela seguradora fica `cadastrado`. Ninguém precisa redigitar o cadastro. O que já existia na carteira (spec 011) não é sobrescrito.

## Regras de negócio

1. **Mesma transação:** `cadastro_mudar_status(par, 'concluido', obs)` chama `carteira_promover_pedido(par)` depois de gravar o status e o histórico. Se a promoção falhar, o status também volta.
2. **Corretora nova** (não existe corretor do tenant com `documento = cnpj`):
   - cria `corretores` com `tipo = 'pj'`, `origem = 'forms'`, `nome = razao_social` e os campos conferidos do pedido: `susep`, `email` (minúsculo), `telefone`, `whatsapp`, endereço (`cep`, `logradouro`, `numero`, `complemento`, `bairro`, `cidade`, `uf`) e `multicalculo` (itens aparados, sem vazios, unidos por `, `);
   - `etapa = 'ativo'` se o pedido tem SUSEP; senão `prospecto` (mesma regra do importador da planilha);
   - responsável: o `responsavel_id` do pedido, se for comercial ativo; senão o usuário de sistema "A distribuir" (o mesmo do importador, criado se faltar);
   - grava `procedencia_campos` de cada campo preenchido com `fonte = 'cadastro'`. A carga da planilha só sobrescreve campo com fonte `planilha`, então diverge em vez de reverter o cadastro.
3. **Corretora existente:** não altera `corretores` nem `procedencia_campos`. Cada campo do pedido preenchido e diferente do valor da carteira vira um item `divergencia_planilha` na fila de revisão, com payload `{campo, planilha: <valor do cadastro>, sistema: <valor da carteira>, origem: 'cadastro', protocolo}`. `aprovar` adota o valor do cadastro (mesmo efeito do item da planilha); `ignorar` mantém o da carteira.
4. **Vínculo:** `vinculos_seguradora (corretor, seguradora)` recebe o conferido: `status_verificado = 'cadastrado'`, `fonte = 'manual'`, `verificado_em = now()`, `verificado_por` = quem concluiu. `status_planilha` nunca muda (vínculo novo fica com o default `nao_verificado`).
   - Se o status anterior (o conferido, ou o da planilha se o conferido falta ou é `nao_verificado`; valores `nao_verificado` são descartados) era diferente de `cadastrado`, grava um item `divergencia_status` com payload `{seguradora: <nome>, motivo: 'cadastro_concluido', status_verificado: 'cadastrado', status_anterior, origem: 'cadastro', protocolo}`. O item é informativo: `aprovar` e `ignorar` só fecham o item. A função `revisao_gravar_vinculo` recusa esse motivo.
5. **Liga o pedido:** `pedidos_cadastro.corretor_id` recebe o corretor (criado ou achado).
6. **Idempotência:** concluir outro par do mesmo CNPJ (outra seguradora ou pedido novo) acha o corretor pelo CNPJ, faz upsert do vínculo pela PK e a fila descarta item igual (`fila_revisao_chave` desconsidera o protocolo nos itens gerados pelo cadastro). Nada duplica.
7. **Concorrência:** `cadastro_mudar_status` preserva a trava da 0017 pelo par (tenant, CNPJ), compartilhada com o envio pelo portal. Dois pares do mesmo CNPJ concluídos ao mesmo tempo criam um só corretor.
8. **Auditoria:** grava `auditoria_cadastro` com `acao = 'promover_carteira'`, pedido, par e seguradora.

## Modelo de dados

| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| auditoria_cadastro | acao | text | não | CHECK ganha `promover_carteira` |

Migração `0018`:
- cria `carteira_promover_pedido(uuid) RETURNS uuid`: `SECURITY DEFINER`, dono `crm_owner`, `SET search_path = pg_catalog, public, pg_temp`, EXECUTE revogado de `PUBLIC`, `crm_app`, `crm_auth` e `crm_publico` (só a `cadastro_mudar_status` chama);
- recria `cadastro_mudar_status` com a chamada (o texto vem da 0017, com uma linha a mais);
- reversível: o downgrade restaura a função da 0017, remove a nova, restaura a chave da fila e a função de revisão e volta o CHECK. Se houver auditoria `promover_carteira`, exige `CRM_PERMITIR_DOWNGRADE_COM_DADOS=1` para apagá-la. Corretores, vínculos e itens de revisão já criados ficam (são dados da carteira).

## Contrato da API

N/A nesta fase: a rota de mudança de status é da F1b.

## Casos de borda

- Corretor anonimizado (LGPD) com o mesmo CNPJ: não é achado (`documento` nulo). A corretora pediu o cadastro de novo, então cria um corretor novo.
- Pedido sem SUSEP → `prospecto`; com SUSEP → `ativo`.
- Campo vazio no pedido → não grava nem diverge.
- Tenant sem usuário "A distribuir" → criado sem login (`sistema = true`), como no importador.
- Hash da procedência: `sha256` do texto JSON do valor (`to_jsonb(valor)::text`). Para texto ASCII é igual ao `_hash` do importador.

## Permissões

- Só quem pode concluir (gestor e administrativo, pela `cadastro_mudar_status`). A função nova não é executável pelo `crm_app` nem pelo `crm_publico`.

## Dados pessoais envolvidos

- E-mail, telefone, WhatsApp e endereço da corretora vão para `corretores` (carteira) e, em divergência, para o payload da fila (retenção da spec 011b). O resumo da fila mascara e-mail, telefone, WhatsApp e os campos pessoais do endereço. Nada vai para log. Testes só com dados fictícios.

## Critérios de aceite (`backend/tests/test_cadastro_carteira_db.py`)

- **Dado** um par `enviado` de CNPJ novo **quando** o gestor conclui **então** existe um corretor com o CNPJ, `origem = forms`, procedência `cadastro`, vínculo `cadastrado`/`manual`/verificado por ele, `pedidos_cadastro.corretor_id` ligado e auditoria `promover_carteira`.
- **Dado** corretor existente com cidade diferente e procedência `planilha` **quando** conclui **então** a cidade e a procedência não mudam e há item `divergencia_planilha` com origem `cadastro`.
- **Dado** vínculo com `status_planilha = outra_assessoria` **quando** conclui **então** `status_verificado = cadastrado`, `status_planilha` intacto e há item `divergencia_status`.
- **Dado** dois pares do mesmo CNPJ (Excelsior e Bradesco) **quando** os dois são concluídos **então** há um corretor, dois vínculos e nenhum item repetido.
- **Dado** um erro na promoção **quando** conclui **então** o status do par não muda.
- `upgrade head` → `downgrade 0017` → `upgrade head` funciona e o downgrade remove a função nova.

## Fora do escopo

- Contato (`contato_nome`) em `contatos_corretor` e dados bancários do pedido em `corretor_dados_bancarios`.
- Rota HTTP e tela.
