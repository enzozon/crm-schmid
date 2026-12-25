# Deploy do staging (spec 014)

> **Fase 1 (atual):** a produção interna roda no notebook (WSL2) com Cloudflare Tunnel e
> Cloudflare Access. Os scripts e o passo a passo ficam em [`local/README-local.md`](local/README-local.md).
> O staging abaixo é a Fase 2.

Staging em `https://crm-staging.tschmid.com.br`, numa VM Ampere A1 (Ubuntu 24.04, aarch64) do
Oracle Cloud Always Free, região São Paulo. Só dados fictícios (LGPD).

## Arquivos

| Arquivo | Vai para | Papel |
|---|---|---|
| `staging/provisionar.sh` | roda uma vez (idempotente) | pacotes, usuários, banco, segredos, sudoers, firewall, units |
| `staging/crm-deploy` | `/usr/local/bin/` | deploy (usuário `deploy`, forced command do SSH) |
| `staging/crm-migrar` | `/usr/local/bin/` | `alembic` como `crm-migra` (único que lê `/etc/crm/migracao.env`) |
| `staging/Caddyfile` | `/etc/caddy/Caddyfile` | HTTPS, front estático, `/api/*` para o uvicorn |
| `staging/crm-api.service` | `/etc/systemd/system/` | uvicorn como `crm`, lendo `/etc/crm/staging.env` |

Na VM: `/srv/crm/releases/<sha>` (backend + `.venv` + `www`), `/srv/crm/current` (symlink),
`/srv/crm/repo.git` (clone bare da `main`), `/srv/crm/backup` (`pg_dump` diário, só `postgres`, 7 cópias).

## Passo a passo do Enzo (uma vez)

1. Criar a conta Oracle Cloud com home region **Brazil East (São Paulo)** (não muda depois).
   Opcional: converter para Pay As You Go para a VM ociosa não ser recuperada.
2. Criar a VM A1 (Ubuntu 24.04, 2 OCPU, 12 GB). Na security list liberar só 22, 80 e 443.
3. GoDaddy: criar **só** o registro `A crm-staging` com o IP da VM. Conferir o MX antes e depois;
   se houver CAA, ele precisa permitir `letsencrypt.org`.
4. No notebook, gerar a chave do GitHub Actions (fica só no GitHub):
   `ssh-keygen -t ed25519 -N '' -C github-actions-staging -f ./staging_deploy`
5. Na VM (usuário `ubuntu`), copiar a pasta `deploy/staging` (ex.: `scp -r deploy/staging ubuntu@IP:`) e rodar:
   `cd staging && sudo bash provisionar.sh "$(cat staging_deploy.pub)"` (cole o conteúdo do `.pub`).
6. O script imprime a chave pública `crm-staging-deploy-key`: cadastre-a no GitHub em
   *Settings > Deploy keys* **sem** permissão de escrita (o repositório é privado).
7. Copiar `/etc/crm/staging.env`, `/etc/crm/migracao.env` e `/etc/crm/robo.env` (`sudo cat`) para o cofre de senhas. Nunca para o repositório.
8. GitHub:
   - environments `staging` e `production` (este com revisor obrigatório);
   - secrets `STAGING_SSH_KEY` (conteúdo de `./staging_deploy`, depois apague o arquivo local) e
     `STAGING_SSH_KNOWN_HOSTS` (saída de `ssh-keyscan -t ed25519 IP`, conferida contra
     `sudo ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` na VM);
   - variables `STAGING_HOST` (IP ou nome) e `STAGING_URL` (`crm-staging.tschmid.com.br`).
     Enquanto `STAGING_HOST` não existir, o job `staging` do workflow `deploy` é pulado (o merge na
     `main` não fica vermelho); o build do front roda do mesmo jeito.
9. Basic auth (ligado até o primeiro uso real): `caddy hash-password`, editar `/etc/caddy/Caddyfile`
   conforme o comentário e `sudo systemctl reload caddy`.
10. Rodar o workflow `deploy` (ou fazer merge na `main`). A API sobe no primeiro deploy.

