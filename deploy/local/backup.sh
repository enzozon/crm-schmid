#!/usr/bin/env bash
# Backup diário da produção local (spec 014, Fase 1). Chamado pelo crm-backup.timer:
#   pg_dump -Fc crm_producao | age -R <chave pública> > ~/.local/state/crm/backup/AAAA-MM-DD.dump.age
# Uploads do cadastro (spec 017g) vão num segundo arquivo: AAAA-MM-DD.uploads.tar.age.
# Provas de coleta da Justos (spec 053) vão num terceiro: AAAA-MM-DD.provas.tar.age.
# Mantém as 7 cópias diárias mais recentes. A chave privada fica só com o Enzo, fora do notebook.
# shellcheck source=comum.sh source-path=SCRIPTDIR
. "$(dirname "$0")/comum.sh"

inicio_backup=$(date +%s)
batimento_backup() (
  local codigo=$1 resultado=ok motivo=()
  ((codigo == 0)) || resultado=erro motivo=(--motivo backup_falhou)
  carrega_env_migracao
  cd "$RAIZ/current/backend"
  .venv/bin/python -m app.cli robo-bater backup "$resultado"
  # histórico (spec 031): robô sem tela, rodada sem print
  .venv/bin/python -m app.cli robo-rodada backup "$resultado" --iniciada "$inicio_backup" \
    --resumo "backup diário: $resultado" "${motivo[@]}"
)
trap 'batimento_backup "$?" || info "batimento do backup indisponível"' EXIT

valida_banco "$BANCO"
ferramentas
postgres_no_ar
banco_existe "$BANCO" || falha "banco $BANCO não existe"

exec 9> "$RAIZ/.backup.lock"
flock -n 9 || falha "outro backup em andamento"

arquivo="$BACKUPS/$(date +%F).dump.age"
dump_cifrado "$BANCO" "$arquivo"
info "backup cifrado: $arquivo ($(stat -c %s "$arquivo") bytes)"
mantem_ultimos 7 '????-??-??.dump.age'

# documentos do cadastro (spec 017g): backup cifrado próprio, separado do dump
uploads="$BACKUPS/$(date +%F).uploads.tar.age"
uploads_cifrados "$uploads"
info "uploads cifrados: $uploads ($(stat -c %s "$uploads") bytes)"
mantem_ultimos 7 '????-??-??.uploads.tar.age'

# provas de coleta da Justos (spec 053): depois do dump, para o tar ter tudo o que o índice cita.
# Falha aqui não segura a cópia do dump para o Google Drive: o erro sai no fim.
provas="$BACKUPS/$(date +%F).provas.tar.age"
falha_provas=
if ! (provas_cifradas "$provas" &&
  info "provas cifradas: $provas ($(stat -c %s "$provas") bytes)" &&
  mantem_ultimos 7 '????-??-??.provas.tar.age'); then
  falha_provas=1
  echo "$NOME: o backup das provas da Justos falhou" >&2
fi

# Cópia fora do notebook (opcional): pasta do Google Drive para computador, caminho Windows numa
# linha em ~/.config/crm/backup-destino-windows (ex.: G:\Meu Drive\backups_schmid). Vai cifrada.
# Uma cópia externa que falha não impede a outra; o erro sai no fim.
falhas=()
destino_win_cfg=${CRM_BACKUP_DESTINO_WIN:-$HOME/.config/crm/backup-destino-windows}
if [[ -r "$destino_win_cfg" ]]; then
  # Caminho do destino fora do journal: pode conter o nome do usuário do Windows.
  if ORIGEM=$(wslpath -w "$arquivo") DESTINO=$(head -n1 "$destino_win_cfg" | tr -d '\r') \
    WSLENV=ORIGEM:DESTINO "$POWERSHELL" \
    -NoProfile -NonInteractive -Command '$ErrorActionPreference = "Stop"
      if (-not (Test-Path -LiteralPath $env:DESTINO -PathType Container)) { exit 3 }
      Copy-Item -LiteralPath $env:ORIGEM -Destination $env:DESTINO -Force
      Get-ChildItem -LiteralPath $env:DESTINO -File |
        Where-Object { $_.Name -match "^\d{4}-\d{2}-\d{2}\.dump\.age$" } |
        Sort-Object Name -Descending | Select-Object -Skip 30 | Remove-Item -Force' > /dev/null 2>&1; then
    info "cópia enviada para o Google Drive (guarda 30)"
  else
    falhas+=("a cópia para o Google Drive falhou (Drive aberto? pasta existe?)")
  fi
fi

# Documentos do cadastro fora do notebook (spec 017g, regra 11): só com configuração própria. A do
# dump não liga este envio. As provas da Justos não saem do notebook.
documentos_cfg=$HOME/.config/crm/backup-documentos-destino-windows
if [[ -e "$documentos_cfg" ]]; then
  (copia_documentos_fora "$uploads" "$documentos_cfg") || falhas+=("a cópia dos documentos para fora falhou")
fi

salvo="backup local ok"
if [[ -n "$falha_provas" ]]; then
  salvo="dump e documentos salvos aqui"
  falhas+=("o backup das provas da Justos falhou")
fi
((${#falhas[@]} == 0)) || falha "$salvo, mas $(printf '%s; ' "${falhas[@]}" | sed 's/; $//')"
