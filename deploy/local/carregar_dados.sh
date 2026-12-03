#!/usr/bin/env bash
# Carga única dos dados reais (spec 014, Fase 1, "Dados reais"). Rodado só pelo Enzo:
#   systemctl --user stop crm-api
#   ~/.local/state/crm/deploy/carregar_dados.sh crm_base_corretores_dados
# Copia o banco inteiro (createdb -T <origem>) para crm_producao e roda alembic upgrade head
# com o código do release atual e as credenciais de migração. Imprime só contagens por tabela.
# Recusa se crm_producao já tiver dados (inquilinos ou usuários) ou se houver conexões abertas.
# shellcheck source=comum.sh source-path=SCRIPTDIR
. "$(dirname "$0")/comum.sh"

readonly BACKEND=${CRM_BACKEND:-$RAIZ/current/backend}

tem_dados() {
  "$PGBIN/psql" -X -d "$1" -v ON_ERROR_STOP=1 -qAt <<'SQL'
SELECT (CASE WHEN to_regclass('public.inquilinos') IS NULL THEN 0
             ELSE (xpath('/row/n/text()', query_to_xml('SELECT count(*) AS n FROM public.inquilinos', false, true, '')))[1]::text::bigint END)
     + (CASE WHEN to_regclass('public.usuarios') IS NULL THEN 0
             ELSE (xpath('/row/n/text()', query_to_xml('SELECT count(*) AS n FROM public.usuarios', false, true, '')))[1]::text::bigint END);
SQL
}

[[ $# -eq 1 ]] || falha "uso: carregar_dados.sh <banco-de-origem>"
origem=$1
valida_banco "$origem"
valida_banco "$BANCO"
[[ "$origem" != "$BANCO" ]] || falha "origem e destino são o mesmo banco"
confere_migracao
[[ -x "$BACKEND/.venv/bin/alembic" ]] || falha "sem release em $BACKEND; rode o atualizar.sh antes"
postgres_no_ar
banco_existe "$origem" || falha "origem $origem não existe"
[[ "$(conexoes "$origem")" == 0 ]] || falha "há conexões abertas em $origem; feche-as antes (createdb -T exige)"

if banco_existe "$BANCO"; then
  [[ "$(tem_dados "$BANCO")" == 0 ]] || falha "$BANCO já tem dados; recuso sobrescrever"
  [[ "$(conexoes "$BANCO")" == 0 ]] || falha "há conexões em $BANCO; pare a API (systemctl --user stop crm-api)"
  info "$BANCO existe sem dados; recriando a partir de $origem"
  psql_adm -c "DROP DATABASE $BANCO"
fi

dono=$(psql_adm -c "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = '$origem'")
psql_adm -c "CREATE DATABASE $BANCO TEMPLATE $origem OWNER \"$dono\""
concede_banco "$BANCO"
info "$BANCO copiado de $origem; aplicando migrações"

alembic_migracao "$BACKEND" upgrade head || falha "alembic upgrade head falhou em $BANCO"

echo "tabela origem destino"
LC_ALL=C join -a1 -a2 -e - -o 0,1.2,2.2 <(contagens "$origem" | LC_ALL=C sort) <(contagens "$BANCO" | LC_ALL=C sort) | column -t
info "pronto. Revise as contagens, suba a API (systemctl --user start crm-api) e valide no CRM."
