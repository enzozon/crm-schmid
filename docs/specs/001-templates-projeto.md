# Spec 001 — Templates de projeto (CI, Projects, lefthook, mise)

- **Status:** implementada
- **Issue:** #1
- **Tamanho (/maestro):** média
- **Autor / data:** Claude (maestro) — 2026-11-26

## Objetivo
Aplicar no CRM Schmid os templates da Fase 5 do claude-config: check `ci` completo, movimentação automática de cards no GitHub Projects, pre-commit com lefthook e `mise.toml` do projeto.

## Regras de negócio
1. O check `ci` é o único obrigatório para merge; partes de backend/frontend só rodam se as pastas existirem.
2. O pre-commit passa hoje só com `gitleaks` (ainda não há `backend/` nem `frontend/`).
3. `mise.toml` não contém segredos; carrega `~/.config/secrets/crm-schmid.env`.
4. Cards da issue movem por branch/PR/deploy (`project-status.yml`); sem `PROJECTS_TOKEN` o workflow só avisa.

## Modelo de dados / Contrato da API / Telas
N/A.

## Casos de borda
- `backend/` ou `frontend/` ausentes → jobs e comandos do pre-commit pulados, `ci` verde.
- `PROJECTS_TOKEN` ausente → `project-status` termina com aviso, sem falhar.

## Permissões
- `PROJECTS_TOKEN` (segredo do repositório) acessa o Project e o repositório; gravado manualmente pelo usuário.

## Dados pessoais envolvidos
- Nenhum.

## Fonte de dados
- N/A.

## Critérios de aceite
- **Dado** um PR **quando** o CI roda **então** o job `ci` passa com backend/frontend pulados.
- **Dado** um commit local **quando** o pre-commit roda **então** só o gitleaks executa e passa.
- **Dado** o script de setup **quando** executado **então** o Project "CRM Schmid" existe com os status/campos e `PROJECT_NUMBER` gravado no repositório.

## Fora do escopo
- Views e workflows nativos do Project (manuais no site).
- Criar o segredo `PROJECTS_TOKEN`.
