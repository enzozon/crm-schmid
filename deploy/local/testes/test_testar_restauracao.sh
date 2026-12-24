#!/usr/bin/env bash
# Sobe um PostgreSQL 16 descartável, sem TCP, no socket de um HOME temporário.
set -euo pipefail

origem=$(cd "$(dirname "$0")/.." && pwd)
readonly pg=/usr/lib/postgresql/16/bin
tmp=$(mktemp -d /tmp/crm-restauro.XXXXXXXX)
pid=
limpa() {
  if [[ -n "$pid" ]]; then
    kill -KILL -- "-$pid" 2>/dev/null || :
    wait "$pid" 2>/dev/null || :
  fi
  "$pg/pg_ctl" -D "$tmp/data" -m immediate -w stop >/dev/null 2>&1 || :
  rm -rf "$tmp"
}
trap limpa EXIT
export HOME="$tmp/home" CRM_RAIZ="$tmp/estado" CRM_BANCO=crm_ficticio
export CRM_ENV_MIGRACAO="$tmp/ausente" MIGRATION_DATABASE_URL=postgresql:///crm_ficticio
export PGBIN_REAL="$pg" TESTE_DIR="$tmp" CENARIO=normal
export PGHOST="$HOME/.local/run/postgresql" PGPORT=5432 PGUSER=restauro_admin
unset PGHOSTADDR PGSERVICE PGSERVICEFILE PGDATABASE PGOPTIONS
mkdir -p "$PGHOST" "$CRM_RAIZ/current/backend/.venv/bin" "$tmp/bin"

"$pg/initdb" -D "$tmp/data" -A trust -U "$PGUSER" --no-locale >/dev/null
"$pg/pg_ctl" -D "$tmp/data" -l "$tmp/postgres.log" -o "-c listen_addresses='' -k $PGHOST -p $PGPORT" -w start >/dev/null
sql() { "$pg/psql" -X -qAt -v ON_ERROR_STOP=1 "$@"; }
sql -d postgres <<'SQL'
CREATE ROLE crm_app LOGIN;
CREATE ROLE crm_auth LOGIN;
CREATE ROLE crm_publico LOGIN;
CREATE ROLE crm_owner;
CREATE DATABASE crm_ficticio;
SQL
sql -d "$CRM_BANCO" <<'SQL'
CREATE TABLE alembic_version (version_num text PRIMARY KEY);
INSERT INTO alembic_version VALUES ('ficticia_1'), ('ficticia_2');
CREATE TABLE inquilinos (id int PRIMARY KEY);
CREATE TABLE usuarios (id int PRIMARY KEY);
CREATE TABLE corretores (id int PRIMARY KEY);
ALTER TABLE corretores OWNER TO crm_owner;
INSERT INTO inquilinos VALUES (1);
INSERT INTO usuarios VALUES (1), (2);
INSERT INTO corretores VALUES (1);
CREATE TABLE justos_provas (tenant_id text, sha256 text);
SQL

# duas coletas da mesma prova fictícia, um parcial que não entra na cópia
provas="$CRM_RAIZ/justos-prova/inquilino-1"
mkdir -p "$provas"
sha_prova=$(printf 'prova ficticia' | sha256sum | cut -d' ' -f1)
printf 'prova ficticia' > "$provas/$sha_prova.json"
printf 'x' > "$provas/.resto.parcial"
sql -d "$CRM_BANCO" -c "INSERT INTO justos_provas SELECT 'inquilino-1', '$sha_prova' FROM generate_series(1, 2)"

# Mantém os clientes reais e injeta somente os pontos de falha do dump.
cp "$origem/testar-restauracao.sh" "$tmp/"
sed "s|^readonly PGBIN=.*|readonly PGBIN=$tmp/bin|" "$origem/comum.sh" > "$tmp/comum.sh"
for cliente in psql pg_isready pg_restore; do
  ln -s "$pg/$cliente" "$tmp/bin/$cliente"
done
cat > "$tmp/bin/pg_dump" <<'DUMP'
#!/usr/bin/env bash
set -euo pipefail
case "$CENARIO" in
  truncado) "$PGBIN_REAL/pg_dump" "$@" | head -c 128 ;;
  interrompido)
    touch "$TESTE_DIR/dump-iniciado"
    exec sleep 60
    ;;
  *) exec "$PGBIN_REAL/pg_dump" "$@" ;;
