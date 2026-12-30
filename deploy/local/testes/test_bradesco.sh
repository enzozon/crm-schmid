#!/usr/bin/env bash
# Testes de shell para deploy/local/bradesco.sh com coletor e CLI falsos.
set -euo pipefail

DIR_TESTE=$(cd "$(dirname "$0")" && pwd)
DIR_LOCAL=$(cd "$DIR_TESTE/.." && pwd)
TENANT=00000000-0000-0000-0000-000000000001
COLETA_ID=00000000-0000-0000-0000-000000000002

TMP_BASE=$(mktemp -d)
trap 'rm -rf "$TMP_BASE"' EXIT

falhar() {
  echo "FALHA: $*" >&2
  exit 1
}

# Prepara um ambiente isolado com CLI, mise, gh e notificar falsos.
preparar_cenario() {
  local nome=$1 saida_coletor=$2 quebrar_mktemp=${3:-0}
  local cenario=$TMP_BASE/$nome
  mkdir -p "$cenario/app" "$cenario/bin" "$cenario/dl" "$cenario/home" \
    "$cenario/raiz/current/backend/.venv/bin"

  cp "$DIR_LOCAL/bradesco.sh" "$cenario/app/bradesco.sh"
  chmod +x "$cenario/app/bradesco.sh"
  cat > "$cenario/app/comum.sh" <<EOF
# shellcheck source=/dev/null
. "$DIR_LOCAL/comum.sh"
postgres_no_ar() { return 0; }
EOF

  cat > "$cenario/migracao.env" <<'EOF'
MIGRATION_DATABASE_URL=postgresql://localhost/crm_teste
EOF
  printf 'ANTHROPIC_API_KEY=chave-falsa\r\nTELEGRAM_CHAT_ID=1;OUTRA_DO_ROBO=$(echo INJETOU >&2)\nOUTRA_DO_ROBO=nao-deve-vazar\n' > "$cenario/robo.env"

  printf '%s' "$saida_coletor" > "$cenario/saida_coletor.txt"

  cat > "$cenario/bin/mise-falso" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >> "$CENARIO/mise.log"
cat "$CENARIO/saida_coletor.txt"
printf '\n'
EOF
  chmod +x "$cenario/bin/mise-falso"

  cat > "$cenario/bin/gh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >> "$CENARIO/gh.log"
exit 0
EOF
  chmod +x "$cenario/bin/gh"

  cat > "$cenario/bin/notificar" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s: %s\n' "$1" "$2" >> "$CENARIO/notificar.log"
EOF
  chmod +x "$cenario/bin/notificar"

  if ((quebrar_mktemp)); then
    cat > "$cenario/bin/mktemp" <<'EOF'
#!/usr/bin/env bash
echo "mktemp: falha simulada" >&2
exit 1
EOF
    chmod +x "$cenario/bin/mktemp"
  fi

  cat > "$cenario/raiz/current/backend/.venv/bin/python" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
# Espera: -m app.cli <comando> ...
shift 2
cmd=$1
shift
printf '%s %s\n' "$cmd" "$*" >> "$CENARIO/cli.log"
printf '%s ia=%s outra=%s chat=%s\n' "$cmd" "${ANTHROPIC_API_KEY:-}" "${OUTRA_DO_ROBO:-}" "${TELEGRAM_CHAT_ID:-}" >> "$CENARIO/env.log"
case "$cmd" in
  coleta-manutencao)
    ;;
  coleta-iniciar)
    printf '%s\n' "$COLETA_ID_TESTE"
    ;;
  robo-bater | robo-rodada)
    ;;
  catalogo)
    printf "Título de teste\nFalha fictícia\nConfira o serviço\n"
    ;;
  importar-producao)
    printf '{"corretoras": 2, "linhas": 4, "parcelas": 0, "pendencias": 0}\n'
    ;;
  coleta-finalizar)
    [[ ! -e "$CENARIO/finalizar_falha" ]] || { echo "falha simulada" >&2; exit 1; }
    resumo_arq=""
    situacao=""
    while (($#)); do
      case "$1" in
        --resumo) resumo_arq=$2; shift 2 ;;
        --situacao) situacao=$2; shift 2 ;;
        --passo | --pagina) printf '%s %s\n' "$1" "$2" >> "$CENARIO/ia.log"; shift 2 ;;
        --tentativas) printf '%s\n' "$2" >> "$CENARIO/tentativas.log"; shift 2 ;;
        *) shift ;;
      esac
    done
    [[ -n "$resumo_arq" && -r "$resumo_arq" ]] || { echo "resumo ausente" >&2; exit 2; }
    jq -e 'type == "object"' "$resumo_arq" > /dev/null || { echo "resumo invalido" >&2; exit 2; }
    cp "$resumo_arq" "$CENARIO/resumo_final.json"
    printf '%s\n' "$situacao" >> "$CENARIO/situacoes_finais.log"
    ;;
  *)
    echo "comando inesperado: $cmd" >&2
    exit 2
    ;;
esac
EOF
  chmod +x "$cenario/raiz/current/backend/.venv/bin/python"
}

executar_cenario() {
  local nome=$1 modo=${2:-agenda}
  local cenario=$TMP_BASE/$nome
  set +e
  env -i \
    PATH="$cenario/bin:/usr/local/bin:/usr/bin:/bin" \
    HOME="$cenario/home" \
    CENARIO="$cenario" \
    COLETA_ID_TESTE="$COLETA_ID" \
    CRM_RAIZ="$cenario/raiz" \
    CRM_BANCO="crm_teste" \
    CRM_ENV_MIGRACAO="$cenario/migracao.env" \
    CRM_ENV_ROBO="$cenario/robo.env" \
    CRM_TENANT="$TENANT" \
    CRM_BRADESCO_DL="$cenario/dl" \
    CRM_ROBO_FALHAS="$cenario/falhas" \
    MISE="$cenario/bin/mise-falso" \
    CRM_BRADESCO_TRAVA_ESPERA="${ESPERA_TRAVA:-900}" \
    bash "$cenario/app/bradesco.sh" "$modo" \
    > "$cenario/stdout.log" 2> "$cenario/stderr.log"
  rc=$?
  set -e
}

