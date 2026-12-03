#!/usr/bin/env bash
# Atualiza a produção local para um commit da main (spec 014, Fase 1). Rodado pelo Enzo após um merge:
#   ~/.local/state/crm/deploy/atualizar.sh <sha-de-40-caracteres>
# Passos: confere o SHA na main, monta o release, pg_dump cifrado, alembic upgrade head,
# troca o symlink current, reinicia a API e confere o health; se falhar, volta o symlink.
# O banco não desce (expand/contract, decisão 6 da spec 014).
# shellcheck source=comum.sh
. "$(dirname "$0")/comum.sh"

readonly REPO=$RAIZ/repo.git
readonly MANTER=5

prepara_release() {
  local sha=$1 dir=$RELEASES/$1
  if [[ -f "$dir/.pronto" ]]; then
    info "release $sha já existe; reaproveitando"
    return 0
  fi
  # a .venv grava caminhos absolutos: monta direto no destino final e marca com .pronto
  rm -rf "$dir"
  mkdir -p "$dir"
  git --git-dir="$REPO" archive "$sha" backend frontend | tar -x -C "$dir"
  (cd "$dir/backend" && uv sync --locked --no-dev --quiet)
  (cd "$dir/frontend" && pnpm install --frozen-lockfile --silent && VITE_API_URL=/api pnpm build)
  mv "$dir/frontend/dist" "$dir/www"
  rm -rf "$dir/frontend"
  [[ -f "$dir/www/index.html" ]] || falha "build do front sem index.html"
  touch "$dir/.pronto"
}

limpa_releases() {
  local atual=$1 anterior=$2 caminho
  # mais novos primeiro; nunca apaga o current nem o anterior
  find "$RELEASES" -mindepth 1 -maxdepth 1 -type d -printf '%T@ %p\n' \
    | sort -rn | tail -n +$((MANTER + 1)) | cut -d' ' -f2- \
    | while IFS= read -r caminho; do
        [[ "$caminho" == "$atual" || "$caminho" == "$anterior" ]] && continue
        info "removendo release antigo $(basename "$caminho")"
        rm -rf "$caminho"
      done
}

[[ $# -eq 1 ]] || falha "uso: atualizar.sh <sha>"
sha=$1
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || falha "SHA inválido (use os 40 caracteres)"
[[ -d "$REPO" ]] || falha "sem $REPO; rode o instalar.sh"
confere_migracao
ferramentas
postgres_no_ar
banco_existe "$BANCO" || falha "banco $BANCO não existe; rode o instalar.sh"

exec 9> "$RAIZ/.atualizar.lock"
flock -n 9 || falha "outra atualização em andamento"

git --git-dir="$REPO" fetch --quiet --prune origin '+refs/heads/main:refs/remotes/origin/main'
git --git-dir="$REPO" cat-file -e "$sha^{commit}" 2>/dev/null || falha "SHA não existe no repositório"
git --git-dir="$REPO" merge-base --is-ancestor "$sha" origin/main || falha "SHA não é ancestral de origin/main"

prepara_release "$sha"
dir=$RELEASES/$sha
anterior=""
[[ -L "$RAIZ/current" ]] && anterior=$(readlink -f "$RAIZ/current")

alembic_migracao "$dir/backend" current 2>/dev/null | awk 'NF {print $1}' | tail -n 1 > "$dir/.alembic_antes"
info "revisão antes: $(cat "$dir/.alembic_antes")"

copia="$BACKUPS/antes-$(date +%Y%m%d-%H%M%S)-${sha:0:12}.dump.age"
dump_cifrado "$BANCO" "$copia"
info "pg_dump cifrado em $copia"

# se falhar, para aqui: o current antigo segue no ar
alembic_migracao "$dir/backend" upgrade head || falha "migração falhou; current não foi trocado (cópia: $copia)"

troca_current "$dir"

if ! reinicia_api || ! saudavel; then
  if [[ -n "$anterior" && "$anterior" != "$dir" ]]; then
    info "health falhou; voltando para $(basename "$anterior")"
    troca_current "$anterior"
    reinicia_api || info "não consegui reiniciar a crm-api; veja journalctl --user -u crm-api"
  fi
  falha "health check falhou para $sha"
fi

info "produção no ar com $sha"
limpa_releases "$dir" "$anterior"
mantem_ultimos "$MANTER" 'antes-*.dump.age'
