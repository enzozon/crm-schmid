# Spec 014 — Staging e deploy (Oracle Cloud Free)

- **Status:** aprovada (Enzo, 2026-12-03); revisada com a revisão adversarial
- **Issue:** #15
- **Tamanho (/maestro):** crítica (integração externa, segredos, migração no deploy)
- **Autor / data:** orquestrador — 2026-12-03

## Objetivo
Ter um staging público com HTTPS em `crm-staging.tschmid.com.br`, atualizado automaticamente a cada merge na `main`, para testar o CRM fora do notebook. O workflow já deixa preparado o environment `production` (`crm.tschmid.com.br`), com aprovação manual, mas sem servidor até a contratação da VPS.

## Decisões
1. **Hospedagem do staging:** Oracle Cloud Always Free.
   - Home region **Brazil East (São Paulo)**, que não pode ser trocada depois.
   - Uma VM Ampere A1 (ARM, aarch64) com Ubuntu 24.04, 2 OCPU, 12 GB de RAM e cerca de 50 GB de disco. Custo zero.
2. **Mesma VM e mesma origem.**
   - O Caddy serve o frontend estático e repassa `/api/*` para o uvicorn com `handle_path` (o prefixo é retirado, porque o backend não usa `/api`).
   - O front é compilado com `VITE_API_URL=/api`.
   - Assim, cookie de sessão e CSRF funcionam sem CORS entre domínios.
3. **Banco:** Postgres 16 com `pgvector` (PGDG) na própria VM, ouvindo só em `127.0.0.1`. O `pg_hba` aceita só `scram-sha-256` local.
   - Os papéis `crm_owner`, `crm_app` e `crm_auth` têm os mesmos atributos do CI: `crm_auth NOINHERIT`, `REVOKE TEMP ... FROM PUBLIC` e extensão `vector`.
   - As senhas são aleatórias e geradas no provisionamento.
4. **Só dados fictícios em staging.** Dados reais de clientes ou corretoras nunca entram em staging (LGPD).
   - A carga vem dos scripts de `backend/scripts`, que se recusam a rodar com `APP_ENV=production`.
5. **DNS (GoDaddy):** criar apenas o registro `A crm-staging` e, no futuro, `A crm`.
   - Nameservers, apex, `www`, MX e TXT não mudam, porque o e-mail Titan depende deles.
   - Se existir um registro CAA, ele precisa permitir `letsencrypt.org`.
6. **Migrações no modelo expand/contract:** o código da versão anterior precisa rodar com o schema novo. Migração destrutiva (DROP, RENAME, NOT NULL novo) fica para um deploy seguinte, quando nenhum código vivo depende mais da estrutura antiga. Isso permite voltar o código sem descer o banco.
7. **Produção:** fica fora deste servidor. Quando a VPS paga em São Paulo for contratada, o mesmo workflow ganha o alvo `production`.

## Arquitetura do staging
- **`caddy`** (systemd), com HTTPS automático pelo Let's Encrypt:
  - `/` serve `/srv/crm/current/www` com `try_files {path} /index.html`; só `/assets/*` tem cache longo;
  - `handle_path /api/*` repassa para `reverse_proxy 127.0.0.1:8000`;
  - todas as respostas levam `X-Robots-Tag: noindex`, e o HSTS é sem `includeSubDomains`, para nunca afetar o apex nem o e-mail;
  - `basic_auth` é opcional, mas fica ligado até o primeiro uso real.
- **`crm-api`** (systemd), com o usuário `crm`, sem login:
  - roda `/srv/crm/current/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000`, sem `--proxy-headers`, porque o IP real vem do `TRUSTED_PROXY`;
  - lê `EnvironmentFile=/etc/crm/staging.env`, com permissão 0600 e dono `crm`;
  - não tem acesso às credenciais de migração.
- **Configuração:**
  - `APP_ENV=staging`, `TRUSTED_PROXY=127.0.0.1`, `FRONTEND_ORIGIN=https://crm-staging.tschmid.com.br`;
  - `AUTH_SECRET` e as chaves TOTP são **novas**, diferentes das de desenvolvimento;
  - `/docs` e `/redoc` ficam desligados fora de `development`;
  - o cookie é `Secure`.
