#!/usr/bin/env bash
# Backup diário da produção local (spec 014, Fase 1). Chamado pelo crm-backup.timer:
#   pg_dump -Fc crm_producao | age -R <chave pública> > ~/.local/state/crm/backup/AAAA-MM-DD.dump.age
# Mantém as 7 cópias diárias mais recentes. A chave privada fica só com o Enzo, fora do notebook.
# shellcheck source=comum.sh source-path=SCRIPTDIR
. "$(dirname "$0")/comum.sh"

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

# Cópia fora do notebook (opcional): pasta do Google Drive para computador, caminho Windows numa
# linha em ~/.config/crm/backup-destino-windows (ex.: G:\Meu Drive\backups_schmid). Vai cifrada.
destino_win_cfg=${CRM_BACKUP_DESTINO_WIN:-$HOME/.config/crm/backup-destino-windows}
if [[ -r "$destino_win_cfg" ]]; then
  ORIGEM=$(wslpath -w "$arquivo") DESTINO=$(head -n1 "$destino_win_cfg" | tr -d '\r') \
    WSLENV=ORIGEM:DESTINO /mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe \
    -NoProfile -NonInteractive -Command '$ErrorActionPreference = "Stop"
      Copy-Item -LiteralPath $env:ORIGEM -Destination $env:DESTINO -Force
      Get-ChildItem -LiteralPath $env:DESTINO -Filter "????-??-??.dump.age" | Sort-Object Name -Descending |
        Select-Object -Skip 30 | Remove-Item -Force' \
    || falha "backup local ok, mas a cópia para $(head -n1 "$destino_win_cfg") falhou (Google Drive aberto?)"
  info "cópia enviada para $(head -n1 "$destino_win_cfg" | tr -d '\r') (guarda 30)"
fi
