#!/usr/bin/env bash
# Executa uma cópia do atualizador com banco, navegador e systemd simulados.
set -euo pipefail

origem=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/bin"
cp "$origem"/{atualizar,comum}.sh "$tmp/"
export MISE="$tmp/bin/mise"
export CRM_BANCO=crm_t396_teste
export CRM_ENV_MIGRACAO="$tmp/ausente"
export MIGRATION_DATABASE_URL="postgresql://ficticio@localhost/$CRM_BANCO"
export PATH="$tmp/bin:$PATH"
export SHA=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa

# Substitui os pontos que acessam o banco, rede ou outras ferramentas reais.
cat >> "$tmp/comum.sh" <<'FAKE'

ferramentas() { :; }
postgres_no_ar() { :; }
banco_existe() { [[ "$1" == crm_t396_teste ]]; }
revisoes_banco() { echo ficticia; }
dump_cifrado() { [[ "$1" == crm_t396_teste ]]; touch "$2"; }
alembic_migracao() {
  echo migracao >> "$EVENTOS"
  [[ "$CENARIO" != migracao ]]
}
saudavel() {
  echo saude >> "$EVENTOS"
  [[ "$CENARIO" != saude ]]
}
FAKE

cat > "$tmp/bin/git" <<'FAKE'
#!/bin/bash
exit 0
FAKE
cat > "$tmp/bin/systemctl" <<'FAKE'
#!/bin/bash
set -eu
case "$2" in
  list-units)
    echo 'crm-robo-excelsior.service loaded active running Excelsior'
    [[ "$CENARIO" == sobra ]] || echo 'crm-robo-mapfre.service loaded activating auto-restart MAPFRE'
    echo 'crm-robo-canario.service loaded active running Canário'
    ;;
  stop|start|restart)
    echo "${*:2}" >> "$EVENTOS"
    if [[ "$2" == start && "$CENARIO" == saude ]]; then
      [[ "$(readlink "$CRM_RAIZ/current")" == "$CRM_RAIZ/releases/antigo" ]]
    fi
    ;;
  *) exit 2 ;;
esac
FAKE
cat > "$tmp/python" <<'FAKE'
#!/bin/bash
set -eu
if [[ "$*" == '-m playwright install chromium' ]]; then
  echo chromium >> "$EVENTOS"
  [[ "$CENARIO" != navegador ]]
  exit
fi
exec python3 "$@"
FAKE
chmod +x "$tmp/bin/"* "$tmp/python"

# Exercita a decisão do dreno sem conexão a um servidor nem espera real.
cat > "$tmp/sqlalchemy.py" <<'FAKE'
import os
import time
from contextlib import contextmanager

def text(sql):
    return sql

class Banco:
    def execute(self, sql):
        if sql.startswith("LOCK TABLE"):
            with open(os.environ["EVENTOS"], "a") as eventos:
                eventos.write("trava metlife\n" if "metlife_acoes" in sql else "trava\n")

    def scalar(self, sql):
        com_metlife = os.environ["CENARIO"].startswith("metlife")
        if "to_regclass" in sql:
            return com_metlife
        assert com_metlife or "metlife_acoes" not in sql  # a tabela pode não existir ainda
        assert "trava_ate > now()" in sql  # lease vencida não segura a atualização
        if os.environ["CENARIO"] == "ocupado" or (
            os.environ["CENARIO"] == "metlife_ocupado" and "metlife_acoes" in sql
        ):
            time.sleep = lambda _: None
            time.monotonic = lambda: float("inf")
            return True
        return False

    @contextmanager
    def begin(self):
        yield self

def create_engine(url, **kwargs):
    assert url == "postgresql+psycopg://ficticio@localhost/crm_t396_teste"
    return Banco()
FAKE
mkdir "$tmp/sqlalchemy"
mv "$tmp/sqlalchemy.py" "$tmp/sqlalchemy/__init__.py"
cat > "$tmp/sqlalchemy/exc.py" <<'FAKE'
class OperationalError(Exception):
    pass
FAKE
export PYTHONPATH="$tmp"

for cenario in migracao saude ocupado metlife_ocupado metlife_livre navegador sobra sucesso; do
  export CENARIO=$cenario CRM_RAIZ="$tmp/$cenario" EVENTOS="$tmp/$cenario.eventos"
  novo="$CRM_RAIZ/releases/$SHA"
  antigo="$CRM_RAIZ/releases/antigo"
  mkdir -p "$novo/backend/.venv/bin" "$antigo" "$CRM_RAIZ"/{repo.git,backup}
  cp "$tmp/python" "$novo/backend/.venv/bin/python"
  touch "$novo/.pronto"
  [[ "$cenario" != sobra ]] || echo crm-robo-mapfre.service > "$CRM_RAIZ/.robos-parados"
  ln -s "$antigo" "$CRM_RAIZ/current"

  status=0
  bash "$tmp/atualizar.sh" "$SHA" > "$tmp/$cenario.log" 2>&1 || status=$?
  esperado=$antigo
  {
    echo chromium
    case "$cenario" in
      navegador) grep -q 'instalação do Chromium falhou' "$tmp/$cenario.log" ;;
      ocupado)
        grep -q 'prazo de 3 minutos' "$tmp/$cenario.log"
        echo trava
        ;;
      metlife_ocupado)
        grep -q 'prazo de 3 minutos' "$tmp/$cenario.log"
        echo 'trava metlife'
        ;;
      *)
        if [[ "$cenario" == metlife_livre ]]; then echo 'trava metlife'; else echo trava; fi
        if [[ "$cenario" == sobra ]]; then
          echo 'stop crm-robo-mapfre.service crm-robo-excelsior.service'
        else
          echo 'stop crm-robo-excelsior.service crm-robo-mapfre.service'
        fi
        echo migracao
        if [[ "$cenario" != migracao ]]; then
          echo 'restart crm-api.service'
          echo saude
          if [[ "$cenario" == saude ]]; then
            echo 'restart crm-api.service'
          else
            esperado=$novo
          fi
        fi
        ;;
    esac
    if [[ "$cenario" == sobra ]]; then
      echo 'start crm-robo-mapfre.service'
      echo 'start crm-robo-excelsior.service'
    elif [[ "$cenario" != navegador ]]; then
      echo 'start crm-robo-excelsior.service'
      echo 'start crm-robo-mapfre.service'
    fi
  } > "$tmp/esperados"

  diff -u "$tmp/esperados" "$EVENTOS"
  [[ "$(readlink "$CRM_RAIZ/current")" == "$esperado" ]]
  [[ ! -e "$CRM_RAIZ/.robos-parados" ]]
  if [[ "$cenario" == sucesso || "$cenario" == metlife_livre || "$cenario" == sobra ]]; then
    [[ "$status" -eq 0 ]]
  else
    [[ "$status" -eq 1 ]]
  fi
  echo "OK: $cenario"
done