esac
DUMP
cat > "$CRM_RAIZ/current/backend/.venv/bin/python" <<'CLI'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$TESTE_DIR/historico"
CLI
chmod +x "$tmp/bin/pg_dump" "$CRM_RAIZ/current/backend/.venv/bin/python"

destino_existe() {
  [[ $(sql -d postgres -c "SELECT count(*) FROM pg_database WHERE datname='crm_restauro_teste'") == 1 ]]
}
sucesso() {
  "$tmp/testar-restauracao.sh" > "$tmp/contagens"
  diff -u <(printf 'inquilinos 1\nusuarios 2\ncorretores 1\nprovas_justos 1\n') "$tmp/contagens"
  if destino_existe; then
    echo 'banco de teste permaneceu após sucesso' >&2
    exit 1
  fi
  [[ -z $(find "$CRM_RAIZ" -name '.restauro-provas.*') ]]
  tail -n 1 "$tmp/historico" | grep -q 'robo-rodada backup ok .*teste semanal de restauração'
}
falha_esperada() {
  if "$tmp/testar-restauracao.sh" > "$tmp/contagens" 2> "$tmp/erro"; then
    echo 'ensaio devia falhar' >&2
    exit 1
  fi
  [[ ! -s "$tmp/contagens" ]]
  grep -q "$1" "$tmp/erro"
  tail -n 1 "$tmp/historico" | grep -q 'robo-rodada backup erro .*--motivo teste_restauracao_falhou'
}

sucesso
CENARIO=truncado falha_esperada 'falha no dump ou na restauração'
! destino_existe || exit 1
sql -d "$CRM_BANCO" -c 'DELETE FROM corretores'
falha_esperada 'tabela principal vazia: corretores'
! destino_existe || exit 1
sql -d "$CRM_BANCO" -c 'INSERT INTO corretores VALUES (1)'

mv "$provas/$sha_prova.json" "$tmp/prova"
falha_esperada 'prova do índice sem arquivo'
! destino_existe || exit 1
printf 'outra' > "$provas/$sha_prova.json"
falha_esperada 'prova alterada na cópia'
[[ -z $(find "$CRM_RAIZ" -name '.restauro-provas.*') ]]
mv "$tmp/prova" "$provas/$sha_prova.json"
sucesso

sql -d postgres -c 'CREATE DATABASE crm_restauro_teste'
sql -d crm_restauro_teste -c 'CREATE TABLE sentinela(id int)'
falha_esperada 'banco de teste preexistente'
[[ $(sql -d crm_restauro_teste -c "SELECT to_regclass('sentinela')") == sentinela ]]
sql -d postgres -c 'DROP DATABASE crm_restauro_teste'

for trava in atualizar backup; do
  (
    flock -n 7
    falha_esperada 'em andamento'
  ) 7>"$CRM_RAIZ/.$trava.lock"
done

for sinal in TERM KILL; do
  rm -f "$tmp/dump-iniciado"
  CENARIO=interrompido setsid "$tmp/testar-restauracao.sh" > "$tmp/contagens" 2> "$tmp/erro" &
  pid=$!
  for (( tentativa=0; tentativa<100; tentativa++ )); do
    [[ ! -f "$tmp/dump-iniciado" ]] || break
    sleep 0.05
  done
  [[ -f "$tmp/dump-iniciado" ]]
  for papel in crm_app crm_auth crm_publico; do
    if sql -U "$papel" -d crm_restauro_teste -c 'SELECT 1' > /dev/null 2> "$tmp/acesso"; then
      echo "conexão foi permitida para $papel" >&2
      exit 1
    fi
    grep -q 'permission denied for database' "$tmp/acesso"
  done
  kill -s "$sinal" -- "-$pid"
  codigo=0
  wait "$pid" 2>/dev/null || codigo=$?
  pid=
  if [[ "$sinal" == TERM ]]; then
    [[ "$codigo" == 143 ]]
    ! destino_existe || exit 1
    tail -n 1 "$tmp/historico" | grep -q 'robo-rodada backup erro '
  else
    [[ "$codigo" == 137 ]]
    destino_existe
    sucesso
  fi
done

echo 'teste de restauração: sucesso, dump truncado, tabela vazia, provas, banco alheio, travas, ACL e interrupções OK'
