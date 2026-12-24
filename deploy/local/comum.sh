# shellcheck shell=bash disable=SC2034
# Funções comuns de deploy/local (spec 014, Fase 1). Carregado pelos outros scripts com `.`.
# Mesma lógica do deploy/staging/crm-deploy (release + symlink atômico + health + rollback),
# adaptada ao notebook: usuário único, sem sudo, serviços systemd de usuário.
# CRM_RAIZ e CRM_BANCO existem para testar com bancos fictícios; em produção ficam no padrão.

set -euo pipefail
umask 077

readonly RAIZ=${CRM_RAIZ:-$HOME/.local/state/crm}
readonly RELEASES=$RAIZ/releases
readonly BACKUPS=$RAIZ/backup
readonly BANCO=${CRM_BANCO:-crm_producao}
# Segredos do Enzo (nunca no git): o app lê crm-producao.env; só os scripts leem o de migração.
readonly ENV_MIGRACAO=${CRM_ENV_MIGRACAO:-$HOME/.config/secrets/crm-producao-migracao.env}
# Chave pública age (não é segredo, mas fica fora do git porque é do ambiente).
readonly AGE_PUB=${CRM_AGE_PUB:-$HOME/.config/crm/backup.age.pub}
readonly PGBIN=/usr/lib/postgresql/16/bin
readonly POWERSHELL=/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe
readonly PGDATA_LOCAL=$HOME/.local/share/postgresql/16/data
# sempre o cluster local (o mesmo do pg-start e do wt-db), como superusuário via socket
export PGHOST="$HOME/.local/run/postgresql" PGPORT=5432
export PYTHONDONTWRITEBYTECODE=1
AQUI=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
readonly AQUI
NOME=$(basename "$0")
readonly NOME

falha() { echo "$NOME: $*" >&2; exit 1; }
info() { echo "$NOME: $*"; }

# ferramentas fixadas no mise.toml ao lado (age, caddy, uv, pnpm...)
ferramentas() {
  local caminhos
  caminhos=$("${MISE:-mise}" -C "$AQUI" bin-paths | paste -sd: -) || falha "mise sem as ferramentas; rode o instalar.sh"
  PATH="$caminhos:$PATH"
}

valida_banco() { [[ "$1" =~ ^[a-z][a-z0-9_]{0,62}$ ]] || falha "nome de banco inválido: $1"; }

psql_adm() { "$PGBIN/psql" -X -d postgres -v ON_ERROR_STOP=1 -qAt "$@"; }

postgres_no_ar() { "$PGBIN/pg_isready" -q -t 5 || falha "Postgres parado (rode pg-start ou systemctl --user start crm-postgres)"; }

# os nomes já passaram por valida_banco
banco_existe() { [[ -n "$(psql_adm -c "SELECT 1 FROM pg_database WHERE datname = '$1'")" ]]; }

conexoes() { psql_adm -c "SELECT count(*) FROM pg_stat_activity WHERE datname = '$1' AND pid <> pg_backend_pid()"; }

# privilégios de banco não vão no template nem no dump: os mesmos do wt-db
concede_banco() {
  psql_adm -d "$1" <<SQL
GRANT CONNECT ON DATABASE $1 TO crm_app;
REVOKE TEMPORARY ON DATABASE $1 FROM PUBLIC;
DO \$\$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'crm_auth') THEN GRANT CONNECT ON DATABASE $1 TO crm_auth; END IF; END \$\$;
DO \$\$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'crm_publico') THEN GRANT CONNECT ON DATABASE $1 TO crm_publico; END IF; END \$\$;
SQL
}

# "tabela contagem" por tabela de public, ordenado; nunca linhas
contagens() {
  "$PGBIN/psql" -X -d "$1" -v ON_ERROR_STOP=1 -qAt -F ' ' <<'SQL'
SELECT c.relname,
       (xpath('/row/n/text()', query_to_xml(format('SELECT count(*) AS n FROM %I.%I', n.nspname, c.relname), false, true, '')))[1]::text
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND NOT c.relispartition
 ORDER BY 1;
SQL
}

