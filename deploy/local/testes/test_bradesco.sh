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

  printf '%s' "$saida_coletor" > "$cenario/saida_coletor.txt"

  cat > "$cenario/bin/mise-falso" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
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
case "$cmd" in
  coleta-iniciar)
    printf '%s\n' "$COLETA_ID_TESTE"
    ;;
  importar-producao)
    printf '{"corretoras": 2, "linhas": 4, "parcelas": 0, "pendencias": 0}\n'
    ;;
  coleta-finalizar)
    resumo_arq=""
    situacao=""
    while (($#)); do
      case "$1" in
        --resumo) resumo_arq=$2; shift 2 ;;
        --situacao) situacao=$2; shift 2 ;;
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
  local nome=$1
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
    CRM_TENANT="$TENANT" \
    CRM_BRADESCO_DL="$cenario/dl" \
    MISE="$cenario/bin/mise-falso" \
    bash "$cenario/app/bradesco.sh" agenda \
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

# 4. Caminho feliz: situacao ok com arquivo válido
preparar_cenario "sucesso" \
  '{"situacao": "ok", "arquivos": [{"fonte": "bi_xlsx", "caminho": "/tmp/falso.xlsx", "referencia": "2026-12-07"}], "erro": null}' 0
executar_cenario "sucesso"
[[ "$rc" -eq 0 ]] || falhar "sucesso: esperava rc=0, obteve $rc (stderr: $(cat "$TMP_BASE/sucesso/stderr.log"))"
assert_finalizou_com "$TMP_BASE/sucesso" concluida
jq -e '.bi_xlsx[0].situacao == "publicada" and .bi_xlsx[0].corretoras == 2' \
  "$TMP_BASE/sucesso/resumo_final.json" > /dev/null \
  || falhar "sucesso: resumo inesperado: $(cat "$TMP_BASE/sucesso/resumo_final.json")"

echo "OK: todos os testes de bradesco.sh passaram."
