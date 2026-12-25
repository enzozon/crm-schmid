#!/usr/bin/env bash
# Provisiona a VM de staging (spec 014): Ubuntu 24.04 aarch64, Oracle Cloud Always Free.
# Idempotente: pode rodar de novo; senhas já gravadas em /etc/crm são mantidas.
#
# Uso (na VM, dentro de deploy/staging de uma cópia do repositório):
#   sudo bash provisionar.sh "<chave pública ssh do GitHub Actions>"
#
# Nenhum segredo sai daqui para o repositório: as senhas são geradas na VM.
set -euo pipefail

AQUI=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
readonly AQUI
readonly RAIZ=/srv/crm
readonly BANCO=crm_staging
readonly DOMINIO=crm-staging.tschmid.com.br
readonly REPO_URL=git@github.com:enzozon/crm-schmid.git
readonly PG=16
# chave de host publicada pelo GitHub (docs: "GitHub's SSH key fingerprints")
readonly GITHUB_HOSTKEY='github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl'

falha() { echo "provisionar: $*" >&2; exit 1; }
passo() { echo; echo "==> $*"; }

[[ $EUID -eq 0 ]] || falha "rode com sudo"
[[ "$(uname -m)" == "aarch64" ]] || echo "aviso: arquitetura $(uname -m), esperado aarch64"
[[ $# -eq 1 ]] || falha "uso: sudo bash provisionar.sh \"ssh-ed25519 AAAA... github-actions\""
readonly CHAVE_ACTIONS=$1
[[ "$CHAVE_ACTIONS" =~ ^ssh-(ed25519|rsa)\ [A-Za-z0-9+/=]+(\ .*)?$ ]] || falha "chave pública inválida"
for f in crm-deploy crm-migrar Caddyfile crm-api.service; do
  [[ -f "$AQUI/$f" ]] || falha "arquivo $AQUI/$f não encontrado"
done

export DEBIAN_FRONTEND=noninteractive

# ---------------------------------------------------------------- pacotes
passo "pacotes base"
apt-get update -q
apt-get install -y -q ca-certificates curl gnupg git openssl build-essential libpq-dev \
  python3.12 python3.12-dev python3.12-venv debian-keyring debian-archive-keyring \
  apt-transport-https sudo

instala_repo() { # nome url_da_chave linha_do_repo
  local chave=/etc/apt/keyrings/$1.gpg
  install -d -m 0755 /etc/apt/keyrings
  if [[ ! -s "$chave" ]]; then
    curl -fsSL "$2" | gpg --dearmor -o "$chave"
    chmod 0644 "$chave"
  fi
  echo "deb [signed-by=$chave] $3" > "/etc/apt/sources.list.d/$1.list"
}

passo "repositórios PGDG, Caddy e NodeSource"
# shellcheck source=/dev/null
codinome=$(. /etc/os-release && echo "$VERSION_CODENAME")
instala_repo pgdg https://www.postgresql.org/media/keys/ACCC4CF8.asc \
  "https://apt.postgresql.org/pub/repos/apt $codinome-pgdg main"
instala_repo caddy https://dl.cloudsmith.io/public/caddy/stable/gpg.key \
  "https://dl.cloudsmith.io/public/caddy/stable/deb/debian any-version main"
instala_repo nodesource https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key \
  "https://deb.nodesource.com/node_22.x nodistro main"
apt-get update -q
echo "iptables-persistent iptables-persistent/autosave_v4 boolean false" | debconf-set-selections
echo "iptables-persistent iptables-persistent/autosave_v6 boolean false" | debconf-set-selections
apt-get install -y -q "postgresql-$PG" "postgresql-$PG-pgvector" caddy nodejs iptables-persistent

passo "uv e pnpm"
if ! command -v uv > /dev/null; then
  curl -LsSf https://astral.sh/uv/install.sh | env UV_UNMANAGED_INSTALL=/usr/local/bin sh
fi
corepack enable
# pnpm só para build de emergência na VM; o deploy normal recebe o front pronto do CI
corepack prepare pnpm@latest --activate > /dev/null || true

# ---------------------------------------------------------------- usuários
passo "usuários crm, crm-migra e deploy"
id crm > /dev/null 2>&1 || useradd --system --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin crm
id crm-migra > /dev/null 2>&1 || useradd --system --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin crm-migra
# deploy precisa de shell para o sshd executar o forced command; a chave só roda o crm-deploy
id deploy > /dev/null 2>&1 || useradd --create-home --shell /bin/bash deploy
passwd -l deploy > /dev/null

# ---------------------------------------------------------------- diretórios
passo "diretórios em $RAIZ"
# 1775 + sticky: deploy troca o próprio symlink, mas não mexe no backup do postgres
install -d -o root -g deploy -m 1775 "$RAIZ"
install -d -o deploy -g deploy -m 0755 "$RAIZ/releases"
install -d -o postgres -g postgres -m 0700 "$RAIZ/backup"
install -d -o root -g root -m 0755 /etc/crm

# ---------------------------------------------------------------- banco
passo "Postgres $PG: só localhost e scram"
conf=/etc/postgresql/$PG/main
cat > "$conf/conf.d/crm.conf" <<EOF
listen_addresses = 'localhost'
password_encryption = 'scram-sha-256'
EOF
cat > "$conf/pg_hba.conf" <<'EOF'
# spec 014: só local, scram; o superusuário entra só por peer no socket
local   all   postgres                 peer
local   all   all                      scram-sha-256
host    all   all        127.0.0.1/32  scram-sha-256
host    all   all        ::1/128       scram-sha-256
EOF
chown postgres:postgres "$conf/conf.d/crm.conf" "$conf/pg_hba.conf"
chmod 0640 "$conf/pg_hba.conf"
systemctl enable --now postgresql
systemctl restart postgresql

# lê a senha já gravada (idempotência) ou gera uma nova
senha_de() { # arquivo papel
  local s=""
  [[ -f "$1" ]] && s=$(sed -n "s|^[A-Z_]*URL=postgresql://$2:\([^@]*\)@.*|\1|p" "$1" | head -n 1)
  [[ -n "$s" ]] || s=$(openssl rand -hex 24)
  printf '%s' "$s"
}
valor_de() { # arquivo chave
  [[ -f "$1" ]] && sed -n "s|^$2=||p" "$1" | head -n 1
  return 0
}

S_OWNER=$(senha_de /etc/crm/migracao.env crm_owner)
S_APP=$(senha_de /etc/crm/staging.env crm_app)
S_AUTH=$(senha_de /etc/crm/staging.env crm_auth)
S_PUBLICO=$(senha_de /etc/crm/staging.env crm_publico)
S_ROBO=$(senha_de /etc/crm/robo.env crm_robo)

passo "papéis e banco (atributos iguais ao ci.yml)"
psql_pg() { runuser -u postgres -- psql -X -q -v ON_ERROR_STOP=1 "$@"; }
# senhas entram pelo stdin (\set), nunca na linha de comando
psql_pg -d postgres <<SQL
DO \$\$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'crm_owner') THEN CREATE ROLE crm_owner; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'crm_app') THEN CREATE ROLE crm_app; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'crm_auth') THEN CREATE ROLE crm_auth; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'crm_publico') THEN CREATE ROLE crm_publico; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'crm_robo') THEN CREATE ROLE crm_robo; END IF;
END
\$\$;
ALTER ROLE crm_owner LOGIN NOSUPERUSER NOBYPASSRLS;
ALTER ROLE crm_app   LOGIN NOSUPERUSER NOBYPASSRLS;
ALTER ROLE crm_auth  LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;
ALTER ROLE crm_publico LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;
ALTER ROLE crm_robo LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;
\set s_owner '$S_OWNER'
\set s_app '$S_APP'
\set s_auth '$S_AUTH'
\set s_publico '$S_PUBLICO'
\set s_robo '$S_ROBO'
ALTER ROLE crm_owner PASSWORD :'s_owner';
ALTER ROLE crm_app   PASSWORD :'s_app';
ALTER ROLE crm_auth  PASSWORD :'s_auth';
ALTER ROLE crm_publico PASSWORD :'s_publico';
ALTER ROLE crm_robo PASSWORD :'s_robo';
SELECT 'CREATE DATABASE $BANCO' WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = '$BANCO') \gexec
SQL