# pg_dump -Fc cifrado com age; grava em .parcial e renomeia só no fim
dump_cifrado() {
  local banco=$1 destino=$2
  [[ -r "$AGE_PUB" ]] || falha "sem a chave pública age em $AGE_PUB (veja README-local.md)"
  mkdir -p "$(dirname "$destino")"
  "$PGBIN/pg_dump" -Fc -d "$banco" | age -R "$AGE_PUB" > "$destino.parcial"
  mv -f "$destino.parcial" "$destino"
}

# uma pasta de $RAIZ num tar cifrado próprio, separado do dump; .parcial até o fim. O comando que
# escreve o tar vem depois do destino. Cada passo confere o erro: no backup das provas o set -e não vale.
pasta_cifrada() {
  local pasta=$1 destino=$2; shift 2
  [[ -r "$AGE_PUB" ]] || falha "sem a chave pública age em $AGE_PUB (veja README-local.md)"
  mkdir -p "$RAIZ/$pasta" "$(dirname "$destino")" || return 1
  if ! "$@" | age -R "$AGE_PUB" > "$destino.parcial"; then
    rm -f "$destino.parcial"
    return 1
  fi
  mv -f "$destino.parcial" "$destino"
}

# uploads do cadastro (spec 017g)
uploads_cifrados() { pasta_cifrada uploads "$1" tar --ignore-failed-read --exclude=.quarentena -C "$RAIZ" -cf - uploads; }

# provas de coleta da Justos (spec 053): arquivo que não dá para ler é falha (saída 2). A saída 1 é
# a pasta que mudou durante a leitura, porque uma coleta gravou: a prova nova entra no próximo.
tar_provas() { tar '--exclude=.*.parcial' -C "$RAIZ" -cf - justos-prova || (($? == 1)); }
provas_cifradas() { pasta_cifrada justos-prova "$1" tar_provas; }

# cada prova tem o SHA-256 do conteúdo no nome; imprime quantas conferem
confere_provas() {
  local arquivo soma total=0
  while IFS= read -r -d '' arquivo; do
    soma=$(sha256sum < "$arquivo")
    [[ "$(basename "$arquivo")" == "${soma%% *}.json" ]] || falha "arquivo de prova alterado"
    total=$((total + 1))
  done < <(find "$1" -type f -print0)
  echo "$total"
}

# restaura um tar cifrado (uploads ou provas) num diretório NOVO (nunca por cima)
restaura_pasta() {
  local arquivo=$1 chave=$2 destino=$3
  [[ ! -e "$destino" ]] || falha "$destino já existe; escolha um diretório novo"
  mkdir -m 700 -p "$destino"
  if ! age -d -i "$chave" "$arquivo" | tar -C "$destino" -xf - --no-same-owner --no-same-permissions; then
    falha "restauração dos arquivos falhou; $destino ficou incompleto"
  fi
}

# mantém os N mais recentes que casam com o padrão (nomes com data/hora ordenam certo)
mantem_ultimos() {
  local n=$1 padrao=$2
  find "$BACKUPS" -maxdepth 1 -type f -name "$padrao" -print | sort -r | tail -n +$((n + 1)) \
    | while IFS= read -r velho; do info "removendo $(basename "$velho")"; rm -f "$velho"; done
}

