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
Nenhuma tabela ou migração nova. Leitura de pedidos, pares, aceite e metadados pela consulta existente, com crm_app e RLS. Sem banco operacional SQLite compartilhado no servidor web.

## Contrato da API
GET /cadastros/pedidos/{id}/metlife/conferencia: gestor/administrativo. Resposta estrutural com campos mapeados, pendências, versão da fonte e bloqueio de homologação. 401 sem sessão; 403 sem papel; 404 para pedido invisível ou sem par MetLife. Cache-Control: no-store. Sem valores pessoais na resposta.

## Telas
Página do pedido: seção MetLife com ação Conferir dados. Exibe carregamento, falha recuperável e pendências em linguagem operacional. Sem botão de envio real.

## Casos de borda
Sem ciência MetLife, duplicado, status cancelado/enviado ou documentos em quarentena: bloqueios explícitos. Sócio do CRM não vira controlador automaticamente. Troca de tenant é resolvida pela sessão, nunca por parâmetro.

## Permissões e dados pessoais
Reutilizar os papéis e a consulta RLS existentes. Nenhum CPF, contato, banco ou documento em resposta operacional, logs ou fixtures reais. Não ler conteúdo dos anexos neste diagnóstico.

## Fonte de dados
Pedidos do portal já recebidos pelo CRM. Origem do código Python registrada em bots/metlife/origem.json, incluindo SHA da PR #12 do bot-metlife, ainda não mesclada.

## Critérios de aceite
- Pacote instalado por uv sync --locked no backend, disponível no artefato de deploy local/staging.
- Testes do pacote rodam no CI do CRM com Chromium e dados fictícios.
- Conferência usa dados da consulta autenticada e aparece apenas para papéis autorizados.
- main intacta; PR aberta para revisão e homologação futura.

## Fora do escopo
Worker/fila MetLife, persistência de complementos exclusivos, controles de assinatura na UI, finalização e upload pelo CRM, homologação no site e implantação. O núcleo importado contém essas operações para posterior ligação ao runtime; esta PR não representa automação operacional completa no CRM.

## Execução e verificação
1. Importar pacote, testes e docs, registrar origem; instalar dependência e incluir no deploy.
2. Testar e implementar conferência autenticada e seção na tela.
3. Executar lint/typecheck/testes locais disponíveis, CI completo (inclui migrações e RLS) e revisão independente; publicar commits e PR sem merge.