psql_pg -d "$BANCO" <<SQL
CREATE EXTENSION IF NOT EXISTS vector;
ALTER SCHEMA public OWNER TO crm_owner;
GRANT USAGE ON SCHEMA public TO crm_app;
ALTER DEFAULT PRIVILEGES FOR ROLE crm_owner IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO crm_app;
REVOKE TEMP ON DATABASE $BANCO FROM PUBLIC;
REVOKE CONNECT ON DATABASE $BANCO FROM PUBLIC;
GRANT CONNECT ON DATABASE $BANCO TO crm_owner, crm_app, crm_auth, crm_publico, crm_robo;
SQL

# ---------------------------------------------------------------- /etc/crm
passo "segredos em /etc/crm (gerados aqui, nunca no repositório)"
AUTH_SECRET=$(valor_de /etc/crm/staging.env AUTH_SECRET)
[[ -n "$AUTH_SECRET" ]] || AUTH_SECRET=$(openssl rand -hex 32)
TOTP_ID=$(valor_de /etc/crm/staging.env TOTP_ENCRYPTION_KEY_ID)
TOTP_KEYS=$(valor_de /etc/crm/staging.env TOTP_ENCRYPTION_KEYS)
if [[ -z "$TOTP_ID" || -z "$TOTP_KEYS" ]]; then
  TOTP_ID=staging1
  # 32 bytes em base64url sem padding, formato id:chave (spec 013)
  TOTP_KEYS="$TOTP_ID:$(openssl rand 32 | basenc --base64url | tr -d '=\n')"
