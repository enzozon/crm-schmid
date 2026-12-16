# Spec 036 — Preparação documental Zurich integrada ao CRM

- **Status:** implementada para revisão; envio real pendente de homologação
- **Issue:** #352
- **Tamanho:** crítica (fila, documentos, IA e migração)
- **Autor / data:** Codex — 2026-12-16, a pedido de Lucas
- **Base:** main `8c628cf5608a7afd6b4f22e2585348c71b4ea441`, Alembic 0061, painel V4

## Objetivo
A equipe recebe o cadastro pelo formulário existente, confere os documentos e gera uma prévia Zurich na mesma fila dos demais robôs. Lucas e Enzo podem revisar e integrar essa fase sem criar um cadastro no portal da seguradora. O usuário adiou a homologação real por não haver corretora autorizada de teste.

```text
Formulário existente → pedido/documentos do tenant → fila preparar
  → snapshot/hash do CRM → extração com orçamento do tenant → validação
  → prévia documental OU revisão manual com códigos de pendências
Envio ao portal: bloqueado no banco e ausente na interface Zurich
```

## Regras de negócio
1. Apenas `preparar`: reutiliza reivindicação, lease, snapshot, hash e conclusão de `app.robos.excelsior`; armazenamento oficial de `app.publico.documentos`; orçamento de `app.ia.extracao`. Nenhuma nova API de serviço ou credencial particular.
2. A prévia tem `etapa=documental` e `portal_homologado=false`. Ela não prova preenchimento, anexação ou envio ao portal. Nenhum navegador é aberto por este worker.
3. Inscrição estadual não é obrigatória; produto pode ser configurado; faixa/opção de conflito é 2 e conflito é Não. Patrimônio vem do contrato, nunca é inferido do capital social. Última alteração contratual é suficiente. Conta exige banco, razão social, CNPJ, agência e conta coincidentes; zeros à esquerda são preservados. Inscrição municipal exige emissão entre hoje e 180 dias atrás e fornece o domicílio fiscal.
4. A extração trata documentos como dados, nunca instruções. Confiança abaixo de 0,9, divergência, arquivo adulterado/ilegível, documento ausente/duplicado e emissão municipal inválida impedem a prévia. São necessários três tipos: `contrato_social`, `comprovante_bancario`, `inscricao_municipal`.
5. Somente faltas de campos documentais específicos podem ser preenchidas por evidências. Complementos divergentes do snapshot são recusados. Ranking soma 100%; o aceite do complemento não substitui a Ciência no pedido.
6. `seguradora_config.valores_fixos.zurich`: `dados` (campos sem fonte no pedido), `ranking` (seguradora/percentual), `aceite` booleano. Campos por corretora precisam ser confirmados para aquele pedido; não tornar dados pessoais de uma corretora padrão global do tenant. Configurar pelos mecanismos administrativos versionados do CRM, nunca alterar SQL sem histórico/versão.
7. O limite local de download é 20 MiB por arquivo; não é limite homologado da Zurich. Só lê arquivo `ok` do mesmo tenant, pedido e documento; confere tamanho e SHA-256 antes da IA. Falhas incertas na IA mantêm reserva estimada; SDK sem retry automático.
8. Não habilitar automaticamente `disparo_automatico`, `envio_real_ativo` ou serviço. Pausa, seleção V4 e permissões existentes permanecem aplicáveis. Mesmo uma configuração indevidamente ligada não torna o envio Zurich disponível.

## Modelo de dados
Migração **0062**, após 0061: inclui Zurich em `seguradora_tem_robo` e nas constraints operacionais de batimentos, avisos e rodadas. Nenhuma tabela de cliente nova, nenhum backfill, nenhuma limpeza de dados.

Trigger em `robo_execucoes` recusa INSERT/UPDATE de `etapa=finalizar` para Zurich, inclusive por operador, com `homologacao_zurich_pendente`. Downgrade restaura registro/constraints anteriores; recusa se houver execuções/telemetria Zurich, para não apagar histórico nem remover a proteção silenciosamente. Rollback de código mantém o banco adiante, conforme deploy existente.

## Contrato da API
Reutiliza `/robos`, `/robos/zurich/fila`, `/robos/zurich/disparar` com seleção, `/robos/zurich/pausa` e `/cadastros/pares/{id}/robo`. Mesmos papéis, tenant e códigos de erro do CRM. `Robo` inclui `zurich`; recusa de envio inclui `homologacao_zurich_pendente`; OpenAPI e tipos TypeScript regenerados.

## Telas
Zurich aparece no painel, detalhe e pedido. Informa que a preparação é documental e aguarda homologação. Não oferece Confirmar envio. Telefone do solicitante, celular, CPF/RG e conta seguem máscara para administrativo; gestor mantém a leitura autorizada. A prévia não replica aliases ou metadados arbitrários do snapshot.

## Permissões e dados pessoais
As rotas continuam com `crm_app`/RLS e funções existentes. O worker usa a conexão de operador já empregada pelos outros robôs; não deve ser exposta ao site. Logs só registram situação; diagnósticos persistem códigos/campos, sem mensagem bruta do SDK, conteúdo de documentos ou dados bancários. Retenção/expurgo continuam no CRM. Testes usam somente dados sintéticos.

## Fonte e instalação
Código canônico: `lucas-favero027/bot-zurich`, PRs #3/#4 e continuação de integração. O CRM inclui snapshot em `bots/zurich`, rastreado por `origem.json` com revisão e hashes; assim CI e deploy não precisam de acesso ao repositório privado. Backend usa dependência local travada em `uv.lock`. Release inclui o pacote mesmo com o serviço parado.

Após aprovação/merge e implantação pelos responsáveis: `uv sync --locked`, `alembic upgrade head`, configurar requisitos/anexos e complementos reais, orçamento/credencial IA já administrados pelo CRM. Rodada manual no backend: `uv run python -m app.robos.zurich --uma-vez --habilitar-ia`. Unit opcional `deploy/local/crm-robo-zurich.service` requer substituir `@RAIZ@`; instalador não a habilita. Não há deploy nem merge automático neste trabalho.

## Casos de borda e critérios de aceite
- Outro tenant/comercial não dispara nem lê documentos alheios; pausa impede novo disparo.
- Sem complemento/documentos: revisão manual sem chamar IA.
- Snapshot/configuração muda durante leitura: descarta prévia; perda de lease impede conclusão.
- Três PDFs sintéticos e extrator falso: persistem prévia/hash; gestor lê dados e administrativo recebe máscaras; nova rodada não duplica execução.
- Envio Zurich segue indisponível mesmo com flag ligada; INSERT direto em finalizar é recusado.
- Migração sobe/desce/sobe sem dados; com dados recusa downgrade preservando histórico.
- CI Linux deve executar PostgreSQL16/pgvector com papéis reais, suíte completa, lint, tipos, migration roundtrip e gitleaks. Local Windows não substitui essa evidência.

## Fora do escopo e próximo marco
Nenhum cadastro real, upload ao portal, protocolo real ou teste com cliente. O serviço não é iniciado. Quando houver corretora autorizada: homologar todas as telas/seletores, primeiro Salvar, anexos, envio e consulta de resultado, ajustar mapeamento, validar retomada/reconciliação e só então propor a retirada da trava em outra migração/PR. Protocolo do primeiro Salvar não comprova envio final.
