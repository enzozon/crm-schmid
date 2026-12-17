# Integração da fila e ações MetLife

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Conectar o bot Python ao runtime e à interface CRM na branch/PR #365, sem homologar.
**Architecture:** Fila comum para preparo, fila específica e limitada para ações locais. Complementos com RLS, hash da fonte, ator da sessão, artefatos privados e bloqueios externos em três camadas.
**Tech Stack:** Python 3.12, PostgreSQL/RLS/Alembic, FastAPI, pacote metlife_bot, React/TypeScript.

- [ ] T1: testes RED de modelos, isolamento e migração; implementar 0064 e modelos de complementos/ações. Expected: validações locais e CI de migração/RLS verdes.
- [ ] T2: testes RED de preparo e executor injetado; implementar worker, lease/fencing, verificação de fonte/anexos, diário privado e ações do núcleo. Expected: nenhum transporte externo por padrão; hashes e tenant preservados.
- [ ] T3: rotas autenticadas e testes de papéis, download e cancelamento; interface para complementos, preparo, fila, conferência e rascunho. Expected: estados de espera/erro, atualização após ação e bloqueios de homologação claros.
- [ ] T4: registro no painel/catálogo, serviço opcional e documentação; revisão independente, regressões RED→GREEN e CI completo. Publicar commits na mesma PR, sem main/merge.

Review focus: fuga entre tenants, alterações após prévia, lease perdida, replay/cancelamento, metadados documentais não confiáveis, caminho de arquivo, permissões de download, privacidade, nenhum envio/consulta real.
