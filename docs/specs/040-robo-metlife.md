# Spec 040 — MetLife no repositório do CRM

- **Status:** implementação em branch; homologação pendente
- **Issue:** #364
- **Tamanho:** média
- **Autor / data:** Codex — 2026-12-17

## Objetivo
Trazer o bot Python já testado para o monorepo e conectar a conferência dos dados do pedido à API e à tela autenticada. A homologação real acontecerá depois, em tarefa própria.

## Regras de negócio
1. Reutilizar o pacote canônico sem alterar os hashes e diários existentes.
2. Usar a sessão e a consulta sob RLS já existentes; não aceitar tenant, aceite ou dados cadastrais do navegador.
3. Somente gestor e administrativo podem conferir. Comercial e corretor não acessam a operação.
4. A conferência é parcial: controladores/PEP, campos específicos, documentos e assinaturas continuam pendências. Não inventar dados nem confundir o hash da fonte com aprovação de envio.
5. Não cadastrar, gerar PDF no site, enviar documentos ou e-mail, nem consultar o portal nesta etapa.

## Modelo de dados
Continuação autorizada: migração 0069 registra MetLife na fila comum e cria complementos privados e fila das ações locais com RLS, lease e auditoria. Leitura de pedidos, pares, aceite e metadados pela consulta existente, com crm_app e RLS. Sem banco operacional SQLite compartilhado no servidor web.

## Contrato da API
GET /cadastros/pedidos/{id}/metlife/conferencia: gestor/administrativo. Resposta estrutural com campos mapeados, pendências, versão da fonte e bloqueio de homologação. 401 sem sessão; 403 sem papel; 404 para pedido invisível ou sem par MetLife. Cache-Control: no-store. Sem valores pessoais na resposta.

## Telas
Página do pedido: seção MetLife com ação Conferir dados. Exibe carregamento, falha recuperável e pendências em linguagem operacional. Sem botão de envio real.

## Casos de borda
Sem ciência MetLife, duplicado, status cancelado/enviado ou documentos em quarentena: bloqueios explícitos. Sócio do CRM não vira controlador automaticamente. Ação pendente há mais de 24 h, ou rodando com lease vencida, é encerrada como erro na primeira edição do pedido ou no expurgo. Ação viva só bloqueia mudança que entra no snapshot da MetLife (409; 503 `repetir` no portal público); promoção à carteira, renovação do link e expurgo passam. Troca de tenant é resolvida pela sessão, nunca por parâmetro.

## Permissões e dados pessoais
Reutilizar os papéis e a consulta RLS existentes. Nenhum CPF, contato, banco ou documento em resposta operacional, logs ou fixtures reais. Não ler conteúdo dos anexos neste diagnóstico.

## Fonte de dados
Pedidos do portal já recebidos pelo CRM. Origem do código Python registrada em bots/metlife/origem.json (SHA do commit importado).

## Critérios de aceite
- Pacote instalado por uv sync --locked no backend, disponível no artefato de deploy local/staging.
- Testes do pacote rodam no CI do CRM com Chromium e dados fictícios.
- Conferência usa dados da consulta autenticada e aparece apenas para papéis autorizados.
- main intacta; PR aberta para revisão e homologação futura.

## Fora do escopo
Homologação no site, liberação de ações externas e implantação. A continuação conecta fila/worker e ações locais; gerar formulário/PDF, enviar documentos e consultar a MetLife permanecem bloqueados em banco, API e worker até futura alteração homologada.

## Execução e verificação
1. Importar pacote, testes e docs, registrar origem; instalar dependência e incluir no deploy.
2. Testar e implementar conferência autenticada e seção na tela.
3. Executar lint/typecheck/testes locais disponíveis, CI completo (inclui migrações e RLS) e revisão independente; publicar commits e PR sem merge.

## Continuação aprovada — fila e ações