fi

escreve_env() { # destino dono (conteúdo no stdin)
  local tmp
  tmp=$(mktemp /etc/crm/.env.XXXXXX)
  cat > "$tmp"
  chown "$2:$2" "$tmp"
  chmod 0600 "$tmp"
  mv -f "$tmp" "$1"
}

escreve_env /etc/crm/staging.env crm <<EOF
APP_ENV=staging
DATABASE_URL=postgresql://crm_app:$S_APP@127.0.0.1:5432/$BANCO
AUTH_DATABASE_URL=postgresql://crm_auth:$S_AUTH@127.0.0.1:5432/$BANCO
PUBLICO_DATABASE_URL=postgresql://crm_publico:$S_PUBLICO@127.0.0.1:5432/$BANCO
AUTH_SECRET=$AUTH_SECRET
TOTP_ENCRYPTION_KEY_ID=$TOTP_ID
TOTP_ENCRYPTION_KEYS=$TOTP_KEYS
FRONTEND_ORIGIN=https://$DOMINIO
TRUSTED_PROXY=127.0.0.1
EOF

escreve_env /etc/crm/migracao.env crm-migra <<EOF
APP_ENV=staging
MIGRATION_DATABASE_URL=postgresql://crm_owner:$S_OWNER@127.0.0.1:5432/$BANCO
EOF

# spec 057: credencial dos robôs em arquivo só dela; root, para a API (crm) não a ler
escreve_env /etc/crm/robo.env root <<EOF
ROBO_DATABASE_URL=postgresql://crm_robo:$S_ROBO@127.0.0.1:5432/$BANCO
EOF
unset S_OWNER S_APP S_AUTH S_ROBO AUTH_SECRET TOTP_KEYS

# ---------------------------------------------------------------- scripts e sudoers
passo "crm-deploy, crm-migrar e sudoers"
install -o root -g root -m 0755 "$AQUI/crm-deploy" /usr/local/bin/crm-deploy
install -o root -g root -m 0755 "$AQUI/crm-migrar" /usr/local/bin/crm-migrar

sudoers_tmp=$(mktemp)
cat > "$sudoers_tmp" <<'EOF'
# spec 014: o deploy só migra (como crm-migra) e reinicia a API; nada mais
Defaults:deploy !requiretty
deploy ALL=(crm-migra) NOPASSWD: /usr/local/bin/crm-migrar
deploy ALL=(root) NOPASSWD: /usr/bin/systemctl restart crm-api.service
EOF
visudo -cf "$sudoers_tmp" > /dev/null || { rm -f "$sudoers_tmp"; falha "sudoers inválido"; }
install -o root -g root -m 0440 "$sudoers_tmp" /etc/sudoers.d/crm-deploy
rm -f "$sudoers_tmp"
visudo -c > /dev/null || falha "visudo -c falhou"

# ---------------------------------------------------------------- ssh do deploy
passo "chaves do usuário deploy"
casa=/home/deploy
install -d -o deploy -g deploy -m 0700 "$casa/.ssh"
# forced command: a chave do Actions só executa o crm-deploy
printf 'command="/usr/local/bin/crm-deploy",restrict %s\n' "$CHAVE_ACTIONS" > "$casa/.ssh/authorized_keys"
echo "$GITHUB_HOSTKEY" > "$casa/.ssh/known_hosts"
if [[ ! -f "$casa/.ssh/id_github" ]]; then
  runuser -u deploy -- ssh-keygen -q -t ed25519 -N '' -C "crm-staging-deploy-key" -f "$casa/.ssh/id_github"
fi
chown deploy:deploy "$casa/.ssh/authorized_keys" "$casa/.ssh/known_hosts"
chmod 0600 "$casa/.ssh/authorized_keys"
chmod 0644 "$casa/.ssh/known_hosts"

