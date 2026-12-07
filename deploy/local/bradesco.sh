#!/usr/bin/env bash
# Coleta automática do Bradesco (spec 016): exporta Mapa de Produção e Prêmio Aceito do portal
# (Chrome do Windows já logado) e publica no CRM pelo CLI de operador.
#   bradesco.sh agenda   — crm-bradesco.timer (dias úteis 09:00 e 14:00)
#   bradesco.sh pedidos  — crm-bradesco-pedidos.timer (2 min): botão do CRM e nova tentativa de
#                          login a cada 15 min até 18h
#   bradesco.sh agora    — comando manual (atalho crm-bradesco-atualizar)
set -euo pipefail
SCRIPT_DIR=$(dirname "$(readlink -f "$0")")
. "$SCRIPT_DIR/comum.sh"

readonly BACKEND=$RAIZ/current/backend
readonly ESTADO=$RAIZ/bradesco
mkdir -p "$ESTADO"
chmod 0700 "$ESTADO"
if [[ -r "$HOME/.config/crm/bradesco.env" ]]; then
  set -a
  # shellcheck source=/dev/null
  . "$HOME/.config/crm/bradesco.env"
  set +a
fi
readonly DL=${CRM_BRADESCO_DL:-/mnt/c/Users/user/Downloads/crm-bradesco}

modo=${1:-agora}
[[ "$modo" =~ ^(agenda|pedidos|agora)$ ]] || falha "uso: bradesco.sh agenda|pedidos|agora"

avisar() {
  if command -v notificar > /dev/null; then notificar "$1" "$2" < /dev/null; else info "$1: $2"; fi
}

cli() (
  carrega_env_migracao
  export APP_ENV=production
  cd "$BACKEND"
  .venv/bin/python -m app.cli "$@"
)

# um coletor por vez (regra 9)
exec 9> "$ESTADO/trava"
flock -n 9 || { info "outra coleta em andamento"; exit 0; }

postgres_no_ar
tenant=${CRM_TENANT:-$("$PGBIN/psql" -X -d "$BANCO" -qAt -c "SELECT id FROM inquilinos")}
[[ "$tenant" =~ ^[0-9a-f-]{36}$ ]] || falha "defina CRM_TENANT em ~/.config/crm/bradesco.env (há mais de um inquilino)"

marca_login=$ESTADO/precisa_login
case $modo in
  agenda | agora) argumentos=(--agenda) ;;
  pedidos)
    argumentos=()
    # nova tentativa automática depois de "precisa de login": 15 em 15 min, só até 18h
    if [[ -e "$marca_login" ]] && ((10#$(date +%H) < 18)) \
      && [[ -n "$(find "$marca_login" -mmin +15)" ]]; then
      argumentos=(--agenda)
    fi
    ;;
esac

set +e
coleta=$(cli coleta-iniciar --tenant "$tenant" "${argumentos[@]}")
codigo=$?
set -e
case $codigo in
  0) ;;
  3) info "coleta já rodando"; exit 0 ;;
  4) exit 0 ;; # nenhum pedido pendente
  *) falha "coleta-iniciar falhou ($codigo)" ;;
esac

find "$DL" -maxdepth 1 -type f -mtime +30 -delete 2> /dev/null || true
saida=$(cd /tmp && "${MISE:-mise}" -C "$SCRIPT_DIR" exec -- \
  uv run --quiet --no-project --with playwright==1.65.3 \
  python -I "$SCRIPT_DIR/bradesco_coletar.py" | tail -n 1) || true
jq -e . > /dev/null 2>&1 <<< "$saida" || saida='{"situacao": "erro", "erro": "coletor sem saída"}'
situacao=$(jq -r '.situacao // "erro"' <<< "$saida")

resumo=$(mktemp)
echo '{}' > "$resumo"
finalizada=0
# qualquer falha daqui em diante ainda registra a coleta como erro (não fica "rodando")
encerrar() {
  ((finalizada)) || cli coleta-finalizar --tenant "$tenant" --id "$coleta" --situacao erro \
    --resumo "$resumo" || true
  rm -f "$resumo" "$resumo.novo"
}
trap encerrar EXIT
final=$situacao
if [[ "$situacao" == ok ]]; then
  rm -f "$marca_login"
  while IFS=$'\t' read -r fonte caminho referencia; do
    set +e
    # < /dev/null: o python não pode consumir a lista de arquivos do while
    linha=$(cli importar-producao "$caminho" --tenant "$tenant" --referencia "$referencia" \
      --automatico < /dev/null)
    codigo=$?
    set -e
    case $codigo in
      0) resultado=publicada ;;
      5) resultado=sem_novidade ;;
      6) resultado=previa; avisar "Bradesco: revisar importação" "$fonte $referencia ficou como prévia no CRM" ;;
      *) resultado=erro; final=erro ;;
    esac
    # resumo só com contagens (schema ResumoColeta): {fonte: [{fonte, referencia, situacao, ...}]}
    jq --arg f "$fonte" --arg r "$referencia" --arg s "$resultado" --arg l "${linha:-}" \
      '.[$f] += [(($l | fromjson?) // {} | {corretoras, linhas, parcelas, pendencias}
        | with_entries(select(.value != null))) + {fonte: $f, referencia: $r, situacao: $s}]' \
      "$resumo" > "$resumo.novo" && mv "$resumo.novo" "$resumo"
  done < <(jq -r '.arquivos[] | [.fonte, .caminho, .referencia] | @tsv' <<< "$saida")
  final=$([[ "$final" == erro ]] && echo erro || echo concluida)
elif [[ "$situacao" == precisa_login ]]; then
  touch "$marca_login"
  avisar "Bradesco: entre no portal" "Faça login no Chrome do Bradesco; a coleta tenta de novo em 15 min"
else
  rm -f "$marca_login" # erro não é login: volta para a agenda normal
  info "coletor: $(jq -r '.erro // "falha no coletor"' <<< "$saida")" >&2
  avisar "Bradesco: coleta falhou" "Veja Produção → Importar no CRM"
fi
cli coleta-finalizar --tenant "$tenant" --id "$coleta" --situacao "$final" --resumo "$resumo"
finalizada=1
info "coleta $coleta: $final"
