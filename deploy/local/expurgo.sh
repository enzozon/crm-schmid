#!/usr/bin/env bash
# shellcheck source=comum.sh source-path=SCRIPTDIR
. "$(dirname "$0")/comum.sh"

carrega_env_migracao
export CRM_RAIZ="$RAIZ"
cd "$RAIZ/current/backend"
if (($#)); then
  [[ $# == 1 && $1 == --dry-run ]] || exit 2
  exec .venv/bin/python -m app.cadastros.expurgo --dry-run
fi

codigo=0
.venv/bin/python -m app.cadastros.expurgo || codigo=$?
resultado=ok
((codigo == 0)) || resultado=erro
.venv/bin/python -m app.cli robo-bater expurgo "$resultado"
exit "$codigo"
