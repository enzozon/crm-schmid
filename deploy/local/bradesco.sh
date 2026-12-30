#!/usr/bin/env bash
# Coleta automática do Bradesco (spec 016): exporta Mapa de Produção e Prêmio Aceito do portal
# (Chrome do Windows já logado) e publica no CRM pelo CLI de operador.
#   bradesco.sh agenda   — crm-bradesco.timer (dias úteis 09:00 e 14:00; na virada do mês, mais horários)
#   bradesco.sh pedidos  — crm-bradesco-pedidos.timer (2 min): botão do CRM e nova tentativa de
#                          login a cada 15 min até 18h
#   bradesco.sh agora    — comando manual (atalho crm-bradesco-atualizar)
#   bradesco.sh manter   — crm-bradesco-sessao.timer (10 min, 24h): keep-alive da sessão do
#                          portal, sem baixar nada; sessão caída dispara o relogin (spec 022)
#   bradesco.sh consulta [--ensaio] — crm-bradesco-consulta.timer (mensal; spec 067): Consulta
#                          Expressa. DESLIGADA sem CRM_BRADESCO_CONSULTA=1; o ensaio não grava
# Todos os modos dividem a trava: o segundo espera até 15 min e, sem ela, sai como "adiada".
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
# mesma pasta do bradesco_coletar.py: só HTML gravado ali vai ao diagnóstico e é apagado
FALHAS=$(realpath -m "${CRM_ROBO_FALHAS:-$HOME/.local/state/crm/robo-falhas}")
readonly FALHAS

modo=${1:-agora}
[[ "$modo" =~ ^(agenda|pedidos|agora|manter|consulta)$ ]] \
  || falha "uso: bradesco.sh agenda|pedidos|agora|manter|consulta [--ensaio]"

ensaio=()
fora=()
if [[ "$modo" == consulta ]]; then
  case ${2:-} in
    "") [[ "${CRM_BRADESCO_CONSULTA:-}" == 1 ]] || exit 0 ;; # desligada: o timer passa em silêncio
    --ensaio) ensaio=(--dry-run) ;;
    *) falha "uso: bradesco.sh consulta [--ensaio]" ;;
  esac
  # sem a lista a corretora que não conta passaria a contar: recusa em vez de esquecer
  lista=${CRM_BRADESCO_CONSULTA_FORA:-}
  lista=${lista// /}
  [[ "$lista" =~ ^[0-9]+(,[0-9]+)*$ ]] \
    || falha "defina CRM_BRADESCO_CONSULTA_FORA (códigos separados por vírgula) em ~/.config/crm/bradesco.env"
  IFS=, read -ra codigos <<< "$lista"
  for c in "${codigos[@]}"; do fora+=(--fora "$c"); done
fi

avisar() {
  if command -v notificar > /dev/null; then notificar "$1" "$2" < /dev/null; else info "$1: $2"; fi
}

# erro da coleta vira issue no GitHub com explicação e provável solução (pedido do usuário);
# o mesmo erro com issue aberta só ganha comentário. Só códigos e contagens vão para a issue. Falha ao abrir a issue nunca derruba a coleta.
readonly REPO_ISSUES=${CRM_ISSUES_REPO:-enzozon/crm-schmid}
codigo_coletor() {
  case $1 in
    *9223*) echo chrome ;;
    *net::ERR_* | *ERR_EMPTY_RESPONSE* | *ERR_CONNECTION* | *ERR_NAME*) echo rede ;;
    *download*) echo download ;;
    *"não encontrad"* | *"não apareceu"* | *"não carregou"*) echo seletor ;;
    *[Tt]imeout*) echo timeout ;;
    *"sem saída"*) echo sem_saida ;;
    *"formato inválido"*) echo formato_invalido ;;
    *) echo coletor ;;
  esac
}

