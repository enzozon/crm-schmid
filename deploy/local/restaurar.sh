#!/usr/bin/env bash
# Restaura um backup cifrado num banco NOVO (spec 014, Fase 1):
#   restaurar.sh <arquivo.dump.age> <chave-privada-age> <banco-novo>
# A chave privada vem do pendrive/cofre do Enzo só para a restauração; não copie para o notebook.
# Nunca restaura por cima de um banco existente. Para trocar a produção, veja README-local.md.
#   restaurar.sh --uploads <arquivo.uploads.tar.age> <chave-privada-age> <diretório-novo>
# (spec 017g) restaura os documentos do cadastro num diretório novo; depois rode o expurgo.
#   restaurar.sh --provas <arquivo.provas.tar.age> <chave-privada-age> <diretório-novo>
# (spec 053) restaura as provas da Justos num diretório novo e confere o SHA-256 de cada uma.
# Imprime só as contagens por tabela do banco restaurado.
# shellcheck source=comum.sh source-path=SCRIPTDIR
. "$(dirname "$0")/comum.sh"

if [[ ${1:-} == --uploads || ${1:-} == --provas ]]; then
  [[ $# -eq 4 ]] || falha "uso: restaurar.sh $1 <arquivo.${1#--}.tar.age> <chave-privada-age> <diretório-novo>"
  [[ -r "$2" ]] || falha "não consigo ler $2"
  [[ -r "$3" ]] || falha "não consigo ler a chave $3"
  ferramentas
  restaura_pasta "$2" "$3" "$4"
  if [[ $1 == --provas ]]; then
    total=$(confere_provas "$4") || falha "$4 tem prova alterada"
    info "provas restauradas em $4 ($total arquivos conferidos)"
    exit 0
  fi
  info "uploads restaurados em $4 ($(find "$4" -type f | wc -l) arquivos); rode o expurgo (README-local.md)"
  exit 0
fi
[[ $# -eq 3 ]] || falha "uso: restaurar.sh <arquivo.dump.age> <chave-privada-age> <banco-novo>"
arquivo=$1 chave=$2 destino=$3
[[ -r "$arquivo" ]] || falha "não consigo ler $arquivo"
[[ -r "$chave" ]] || falha "não consigo ler a chave $chave"
valida_banco "$destino"
[[ "$destino" != "$BANCO" ]] || falha "restaure num banco novo e troque os nomes à mão (README-local.md)"
ferramentas
postgres_no_ar
banco_existe "$destino" && falha "$destino já existe; escolha outro nome"

psql_adm -c "CREATE DATABASE $destino TEMPLATE template0 OWNER crm_owner"
concede_banco "$destino"
if ! age -d -i "$chave" "$arquivo" | "$PGBIN/pg_restore" --exit-on-error -d "$destino"; then
  falha "restauração falhou; $destino ficou incompleto (apague com: dropdb -h \"$PGHOST\" $destino)"
fi
info "restaurado em $destino"
contagens "$destino" | column -t
