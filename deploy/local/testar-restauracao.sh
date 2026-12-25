#!/usr/bin/env bash
# Ensaio semanal do dump lógico e das provas da Justos (spec 053). Origem somente leitura, destino
# descartável e fixo.
# shellcheck source=comum.sh source-path=SCRIPTDIR
. "$(dirname "$0")/comum.sh"

readonly DESTINO=crm_restauro_teste
readonly MARCA='CRM Schmid: banco descartável de testar-restauracao.sh (#401)'
inicio=$(date +%s)
limpar=0
copia_provas=
resumo_provas=

# O comentário é consultado também na limpeza para nunca apagar um banco alheio.
apaga_destino() {
  psql_adm <<SQL
SELECT format('DROP DATABASE %I WITH (FORCE)', datname)
  FROM pg_database
 WHERE datname = '$DESTINO'
   AND shobj_description(oid, 'pg_database') = '$MARCA'
\gexec
SQL
}

registra_rodada() (
  local resultado=ok motivo=()
  if (( $1 != 0 )); then
    resultado=erro
    motivo=(--motivo teste_restauracao_falhou)
  fi
  carrega_env_migracao
  cd "$RAIZ/current/backend"
  # O batimento de saúde do backup diário só aceita a etapa ciclo.
  .venv/bin/python -m app.cli robo-rodada backup "$resultado" --iniciada "$inicio" \
    --resumo "teste semanal de restauração: $resultado$resumo_provas" "${motivo[@]}"
)

finaliza() {
  local codigo=$?
  trap - EXIT
  trap '' INT TERM
  if (( limpar )) && ! apaga_destino >/dev/null 2>&1; then
    printf '%s: falha ao remover o banco de teste marcado\n' "$NOME" >&2
    codigo=1
  fi
  [[ -z "$copia_provas" ]] || rm -rf "$copia_provas"
  registra_rodada "$codigo" >/dev/null || printf '%s: histórico indisponível\n' "$NOME" >&2
  exit "$codigo"
}

[[ $# -eq 0 ]] || falha "uso: testar-restauracao.sh"
valida_banco "$BANCO"
[[ "$BANCO" != "$DESTINO" ]] || falha "a origem não pode ser o banco de teste"
trap finaliza EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Mesmas travas usadas pelos outros scripts, mantidas até a limpeza do destino.
exec 8>"$RAIZ/.atualizar.lock"
flock -n 8 || falha "atualização em andamento"
exec 9>"$RAIZ/.backup.lock"
flock -n 9 || falha "backup ou teste de restauração em andamento"

postgres_no_ar
banco_existe "$BANCO" || falha "banco de origem ausente"
estado=$(psql_adm -c "
  SELECT CASE WHEN shobj_description(oid, 'pg_database') = '$MARCA' THEN 'nosso' ELSE 'alheio' END
  FROM pg_database WHERE datname = '$DESTINO'" 2>/dev/null) || falha "falha ao consultar o destino"
case "$estado" in
  alheio) falha "banco de teste preexistente sem a marca do ensaio" ;;
  nosso) apaga_destino >/dev/null 2>&1 || falha "falha ao remover banco de ensaio anterior" ;;
esac

limpar=1
# Fecha a janela entre CREATE e o REVOKE, inclusive se cair antes de gravar a marca.
psql_adm >/dev/null 2>&1 <<SQL || falha "falha ao criar e isolar o banco de teste"
CREATE DATABASE $DESTINO TEMPLATE template0 ALLOW_CONNECTIONS false;
COMMENT ON DATABASE $DESTINO IS '$MARCA';
BEGIN;
REVOKE ALL ON DATABASE $DESTINO FROM PUBLIC;
DO \$\$
BEGIN
  IF EXISTS (
    SELECT FROM pg_roles
     WHERE rolname IN ('crm_app', 'crm_auth', 'crm_publico', 'crm_robo')
       AND has_database_privilege(oid, '$DESTINO', 'CONNECT')
  ) THEN
    RAISE EXCEPTION 'papel da aplicação ainda tem CONNECT';
  END IF;
END
\$\$;
ALTER DATABASE $DESTINO ALLOW_CONNECTIONS true;
COMMIT;
SQL

consulta() { psql_adm -d "$1" -c "$2" 2>/dev/null; }
sql_revisoes='SELECT version_num FROM public.alembic_version ORDER BY version_num'
revisao_origem=$(consulta "$BANCO" "$sql_revisoes") || falha "falha ao ler a revisão da origem"

# O dump não inclui os privilégios do próprio banco sem --create. Suprime erros
# dos clientes e detalhes de COPY no log do servidor, que podem carregar dados.
if ! "$PGBIN/pg_dump" -Fc -d "$BANCO" 2>/dev/null |
  PGOPTIONS='-c log_error_verbosity=terse -c log_min_error_statement=panic' \
    "$PGBIN/pg_restore" --exit-on-error -d "$DESTINO" >/dev/null 2>&1; then
  falha "falha no dump ou na restauração"
fi

revisao_restaurada=$(consulta "$DESTINO" "$sql_revisoes") || falha "falha ao ler a revisão restaurada"
[[ -n "$revisao_origem" && "$revisao_origem" == "$revisao_restaurada" ]] || falha "revisão Alembic divergente"

contagens_principais=()
for tabela in inquilinos usuarios corretores; do
  total=$(consulta "$DESTINO" "SELECT count(*) FROM public.$tabela") || falha "falha ao contar $tabela"
  [[ "$total" =~ ^[1-9][0-9]*$ ]] || falha "tabela principal vazia: $tabela"
  contagens_principais+=("$tabela $total")
done

# Índice das provas da Justos no banco restaurado; versão antiga ainda não tem a tabela.
tabela_provas=$(consulta "$DESTINO" "SELECT to_regclass('public.justos_provas')") \
  || falha "falha ao procurar o índice das provas"
citadas=
if [[ -n "$tabela_provas" ]]; then
  citadas=$(consulta "$DESTINO" "SELECT DISTINCT tenant_id || '/' || sha256 FROM public.justos_provas") \
    || falha "falha ao ler o índice das provas"
fi

apaga_destino >/dev/null 2>&1 || falha "falha ao remover o banco de teste"
limpar=0
printf '%s\n' "${contagens_principais[@]}"

# O dump já passou; daqui em diante o resultado é só das provas. A cópia sai do mesmo tar do backup
# (sem a cifra, que pede a chave privada). Prova do índice sem arquivo só é contada: ela não volta
# sozinha, e reprovar toda semana esconderia uma falha nova.
ensaia_provas() {
  local citada total
  rm -rf "$RAIZ"/.restauro-provas.*
  copia_provas=$(mktemp -d "$RAIZ/.restauro-provas.XXXXXXXX") && mkdir -p "$RAIZ/justos-prova" || return 1
  if ! tar_provas 2>/dev/null |
    tar -C "$copia_provas" -xf - --no-same-owner --no-same-permissions 2>/dev/null; then
    echo "$NOME: falha na cópia das provas" >&2
    return 1
  fi
  while IFS= read -r citada; do
    [[ -z "$citada" || -f "$copia_provas/justos-prova/$citada.json" ]] || perdidas=$((perdidas + 1))
  done <<< "$citadas"
  echo "provas_perdidas $perdidas"
  total=$(confere_provas "$copia_provas") || return 1
  echo "provas_justos $total"
}

perdidas=0
if ! ensaia_provas; then
  resumo_provas="; dump ok, provas da Justos com falha"
  falha "dump conferido, mas o ensaio das provas da Justos falhou"
fi
resumo_provas="; provas da Justos perdidas: $perdidas"
