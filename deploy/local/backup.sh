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