# Uma operação na pasta do Google Drive, que só o Windows enxerga. stdin fechado para não engolir o
# laço de quem chama; erros descartados porque trazem o caminho do destino.
#   na_pasta_externa <destino> copiar <nome> <origem> | conferir <nome> | renomear <nome> <novo>
#                              | listar | apagar <nome>
na_pasta_externa() {
  local origem=
  [[ $2 != copiar ]] || origem=$(wslpath -w "$4" 2>/dev/null) || return 1
  DESTINO=$1 OPERACAO=$2 ARQUIVO=${3:-} NOVO=${4:-} ORIGEM=$origem \
    WSLENV=DESTINO:OPERACAO:ARQUIVO:NOVO:ORIGEM "$POWERSHELL" \
    -NoProfile -NonInteractive -Command '$ErrorActionPreference = "Stop"
      if (-not (Test-Path -LiteralPath $env:DESTINO -PathType Container)) { exit 3 }
      if ($env:OPERACAO -eq "listar") {
        Get-ChildItem -LiteralPath $env:DESTINO -File | ForEach-Object { $_.Name }
        exit 0
      }
      $alvo = Join-Path $env:DESTINO $env:ARQUIVO
      switch ($env:OPERACAO) {
        "copiar" { Copy-Item -LiteralPath $env:ORIGEM -Destination $alvo -Force }
        "conferir" {
          (Get-Item -LiteralPath $alvo).Length
          (Get-FileHash -LiteralPath $alvo -Algorithm SHA256).Hash.ToLower()
        }
        "renomear" { Move-Item -LiteralPath $alvo -Destination (Join-Path $env:DESTINO $env:NOVO) -Force }
        "apagar" { Remove-Item -LiteralPath $alvo -Force }
        default { exit 4 }
      }' < /dev/null 2>/dev/null | tr -d '\r'
}

# Copia o tar cifrado dos documentos para fora do notebook (spec 017g, regra 11) e guarda 7 lá.
# Rode em subshell: sai no primeiro erro. As mensagens nunca citam o destino.
copia_documentos_fora() {
  local arquivo=$1 config=$2 destino nome parcial esperado conferido lista velho
  local padrao='^[0-9]{4}-[0-9]{2}-[0-9]{2}\.uploads\.tar\.age'
  nome=$(basename "$arquivo")
  parcial=$nome.parcial
  [[ "$nome" =~ $padrao$ ]] || falha "documentos: nome de arquivo inesperado; nada foi copiado"
  printf 'age-encryption.org/v1\n' | cmp -s -n 22 - "$arquivo" \
    || falha "documentos: o arquivo não está cifrado com age; nada foi copiado"
  destino=$(head -n1 "$config" 2>/dev/null | tr -d '\r') || falha "documentos: não consigo ler a configuração do destino"
  [[ "$destino" =~ ^[A-Za-z]:\\ ]] || falha "documentos: a configuração não tem um caminho completo do Windows"

  esperado=$(stat -c %s "$arquivo" && sha256sum < "$arquivo" | cut -d' ' -f1) \
    || falha "documentos: não consigo ler o backup local"
  if ! na_pasta_externa "$destino" copiar "$parcial" "$arquivo" > /dev/null; then
    na_pasta_externa "$destino" apagar "$parcial" > /dev/null || :
    falha "documentos: a cópia para o Google Drive falhou (Drive aberto? pasta existe?)"
  fi
  if ! conferido=$(na_pasta_externa "$destino" conferir "$parcial"); then
    na_pasta_externa "$destino" apagar "$parcial" > /dev/null || :
    falha "documentos: não consegui conferir a cópia no Google Drive (Drive aberto?)"
  fi
  if [[ "$conferido" != "$esperado" ]]; then
    na_pasta_externa "$destino" apagar "$parcial" > /dev/null || :
    falha "documentos: a cópia no Google Drive não confere com o original (tamanho ou SHA-256)"
  fi
  # o .parcial já conferido fica: a troca pode ter apagado a cópia anterior do dia antes de falhar
  na_pasta_externa "$destino" renomear "$parcial" "$nome" > /dev/null \
    || falha "documentos: a cópia conferida não pôde ser renomeada no Google Drive; ficou como .parcial"

  lista=$(na_pasta_externa "$destino" listar) && grep -qxF "$nome" <<< "$lista" \
    || falha "documentos: a cópia nova não aparece no Google Drive; nenhuma antiga foi apagada"
  # ficam a de hoje (mesmo com o relógio errado) e as 6 mais novas; saem também os .parcial que uma queda de energia tenha deixado
  while IFS= read -r velho; do
    na_pasta_externa "$destino" apagar "$velho" > /dev/null \
      || falha "documentos: cópia nova enviada, mas não consegui apagar as antigas no Google Drive"
  done < <(grep -E "$padrao$" <<< "$lista" | grep -vxF "$nome" | sort -r | tail -n +7
    grep -E "$padrao\.parcial$" <<< "$lista")
  info "documentos cifrados copiados para o Google Drive e conferidos (guarda 7)"
}