abrir_issue() { # tipo [detalhe]
  local tipo=$1 detalhe=${2:-} linhas titulo corpo numero acao= create_args=()
  local PATH="${MISE_DATA_DIR:-$HOME/.local/share/mise}/shims:$PATH"
  mapfile -t linhas < <(cli catalogo "$tipo") || return 1
  [[ ${#linhas[@]} -eq 3 ]] || return 1
  titulo="Coleta Bradesco: ${linhas[0]}"
  corpo=$(printf '**Quando:** %s (modo %s)\n\n**O que aconteceu:** %s\n\n**Possível solução:** %s\n\n**Código:** %s %s\n' \
    "$(date '+%d/%m/%Y %H:%M')" "$modo" "${linhas[1]}" "${linhas[2]}" "$tipo" "$detalhe") || return 1
  if ! command -v gh > /dev/null; then
    info "gh indisponível para registrar issue da coleta" >&2
    return 1
  fi
  if ! numero=$(timeout 30 gh issue list -R "$REPO_ISSUES" --state open --search "in:title \"$titulo\"" \
    --json number,title -q ".[] | select(.title == \"$titulo\") | .number" 2> /dev/null); then
    info "gh issue list falhou ($tipo)" >&2
    return 1
  fi
  numero=${numero%%$'\n'*}
  if [[ -n "$numero" ]]; then
    acao=comment
    create_args=("$numero")
  else
    acao=create
    create_args=(--title "$titulo" --label bug)
  fi
  if ! timeout 30 gh issue "$acao" "${create_args[@]}" -R "$REPO_ISSUES" --body "$corpo" > /dev/null 2>&1; then
    info "gh issue $acao falhou ($tipo)" >&2
    return 1
  fi
}

# IA e Telegram (spec 022) ficam no env do robô; daqui só estas três variáveis (#225)
readonly ENV_ROBO=${CRM_ENV_ROBO:-$HOME/.config/secrets/crm-robo.env}

cli() (
  carrega_env_migracao
  # Leitura literal, como o EnvironmentFile= do systemd: nada do arquivo é executado
  if [[ -r "$ENV_ROBO" ]]; then
    local linha
    while IFS= read -r linha || [[ -n "$linha" ]]; do
      linha=${linha%$'\r'}
      case "$linha" in
        ANTHROPIC_API_KEY=* | TELEGRAM_BOT_TOKEN=* | TELEGRAM_CHAT_ID=*) export "$linha" ;;
      esac
    done < "$ENV_ROBO"
  else
    echo "bradesco.sh: $ENV_ROBO ausente; coleta sem diagnóstico por IA nem aviso no Telegram" >&2
  fi
  export APP_ENV=production
  cd "$BACKEND"
  .venv/bin/python -m app.cli "$@"
)

motivo=ok
adiada=0
rodou=0 # coleta que fez algo (spec 031): vira rodada no histórico; keep-alive e fila vazia não
inicio_rodada=0
login_detalhe=""
# histórico (spec 031): só contagens no resumo; prints = os PNG desta rodada (login-*, final-*)
rodada_bradesco() { # $1 = resultado do batimento (ok ou código)
  local resultado=erro codigo=$1 s=${saida:-} n png prints=()
  [[ -n "$s" ]] || s='{}'
  n=$(jq -r '(.arquivos // []) | length' <<< "$s" 2> /dev/null) || n=0
  [[ "$n" =~ ^[0-9]+$ ]] || n=0
  if [[ "$codigo" == ok ]]; then
    resultado=ok codigo=""
  elif [[ "${final:-}" == parcial ]]; then
    resultado=parcial
  fi
  [[ "$codigo" != login || -z "$login_detalhe" ]] || codigo=$login_detalhe
  while IFS= read -r png; do
    prints+=(--print "$png")
  done < <(find "$FALHAS" -path "$FALHAS/bradesco-*" -name '*.png' -newermt "@$inicio_rodada" \
    -printf '%T@ %p\n' 2> /dev/null | sort -n | tail -n 5 | cut -d' ' -f2-)
  cli robo-rodada bradesco "$resultado" --tenant "$tenant" --iniciada "$inicio_rodada" \
    --resumo "coleta ${final:-erro}: $n arquivo(s) baixado(s)" --detalhe "arquivos=$n" \
    ${codigo:+--motivo "$codigo"} "${prints[@]}" || info "histórico do Bradesco indisponível"
}
batimento_bradesco() {
  ((!adiada)) || return 0 # não rodou: não há batimento
  local resultado=$motivo
  if (($1 != 0)) && [[ "$resultado" == ok ]]; then resultado=wrapper; fi
  local etapa=()
  [[ "$modo" != manter ]] || etapa=(--etapa sessao) # keep-alive não conta como ciclo da coleta
  cli robo-bater bradesco "$resultado" "${etapa[@]}" || info "batimento do Bradesco indisponível"
  ((!rodou)) || rodada_bradesco "$resultado"
}
# a consulta não entra no batimento nem no histórico: não muda o resultado de mapa e pa
[[ "$modo" == consulta ]] || trap 'batimento_bradesco "$?"' EXIT

# um coletor por vez (regra 9); o segundo espera a trava em vez de virar erro (spec 022)
exec 9> "$ESTADO/trava"
if ! flock -w "${CRM_BRADESCO_TRAVA_ESPERA:-900}" 9; then
  adiada=1
  info "Bradesco ($modo) adiada: outra coleta segurou a trava por mais de 15 min"
  exit 0
fi

postgres_no_ar

coletor() { # args do bradesco_coletar.py -> última linha da saída (JSON)
  (cd /tmp && "${MISE:-mise}" -C "$SCRIPT_DIR" exec -- \
    uv run --quiet --no-project --with playwright==1.65.3 \
    python -I "$SCRIPT_DIR/bradesco_coletar.py" "$@" | tail -n 1) || true
}

motivo_login() { # saída do coletor -> token|captcha|senha|sessao_meia|desconhecido
  local m
  m=$(jq -r '.motivo // ""' <<< "$1" 2> /dev/null) || m=""
  case $m in token | captcha | senha | sessao_meia) ;; *) m=desconhecido ;; esac # detalhe do login, não código do catálogo
  echo "$m"
}

