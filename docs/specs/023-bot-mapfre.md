# Spec 023 — preparação independente do bot MAPFRE

Status de implementação local na branch feat/mapfre-bot-integracao. Solicitação direta do responsável do projeto em 10/12/2026, sem issue associada.

## Objetivo

Disponibilizar para o Enzo o projeto MAPFRE revisado e catalogado, com demonstrações reproduzíveis e contrato de preparação para o futuro adaptador do CRM.

## Regras de negócio

1. Remetente definido hevelyn@tschmid.com.br.
2. Unidade de trabalho tenant e par_id. Preparação exige par MAPFRE em pronto_para_envio, aceite específico e duplicidade revisada.
3. Corpo com razão social, CNPJ, SUSEP e nome, CPF, e-mail e telefone do sócio. Quatro PDFs aprovados e íntegros.
4. Timeout mantém o estado indeterminado até evidência conclusiva. Ausência definitiva de aceite libera nova tentativa.
5. APIs e provedor da demonstração são locais, com dados fictícios.

## Implementação e catálogo

Ponto de entrada em bots/mapfre/README.md. Contrato tipado em bots/mapfre/contrato_crm.py. Mapeamento e critérios de habilitação em bots/mapfre/INTEGRACAO.md. Revisão em bots/mapfre/AUDITORIA.md.

O estado da simulação é mantido em SQLite. O contrato futuro de operação reserva atomicamente uma versão do par no tenant. A autorização de escrita dos status do robô pertence ao contrato do CRM a homologar.

## Dados e permissões

A demonstração usa fixtures fictícias. O remetente corporativo é configuração de negócio. O futuro adaptador deve aplicar autenticação de máquina, RLS por tenant e auditoria de documentos. Dados concretos do sócio e o formulário oficial dependem da captação do site e da validação comercial.

## Aceite

- Testes, lint e formatação do módulo independente passam.
- O contrato de preparo recusa campos ausentes, identidade divergente, documentos alterados, PDFs ilegíveis e mudanças durante o download.
- As demonstrações preservam um aceite por par e retomam após queda durante reconciliação.
- O código publicado fica em branch própria para revisão do Enzo.