## Como o deploy funciona

O workflow envia o front no stdin: `ssh deploy@HOST "deploy <sha> <sha256>" < www-<sha>.tar.gz`
(o tar.gz tem o conteúdo de `frontend/dist` na raiz). A chave só roda `crm-deploy`, que:

1. aceita só SHA `^[0-9a-f]{40}$` e sha256 de 64 hex; busca a `main` e recusa SHA que não seja ancestral de `origin/main`;
2. monta `/srv/crm/releases/<sha>` (`git archive` do backend e de `bots/zurich`, `bots/metlife` e `bots/youse`, dependências locais dele, `uv sync --locked --no-dev`, front após conferir o sha256); reaproveita o release se já existir;
3. grava a revisão alembic atual em `.alembic_antes` (lida de `alembic_version`) e roda `sudo -u crm-migra crm-migrar <sha>` (`alembic upgrade head`); se falhar, para e o `current` antigo segue no ar. Se o banco estiver numa revisão que o release não conhece (volta para um SHA anterior), a migração é pulada com aviso na saída e só o código muda;
4. troca `/srv/crm/current` de forma atômica (`ln -sfn` + `mv -T`) e reinicia `crm-api`;
5. confere `https://crm-staging.tschmid.com.br/api/health` pelo Caddy local por até 30 s; se falhar, volta o symlink, reinicia e o job falha (o banco não desce: expand/contract);
6. mantém os 5 releases mais novos (nunca apaga o atual nem o anterior).

O `crm-deploy` instalado é uma cópia: quando ele mudar no repositório (como na spec 036, que
passou a levar `bots/zurich`), reinstale em `/usr/local/bin/` **antes** do deploy.

## Rollback

- **Código:** no GitHub, *Actions > deploy > Run workflow* com o SHA anterior da `main`. O release é reaproveitado se ainda existir. O banco fica na revisão nova (expand/contract) e o `crm-migrar` pula a migração.
- **Migração não compatível** (exceção ao expand/contract), sempre manual, **antes** de voltar o código:
  1. ver a revisão anterior: `cat /srv/crm/releases/<sha-atual>/.alembic_antes`;
  2. `sudo -u deploy /usr/local/bin/crm-deploy --downgrade <rev>` (roda `alembic downgrade` com o código **atual**, que conhece a revisão nova);
  3. disparar o workflow com o SHA anterior.
- **Banco:** dumps em `/srv/crm/backup` (`sudo ls /srv/crm/backup`). Restaurar:
  `sudo systemctl stop crm-api && sudo -u postgres pg_restore --clean --if-exists -d crm_staging /srv/crm/backup/<arquivo>.dump && sudo systemctl start crm-api`.

## Recuperação da VM (perdida ou recuperada pela Oracle)

1. Criar VM nova (passo 2); ela terá IP novo.
2. Atualizar o registro `A crm-staging`, a variable `STAGING_HOST` e o secret `STAGING_SSH_KNOWN_HOSTS`.
3. Restaurar os `.env` do cofre em `/etc/crm/` **antes** de provisionar (o script reaproveita as senhas e chaves TOTP existentes);
   donos e permissões são corrigidos pelo próprio script.
4. Rodar o `provisionar.sh` (passo 5) e cadastrar a nova deploy key (passo 6), apagando a antiga.
5. Rodar o workflow `deploy`. Como são só dados fictícios, refazer a carga com os scripts de `backend/scripts`.

## Segurança

- `deploy`: senha travada, só entra por chave; a chave do Actions é `command="/usr/local/bin/crm-deploy",restrict`.
  No sudoers só pode `crm-migrar` (como `crm-migra`) e `systemctl restart crm-api.service`. Não lê `/etc/crm`.
- SSH sem senha e sem root; entrada só 22, 80 e 443 (`iptables-persistent`); Postgres e uvicorn só em `127.0.0.1`.
- `X-Robots-Tag: noindex` em tudo; HSTS sem `includeSubDomains` (não afeta apex nem e-mail).