marca_sessao=$ESTADO/sessao_caiu
# marca: linha 1 = epoch da última tentativa de relogin; linha 2 = motivo que exige humano (token|captcha|senha);
# linha 3 = rodadas seguidas que falharam sem motivo humano. Vale para todo modo que relogue:
# relogina no máximo 1 vez a cada 30 min, para na 3ª falha seguida, e com motivo humano só confere
TETO_RELOGIN=3
so_conferir=()
falhas=0
if [[ -e "$marca_sessao" ]]; then
  ultima=$(sed -n 1p "$marca_sessao"); parado=$(sed -n 2p "$marca_sessao"); falhas=$(sed -n 3p "$marca_sessao")
  agora=$(date +%s)
  [[ "$ultima" =~ ^[0-9]+$ ]] || ultima=0
  ((ultima <= agora)) || ultima=0 # carimbo no futuro conta como vencido
  case $parado in token | captcha | senha) ;; *) parado="" ;; esac
  [[ "$falhas" =~ ^[0-9]{1,4}$ ]] || falhas=0
  if [[ -n "$parado" ]] || ((falhas >= TETO_RELOGIN)) \
    || ((agora - ultima < ${CRM_BRADESCO_RELOGIN_INTERVALO:-1800})); then
    so_conferir=(--so-conferir)
  fi
