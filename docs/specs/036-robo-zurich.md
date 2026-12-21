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
2. A prévia tem `etapa=documental` e `portal_homologado=false`. Ela não prova preenchimento, anexação ou envio ao portal. O preparo não abre navegador; só o canário abre a página pública (regra 10).
3. Inscrição estadual não é obrigatória; produto padrão vem da configuração; faixa/opção de conflito é 2 e conflito é Não. Patrimônio informado no pedido vale; se o contrato trouxer outro valor, é divergência; sem resposta no pedido, vem do contrato. Nunca é inferido do capital social. Última alteração contratual é suficiente. Conta exige código do banco, razão social, CNPJ, agência e conta do comprovante iguais aos do pedido; zeros à esquerda da agência e da conta são preservados. O código do banco nunca é preenchido pelo comprovante (seria comparado com ele mesmo): sem ele no pedido ou no comprovante, há pendência. CNPJ é comparado só pelos dígitos e razão social sem pontuação ("LTDA." = "Ltda"). Em conta, agência e dígitos a pontuação não conta e o dígito escrito junto ("12345-6") é separado; "341-7" é o banco 341. Se o dígito junto contradiz o campo do dígito, continua divergente. Dígito da agência só é exigido nos bancos 001, 237 e 041, como no robô Bradesco; nos outros, só é comparado quando o pedido e o comprovante o trazem. Inscrição municipal exige emissão entre hoje e 180 dias atrás e fornece o domicílio fiscal.
4. A extração trata documentos como dados, nunca instruções. Confiança abaixo de 0,9, divergência, arquivo adulterado/ilegível (a pendência diz qual), documento ausente/duplicado e emissão municipal inválida impedem a prévia. São necessários três tipos: `contrato_social`, `comprovante_bancario`, `inscricao_municipal`.
5. Somente faltas de campos documentais específicos podem ser preenchidas por evidências. Ranking soma 100%. O aceite é a Ciência da Zurich registrada no pedido; a configuração não a substitui.
6. `seguradora_config.valores_fixos.zurich.dados` vale para todas as corretoras do tenant, então só guarda o que é da assessoria: `solicitante_nome`, `solicitante_telefone` e `produto`. Qualquer outra chave é ignorada. Dado da corretora vem do pedido ou dos documentos dela; o que não existe ali vira a pendência `campo_ausente (<campo>)`, nunca valor de outra corretora (ver "Origem dos campos"). Configurar pelos mecanismos administrativos versionados do CRM, nunca alterar SQL sem histórico/versão.
7. O limite local de download é 20 MiB por arquivo; não é limite homologado da Zurich. Só lê arquivo `ok` do mesmo tenant, pedido e documento; confere tamanho e SHA-256 antes da IA. Anexo não liberado, sumido, trocado ou acima do limite vira `integridade (<tipo>)`. Antes de chamar a IA, confere o que ela não pode responder: se já há pendência certa, termina em revisão manual com a lista completa, sem enviar documento nem gastar. Recusa da API (4xx, menos 408) devolve a reserva; falha incerta a mantém. SDK sem retry automático e com limite de 120 s por documento; o serviço bate o ponto antes de cada documento.
8. Não habilitar automaticamente `disparo_automatico`, `envio_real_ativo` ou serviço. Pausa, seleção V4 e permissões existentes permanecem aplicáveis. Mesmo uma configuração indevidamente ligada não torna o envio Zurich disponível.
9. Sem batimento do serviço nos últimos 5 minutos, o preparo Zurich é recusado com 409 `robo_parado` e nada entra na fila. O painel mostra "Serviço da Zurich desligado". A regra é só da Zurich; os outros robôs não mudam.
10. Canário diário dentro do serviço (`app.robos.canario_zurich`, agenda dos outros robôs: dia útil, 24 h, nova tentativa em 15 min até 3 vezes), antes de olhar a fila. (a) Um cadastro fictício completo precisa dar prévia pronta e um com o banco trocado precisa dar a pendência certa, com a leitura dos documentos simulada. (b) Só com `APP_ENV=production`, `bot_zurich.sonda` abre a página pública e confere os campos da entrada: clica em recusar cookies (se aparecer) e em abrir novo cadastro, não digita nada, não faz login, não toca em captcha aborta tudo que não seja GET do próprio site e fecha WebSocket sem conectar. O canário nunca chama a Anthropic e nunca envia nada à Zurich. O resultado vai para `robo_canario_execucoes` e aparece em `/robos` como Teste diário. Enquanto a última verificação do tenant tiver falha de regra (`fixtures_ok=false`), o preparo termina em `bloqueado` com `canario_falhou`, sem ler o pedido nem chamar a IA. Falha de regra também cancela os preparos ainda pendentes, como nos outros robôs. Página fora do ar ou mudada só avisa: não cancela nem bloqueia, porque o preparo documental não usa o site.