# carrega as credenciais de migração (use só dentro de subshell) e confere que apontam para $BANCO
carrega_env_migracao() {
  local url alvo
  if [[ -r "$ENV_MIGRACAO" ]]; then
    set -a
    # shellcheck source=/dev/null
    . "$ENV_MIGRACAO"
    set +a
  fi
  url=${MIGRATION_DATABASE_URL:?MIGRATION_DATABASE_URL ausente (veja README-local.md)}
  alvo=${url##*/}
  alvo=${alvo%%\?*}
  [[ "$alvo" == "$BANCO" ]] || falha "MIGRATION_DATABASE_URL aponta para outro banco, não para $BANCO"
}

confere_migracao() { (carrega_env_migracao); }

# alembic no backend dado, com as credenciais de migração
alembic_migracao() {
  local backend=$1; shift
  [[ -x "$backend/.venv/bin/alembic" ]] || falha "sem $backend/.venv/bin/alembic"
  (
    carrega_env_migracao
    export APP_ENV=production
    cd "$backend"
    .venv/bin/alembic "$@"
  )
}

# Imprime as revisões alembic do banco (uma por linha) lendo alembic_version direto, sem o
# `alembic current`, que quebra quando o banco está numa revisão que o código não conhece.
# Sai 3 se alguma revisão não existe nas migrações do backend dado: banco mais novo que o
# código (rollback só de código; expand/contract, decisão 6 da spec 014). Mesma lógica do
# deploy/staging/crm-migrar.
revisoes_banco() {
  local backend=$1
  [[ -x "$backend/.venv/bin/python" ]] || falha "sem $backend/.venv/bin/python"
  (
    carrega_env_migracao
    cd "$backend"
    .venv/bin/python - <<'PY'
import os
import sys

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, pool, text

try:
    url = os.environ["MIGRATION_DATABASE_URL"]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url.removeprefix("postgresql://")
    engine = create_engine(url, poolclass=pool.NullPool, hide_parameters=True)
    with engine.connect() as conexao:
        revs = []
        if conexao.execute(text("SELECT to_regclass('public.alembic_version')")).scalar():
            revs = list(conexao.execute(text("SELECT version_num FROM alembic_version")).scalars())
    conhecidas = {s.revision for s in ScriptDirectory.from_config(Config("alembic.ini")).walk_revisions()}
except Exception as erro:  # a mensagem do driver pode trazer dados de conexão: só a classe
    print(f"falha ao ler alembic_version: {type(erro).__name__}", file=sys.stderr)
    sys.exit(1)
print("\n".join(revs))
sys.exit(3 if set(revs) - conhecidas else 0)
PY
  )
}

troca_current() {
  ln -sfn "$1" "$RAIZ/current.tmp"
  mv -T "$RAIZ/current.tmp" "$RAIZ/current"
}

reinicia_api() { systemctl --user restart crm-api.service; }

saudavel() {
  local i
  for i in $(seq 1 15); do
    # passa pelo Caddy local, como o túnel
    if curl -fsS --max-time 5 -o /dev/null http://127.0.0.1:8080/api/health; then
      return 0
    fi
    info "health ainda falhando (tentativa $i)"
    sleep 2
  done
  return 1
}