fi
# depois de um precisa_login: grava a marca se o relogin foi tentado agora; ecoa 1 quando é a queda nova
marcar_queda() { # $1 = motivo do login
  local m=$1 novo=0 humano=""
  [[ -e "$marca_sessao" ]] || novo=1
  if ((${#so_conferir[@]} == 0)); then
    case $m in token | captcha | senha) humano=$m ;; esac
    falhas=$((10#${falhas:-0} + 1))
    [[ -n "$humano" ]] && falhas=0
    printf '%s\n%s\n%s\n' "$(date +%s)" "$humano" "$falhas" > "$marca_sessao"
    if [[ -z "$humano" ]] && ((falhas == TETO_RELOGIN)); then
      avisar "Bradesco: relogin parou" \
        "relogin automático parou depois de $TETO_RELOGIN tentativas; faça login no Chrome do Bradesco"
    fi
  fi
  return $((1 - novo))
}

achar_tenant() {
  tenant=${CRM_TENANT:-$("$PGBIN/psql" -X -d "$BANCO" -qAt -c "SELECT id FROM inquilinos")}
  [[ "$tenant" =~ ^[0-9a-f-]{36}$ ]] || falha "defina CRM_TENANT em ~/.config/crm/bradesco.env (há mais de um inquilino)"
}

if [[ "$modo" == consulta ]]; then
  achar_tenant
  rm -rf "$ESTADO"/consulta.* # sobra de execução morta sem chance de limpar (já temos a trava)
  paginas=$(mktemp -d "$ESTADO/consulta.XXXXXX") # 0700; as páginas têm dado pessoal
  trap 'rm -rf "$paginas"' EXIT
  trap 'exit 143' TERM INT
  # stderr descartado: o texto do Playwright pode trazer a tela; o erro vem como código no JSON
  saida=$(coletor --fontes consulta --destino "$paginas" --so-conferir 2> /dev/null)
  # o jq entrega o prefixo antes de rejeitar o resto: confere tudo antes de gravar qualquer mês
  jq -es 'def casa($re): type == "string" and (contains("\n") | not) and test($re);
    def dia: casa("^[0-9]{4}-[0-9]{2}-[0-9]{2}$");
    length == 1 and (.[0] | type == "object" and (.meses | type == "array"
      and all(.[]; type == "object" and (.mes | casa("^[0-9]{4}-[0-9]{2}$"))
        and (.paginas | type == "array" and length > 0
          and all(.[]; type == "object" and (.caminho | casa("^/")) and (.de | dia) and (.ate | dia)))))
      and ([.meses[].mes] | length == (unique | length)))' <<< "$saida" > /dev/null 2>&1 \
    || saida='{"situacao":"erro","erro":"formato_invalido","meses":[]}'
  situacao=$(jq -r 'if type == "object" then .situacao // "erro" else "erro" end' \
    <<< "$saida" 2> /dev/null) || situacao=erro
  recusados=0
  lidos=0
  while IFS= read -r mes; do
    mapfile -t p < <(jq -r --arg m "$mes" \
      '.meses[] | select(.mes == $m) | .paginas[] | .caminho, .de, .ate' <<< "$saida")
    argumentos=("${p[0]}" --de "${p[1]}" --ate "${p[2]}")
    for ((i = 3; i < ${#p[@]}; i += 3)); do argumentos+=(--mais "${p[@]:i:3}"); done
    lidos=$((lidos + 1))
    if linha=$(cli bradesco-consulta-gravar "${argumentos[@]}" --tenant "$tenant" \
      "${fora[@]}" "${ensaio[@]}" < /dev/null); then
      info "$mes: $linha"
    else
      info "$mes: ${linha:-sem resposta do gravador}"
      # o mês da ponta já gravado recusa toda vez: é o esperado, não é falha
      [[ "$(jq -r '.motivo // ""' <<< "$linha" 2> /dev/null)" == parcial_nao_substitui ]] \
        || recusados=$((recusados + 1))
    fi
  done < <(jq -r '.meses[]?.mes' <<< "$saida" 2> /dev/null)
  parou=""
  case $situacao in
    ok) ((lidos)) || parou=sem_meses ;;
    precisa_login) parou="precisa_login ($(motivo_login "$saida"))" ;;
    manutencao) parou=manutencao ;;
    *)
      parou=$(jq -r '.erro // ""' <<< "$saida" 2> /dev/null) || parou=""
      case $parou in
        dialogo | resposta | rede | chrome | zoom | timeout | seletor | interrompido | formato_invalido) ;;
        *) parou=coletor ;;
      esac
      ;;
  esac
  info "Consulta Expressa: $lidos mês(es) lido(s), $recusados recusado(s)${parou:+, parou: $parou}"
  if [[ -z "$parou" ]] && ((!recusados)); then exit 0; fi
  ((${#ensaio[@]})) || avisar "Bradesco: Consulta Expressa incompleta" \
    "${parou:-$recusados mês(es) recusado(s)}; veja o journal do crm-bradesco-consulta"
  exit 1
fi

marca_login=$ESTADO/precisa_login
# manutenção do portal: não conta tentativa de login e o próximo precisa_login é queda nova
limpar_marcas() { rm -f "$marca_login" "$marca_login.desde" "$marca_login.issue" "$marca_sessao"; }

if [[ "$modo" == manter ]]; then
  saida=$(coletor --manter "${so_conferir[@]}")
  situacao=$(jq -r 'if type == "object" then .situacao // "erro" else "erro" end' \
    <<< "$saida" 2> /dev/null) || situacao=erro
  case $situacao in
    ok) rm -f "$marca_sessao" ;;
    manutencao)
      limpar_marcas
      motivo=manutencao # o CRM sabe que o portal voltou quando o batimento deixa de ser este
      ate=$(jq -r '.ate // ""' <<< "$saida")
      [[ "$ate" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || ate=""
      achar_tenant
      cli coleta-manutencao --tenant "$tenant" ${ate:+--ate "$ate"} \
        || info "registro da manutenção do Bradesco indisponível"
      ;;
    precisa_login)
      motivo=login
      m=$(motivo_login "$saida")
      novo=0
      marcar_queda "$m" && novo=1
      if ((novo)); then # um aviso por queda, não a cada 10 min
        avisar "Bradesco: entre no portal" \
          "A sessão caiu e o relogin não passou ($m); faça login no Chrome do Bradesco"
      fi
      ;;
    *)
      erro_coletor=$(jq -r '.erro // "falha no keep-alive"' <<< "$saida" 2> /dev/null) \
        || erro_coletor="saída do keep-alive com formato inválido"
      motivo=$(codigo_coletor "$erro_coletor")
      info "keep-alive: $motivo" >&2
      situacao=erro
      ;;
  esac
  info "sessão do Bradesco: $situacao"
  exit 0
fi
achar_tenant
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

inicio_rodada=$(date +%s)
set +e
coleta=$(cli coleta-iniciar --tenant "$tenant" "${argumentos[@]}")
codigo=$?
set -e
case $codigo in
  0) rodou=1 ;;
  3) info "coleta já rodando"; exit 0 ;;
  4) exit 0 ;; # nenhum pedido pendente
  *) rodou=1; motivo=iniciar; abrir_issue iniciar "código $codigo" || true; falha "coleta-iniciar falhou ($codigo)" ;;