- **Credenciais de migração:** ficam em `/etc/crm/migracao.env` (0600, dono `crm-migra`). Só o wrapper do deploy as usa, por meio de uma regra de sudoers exata.
- **Rede:**
  - a security list da OCI libera só as portas 22, 80 e 443;
  - na VM, o firewall é `iptables-persistent` (as regras padrão da imagem Oracle conflitam com o `ufw`);
  - SSH só com chave, sem senha e sem root;
  - as portas 5432 e 8000 nunca ficam expostas.

## Deploy (GitHub Actions, `.github/workflows/deploy.yml`)
1. **Gatilhos:**
   - `workflow_run` do `ci`, somente quando `conclusion == 'success'`, `event == 'push'` e `head_branch == 'main'`;
   - `workflow_dispatch` com o input `sha`, usado no rollback.
   - Os dois usam `concurrency: deploy-staging`, sem cancelar o deploy em andamento.
2. **Job `build`:** faz checkout do SHA exato, roda `pnpm build` com `VITE_API_URL=/api` e gera o artefato `www-<sha>.tar.gz` com o sha256 dele.
3. **Job `staging`** (`environment: staging`):
   - Faz SSH com `STAGING_SSH_KEY` (secret) e `STAGING_SSH_KNOWN_HOSTS` (secret fixado); nunca usa `StrictHostKeyChecking=no`.
   - Envia o artefato e chama `deploy <sha> <sha256>`.
   - No servidor, a chave é *forced command* em `authorized_keys`: `command="/usr/local/bin/crm-deploy",restrict`.
   - O `crm-deploy` aceita só um SHA `^[0-9a-f]{40}$` e um sha256, e recusa um SHA que não seja ancestral de `origin/main` (`git merge-base --is-ancestor`).
4. **`crm-deploy`** (versionado em `deploy/staging/`), passo a passo:
   1. Prepara `/srv/crm/releases/<sha>`: `git worktree`/export do SHA, `uv sync --locked` e o front descompactado após conferir o sha256.
   2. Grava a revisão alembic atual em `releases/<sha>/.alembic_antes`.
   3. Roda `sudo -u crm-migra crm-migrar <sha>`, que executa `alembic upgrade head`. Se falhar, o deploy para e o `current` antigo segue no ar.
   4. Troca o symlink `/srv/crm/current` de forma atômica, cobrindo backend e frontend juntos.
   5. Roda `sudo /usr/bin/systemctl restart crm-api.service`, a única outra regra de sudoers.
   6. Verifica a saúde com `curl https://crm-staging.tschmid.com.br/api/health`, passando pelo Caddy, com até 30 s de tentativas.
   7. Se a saúde falhar, volta o symlink para o release anterior e reinicia. Pelo expand/contract (decisão 6), o banco não desce. O job falha.
   8. Mantém os 5 últimos releases.
5. **Job `production`** (`environment: production`, com revisor obrigatório): fica com `if: false` até existir a VPS.
6. **`project-status.yml`:** já reage ao `deployment_status`.

## Rollback (documentado em `deploy/README.md`)
- **Código:** `workflow_dispatch` com o SHA anterior. O `crm-deploy` reaproveita o release, se ainda existir.
- **Migração não compatível** (exceção ao expand/contract): `crm-deploy --downgrade <rev>` roda `alembic downgrade` com o código **atual**, antes de voltar o código, porque as revisões antigas não conhecem a nova. Isso é sempre manual e documentado.
- **Banco:** `pg_dump` diário em `/srv/crm/backup`, com dono `postgres`, permissão 0700 e 7 cópias. O usuário `deploy` não tem acesso.

## Arquivos
- `deploy/staging/provisionar.sh`: idempotente, e o Enzo roda uma vez com `sudo`. Ele faz o seguinte:
  - instala `build-essential`, `libpq-dev`, Postgres 16 e pgvector (PGDG), Caddy, uv e Node/pnpm;
  - cria os usuários `crm`, `crm-migra` e `deploy`;
  - instala os sudoers exatos e confere com `visudo -c`;
  - configura systemd, iptables, papéis e senhas aleatórias, e grava os `.env` em `/etc/crm`;
  - instala o forced command.