if [[ ! -d "$RAIZ/repo.git" ]]; then
  runuser -u deploy -- git init -q --bare "$RAIZ/repo.git"
  runuser -u deploy -- git --git-dir="$RAIZ/repo.git" remote add origin "$REPO_URL"
fi

# ---------------------------------------------------------------- sshd
passo "sshd: só chave, sem root"
cat > /etc/ssh/sshd_config.d/00-crm.conf <<'EOF'
# spec 014 (lido antes do 50-cloud-init.conf, então prevalece)
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
PubkeyAuthentication yes
EOF
sshd -t || falha "sshd_config inválido"
systemctl reload ssh

# ---------------------------------------------------------------- firewall
passo "iptables-persistent: entrada só 22, 80 e 443"
systemctl disable --now ufw 2> /dev/null || true
cat > /etc/iptables/rules.v4 <<'EOF'
*filter
:INPUT DROP [0:0]
:FORWARD DROP [0:0]
:OUTPUT ACCEPT [0:0]
-A INPUT -i lo -j ACCEPT
-A INPUT -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
-A INPUT -p icmp -j ACCEPT
-A INPUT -p tcp --dport 22 -j ACCEPT
-A INPUT -p tcp --dport 80 -j ACCEPT
-A INPUT -p tcp --dport 443 -j ACCEPT
-A INPUT -p udp --dport 443 -j ACCEPT
COMMIT
EOF
cat > /etc/iptables/rules.v6 <<'EOF'
*filter
:INPUT DROP [0:0]
:FORWARD DROP [0:0]
:OUTPUT ACCEPT [0:0]
-A INPUT -i lo -j ACCEPT
-A INPUT -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
-A INPUT -p ipv6-icmp -j ACCEPT
-A INPUT -p tcp --dport 22 -j ACCEPT
-A INPUT -p tcp --dport 80 -j ACCEPT
-A INPUT -p tcp --dport 443 -j ACCEPT
-A INPUT -p udp --dport 443 -j ACCEPT
COMMIT
EOF
systemctl enable netfilter-persistent > /dev/null
netfilter-persistent reload

# ---------------------------------------------------------------- systemd
passo "units: crm-api, backup diário e caddy"
install -o root -g root -m 0644 "$AQUI/crm-api.service" /etc/systemd/system/crm-api.service

cat > /usr/local/bin/crm-backup <<EOF
#!/usr/bin/env bash
# pg_dump diário do staging (spec 014): 7 cópias em $RAIZ/backup, só postgres lê
set -euo pipefail
umask 077
destino=$RAIZ/backup/$BANCO-\$(date +%F).dump
pg_dump -Fc -f "\$destino.tmp" $BANCO
mv -f "\$destino.tmp" "\$destino"
ls -1t $RAIZ/backup/$BANCO-*.dump | tail -n +8 | xargs -r rm -f --
EOF
chmod 0755 /usr/local/bin/crm-backup

cat > /etc/systemd/system/crm-backup.service <<'EOF'
[Unit]
Description=pg_dump diário do CRM (staging)
After=postgresql.service

[Service]
Type=oneshot
User=postgres
Group=postgres
ExecStart=/usr/local/bin/crm-backup
EOF

cat > /etc/systemd/system/crm-backup.timer <<'EOF'
[Unit]
Description=pg_dump diário do CRM (staging)

[Timer]
OnCalendar=*-*-* 03:30:00
Persistent=true
RandomizedDelaySec=10m

[Install]
WantedBy=timers.target
EOF

install -o root -g root -m 0644 "$AQUI/Caddyfile" /etc/caddy/Caddyfile
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile > /dev/null

systemctl daemon-reload
systemctl enable --now crm-backup.timer
# a API só sobe depois do primeiro deploy criar /srv/crm/current
systemctl enable crm-api.service
systemctl enable caddy
systemctl reload-or-restart caddy

# ---------------------------------------------------------------- fim
passo "pronto"
cat <<EOF

Próximos passos (deploy/README.md):
1. Adicione esta chave como Deploy key SOMENTE LEITURA do repositório no GitHub
   (Settings > Deploy keys), para o crm-deploy buscar a main:

$(cat "$casa/.ssh/id_github.pub")

2. Copie /etc/crm/staging.env, /etc/crm/migracao.env e /etc/crm/robo.env para o cofre de senhas.
3. Rode o workflow deploy no GitHub; a API sobe no primeiro deploy.
EOF