- Worker Python opcional `app.robos.metlife_worker`, sem habilitação automática. Reutiliza reivindicação, lease, conclusão, batimento e histórico da fila comum para preparar; zero navegador no preparo.
- Complementos exclusivos editáveis pelo gestor com versão otimista; CPF e PEP não são inferidos. Administrativo confere e solicita preparo/validação, sem ler complementos pessoais nem baixar artefatos.
- Ações locais por par: validar documentos, confirmar/revogar conferência das assinaturas, criar rascunho. Atores vêm da sessão; UUIDs dos anexos são resolvidos exclusivamente no pedido/tenant; integridade, MIME, tamanho e PDF conferidos pelo núcleo Python.
- Fila de ações possui uma operação ativa por par, lease e token do worker. Job vencido não é repetido silenciosamente: termina em erro para conferência. Cancelamento só antes do início. Resultados são estruturais, sem dados pessoais.
- Diário SQLite somente no worker, isolado por tenant/par, em pasta privada do CRM. Snapshot original congelado, hash e identidade conferidos antes das etapas posteriores. Nenhuma rota web acessa SQLite ou aceita caminhos/URLs/snapshot do navegador.
- Rascunho e PDF baixados só pelo gestor sob sessão/RLS, com no-store, hash e tamanho; nome e caminho gerados no servidor. Sem SMTP. Um formulário original confirmado é pré-requisito para assinatura e rascunho; antes de homologar, a UI informa a pendência.
- Envio real e consulta ao portal indisponíveis inclusive se alguém alterar flags de configuração: gatilhos recusam finalização, ativação e ações externas. O executor oferece conexões ao núcleo para testes injetados sem portal real; o worker instalado não recebe adaptadores externos.
- Tipos documentais MetLife oferecidos no anexo interno para os pares MetLife; não alterar automaticamente requisitos do site público.
- Downgrade sem dados é testado; com complementos, ações, execuções ou telemetria MetLife, recusa para preservar evidências. O expurgo do CRM (`app.cadastros.expurgo`) apaga complementos e artefatos privados pelo prazo do próprio par (6 meses abandonado, 12 encerrado) ou do pedido expurgado, com ou sem worker.

## Configuração

`seguradora_config.valores_fixos` da `metlife` (editada pelo gestor na tela de configuração):

| Chave | Uso |
|---|---|
| `destinatario_provisionamento` | Um único e-mail, destinatário do rascunho de provisionamento. Exemplo: `provisionamento@exemplo.invalid`. Vazio ou inválido: a ação termina bloqueada com `destinatario_provisionamento_pendente`. O contato real fica só na configuração, nunca no repositório. |

## Decisões do projeto do bot

Resumo do desenho original (16/12/2026), que veio com o pacote importado.

- **Escopo:** só PJ. PF fica fora da primeira versão.
- **Portal:** formulário público com três páginas: cadastro (gera o número do formulário e a impressão), envio de documentos e acompanhamento. Os endpoints vistos no JavaScript não são API garantida; revalidar seletores e respostas na homologação e nunca consultar protocolo de terceiros.
- **Dados:** não deduzir faturamento de produção anual, patrimônio de capital social, PEP "não" por ausência de resposta, nem titular bancário pelo nome do contato. Mais de quatro controladores exige revisão, nunca truncar. Faixas são escolhidas pelo texto, porque há opções com `value` vazio.
- **Efeito externo:** intenção gravada antes da ação; tempo esgotado depois dela vira resultado indeterminado, sem repetição automática. Com protocolo confirmado e falha no PDF, recuperar a impressão pelo mesmo número, sem recadastrar.
- **Fases separadas:** preparo, cadastro, assinatura, provisionamento, documentação e acompanhamento. Provisionamento e assinatura podem correr em paralelo. Formulário gerado não é documentação enviada nem cadastro aprovado.
- **Em aberto para a homologação:** significado dos campos de emissão PJ, requisitos sindicais e modelo da declaração, tipos e teto dos anexos (a página indica 40 MB) e política de retenção. O prazo de 5 a 7 dias úteis é referência recebida, não SLA verificado.
