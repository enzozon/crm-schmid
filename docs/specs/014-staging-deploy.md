# Spec 014 — Staging e deploy (Oracle Cloud Free)

- **Status:** rascunho
- **Issue:** #15
- **Tamanho (/maestro):** crítica (integração externa, segredos, migração no deploy)
- **Autor / data:** orquestrador — 2026-12-03

## Objetivo
Ter um ambiente de staging público, com HTTPS, que recebe deploy automático a cada merge na `main`, para testar o CRM fora do notebook. Produção fica preparada no workflow (environment com aprovação manual), mas sem servidor até a contratação da VPS.

## Decisões
1. **Hospedagem de staging:** Oracle Cloud Always Free, região **Brazil East (São Paulo)** como *home region* (não muda depois), uma VM Ampere A1 (ARM) com Ubuntu 24.04 e 2 OCPU, 12 GB de RAM e cerca de 50 GB de disco. Custo zero.
2. **Tudo na mesma VM e na mesma origem:** Caddy serve o frontend estático (`frontend/dist`) e repassa `/api` para o uvicorn em `127.0.0.1`. Assim o cookie de sessão e o CSRF funcionam sem CORS entre domínios.
3. **Banco:** Postgres 16 na própria VM, ouvindo só em `localhost`, com os papéis `crm_owner`, `crm_app` e `crm_auth`, iguais aos do CI.
4. **Só dados fictícios em staging.** Dados reais de clientes ou corretoras nunca entram em staging (LGPD). A carga inicial vem dos scripts de demonstração de `backend/scripts`.
5. **Produção:** fora deste servidor. Quando a VPS paga em São Paulo for contratada, o mesmo workflow ganha o alvo `production`.

## Arquitetura de staging
- `caddy` (systemd): HTTPS automático (Let's Encrypt), `/` com os arquivos estáticos e `/api/*` com `reverse_proxy 127.0.0.1:8000`.
- `crm-api` (systemd, usuário `crm`, sem login): `uv run uvicorn app.main:app --host 127.0.0.1 --port 8000`. As variáveis ficam em `/etc/crm/staging.env` (0600, dono `crm`), que é gravado à mão no servidor e nunca vai para o git.
- `postgresql@16-main`: base `crm_staging`.
- Configurações: `APP_ENV=staging`, `TRUSTED_PROXY=127.0.0.1`, `FRONTEND_ORIGIN=https://<domínio>`, `AUTH_SECRET` e as chaves TOTP **novas** (diferentes das de desenvolvimento).
- Firewall: security list da OCI e `ufw` liberam só as portas 22, 80 e 443. O SSH aceita só chave, sem senha e sem root.

## Deploy (GitHub Actions)
Arquivo novo `.github/workflows/deploy.yml`:
1. Gatilho: `workflow_run` do `ci` concluído com sucesso na `main`, mais `workflow_dispatch` com o SHA desejado (usado no rollback).
2. Job `build`: `pnpm build` do frontend para ARM. O código do front é estático, então não depende da arquitetura. O resultado vira um artefato `dist.tar.gz`.
3. Job `staging` (`environment: staging`) faz SSH com o usuário `deploy` e a chave guardada em `STAGING_SSH_KEY` (environment secret). No servidor roda `deploy/staging/aplicar.sh <sha>`, que:
   - faz `git fetch` e `git checkout <sha>` em `/srv/crm/app`;
   - roda `uv sync --locked`;
   - roda `alembic upgrade head` com `MIGRATION_DATABASE_URL`;
   - troca `/srv/crm/www` pelo novo `dist`, de forma atômica, por symlink;
   - roda `systemctl restart crm-api`, a única regra de sudo do usuário `deploy`;
   - por fim, testa com `curl /api/health` e, se falhar, volta para o SHA anterior e falha o job.
4. Job `production` (`environment: production`, com aprovação manual): fica com `if: false` até existir a VPS.
5. O `project-status.yml` já reage ao `deployment_status`.

## Rollback (documentado em `deploy/README.md`)
- **Código:** rodar o `workflow_dispatch` com o SHA anterior.
- **Migração:** antes de voltar o código, rodar `alembic downgrade <revisão>` no servidor. Toda migração já é testada para descer no CI.
- **Banco de staging:** `pg_dump` diário em `/srv/crm/backup`, com 7 cópias. São só dados fictícios, então não há backup externo.

## Arquivos
- `deploy/staging/provisionar.sh`: idempotente. O Enzo roda uma vez com sudo na VM. Ele instala Postgres 16, Caddy, uv e mise, cria os usuários `crm` e `deploy`, o sudoers restrito, os serviços systemd, o firewall e os papéis do banco.
- `deploy/staging/aplicar.sh`, `deploy/staging/Caddyfile`, `deploy/staging/crm-api.service`, `deploy/README.md`.
- `.github/workflows/deploy.yml`.

## O que o Enzo faz (ninguém além dele mexe em conta ou segredo)
1. Criar a conta Oracle Cloud com a home region **São Paulo**. A conta pede cartão, mas o Always Free não cobra.
2. Criar a VM A1 (Ubuntu 24.04) e liberar as portas 80 e 443 na security list.
3. Apontar um domínio para o IP da VM. Pode ser um subdomínio de um domínio seu ou um gratuito (DuckDNS).
4. Rodar `sudo bash provisionar.sh` na VM e gravar `/etc/crm/staging.env`.
5. Criar no GitHub os environments `staging` e `production` (este com revisor obrigatório) e o secret `STAGING_SSH_KEY`, mais `STAGING_HOST` como variable.

## Casos de borda
- A Oracle está sem capacidade de A1 em São Paulo → tentar de novo mais tarde, ou usar a VM AMD micro do Always Free (1 GB) só para a API e o banco no Neon Free.
- A migração falha no deploy → o job falha antes de reiniciar a API, que segue rodando o código antigo.
- O health check falha depois do restart → o script volta para o SHA anterior e o job falha.
- A Oracle recupera VMs ociosas do Always Free → o timer diário do `pg_dump` mantém um pouco de uso. Se a VM sumir, basta rodar o `provisionar.sh` de novo.

## Permissões e segurança
- Os segredos ficam só em environment secrets do GitHub e em `/etc/crm/staging.env` no servidor.
- O usuário `deploy` não tem shell de root. No sudoers ele só pode rodar `systemctl restart crm-api`.
- O Postgres não fica exposto à internet.

## Dados pessoais envolvidos
- Nenhum dado real. Staging usa só dados fictícios.

## Critérios de aceite
- **Dado** um merge na `main` com `ci` verde **quando** o workflow roda **então** o staging passa a servir aquele SHA, com as migrações aplicadas, e `/api/health` responde 200.
- **Dado** uma migração com erro **quando** o deploy roda **então** o job falha e a versão anterior segue no ar.
- **Dado** o job `production` **quando** for habilitado **então** ele só roda depois da aprovação manual no environment.
- **Dado** o `workflow_dispatch` com um SHA anterior **então** o staging volta para aquele SHA.
- Nenhum segredo aparece no repositório: o `gitleaks` passa.

## Fora do escopo
- O servidor de produção e o backup externo, que ficam para quando houver VPS paga.
- Monitoramento e alertas.