esac

finalizada=0
resumo=""
pagina="" # HTML da aba que falhou (dados pessoais): o trap apaga mesmo se coleta-finalizar falhar
# qualquer falha depois de coleta-iniciar ainda registra a coleta como erro (não fica "rodando")
encerrar() {
  local alvo=$resumo fallback=""
  if ((! finalizada)); then
    motivo=wrapper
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
      cli coleta-finalizar --tenant "$tenant" --id "$coleta" --situacao erro --codigo wrapper \
        --resumo "$alvo" || true
    else
      cli coleta-finalizar --tenant "$tenant" --id "$coleta" --situacao erro --codigo wrapper \
        --resumo <(printf '{}\n') || true
    fi
  fi
  if [[ -n "$resumo" ]]; then rm -f "$resumo" "$resumo.novo"; fi
  if [[ -n "$fallback" ]]; then rm -f "$fallback"; fi
  if [[ -n "$pagina" ]]; then rm -f "$pagina"; fi
}
# shellcheck disable=SC2154 # rc é atribuído dentro do próprio trap
trap 'rc=$?; encerrar; batimento_bradesco "$rc"' EXIT

resumo=$(mktemp)
echo '{}' > "$resumo"

find "$DL" -maxdepth 1 -type f -mtime +30 -delete 2> /dev/null || true
saida=$(coletor "${so_conferir[@]}")
if [[ -z "$saida" ]]; then
  saida='{"situacao": "erro", "arquivos": [], "erro": "coletor sem saída"}'
