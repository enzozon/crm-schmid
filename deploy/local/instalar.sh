#!/usr/bin/env bash
# Instala a produção local no WSL (spec 014, Fase 1). Idempotente, sem sudo; rode de novo
# sempre que deploy/local mudar:
#   bash deploy/local/instalar.sh
# Cria ~/.local/state/crm (0700) com releases/, backup/ e deploy/ (cópia destes scripts),
# instala as ferramentas do mise.toml, o clone bare do repositório, as units systemd de usuário
# e o banco crm_producao (vazio, só se não existir). Não liga o túnel nem toca em segredos.
# shellcheck source=comum.sh source-path=SCRIPTDIR
. "$(dirname "$0")/comum.sh"

readonly UNITS=${CRM_UNITS:-$HOME/.config/systemd/user}
readonly DEPLOY=$RAIZ/deploy
readonly ORIGEM=${CRM_ORIGEM:-$(git -C "$AQUI" remote get-url origin)}

[[ "$(id -u)" != 0 ]] || falha "não rode como root"
command -v "${MISE:-mise}" > /dev/null || falha "mise não encontrado"
valida_banco "$BANCO"
postgres_no_ar

mkdir -p "$RAIZ" "$RELEASES" "$BACKUPS" "$DEPLOY" "$UNITS"
chmod 0700 "$RAIZ" "$RELEASES" "$BACKUPS" "$DEPLOY"

install -m 0700 "$AQUI"/{comum,atualizar,carregar_dados,backup,expurgo,restaurar,testar-restauracao,instalar,bradesco}.sh "$DEPLOY/"
install -m 0600 "$AQUI"/bradesco_coletar.py "$DEPLOY/"
mkdir -p "$HOME/.local/bin"
ln -sf "$DEPLOY/bradesco.sh" "$HOME/.local/bin/crm-bradesco-atualizar"
install -m 0600 "$AQUI"/{mise.toml,Caddyfile,README-local.md} "$DEPLOY/"
"${MISE:-mise}" trust --quiet "$DEPLOY/mise.toml"
"${MISE:-mise}" -C "$DEPLOY" install --quiet
info "ferramentas instaladas: $("${MISE:-mise}" -C "$DEPLOY" ls --current --no-header 2>/dev/null | awk '{printf "%s %s; ", $1, $2}')"

if [[ ! -d "$RAIZ/repo.git" ]]; then
  git clone --bare --quiet "$ORIGEM" "$RAIZ/repo.git"
  info "clone bare em $RAIZ/repo.git"
fi

mise_bin=$(command -v "${MISE:-mise}")
caddy=$("$mise_bin" -C "$DEPLOY" which caddy)
cloudflared=$("$mise_bin" -C "$DEPLOY" which cloudflared)
for unit in crm-postgres.service crm-api.service crm-caddy.service crm-cloudflared.service crm-backup.service crm-backup.timer \
  crm-expurgo.service crm-expurgo.timer \
  crm-leitura-portais.service crm-leitura-portais.timer \
  crm-youse-coleta.service crm-youse-coleta.timer \
  crm-ezze-coleta.service crm-ezze-coleta.timer crm-ezze-gravar.service \
  crm-receita-semanal.service crm-receita-semanal.timer \
  crm-teste-restauracao.service crm-teste-restauracao.timer \
  crm-bradesco.service crm-bradesco.timer crm-bradesco-pedidos.service crm-bradesco-pedidos.timer \
  crm-bradesco-sessao.service crm-bradesco-sessao.timer crm-robo-mapfre.service \
  crm-bradesco-consulta.service crm-bradesco-consulta.timer \
  crm-robo-avisos.service crm-robo-avisos.timer \
  crm-resumo-diario.service crm-resumo-diario.timer; do
  sed -e "s|@RAIZ@|$RAIZ|g" -e "s|@MISE@|$mise_bin|g" -e "s|@CADDY@|$caddy|g" \
    -e "s|@CLOUDFLARED@|$cloudflared|g" -e "s|@PGDATA@|$PGDATA_LOCAL|g" \
    "$AQUI/$unit" > "$UNITS/$unit.novo"
  chmod 0644 "$UNITS/$unit.novo"
  mv -f "$UNITS/$unit.novo" "$UNITS/$unit"
done
info "units em $UNITS"

if banco_existe "$BANCO"; then
  info "banco $BANCO já existe (não mexo)"
else
  psql_adm -c "CREATE DATABASE $BANCO TEMPLATE crm_template OWNER crm_owner"
  concede_banco "$BANCO"
  info "banco $BANCO criado vazio (o schema vem do atualizar.sh)"
fi

for arquivo in "$HOME/.config/secrets/crm-producao.env" "$ENV_MIGRACAO" "$AGE_PUB"; do
  [[ -e "$arquivo" ]] || info "AINDA FALTA: $arquivo (README-local.md)"
done

if systemctl --user daemon-reload 2> /dev/null; then
  systemctl --user enable crm-postgres.service crm-api.service crm-caddy.service crm-backup.timer \
    crm-bradesco.timer crm-bradesco-pedidos.timer crm-bradesco-sessao.timer crm-robo-avisos.timer \
    crm-bradesco-consulta.timer
  info "units habilitadas; o crm-cloudflared é habilitado depois do túnel criado (README-local.md)"
else
  info "systemd de usuário indisponível nesta sessão: rode 'systemctl --user daemon-reload' depois"
fi