assert_sem_dado_pessoal() {
  local cenario=$1
  local arq
  for arq in "$cenario/stdout.log" "$cenario/stderr.log" "$cenario/gh.log" "$cenario/notificar.log"; do
    [[ -e "$arq" ]] || continue
    if grep -Eq '111\.222\.333-44|fulano@teste\.invalid' "$arq"; then
      falhar "dado pessoal vazou em $arq: $(cat "$arq")"
    fi
  done
}

assert_finalizou_com() {
  local cenario=$1 esperada=$2
  [[ -s "$cenario/situacoes_finais.log" ]] || falhar "coleta-finalizar não foi chamado em $cenario"
  local qtd ultima
  qtd=$(wc -l < "$cenario/situacoes_finais.log")
  ultima=$(tail -n 1 "$cenario/situacoes_finais.log")
  [[ "$qtd" -eq 1 ]] || falhar "esperava 1 coleta-finalizar em $cenario, obteve $qtd"
  [[ "$ultima" == "$esperada" ]] || falhar "esperava situacao=$esperada em $cenario, obteve $ultima"
  jq -e 'type == "object"' "$cenario/resumo_final.json" > /dev/null \
    || falhar "resumo final inválido em $cenario"
}

# 1. Saídas inválidas (vazia, não JSON, múltiplos JSONs, não-objeto, ok sem arquivos válidos, situação inválida)
casos_invalidos=(
  'invalido_vazio|'
  'invalido_nao_json|lixo com CPF 111.222.333-44 e fulano@teste.invalid'
  'invalido_multiplo|123 {"situacao": "ok", "arquivos": []}'
  'invalido_array|["111.222.333-44", "fulano@teste.invalid"]'
  'invalido_ok_arquivos|{"situacao": "ok", "arquivos": "cpf 111.222.333-44 fulano@teste.invalid"}'
  'invalido_ok_item|{"situacao": "ok", "arquivos": [{"fonte": "bi_xlsx", "caminho": "111.222.333-44"}]}'
  'invalido_situacao|{"situacao": "desconhecida", "arquivos": [], "erro": "fulano@teste.invalid"}'
)
for item in "${casos_invalidos[@]}"; do
  nome=${item%%|*}
  payload=${item#*|}
  preparar_cenario "$nome" "$payload" 0
  executar_cenario "$nome"
  [[ "$rc" -eq 0 ]] || falhar "$nome: esperava rc=0, obteve $rc (stderr: $(cat "$TMP_BASE/$nome/stderr.log"))"
  assert_finalizou_com "$TMP_BASE/$nome" erro
  assert_sem_dado_pessoal "$TMP_BASE/$nome"
done

# 2. Falha de mktemp: trap encerrar deve finalizar a coleta como erro
preparar_cenario "falha_mktemp" '{"situacao": "ok", "arquivos": [], "erro": null}' 1
executar_cenario "falha_mktemp"
[[ "$rc" -ne 0 ]] || falhar "falha_mktemp: esperava saída diferente de 0"
assert_finalizou_com "$TMP_BASE/falha_mktemp" erro
if compgen -G "$TMP_BASE/falha_mktemp/raiz/bradesco/resumo-erro.*.json" > /dev/null; then
  falhar "falha_mktemp: sobrou arquivo temporário de fallback em \$ESTADO"
fi

# 3. Erro estruturado com dado pessoal: mascara antes de logar e abrir issue
preparar_cenario "erro_mascarado" \
  '{"situacao": "erro", "arquivos": [], "erro": "portal falhou para fulano@teste.invalid CPF 111.222.333-44"}' 0
executar_cenario "erro_mascarado"
[[ "$rc" -eq 0 ]] || falhar "erro_mascarado: esperava rc=0, obteve $rc"
assert_finalizou_com "$TMP_BASE/erro_mascarado" erro
assert_sem_dado_pessoal "$TMP_BASE/erro_mascarado"

# 3b. Erro com a aba guardada: passo e página vão ao diagnóstico por IA e o HTML é apagado
pagina_ia="$TMP_BASE/erro_pagina/falhas/bradesco-2026-12-10/pagina-101010.html"
preparar_cenario "erro_pagina" \
  "{\"situacao\": \"erro\", \"arquivos\": [], \"erro\": \"tabela do Mapa não encontrada\", \"passo\": \"mapa\", \"pagina\": \"$pagina_ia\"}" 0
mkdir -p "$(dirname "$pagina_ia")" && printf '<html></html>' > "$pagina_ia"
executar_cenario "erro_pagina"
[[ "$rc" -eq 0 ]] || falhar "erro_pagina: esperava rc=0, obteve $rc"
assert_finalizou_com "$TMP_BASE/erro_pagina" erro
[[ "$(cat "$TMP_BASE/erro_pagina/ia.log")" == "--passo mapa"$'\n'"--pagina $pagina_ia" ]] \
  || falhar "erro_pagina: passo/página não chegaram ao coleta-finalizar"
[[ ! -e "$pagina_ia" ]] || falhar "erro_pagina: o HTML bruto não foi apagado"
[[ ! -e "$TMP_BASE/erro_mascarado/ia.log" ]] || falhar "erro sem página não pede diagnóstico"

# 3c. coleta-finalizar falhou: o HTML bruto (dados pessoais) é apagado mesmo assim
pagina_ia="$TMP_BASE/erro_finalizar/falhas/bradesco-2026-12-10/pagina-101010.html"
preparar_cenario "erro_finalizar" \
  "{\"situacao\": \"erro\", \"arquivos\": [], \"erro\": \"tabela do Mapa não encontrada\", \"passo\": \"mapa\", \"pagina\": \"$pagina_ia\"}" 0
mkdir -p "$(dirname "$pagina_ia")" && printf '<html></html>' > "$pagina_ia"
touch "$TMP_BASE/erro_finalizar/finalizar_falha"
executar_cenario "erro_finalizar"
[[ "$rc" -ne 0 ]] || falhar "erro_finalizar: a falha do coleta-finalizar devia propagar"
[[ ! -e "$pagina_ia" ]] || falhar "erro_finalizar: o HTML bruto ficou em disco"

# 3d. caminho com .. que sai da pasta de falhas: não vai ao diagnóstico nem é apagado
fora="$TMP_BASE/erro_fora/outra/bradesco-x/pagina-1.html"
preparar_cenario "erro_fora" \
  "{\"situacao\": \"erro\", \"arquivos\": [], \"erro\": \"tabela do Mapa não encontrada\", \"passo\": \"mapa\", \"pagina\": \"$TMP_BASE/erro_fora/falhas/bradesco-a/../../outra/bradesco-x/pagina-1.html\"}" 0
mkdir -p "$TMP_BASE/erro_fora/falhas/bradesco-a" "$(dirname "$fora")" && printf '<html></html>' > "$fora"
executar_cenario "erro_fora"
[[ "$rc" -eq 0 ]] || falhar "erro_fora: esperava rc=0, obteve $rc"
assert_finalizou_com "$TMP_BASE/erro_fora" erro
[[ ! -e "$TMP_BASE/erro_fora/ia.log" ]] || falhar "erro_fora: caminho fora da pasta foi ao diagnóstico"
[[ -e "$fora" ]] || falhar "erro_fora: arquivo fora da pasta de falhas foi apagado"

# 3e. Mapa sem dados: importa o resto, conclui com aviso, sem issue
preparar_cenario "mapa_sem_dados" \
  '{"situacao": "ok", "mapa": "sem_dados", "arquivos": [{"fonte": "premio_aceito_xls", "caminho": "/tmp/falso.xls", "referencia": "2026-12-01"}], "erro": null}' 0
executar_cenario "mapa_sem_dados"
[[ "$rc" -eq 0 ]] || falhar "mapa_sem_dados: esperava rc=0, obteve $rc"
assert_finalizou_com "$TMP_BASE/mapa_sem_dados" concluida
jq -e '.mapa == "sem_dados" and .premio_aceito_xls[0].situacao == "publicada"' \
  "$TMP_BASE/mapa_sem_dados/resumo_final.json" > /dev/null || falhar "mapa_sem_dados: resumo inesperado"
! grep -q "^catalogo" "$TMP_BASE/mapa_sem_dados/cli.log" || falhar "mapa_sem_dados não abre issue"

# 3f. Mapa com erro de seletor: importa o prêmio, registra parcial e diagnostica
pagina_ia="$TMP_BASE/mapa_erro/falhas/bradesco-2026-12-10/pagina-101010.html"
preparar_cenario "mapa_erro" \
  "{\"situacao\": \"ok\", \"mapa\": \"erro\", \"arquivos\": [{\"fonte\": \"premio_aceito_xls\", \"caminho\": \"/tmp/falso.xls\", \"referencia\": \"2026-12-01\"}], \"erro\": \"tabela do Mapa não encontrada\", \"passo\": \"mapa\", \"pagina\": \"$pagina_ia\"}" 0
mkdir -p "$(dirname "$pagina_ia")" && printf '<html></html>' > "$pagina_ia"
executar_cenario "mapa_erro"
[[ "$rc" -eq 0 ]] || falhar "mapa_erro: esperava rc=0, obteve $rc"
assert_finalizou_com "$TMP_BASE/mapa_erro" parcial
jq -e '.mapa == "erro" and .premio_aceito_xls[0].situacao == "publicada"' \
  "$TMP_BASE/mapa_erro/resumo_final.json" > /dev/null || falhar "mapa_erro: resumo inesperado"
grep -q -- "--codigo seletor" "$TMP_BASE/mapa_erro/cli.log" || falhar "mapa_erro: sem código"
grep -q -- "--passo mapa" "$TMP_BASE/mapa_erro/ia.log" || falhar "mapa_erro: sem diagnóstico"
grep -q "^catalogo seletor" "$TMP_BASE/mapa_erro/cli.log" || falhar "mapa_erro: não tentou abrir a issue"
[[ ! -e "$pagina_ia" ]] || falhar "mapa_erro: o HTML bruto não foi apagado"
grep -qE "^robo-rodada bradesco parcial .*--motivo seletor" "$TMP_BASE/mapa_erro/cli.log" \
  || falhar "mapa_erro: rodada parcial não registrada: $(cat "$TMP_BASE/mapa_erro/cli.log")"

# Prêmio com erro preserva o Mapa.
preparar_cenario "pa_erro" \
  '{"situacao":"ok","pa":"erro","arquivos":[{"fonte":"bi_xlsx","caminho":"/tmp/falso.xlsx","referencia":"2026-12-07"}],"erro":"timeout","passo":"pa"}'
executar_cenario "pa_erro"
assert_finalizou_com "$TMP_BASE/pa_erro" parcial
jq -e '.bi_xlsx[0].situacao == "publicada" and .pa == "erro"' \
  "$TMP_BASE/pa_erro/resumo_final.json" > /dev/null || falhar "pa_erro: resumo inesperado"

mkdir -p "$TMP_BASE/pa_erro/home/.local/share/mise/shims"
mv "$TMP_BASE/pa_erro/bin/gh" "$TMP_BASE/pa_erro/home/.local/share/mise/shims/gh"
printf '#!/bin/sh\nexit 1\n' > "$TMP_BASE/pa_erro/home/.local/share/mise/shims/gh"
rm "$TMP_BASE/pa_erro/situacoes_finais.log"
executar_cenario "pa_erro"
grep -q "gh issue list falhou" "$TMP_BASE/pa_erro/stderr.log" || falhar "gh falhou sem log"
assert_finalizou_com "$TMP_BASE/pa_erro" parcial

# 4. Caminho feliz: situacao ok com arquivo válido
preparar_cenario "sucesso" \
  '{"situacao": "ok", "arquivos": [{"fonte": "bi_xlsx", "caminho": "/tmp/falso.xlsx", "referencia": "2026-12-07"}], "erro": null}' 0
executar_cenario "sucesso"
[[ "$rc" -eq 0 ]] || falhar "sucesso: esperava rc=0, obteve $rc (stderr: $(cat "$TMP_BASE/sucesso/stderr.log"))"
assert_finalizou_com "$TMP_BASE/sucesso" concluida
jq -e '.bi_xlsx[0].situacao == "publicada" and .bi_xlsx[0].corretoras == 2' \
  "$TMP_BASE/sucesso/resumo_final.json" > /dev/null \
  || falhar "sucesso: resumo inesperado: $(cat "$TMP_BASE/sucesso/resumo_final.json")"
# histórico (spec 031): rodada ok com o print final desta coleta, sem o de antes
mkdir -p "$TMP_BASE/sucesso2/falhas/bradesco-2026-12-10"
preparar_cenario "sucesso2" \
  '{"situacao": "ok", "arquivos": [{"fonte": "bi_xlsx", "caminho": "/tmp/falso.xlsx", "referencia": "2026-12-07"}], "erro": null}' 0
touch -d '-1 day' "$TMP_BASE/sucesso2/falhas/bradesco-2026-12-10/login-090000.png"
printf 'printf "png" > "$CENARIO/falhas/bradesco-2026-12-10/final-100000.png"\n' \
  >> "$TMP_BASE/sucesso2/bin/mise-falso"
executar_cenario "sucesso2"
grep -qE "^robo-rodada bradesco ok --tenant [0-9a-f-]{36} --iniciada [0-9]+ --resumo coleta concluida: 1 arquivo\(s\) baixado\(s\) --detalhe arquivos=1 --print .*/final-100000\.png$" \
  "$TMP_BASE/sucesso2/cli.log" || falhar "sucesso2: rodada inesperada: $(cat "$TMP_BASE/sucesso2/cli.log")"

# 5. Tentativas do coletor (spec 022) vão para o journal
preparar_cenario "tentativas" \
  '{"situacao": "ok", "arquivos": [], "erro": null, "tentativas": {"mapa": 2, "pa": 1}}' 0
executar_cenario "tentativas"
[[ "$rc" -eq 0 ]] || falhar "tentativas: esperava rc=0, obteve $rc"
assert_finalizou_com "$TMP_BASE/tentativas" concluida
cat "$TMP_BASE/tentativas/stdout.log" "$TMP_BASE/tentativas/stderr.log" | grep -q "mapa=2 pa=1" \
  || falhar "tentativas: número de tentativas não foi registrado"
[[ "$(cat "$TMP_BASE/tentativas/tentativas.log" 2> /dev/null)" == 2 ]] \
  || falhar "tentativas: coleta-finalizar sem --tentativas 2"

# 6. Trava ocupada por pouco tempo: a segunda coleta espera e conclui, sem erro
segurar_trava() { # cenario segundos
  mkdir -p "$1/raiz/bradesco"
  flock "$1/raiz/bradesco/trava" sleep "$2" &
  sleep 0.3
}
preparar_cenario "trava_espera" \
  '{"situacao": "ok", "arquivos": [{"fonte": "bi_xlsx", "caminho": "/tmp/falso.xlsx", "referencia": "2026-12-07"}], "erro": null}' 0
segurar_trava "$TMP_BASE/trava_espera" 2
ESPERA_TRAVA=20 executar_cenario "trava_espera"
wait
[[ "$rc" -eq 0 ]] || falhar "trava_espera: esperava rc=0, obteve $rc"
assert_finalizou_com "$TMP_BASE/trava_espera" concluida

# 7. Trava presa além do limite: sai como adiada, sem erro, sem coleta nem batimento
preparar_cenario "trava_adiada" '{"situacao": "ok", "arquivos": [], "erro": null}' 0
segurar_trava "$TMP_BASE/trava_adiada" 4
ESPERA_TRAVA=1 executar_cenario "trava_adiada" pedidos
wait
[[ "$rc" -eq 0 ]] || falhar "trava_adiada: esperava rc=0, obteve $rc"
[[ ! -e "$TMP_BASE/trava_adiada/cli.log" ]] || falhar "trava_adiada: chamou a CLI: $(cat "$TMP_BASE/trava_adiada/cli.log")"
cat "$TMP_BASE/trava_adiada/stdout.log" "$TMP_BASE/trava_adiada/stderr.log" | grep -q "adiada" \
  || falhar "trava_adiada: não registrou 'adiada'"

# 8. Keep-alive com sessão viva: só batimento ok, nada de coleta
preparar_cenario "manter_ok" '{"situacao": "ok", "arquivos": [], "erro": null, "tentativas": {}}' 0
executar_cenario "manter_ok" manter
[[ "$rc" -eq 0 ]] || falhar "manter_ok: esperava rc=0, obteve $rc (stderr: $(cat "$TMP_BASE/manter_ok/stderr.log"))"
grep -q -- "--manter" "$TMP_BASE/manter_ok/mise.log" || falhar "manter_ok: coletor sem --manter"
! grep -q INJETOU "$TMP_BASE/manter_ok/stderr.log" || falhar "manter_ok: env do robô executou comando"
grep -qxF 'robo-bater ia=chave-falsa outra= chat=1;OUTRA_DO_ROBO=$(echo INJETOU >&2)' "$TMP_BASE/manter_ok/env.log" \
  || falhar "manter_ok: cli sem a chave da IA ou com variável extra: $(cat "$TMP_BASE/manter_ok/env.log")"
grep -qx "robo-bater bradesco ok --etapa sessao" "$TMP_BASE/manter_ok/cli.log" \
  || falhar "manter_ok: batimento inesperado: $(cat "$TMP_BASE/manter_ok/cli.log")"
! grep -q "coleta-" "$TMP_BASE/manter_ok/cli.log" || falhar "manter_ok: abriu coleta"
! grep -q "robo-rodada" "$TMP_BASE/manter_ok/cli.log" || falhar "manter_ok: keep-alive virou rodada"

# 9. Keep-alive com relogin barrado por token: batimento login e um único aviso por queda
preparar_cenario "manter_login" \
  '{"situacao": "precisa_login", "motivo": "token", "arquivos": [], "erro": null}' 0
executar_cenario "manter_login" manter
executar_cenario "manter_login" manter
[[ "$rc" -eq 0 ]] || falhar "manter_login: esperava rc=0, obteve $rc"
[[ "$(grep -cx "robo-bater bradesco login --etapa sessao" "$TMP_BASE/manter_login/cli.log")" -eq 2 ]] \
  || falhar "manter_login: batimentos inesperados: $(cat "$TMP_BASE/manter_login/cli.log")"
[[ "$(wc -l < "$TMP_BASE/manter_login/notificar.log")" -eq 1 ]] \
  || falhar "manter_login: esperava 1 aviso, obteve: $(cat "$TMP_BASE/manter_login/notificar.log")"
grep -q "(token)" "$TMP_BASE/manter_login/notificar.log" || falhar "manter_login: aviso sem o motivo"

# 9b. Queda sem motivo humano: relogina no máximo 1 vez a cada 30 min; aviso uma vez só
preparar_cenario "manter_30min" \
  '{"situacao": "precisa_login", "motivo": "desconhecido", "arquivos": [], "erro": null}' 0
executar_cenario "manter_30min" manter
executar_cenario "manter_30min" manter # dentro dos 30 min: só confere
marca30="$TMP_BASE/manter_30min/raiz/bradesco/sessao_caiu"
printf '%s\n\n' "$(($(date +%s) - 1900))" > "$marca30" # última tentativa há 31 min
executar_cenario "manter_30min" manter
[[ "$(grep -c -- '--so-conferir' "$TMP_BASE/manter_30min/mise.log")" -eq 1 ]] \
  || falhar "manter_30min: esperava 1 só conferência: $(cat "$TMP_BASE/manter_30min/mise.log")"
[[ "$(wc -l < "$TMP_BASE/manter_30min/mise.log")" -eq 3 ]] || falhar "manter_30min: esperava 3 execuções"
sed -n 2p "$TMP_BASE/manter_30min/mise.log" | grep -q -- '--so-conferir' || falhar "manter_30min: 2ª não só conferiu"
[[ "$(wc -l < "$TMP_BASE/manter_30min/notificar.log")" -eq 1 ]] || falhar "manter_30min: esperava 1 aviso"

# 9c. Captcha/token: não tenta de novo, nem passados os 30 min
preparar_cenario "manter_captcha" \
  '{"situacao": "precisa_login", "motivo": "captcha", "arquivos": [], "erro": null}' 0
executar_cenario "manter_captcha" manter
printf '%s\ncaptcha\n' "$(($(date +%s) - 7200))" > "$TMP_BASE/manter_captcha/raiz/bradesco/sessao_caiu"
executar_cenario "manter_captcha" manter
sed -n 2p "$TMP_BASE/manter_captcha/mise.log" | grep -q -- '--so-conferir' || falhar "manter_captcha: tentou de novo"
[[ "$(wc -l < "$TMP_BASE/manter_captcha/notificar.log")" -eq 1 ]] || falhar "manter_captcha: esperava 1 aviso"

# 9d. Teto: 3 falhas seguidas param o relogin, com um aviso; ok apaga a marca
preparar_cenario "manter_teto" \
  '{"situacao": "precisa_login", "motivo": "desconhecido", "arquivos": [], "erro": null}' 0
marcat="$TMP_BASE/manter_teto/raiz/bradesco/sessao_caiu"
for _ in 1 2 3 4; do
  executar_cenario "manter_teto" manter
  [[ ! -e "$marcat" ]] || printf '%s\n\n%s\n' "$(($(date +%s) - 7200))" "$(sed -n 3p "$marcat")" > "$marcat"
done
[[ "$(grep -c -- '--so-conferir' "$TMP_BASE/manter_teto/mise.log")" -eq 1 ]] \
  || falhar "manter_teto: esperava só a 4ª conferindo: $(cat "$TMP_BASE/manter_teto/mise.log")"
[[ "$(grep -c "3 tentativas" "$TMP_BASE/manter_teto/notificar.log")" -eq 1 ]] \
  || falhar "manter_teto: esperava 1 aviso do teto: $(cat "$TMP_BASE/manter_teto/notificar.log")"

# 9e. pedidos respeita a marca (motivo humano e teto) e o intervalo; linha 2 com lixo e carimbo no futuro
preparar_cenario "pedidos_marca" \
  '{"situacao": "precisa_login", "motivo": "desconhecido", "arquivos": [], "erro": null}' 0
marcap="$TMP_BASE/pedidos_marca/raiz/bradesco/sessao_caiu"
mkdir -p "$(dirname "$marcap")"
printf '%s\ncaptcha\n' "$(($(date +%s) - 7200))" > "$marcap"
executar_cenario "pedidos_marca" pedidos
printf '%s\n\n3\n' "$(($(date +%s) - 7200))" > "$marcap"
executar_cenario "pedidos_marca" pedidos
[[ "$(grep -c -- '--so-conferir' "$TMP_BASE/pedidos_marca/mise.log")" -eq 2 ]] \
  || falhar "pedidos_marca: esperava 2 conferências: $(cat "$TMP_BASE/pedidos_marca/mise.log")"
printf '%s\nlixo\n' "$(($(date +%s) - 7200))" > "$marcap"
executar_cenario "pedidos_marca" pedidos
printf '%s\n\n' "$(($(date +%s) + 7200))" > "$marcap"
executar_cenario "pedidos_marca" pedidos
printf '' > "$marcap"
executar_cenario "pedidos_marca" pedidos
[[ "$(grep -c -- '--so-conferir' "$TMP_BASE/pedidos_marca/mise.log")" -eq 2 ]] \
  || falhar "pedidos_marca: lixo/futuro/vazio deviam relogar: $(cat "$TMP_BASE/pedidos_marca/mise.log")"

# 10. Keep-alive com erro de rede: batimento com o código do erro, sem dado pessoal no log
preparar_cenario "manter_rede" \
  '{"situacao": "erro", "arquivos": [], "erro": "net::ERR_EMPTY_RESPONSE para fulano@teste.invalid"}' 0
executar_cenario "manter_rede" manter
[[ "$rc" -eq 0 ]] || falhar "manter_rede: esperava rc=0, obteve $rc"
grep -qx "robo-bater bradesco rede --etapa sessao" "$TMP_BASE/manter_rede/cli.log" \
  || falhar "manter_rede: batimento inesperado: $(cat "$TMP_BASE/manter_rede/cli.log")"
assert_sem_dado_pessoal "$TMP_BASE/manter_rede"

# 11. Manutenção no keep-alive: registra, apaga as marcas, sem relogin, issue ou aviso local;
# o precisa_login seguinte é queda nova e avisa
preparar_cenario "manter_manutencao" \
  '{"situacao": "manutencao", "ate": "2026-12-27", "arquivos": [], "erro": null}' 0
estado="$TMP_BASE/manter_manutencao/raiz/bradesco"
mkdir -p "$estado"
printf '%s\ncaptcha\n' "$(date +%s)" > "$estado/sessao_caiu"
touch "$estado/precisa_login" "$estado/precisa_login.desde" "$estado/precisa_login.issue"
executar_cenario "manter_manutencao" manter
[[ "$rc" -eq 0 ]] || falhar "manter_manutencao: rc=$rc $(cat "$TMP_BASE/manter_manutencao/stderr.log")"
grep -qx "coleta-manutencao --tenant $TENANT --ate 2026-12-27" "$TMP_BASE/manter_manutencao/cli.log" \
  || falhar "manter_manutencao: não registrou: $(cat "$TMP_BASE/manter_manutencao/cli.log")"
grep -qx "robo-bater bradesco manutencao --etapa sessao" "$TMP_BASE/manter_manutencao/cli.log" \
  || falhar "manter_manutencao: batimento inesperado"
[[ -z "$(ls "$estado" | grep -v '^trava$')" ]] || falhar "manter_manutencao: sobraram marcas: $(ls "$estado")"
[[ ! -e "$TMP_BASE/manter_manutencao/notificar.log" && ! -e "$TMP_BASE/manter_manutencao/gh.log" ]] \
  || falhar "manter_manutencao: aviso local ou issue"
printf '%s' '{"situacao": "precisa_login", "motivo": "desconhecido", "arquivos": [], "erro": null}' \
  > "$TMP_BASE/manter_manutencao/saida_coletor.txt"
executar_cenario "manter_manutencao" manter
! sed -n 2p "$TMP_BASE/manter_manutencao/mise.log" | grep -q -- "--so-conferir" || falhar "manter_manutencao: não relogou"
[[ "$(wc -l < "$TMP_BASE/manter_manutencao/notificar.log")" -eq 1 ]] \
  || falhar "manter_manutencao: queda depois da manutenção devia avisar"

# 12. Manutenção na coleta, com e sem data: situação própria, sem rodada, issue ou aviso
for caso in 'com_data|"2026-12-27"|{"manutencao_ate":"2026-12-27"}' 'sem_data|null|{}'; do
  IFS='|' read -r nome ate esperado <<< "$caso"
  preparar_cenario "manutencao_$nome" \
    "{\"situacao\": \"manutencao\", \"ate\": $ate, \"arquivos\": [], \"erro\": null}" 0
  dir="$TMP_BASE/manutencao_$nome"
  mkdir -p "$dir/raiz/bradesco"
  touch "$dir/raiz/bradesco/precisa_login"
  executar_cenario "manutencao_$nome"
  [[ "$rc" -eq 0 ]] || falhar "manutencao_$nome: rc=$rc $(cat "$dir/stderr.log")"
  assert_finalizou_com "$dir" manutencao
  [[ "$(jq -cS . "$dir/resumo_final.json")" == "$esperado" ]] \
    || falhar "manutencao_$nome: resumo $(cat "$dir/resumo_final.json")"
  [[ ! -e "$dir/raiz/bradesco/precisa_login" ]] || falhar "manutencao_$nome: marca ficou"
  grep -qx "robo-bater bradesco ok" "$dir/cli.log" || falhar "manutencao_$nome: batimento"
  ! grep -q "robo-rodada\|catalogo" "$dir/cli.log" || falhar "manutencao_$nome: rodada ou erro"
  [[ ! -e "$dir/notificar.log" && ! -e "$dir/gh.log" ]] || falhar "manutencao_$nome: aviso ou issue"
done

# 13. Consulta Expressa (spec 067): coletor e gravador falsos
preparar_consulta() { # nome situacao [linhas do bradesco.env]
  local nome=$1 situacao=$2
  shift 2
  preparar_cenario "$nome" "" 0
  local dir=$TMP_BASE/$nome
  mkdir -p "$dir/home/.config/crm"
  printf '%s\n' "$@" > "$dir/home/.config/crm/bradesco.env"
  # coletor falso: grava as páginas no --destino e devolve dois meses
  cat > "$dir/bin/mise-falso" <<EOF
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "\$*" >> "\$CENARIO/mise.log"
while ((\$#)); do [[ \$1 != --destino ]] || destino=\$2; shift; done
stat -c %a "\$destino" > "\$CENARIO/modo_pasta"
for p in a b c; do echo FICTICIO > "\$destino/\$p.html"; done
jq -nc --arg d "\$destino" '{situacao: "$situacao", motivo: "captcha", meses: [
  {mes: "2026-12", paginas: [{caminho: (\$d + "/a.html"), de: "2026-12-01", ate: "2026-12-15"},
    {caminho: (\$d + "/b.html"), de: "2026-12-16", ate: "2026-12-28"}]},
  {mes: "2026-11", paginas: [{caminho: (\$d + "/c.html"), de: "2026-11-01", ate: "2026-11-30"}]}]}'
EOF
  cat > "$dir/raiz/current/backend/.venv/bin/python" <<'EOF'
#!/usr/bin/env bash
shift 2
printf '%s\n' "$*" >> "$CENARIO/cli.log"
[[ "$1" == bradesco-consulta-gravar && -r "$2" ]] || exit 2
[[ ! -e "$CENARIO/demora" ]] || { touch "$CENARIO/gravando"; sleep 2; }
if [[ "$4" == 2026-12-01 && -e "$CENARIO/recusa" ]]; then
  printf '{"resultado": "recusada", "motivo": "%s"}\n' "$(cat "$CENARIO/recusa")"
  exit 1
fi
echo '{"resultado": "gravada", "producao": "10.00"}'
EOF
}
sem_paginas() {
  [[ -z "$(find "$1/raiz/bradesco" -name '*.html' -o -name 'consulta.*')" ]] \
    || falhar "$1: páginas ficaram em disco"
}
consultar() { # nome [args]
  local dir=$TMP_BASE/$1
  shift
  set +e
  env -i PATH="$dir/bin:/usr/local/bin:/usr/bin:/bin" HOME="$dir/home" CENARIO="$dir" \
    CRM_RAIZ="$dir/raiz" CRM_BANCO=crm_teste CRM_ENV_MIGRACAO="$dir/migracao.env" \
    CRM_ENV_ROBO="$dir/robo.env" CRM_TENANT="$TENANT" MISE="$dir/bin/mise-falso" \
    bash "$dir/app/bradesco.sh" consulta "$@" > "$dir/stdout.log" 2> "$dir/stderr.log"
  rc=$?
  set -e
}
LIGADA=(CRM_BRADESCO_CONSULTA=1 'CRM_BRADESCO_CONSULTA_FORA="007, 8"')

preparar_consulta desligada ok CRM_BRADESCO_CONSULTA_FORA=7
consultar desligada
dir=$TMP_BASE/desligada
[[ "$rc" -eq 0 && ! -s "$dir/stdout.log" && ! -s "$dir/stderr.log" ]] || falhar "desligada: não saiu em silêncio"
[[ ! -e "$dir/mise.log" && ! -e "$dir/cli.log" ]] || falhar "desligada: abriu o portal"
consultar desligada --ensaio
[[ "$rc" -eq 0 ]] || falhar "ensaio desligado: rc=$rc $(cat "$dir/stderr.log")"
[[ "$(grep -c -- '--dry-run' "$dir/cli.log")" == 2 ]] || falhar "ensaio: sem --dry-run"

n=0
for lista in '' ',' 'abc'; do
  n=$((n + 1))
  preparar_consulta "sem_lista$n" ok CRM_BRADESCO_CONSULTA=1 "CRM_BRADESCO_CONSULTA_FORA=$lista"
  for arg in '' --ensaio; do
    consultar "sem_lista$n" ${arg:+"$arg"}
    [[ "$rc" -ne 0 && ! -e "$TMP_BASE/sem_lista$n/mise.log" ]] || falhar "sem lista ($lista $arg): abriu o portal"
  done
done

preparar_consulta consulta_ok ok "${LIGADA[@]}"
consultar consulta_ok
dir=$TMP_BASE/consulta_ok
[[ "$rc" -eq 0 ]] || falhar "consulta_ok: rc=$rc $(cat "$dir/stderr.log")"
grep -qE -- '--fontes consulta --destino .* --so-conferir$' "$dir/mise.log" || falhar "consulta_ok: coletor"
grep -qE '/a\.html --de 2026-12-01 --ate 2026-12-15 --mais .*/b\.html 2026-12-16 2026-12-28 --tenant [0-9a-f-]+ --fora 007 --fora 8$' \
  "$dir/cli.log" || falhar "consulta_ok: gravador: $(cat "$dir/cli.log")"
[[ "$(wc -l < "$dir/cli.log")" == 2 ]] || falhar "consulta_ok: batimento ou rodada: $(cat "$dir/cli.log")"
[[ "$(cat "$dir/modo_pasta")" == 700 ]] || falhar "consulta_ok: pasta sem 0700"
sem_paginas "$dir"

preparar_consulta consulta_recusa ok "${LIGADA[@]}"
echo vazia_nao_substitui > "$TMP_BASE/consulta_recusa/recusa"
consultar consulta_recusa
dir=$TMP_BASE/consulta_recusa
[[ "$rc" -eq 1 ]] || falhar "consulta_recusa: rc=$rc"
grep -q '^bradesco.sh: 2026-11: .*gravada' "$dir/stdout.log" || falhar "consulta_recusa: o outro mês parou"
sem_paginas "$dir"
echo parcial_nao_substitui > "$dir/recusa"
consultar consulta_recusa
[[ "$rc" -eq 0 ]] || falhar "parcial já gravada não é falha: rc=$rc"

preparar_consulta consulta_caiu precisa_login "${LIGADA[@]}"
consultar consulta_caiu
dir=$TMP_BASE/consulta_caiu
[[ "$rc" -eq 1 ]] || falhar "consulta_caiu: rc=$rc"
grep -q 'parou: precisa_login (captcha)' "$dir/stdout.log" || falhar "consulta_caiu: motivo"
[[ "$(grep -c '^bradesco-consulta-gravar' "$dir/cli.log")" == 2 ]] || falhar "consulta_caiu: meses lidos não gravados"
[[ ! -e "$dir/raiz/bradesco/sessao_caiu" && ! -e "$dir/raiz/bradesco/precisa_login" ]] \
  || falhar "consulta_caiu: mexeu nas marcas da coleta"
sem_paginas "$dir"

preparar_consulta consulta_sigterm ok "${LIGADA[@]}"
dir=$TMP_BASE/consulta_sigterm
touch "$dir/demora"
consultar consulta_sigterm &
pai=$!
for _ in $(seq 1 100); do [[ -e "$dir/gravando" ]] && break; sleep 0.1; done
[[ -n "$(find "$dir/raiz/bradesco" -name '*.html')" ]] || falhar "sigterm: sem página para apagar"
pkill -TERM -f "^bash $dir/app/bradesco.sh"
wait "$pai"
sem_paginas "$dir"
[[ "$(wc -l < "$dir/cli.log")" == 1 ]] || falhar "sigterm: seguiu gravando"

# coletor que devolve saída fixa: nada é gravado se a forma não confere
pagina='{"caminho":"/dev/null","de":"2026-12-01","ate":"2026-12-15"}'
bom='{"mes":"2026-12","paginas":['$pagina']}'
n=0
for ruim in \
  '{"situacao":"ok","meses":['"$bom"']} lixo' \
  '{"situacao":"ok","meses":['"$bom"']} {}' \
  '{"situacao":"ok","meses":['"$bom"',{"mes":"2026-11","paginas":[]}]}' \
  '{"situacao":"ok","meses":['"$bom"',{"mes":"2026-11","paginas":[{"caminho":"/x","de":"2026-11-01"}]}]}' \
  '{"situacao":"ok","meses":['"$bom"','"$bom"']}' \
  '{"situacao":"ok","meses":['"${bom/2026-12/fulano@exemplo.invalid}"']}' \
  '{"situacao":"ok","meses":['"${bom/2026-12-15/fulano@exemplo.invalid}"']}'; do
  n=$((n + 1))
  preparar_consulta "forma$n" ok "${LIGADA[@]}"
  dir=$TMP_BASE/forma$n
  printf '#!/usr/bin/env bash\ncat <<"FIM"\n%s\nFIM\n' "$ruim" > "$dir/bin/mise-falso"
  consultar "forma$n"
  [[ "$rc" -eq 1 && ! -e "$dir/cli.log" ]] || falhar "forma$n: gravou ou rc=$rc"
  grep -q 'parou: formato_invalido' "$dir/stdout.log" || falhar "forma$n: motivo"
  ! grep -q fulano "$dir/stdout.log" "$dir/stderr.log" "$dir/notificar.log" || falhar "forma$n: vazou"
  grep -q 'Consulta Expressa incompleta' "$dir/notificar.log" || falhar "forma$n: sem aviso"
done

# erro e stderr do coletor: só o código chega ao journal e ao aviso
for par in 'rede:rede' 'TELA-DO-PORTAL:coletor'; do
  nome=erro_${par#*:}
  preparar_consulta "$nome" ok "${LIGADA[@]}"
  dir=$TMP_BASE/$nome
  printf '#!/usr/bin/env bash\necho TELA-DO-PORTAL >&2\necho %s\n' \
    "'{\"situacao\":\"erro\",\"erro\":\"${par%:*}\",\"meses\":[]}'" > "$dir/bin/mise-falso"
  consultar "$nome"
  grep -q "parou: ${par#*:}\$" "$dir/stdout.log" || falhar "$nome: código"
  ! grep -q TELA-DO-PORTAL "$dir/stdout.log" "$dir/stderr.log" "$dir/notificar.log" || falhar "$nome: vazou"
done

echo "OK: todos os testes de bradesco.sh passaram."