elif ! jq -se '
  length == 1 and (.[0] |
    type == "object"
    and (.situacao | IN("ok", "precisa_login", "manutencao", "erro"))
    and (.ate == null or (.ate | type == "string" and test("^[0-9]{4}-[0-9]{2}-[0-9]{2}$")))
    and (.erro == null or (.erro | type == "string"))
    and (.mapa == null or (.mapa | IN("sem_dados", "erro")))
    and (.pa == null or (.pa | IN("sem_dados", "erro")))
    and (.tentativas == null
      or (.tentativas | type == "object" and all(.[]; type == "number")
        and all(keys[]; test("^[a-z_]{1,20}$"))))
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
# tentativas por fonte (spec 022); o resumo da coleta no banco só aceita contagens de importação
tentativas=$(jq -r '.tentativas // {} | to_entries | map("\(.key)=\(.value)") | join(" ")' <<< "$saida")
info "tentativas do coletor: ${tentativas:-nenhuma}"
if [[ "$situacao" == manutencao ]]; then
  limpar_marcas
  rodou=0 # nada foi coletado: não vira rodada com erro no histórico
  jq --argjson ate "$(jq '.ate' <<< "$saida")" \
    'if $ate then .manutencao_ate = $ate else . end' "$resumo" > "$resumo.novo" && mv "$resumo.novo" "$resumo"
elif [[ "$situacao" == ok ]]; then
  limpar_marcas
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
      6)
        resultado=previa; motivo=importar
        if jq -e '.filtros_bi_alterados == true' > /dev/null 2>&1 <<< "$linha"; then
          avisar "Bradesco: filtros do Power BI mudaram" "Revise a prévia em Produção → Importar no CRM"
        else
          avisar "Bradesco: revisar importação" "$fonte $referencia ficou como prévia no CRM"
        fi
        ;;
      *) resultado=erro; motivo=importar; abrir_issue importar "$fonte $referencia, código $codigo" || true ;;
    esac
    # resumo só com contagens (schema ResumoColeta): {fonte: [{fonte, referencia, situacao, ...}]}
    jq --arg f "$fonte" --arg r "$referencia" --arg s "$resultado" --arg l "${linha:-}" \
      '.[$f] += [(($l | fromjson?) // {} | {corretoras, linhas, parcelas, pendencias, filtros_bi_alterados}
        | with_entries(select(.value != null))) + {fonte: $f, referencia: $r, situacao: $s}]' \
      "$resumo" > "$resumo.novo" && mv "$resumo.novo" "$resumo"
  done < <(jq -r '.arquivos[] | [.fonte, .caminho, .referencia] | @tsv' <<< "$saida")
  # Registra o estado de cada fonte para distinguir falha e ausência de novidades.
  aviso_mapa=$(jq -r '.mapa // ""' <<< "$saida")
  if [[ -n "$aviso_mapa" ]]; then
    jq --arg m "$aviso_mapa" '.mapa = $m' "$resumo" > "$resumo.novo" && mv "$resumo.novo" "$resumo"
  fi
  if [[ "$aviso_mapa" == sem_dados && "$(jq '.arquivos | length' <<< "$saida")" == 0 ]]; then
    # só o Mapa foi pedido e veio vazio: não é sucesso silencioso, nada foi importado nem o Metas mudou
    avisar "Bradesco: Mapa sem dados" "Nada foi importado nesta coleta; o acumulado do Metas ficou como estava"
  fi
  aviso_pa=$(jq -r '.pa // ""' <<< "$saida")
  if [[ -n "$aviso_pa" ]]; then
    jq --arg m "$aviso_pa" '.pa = $m' "$resumo" > "$resumo.novo" && mv "$resumo.novo" "$resumo"
  fi
  if [[ "$aviso_mapa" == erro || "$aviso_pa" == erro ]]; then
    erro_coletor=$(jq -r '.erro // "falha no coletor"' <<< "$saida")
    codigo_fonte=$(codigo_coletor "$erro_coletor")
    info "coletor: falha em $(jq -r '.passo' <<< "$saida") ($codigo_fonte)" >&2
    [[ "$motivo" != ok ]] || motivo=$codigo_fonte
    abrir_issue "$codigo_fonte" || true
  fi
  final=$(jq -r '
    [ .[] | arrays | .[].situacao ] as $resultados |
    if .mapa == "erro" or .pa == "erro" or any($resultados[]; IN("erro", "previa")) then
      if .pa == "sem_dados" or any($resultados[]; IN("publicada", "sem_novidade"))
      then "parcial" else "erro" end
    else "concluida" end' "$resumo")
elif [[ "$situacao" == precisa_login ]]; then
  motivo=login
  login_detalhe=$(motivo_login "$saida")
  marcar_queda "$login_detalhe" || true
  touch "$marca_login"
  # login que não se resolve em 3 h (várias tentativas de 15 min) vira issue, uma vez por queda
  [[ -e "$marca_login.desde" ]] || touch "$marca_login.desde"
  if [[ -n "$(find "$marca_login.desde" -mmin +180)" && ! -e "$marca_login.issue" ]] \
    && abrir_issue login; then
    touch "$marca_login.issue"
  fi
  avisar "Bradesco: entre no portal" \
    "O relogin não passou ($(motivo_login "$saida")); faça login no Chrome do Bradesco; a coleta tenta de novo em 15 min"
else
  rm -f "$marca_login" "$marca_login.desde" "$marca_login.issue" # erro não é login: volta para a agenda normal
  erro_coletor=$(jq -r 'if (.erro // "") == "" then "falha no coletor" else .erro end' <<< "$saida")
  motivo=$(codigo_coletor "$erro_coletor")
  info "coletor: $motivo" >&2
  abrir_issue "$motivo" || true
  avisar "Bradesco: coleta falhou" "Veja Produção → Importar no CRM"
fi
codigo_args=()
[[ "$motivo" == ok ]] || codigo_args=(--codigo "$motivo")
# coluna tentativas (spec 022): a fonte que mais precisou de tentativas
max_tentativas=$(jq -r '[.tentativas // {} | .[]] | max // ""' <<< "$saida" 2> /dev/null) || max_tentativas=""
[[ "$max_tentativas" =~ ^[0-9]{1,2}$ ]] && codigo_args+=(--tentativas "$max_tentativas")
# spec 022: a aba que falhou vai saneada para o diagnóstico por IA; o HTML bruto é apagado depois
if [[ "$final" == erro || "$final" == parcial ]]; then
  pagina=$(jq -r '.pagina // ""' <<< "$saida" 2> /dev/null) || pagina=""
  passo=$(jq -r '.passo // ""' <<< "$saida" 2> /dev/null) || passo=""
  # só o arquivo que o coletor gravou: caminho resolvido (sem ..) dentro de $FALHAS/bradesco-*/
  [[ -n "$pagina" ]] && pagina=$(realpath -m -- "$pagina")
  [[ "${pagina#"$FALHAS"/}" =~ ^bradesco-[^/]+/pagina-[^/]+\.html$ ]] || pagina=""
  if [[ -f "$pagina" && "$passo" =~ ^[a-z0-9_]{1,40}$ ]]; then
    codigo_args+=(--passo "$passo" --pagina "$pagina")
  fi
fi
cli coleta-finalizar --tenant "$tenant" --id "$coleta" --situacao "$final" --resumo "$resumo" "${codigo_args[@]}"
finalizada=1
info "coleta $coleta: $final"
