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

# erro da coleta vira issue no GitHub com explicação e provável solução (pedido do usuário);
# o mesmo erro com issue aberta só ganha comentário. Nunca vai dado real: números longos e nomes
# configurados saem do texto. Falha ao abrir a issue nunca derruba a coleta.
readonly REPO_ISSUES=${CRM_ISSUES_REPO:-enzozon/crm-schmid}
diagnostico() { # tipo detalhe -> título, explicação e solução (uma por linha)
  local d=$2
  case $1 in
    login)
      printf '%s\n' "login não resolvido há mais de 3 horas" \
        "O portal pediu login e o login automático (CPF/CNPJ preenchido → Continuar → senha salva no Chrome → vínculo) não passou nas novas tentativas." \
        "Abra o Chrome da coleta, entre no portal Bradesco à mão (pode ter pedido token, captcha ou troca de senha) e salve a senha no Chrome se ele oferecer. A coleta tenta de novo em até 15 min." ;;
    importar)
      printf '%s\n' "importação falhou ($d)" \
        "O arquivo baixado do portal não passou na importação do CRM (layout da planilha mudou, coluna nova/renomeada ou arquivo incompleto)." \
        "Em Produção → Importar, envie à mão o arquivo mais recente de Downloads\\crm-bradesco para ver a mensagem exata. Se o layout mudou, ajuste o importador em backend/app/producao/importadores/." ;;
    iniciar)
      printf '%s\n' "coleta não iniciou ($d)" \
        "O CLI do CRM não conseguiu registrar a coleta (banco parado, migração pendente ou deploy quebrado)." \
        "Rode pg-status e ~/.local/state/crm/deploy/atualizar.sh com o commit atual; depois crm-bradesco-atualizar." ;;
    wrapper)
      printf '%s\n' "falha inesperada no bradesco.sh" \
        "O script da coleta parou no meio (comando faltando, permissão ou erro de shell); a coleta ficou registrada como erro." \
        "Rode crm-bradesco-atualizar no terminal e leia a saída; veja também journalctl --user -u crm-bradesco -n 50." ;;
    *)
      case $d in
        *9223*)
          printf '%s\n' "Chrome da coleta não abriu" \
            "O coletor não conseguiu abrir ou falar com o Chrome de depuração (porta 9223)." \
            "Feche todas as janelas do Chrome da coleta e rode crm-bradesco-atualizar; se repetir, confira o caminho do Chrome e o perfil chrome-bradesco em bradesco_coletar.py." ;;
        *net::ERR_* | *ERR_EMPTY_RESPONSE* | *ERR_CONNECTION* | *ERR_NAME*)
          printf '%s\n' "portal Bradesco fora do ar ou sem internet" \
            "O portal não respondeu (sem internet, instabilidade ou manutenção do Bradesco)." \
            "Confira a internet do notebook e se o portal abre no Chrome. Se abrir, rode crm-bradesco-atualizar; senão a próxima coleta agendada tenta sozinha." ;;
        *download*)
          printf '%s\n' "download do relatório não chegou" \
            "O portal começou a exportação, mas o arquivo não apareceu em Downloads\\crm-bradesco a tempo." \
            "Veja se o Chrome está bloqueando downloads automáticos ou pedindo onde salvar, e se a pasta Downloads\\crm-bradesco existe. Depois rode crm-bradesco-atualizar." ;;
        *"não encontrad"* | *"não apareceu"* | *"não carregou"*)
          printf '%s\n' "tela do portal diferente do esperado" \
            "Um botão, menu ou tabela do portal não apareceu: o portal ficou lento ou o Bradesco mudou a tela." \
            "Rode crm-bradesco-atualizar de novo. Se repetir, abra a tela no Chrome, compare com o passo indicado no erro e ajuste o seletor em deploy/local/bradesco_coletar.py." ;;
        *[Tt]imeout*)
          printf '%s\n' "portal Bradesco demorou demais" \
            "Uma página do portal passou do tempo limite (lentidão do portal ou tela mudou)." \
            "Rode crm-bradesco-atualizar de novo; se repetir em horários diferentes, a tela provavelmente mudou: ajuste o passo indicado em deploy/local/bradesco_coletar.py." ;;
        *"sem saída"*)
          printf '%s\n' "coletor terminou sem resposta" \
            "O coletor Python quebrou antes de responder (dependência, Playwright ou mise)." \
            "Rode crm-bradesco-atualizar no terminal para ver o erro completo; confira mise e uv no PATH do serviço." ;;
        *"formato inválido"*)
          printf '%s\n' "coletor respondeu com formato inválido" \
            "O coletor Python imprimiu um JSON fora do contrato esperado pelo bradesco.sh." \
            "Rode crm-bradesco-atualizar no terminal para ver a saída; confira deploy/local/bradesco_coletar.py." ;;
        *)
          printf '%s\n' "erro no coletor" \
            "O coletor parou com um erro não classificado." \
            "Rode crm-bradesco-atualizar no terminal e leia a mensagem completa; ajuste deploy/local/bradesco_coletar.py conforme o passo que falhou." ;;
      esac ;;
  esac
}