- `deploy/staging/crm-deploy`, `crm-migrar`, `Caddyfile`, `crm-api.service`, `deploy/README.md`.
- `.github/workflows/deploy.yml`.

## O que o Enzo faz (só ele mexe em conta e segredo)
1. Criar a conta Oracle Cloud com home region **São Paulo**.
   - Opcional: converter para Pay As You Go. Continua grátis dentro do limite e evita que a VM ociosa seja recuperada pela Oracle.
2. Criar a VM A1 (Ubuntu 24.04) e liberar as portas 80 e 443 na security list.
3. No DNS da GoDaddy, criar **só** o registro `A crm-staging` com o IP da VM. Conferir o MX antes e depois.
4. Rodar `sudo bash provisionar.sh` na VM e guardar fora da VM uma cópia de `/etc/crm/*.env`, no cofre de senhas.
5. No GitHub:
   - criar os environments `staging` e `production` (este com revisor obrigatório);
   - criar os secrets `STAGING_SSH_KEY` e `STAGING_SSH_KNOWN_HOSTS`;
   - criar as variables `STAGING_HOST` e `STAGING_URL`.

## Casos de borda
- **Sem capacidade de A1 em São Paulo:** tentar mais tarde ou usar a VM AMD micro (1 GB) para a API, com o banco no Neon Free.
- **VM recuperada pela Oracle ou perdida:** criar uma VM nova, que terá IP novo. Atualizar o registro `A` e o `STAGING_SSH_KNOWN_HOSTS`, rodar o `provisionar.sh` e restaurar os `.env` do cofre. Como são só dados fictícios, a carga é refeita.
- **Migração falha:** o deploy para antes da troca do symlink, e a versão anterior segue no ar.
- **Health check falha:** o symlink volta e o job falha.
- **Pacote sem wheel ARM:** a compilação local usa `build-essential`/`libpq-dev`.
- **Dispatch com SHA fora da `main`:** é recusado.

## Permissões e segurança
- Segredos ficam só em environment secrets do GitHub e em `/etc/crm` na VM.
- O usuário `deploy` não tem shell. Pela chave, só executa o `crm-deploy`. Ele não lê `/etc/crm` e não pode rodar outro comando com `sudo`.
- O Postgres e o uvicorn não ficam expostos.

## Dados pessoais envolvidos
- Nenhum dado real. O staging tem só dados fictícios e o bloqueio de indexação.

## Critérios de aceite
- **Dado** um merge na `main` com o `ci` verde **quando** o workflow roda **então** o staging serve aquele SHA, com as migrações aplicadas, e `https://crm-staging.tschmid.com.br/api/health` responde 200.
- **Dado** um `ci` verde num PR **quando** ele conclui **então** nenhum deploy roda.
- **Dado** uma migração com erro **quando** o deploy roda **então** o job falha e a versão anterior segue no ar.
- **Dado** um health check com falha **então** o symlink volta para o release anterior e o job falha.
- **Dado** o `workflow_dispatch` com um SHA anterior da `main` **então** o staging volta para ele.
- **Dado** um SHA de fora da `main` **então** o dispatch é recusado.
- **Dado** o job `production` **quando** for habilitado **então** ele só roda após a aprovação manual.
- **Segurança:**
  - SSH com senha ou como root é recusado;
  - as portas 5432 e 8000 estão fechadas para fora;
  - o `deploy` não roda outro comando nem lê `/etc/crm`;
  - o cookie sai com `Secure`;
  - logins de dois IPs diferentes gravam IPs diferentes.
- **E-mail:** o Titan continua funcionando depois da mudança no DNS, e o MX não muda.
- **Repositório:** nenhum segredo aparece nele, e o `gitleaks` passa.

## Fora do escopo
- Servidor de produção e backup externo, que ficam para quando houver VPS paga.
- Monitoramento e alertas.
- Site público da Schmid com o cadastro de corretores, que terá spec própria.