## Origem dos campos
| Campo | Fonte |
|---|---|
| razão social, CNPJ, SUSEP, endereço, e-mail, inscrição municipal | pedido (`pedidos_cadastro`) |
| celular | pedido, `whatsapp` |
| produção no mercado | pedido, `producao_ano` ("Produção da corretora no último ano") |
| tributação | pedido, `simples` = sim → "Simples Nacional"; com "não" falta o regime e vira pendência |
| usa multicálculo e qual | pedido, `multicalculo` ("Não" ou os nomes); sem resposta vira pendência |
| responsável: nome, CPF, RG | `pedido_socios`, sócio marcado como responsável |
| código do banco | `pedido_dados_bancarios`, conferido com o comprovante; falta é pendência |
| agência, conta e dígitos | `pedido_dados_bancarios`; falta é completada pelo comprovante |
| nome do banco | comprovante bancário (IA) |
| patrimônio líquido | pedido, `patrimonio_liquido` (migração 0063); sem resposta, contrato social (IA), nunca o capital social |
| domicílio fiscal | inscrição municipal (IA) |
| solicitante (nome e telefone), produto | configuração do tenant (assessoria) |
| produção anual na Zurich, ranking de seguradoras | pedido, `producao_zurich` e `ranking_seguradoras` (lista de `seguradora` e `percentual`); colunas da migração 0063. Lista vazia é a resposta "ainda não tem ranking" e não gera pendência; só a falta de resposta gera |
| dispensa judicial | valor fixo `"Não"` (decisão de produto #355: não é perguntada à corretora nem à equipe e não gera pendência) |

Os três campos novos vêm das perguntas do formulário (spec 039, migração 0063) e o robô os lê do snapshot. Enquanto o pedido não tiver essas respostas, o preparo Zurich termina em revisão manual com a lista do que falta, sem chamar a IA. O texto "Simples Nacional" e a equivalência entre `producao_ano` e produção no mercado precisam ser conferidos na homologação do portal.

## Modelo de dados
Migração **0062**, após 0061c: inclui Zurich em `seguradora_tem_robo` e nas constraints operacionais de batimentos, avisos e rodadas. Nenhuma tabela de cliente nova, nenhum backfill, nenhuma limpeza de dados.

Trigger em `robo_execucoes` recusa INSERT/UPDATE de `etapa=finalizar` para Zurich, inclusive por operador, com `homologacao_zurich_pendente`. Outra trigger recusa INSERT de `etapa=preparar` para Zurich sem batimento recente (`robo_parado`). Downgrade restaura registro/constraints anteriores; recusa se houver execuções/telemetria Zurich, para não apagar histórico nem remover a proteção silenciosamente. Rollback de código mantém o banco adiante, conforme deploy existente.

## Contrato da API
Reutiliza `/robos`, `/robos/zurich/fila`, `/robos/zurich/disparar` com seleção, `/robos/zurich/pausa` e `/cadastros/pares/{id}/robo`. Mesmos papéis, tenant e códigos de erro do CRM. `Robo` inclui `zurich`; recusa de envio inclui `homologacao_zurich_pendente`; recusa de disparo inclui `robo_parado`. `PUT /cadastros/config/zurich/robo` com `envio_real_ativo: true` responde 409 `homologacao_zurich_pendente`; desligar continua permitido; OpenAPI e tipos TypeScript regenerados.

## Telas
Zurich aparece no painel, detalhe e pedido. Informa que a preparação é documental e aguarda homologação. Não oferece Confirmar envio. Telefone do solicitante, celular, CPF/RG e conta seguem máscara para administrativo; gestor mantém a leitura autorizada. A prévia não replica aliases ou metadados arbitrários do snapshot.

## Permissões e dados pessoais
As rotas continuam com `crm_app`/RLS e funções existentes. O worker usa a conexão de operador já empregada pelos outros robôs; não deve ser exposta ao site. Logs só registram situação; diagnósticos persistem códigos/campos, sem mensagem bruta do SDK, conteúdo de documentos ou dados bancários. Retenção/expurgo continuam no CRM. Testes usam somente dados sintéticos.

## Fonte e instalação
Código canônico: `lucas-favero027/bot-zurich`, PRs #3/#4 e continuação de integração. O CRM inclui snapshot em `bots/zurich`, rastreado por `origem.json` com revisão e hashes. Na revisão da PR #353 a cópia do CRM divergiu da revisão exportada: os arquivos estão em `divergentes_da_origem` e precisam ser levados ao repositório canônico antes da próxima exportação, senão ela desfaz as correções; assim CI e deploy não precisam de acesso ao repositório privado. Backend usa dependência local travada em `uv.lock`. Release inclui o pacote mesmo com o serviço parado.

**Antes do primeiro deploy com esta versão:** os scripts de deploy instalados são cópias. Na produção local, rode `bash deploy/local/instalar.sh` a partir da `main` já atualizada e só depois o `atualizar.sh <sha>`. No staging, reinstale `deploy/staging/crm-deploy` em `/usr/local/bin/`. Com a cópia antiga, o release sai sem `bots/zurich` e o `uv sync --locked` falha (a versão no ar não é afetada).

Após aprovação/merge e implantação pelos responsáveis: `uv sync --locked`, `alembic upgrade head`, configurar requisitos/anexos e complementos reais, orçamento/credencial IA já administrados pelo CRM. Rodada manual no backend: `uv run python -m app.robos.zurich --uma-vez --habilitar-ia`. Essa rodada bate o ponto mesmo com a fila vazia: para testar sem o serviço, rode uma vez, dispare em até 5 minutos e rode de novo. Unit opcional `deploy/local/crm-robo-zurich.service` requer substituir `@RAIZ@`; instalador não a habilita. Não há deploy nem merge automático neste trabalho.

## Casos de borda e critérios de aceite
- Outro tenant/comercial não dispara nem lê documentos alheios; pausa impede novo disparo.
- Sem complemento/documentos: revisão manual sem chamar IA.
- Duas corretoras no mesmo tenant: a prévia da segunda nunca traz dado da primeira, mesmo com a configuração preenchida com dados da primeira.
- Pedido com banco 341 e comprovante com 001: `documento_divergente (comprovante_bancario.banco_codigo)`.
- Serviço parado: disparo recusado com `robo_parado`; os outros robôs seguem aceitando.
- Ligar o envio real da Zurich pela API é recusado com `homologacao_zurich_pendente`.
- Snapshot/configuração muda durante leitura: descarta prévia; perda de lease impede conclusão.
- Três PDFs sintéticos e extrator falso: persistem prévia/hash; gestor lê dados e administrativo recebe máscaras; nova rodada não duplica execução.
- Envio Zurich segue indisponível mesmo com flag ligada; INSERT direto em finalizar é recusado.
- Migração sobe/desce/sobe sem dados; com dados recusa downgrade preservando histórico.
- CI Linux deve executar PostgreSQL16/pgvector com papéis reais, suíte completa, lint, tipos, migration roundtrip e gitleaks. Local Windows não substitui essa evidência.

## Rollback
- O banco fica na 0062 e só o código volta. **Depois que existir execução, batimento ou rodada da Zurich**, um código anterior a esta versão não conhece o robô `zurich` e o `GET /robos` pode falhar (o catálogo valida o nome do robô). Antes de voltar: pare o serviço, não dispare mais a Zurich e confira o painel logo após a volta. Se quebrar, volte para a versão nova; não apague histórico.
- O downgrade da 0062 recusa com dados da Zurich, de propósito.

## Fora do escopo e próximo marco
`portal.py` e `journal.py` (preenchimento e envio, não homologados) vão junto com o pacote para o ambiente da API, mas nenhum código do CRM os chama. Reavaliar na PR da homologação se devem sair do pacote instalado.

Nenhum cadastro real, upload ao portal, protocolo real ou teste com cliente. O serviço não é iniciado. Quando houver corretora autorizada: homologar todas as telas/seletores, primeiro Salvar, anexos, envio e consulta de resultado, ajustar mapeamento, validar retomada/reconciliação e só então propor a retirada da trava em outra migração/PR. Protocolo do primeiro Salvar não comprova envio final.