sanitizar_detalhe() { # texto -> 1ª linha sem e-mails, números longos, vínculo nem empresa
  local texto=${1:0:300}
  texto=$(head -n 1 <<< "$texto" \
    | sed -E 's/[[:alnum:]._%+-]+@[[:alnum:].-]+/<e-mail>/g; s/[0-9][0-9 ./()-]{4,}[0-9]/<número>/g') || return 1
  if [[ -n "${CRM_BRADESCO_VINCULO:-}" ]]; then
    texto=${texto//"$CRM_BRADESCO_VINCULO"/<vínculo>}
  fi
  if [[ -n "${CRM_BRADESCO_EMPRESA:-}" ]]; then
    texto=${texto//"$CRM_BRADESCO_EMPRESA"/<empresa>}
  fi
  printf '%s' "$texto"
}

abrir_issue() { # tipo [detalhe]
  local tipo=$1 detalhe=${2:-} linhas titulo corpo numero
  if [[ "$tipo" == coletor ]]; then # texto do portal/Playwright: pode trazer números e nomes
    detalhe=$(sanitizar_detalhe "$detalhe") || return 1
  fi
  mapfile -t linhas < <(diagnostico "$tipo" "$detalhe") || return 1
  [[ ${#linhas[@]} -eq 3 ]] || return 1
  titulo="Coleta Bradesco: ${linhas[0]}"
  # shellcheck disable=SC2016 # crases do markdown, não expansão
  corpo=$(printf '**Quando:** %s (modo %s)\n\n**O que aconteceu:** %s\n\n**Possível solução:** %s\n\n**Erro (sem dados reais):**\n```\n%s\n```\n\n_Aberta automaticamente por deploy/local/bradesco.sh._' \
    "$(date '+%d/%m/%Y %H:%M')" "$modo" "${linhas[1]}" "${linhas[2]}" "${detalhe:-—}") || return 1
  command -v gh > /dev/null || return 1
  numero=$(timeout 30 gh issue list -R "$REPO_ISSUES" --state open --search "in:title \"$titulo\"" \
    --json number,title -q ".[] | select(.title == \"$titulo\") | .number" 2> /dev/null) || return 1
  numero=${numero%%$'\n'*}
  if [[ -n "$numero" ]]; then
    timeout 30 gh issue comment "$numero" -R "$REPO_ISSUES" --body "$corpo" > /dev/null 2>&1
  else
    timeout 30 gh issue create -R "$REPO_ISSUES" --title "$titulo" --label bug --body "$corpo" \
      > /dev/null 2>&1
  fi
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
  *) abrir_issue iniciar "código $codigo" || true; falha "coleta-iniciar falhou ($codigo)" ;;
esac

finalizada=0
resumo=""
# qualquer falha depois de coleta-iniciar ainda registra a coleta como erro (não fica "rodando")
encerrar() {
  local alvo=$resumo fallback=""
  if ((! finalizada)); then
    abrir_issue wrapper || true
    if [[ -z "$alvo" ]] || ! jq -e 'type == "object"' "$alvo" > /dev/null 2>&1; then
      fallback="$ESTADO/resumo-erro.$$.json"
      if printf '{}\n' > "$fallback" 2> /dev/null; then
        alvo=$fallback
      else
        alvo=""
      fi
    fi
    if [[ -n "$alvo" ]]; then
      cli coleta-finalizar --tenant "$tenant" --id "$coleta" --situacao erro \
        --resumo "$alvo" || true
    else
      cli coleta-finalizar --tenant "$tenant" --id "$coleta" --situacao erro \
        --resumo <(printf '{}\n') || true
    fi
  fi
  if [[ -n "$resumo" ]]; then rm -f "$resumo" "$resumo.novo"; fi
  if [[ -n "$fallback" ]]; then rm -f "$fallback"; fi
}
trap encerrar EXIT

resumo=$(mktemp)
echo '{}' > "$resumo"

find "$DL" -maxdepth 1 -type f -mtime +30 -delete 2> /dev/null || true
saida=$(cd /tmp && "${MISE:-mise}" -C "$SCRIPT_DIR" exec -- \
  uv run --quiet --no-project --with playwright==1.65.3 \
  python -I "$SCRIPT_DIR/bradesco_coletar.py" | tail -n 1) || true
if [[ -z "$saida" ]]; then
  saida='{"situacao": "erro", "arquivos": [], "erro": "coletor sem saída"}'
elif ! jq -se '
  length == 1 and (.[0] |
    type == "object"
    and (.situacao | IN("ok", "precisa_login", "erro"))
    and (.erro == null or (.erro | type == "string"))
    and (
      if .situacao == "ok" then
        (.arquivos | type == "array")
        and all(.arquivos[];
          type == "object"
          and (.fonte | type == "string" and length > 0 and (test("[\t\r\n]") | not))
          and (.caminho | type == "string" and length > 0 and (test("[\t\r\n]") | not))
          and (.referencia | type == "string" and length > 0 and (test("[\t\r\n]") | not))
        )
      else
        .arquivos == null or (.arquivos | type == "array")
      end
    )
  )
' > /dev/null 2>&1 <<< "$saida"; then
  saida='{"situacao": "erro", "arquivos": [], "erro": "saída do coletor com formato inválido"}'
fi
situacao=$(jq -r '.situacao' <<< "$saida")
final=$situacao
if [[ "$situacao" == ok ]]; then
  rm -f "$marca_login" "$marca_login.desde" "$marca_login.issue"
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
      *) resultado=erro; final=erro; abrir_issue importar "$fonte $referencia, código $codigo" || true ;;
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
  # login que não se resolve em 3 h (várias tentativas de 15 min) vira issue, uma vez por queda
  [[ -e "$marca_login.desde" ]] || touch "$marca_login.desde"
  if [[ -n "$(find "$marca_login.desde" -mmin +180)" && ! -e "$marca_login.issue" ]] \
    && abrir_issue login; then
    touch "$marca_login.issue"
  fi
  avisar "Bradesco: entre no portal" "Faça login no Chrome do Bradesco; a coleta tenta de novo em 15 min"
else
  rm -f "$marca_login" "$marca_login.desde" "$marca_login.issue" # erro não é login: volta para a agenda normal
  erro_coletor=$(jq -r 'if (.erro // "") == "" then "falha no coletor" else .erro end' <<< "$saida")
  erro_coletor=$(sanitizar_detalhe "$erro_coletor")
  info "coletor: $erro_coletor" >&2
  abrir_issue coletor "$erro_coletor" || true
  avisar "Bradesco: coleta falhou" "Veja Produção → Importar no CRM"
fi
cli coleta-finalizar --tenant "$tenant" --id "$coleta" --situacao "$final" --resumo "$resumo"
finalizada=1
info "coleta $coleta: $final"
