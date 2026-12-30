# Produção local do CRM no notebook (spec 014, Fase 1)

O CRM interno roda no WSL2 do notebook e fica acessível em `https://crm.tschmid.com.br` pelo
Cloudflare Tunnel. O Cloudflare Access fica na frente: só e-mails `@tschmid.com.br` passam.
Nenhuma porta do notebook fica aberta: o `cloudflared` só faz conexões de saída.

```
navegador → Cloudflare (Access + TLS) → túnel → cloudflared → Caddy 127.0.0.1:8080
            ├─ /        → ~/.local/state/crm/current/www
            └─ /api/*   → uvicorn 127.0.0.1:8000 → Postgres local (crm_producao)
```

Tudo roda como o usuário `enzozon`, sem `sudo`, com units systemd **de usuário**:
`crm-postgres`, `crm-api`, `crm-caddy`, `crm-cloudflared` e `crm-backup.timer`.

Só o Enzo segue este roteiro: ele mexe em contas, segredos e dados reais. Agentes não rodam a
carga, não leem os segredos e não leem o banco `crm_producao`.

## 1. Windows e WSL (uma vez)

1. **BitLocker:** confirme que está ligado no disco C: (Configurações > Privacidade e segurança >
   Criptografia do dispositivo, ou `manage-bde -status` num PowerShell de administrador). Os dados
   reais ficam no SSD; sem BitLocker, não siga.
2. **Não suspender:** Configurações > Sistema > Energia: com o carregador ligado, "Suspender" e
   "Desligar a tela" em **Nunca** (a tela pode desligar; o notebook não pode suspender).
   Desligue também a hibernação da tampa: Painel de Controle > Opções de Energia > "Ao fechar a
   tampa" > **Nada a fazer** (na tomada).
3. **WSL iniciar com o Windows:** no Agendador de Tarefas, crie uma tarefa "WSL CRM":
   - disparador "Ao fazer logon" do seu usuário;
   - ação: programa `wsl.exe`, argumentos `-d Ubuntu-24.04 --exec /bin/sh -c "sleep infinity"`;
   - marque "Executar estando o usuário conectado ou não" só se quiser o CRM no ar antes do
     logon (pede a senha do Windows).
   O WSL desliga sozinho quando nenhum processo o segura; esta tarefa o mantém vivo.
4. **systemd de usuário sem sessão aberta:** no Ubuntu do WSL rode `loginctl enable-linger`.
   Se der "Access denied", rode você mesmo `sudo loginctl enable-linger enzozon`.
   Confira com `systemctl --user status` (o `/etc/wsl.conf` já precisa ter `systemd=true`).

## 2. Segredos (só você; nunca no repositório)

Crie os dois arquivos com permissão 0600 (`chmod 600`). Gere valores **novos**, diferentes dos de
desenvolvimento (por exemplo `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`).

`~/.config/secrets/crm-producao.env` (lido pela `crm-api`):

- `DATABASE_URL` (papel `crm_app`, banco `crm_producao`)
- `AUTH_DATABASE_URL` (papel `crm_auth`, banco `crm_producao`)
- `AUTH_SECRET`
- `DOMINIO_EMAIL_INTERNO=tschmid.com.br`
- `TOTP_ENCRYPTION_KEYS`
- `TOTP_ENCRYPTION_KEY_ID`
- `PUBLICO_DATABASE_URL` (papel `crm_publico`, banco `crm_producao`; spec 017e, portal público)
- `TURNSTILE_SECRET_KEY` (chave secreta do widget Turnstile do portal; sem ela, a API pública
  responde 503)
- `GOOGLE_MAPS_BROWSER_KEY` (chave do Google Maps para o navegador, restrita por site e à Maps
  JavaScript API; spec 049; sem ela, o mapa do Google não abre)

`~/.config/secrets/crm-producao-migracao.env` (lido só pelos scripts `atualizar.sh` e
`carregar_dados.sh`, nunca pela API):

- `MIGRATION_DATABASE_URL` (papel `crm_owner`, banco `crm_producao`; os scripts recusam
  outro banco)

### 2.1 Papel dos robôs (`crm_robo`, spec 057)

Nenhum serviço usa o papel ainda; criá-lo não muda nada no ar. Só você roda, como superusuário do
cluster (`psql -h ~/.local/run/postgresql -d postgres`), com senha nova, guardada só no cofre:

```sql
CREATE ROLE crm_robo LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;
GRANT CONNECT ON DATABASE crm_producao TO crm_robo;
\password crm_robo
```

O `\password` fica por último: colado antes do `GRANT`, ele engole a linha seguinte. Ele pede a
senha sem deixá-la no histórico. Não a ponha nos arquivos de segredo acima:
ela terá um arquivo próprio quando o primeiro robô trocar de papel.

**Crie o papel antes de restaurar um backup que tenha concessões a ele** (os feitos depois da
migração das funções dos robôs), também num cluster novo. Sem o papel, a restauração para no
primeiro `GRANT` a `crm_robo` e o banco fica incompleto.

`APP_ENV=production`, `TRUSTED_PROXY=127.0.0.1` e `FRONTEND_ORIGIN=https://crm.tschmid.com.br`
já estão na unit `crm-api.service`.

## 3. Chave do backup (age)

O backup diário é cifrado com a chave **pública**. A chave **privada** nunca fica no notebook.

1. Gere o par num pendrive ou no cofre de senhas, fora do notebook:
   `age-keygen -o /caminho/no/pendrive/crm-backup.key` (o `age` vem do `mise` em
   `~/.local/state/crm/deploy`; rode `mise -C ~/.local/state/crm/deploy x -- age-keygen ...`).
2. Copie só a linha `# public key: age1...` (sem o `# public key: `) para
   `~/.config/crm/backup.age.pub` (`mkdir -p ~/.config/crm`).
3. Guarde a chave privada em dois lugares fora do notebook (pendrive + cofre de senhas).
   Sem ela, nenhum backup pode ser restaurado.

## 4. Instalação (uma vez, e de novo sempre que `deploy/local` mudar)

```bash
pg-start                          # se o Postgres estiver parado
bash ~/code/crm-schmid/deploy/local/instalar.sh
```

O `instalar.sh` é idempotente. Ele faz o seguinte:

- cria `~/.local/state/crm` (0700) com `releases/`, `backup/` e `deploy/` (cópia dos scripts);
- instala caddy, cloudflared, age, uv, node e pnpm pelo `mise`, sem `sudo`;
- faz um clone bare do repositório em `~/.local/state/crm/repo.git`;
- grava as units em `~/.config/systemd/user` e habilita `crm-postgres`, `crm-api`, `crm-caddy`
  e `crm-backup.timer`;
- cria o banco `crm_producao` vazio, só se ele ainda não existir.

Os avisos dos robôs saem do `crm-robo-avisos.timer` (a cada 2 min), não mais do worker da
Excelsior. Ele lê `~/.config/secrets/crm-robo.env`. No primeiro deploy, rode o `instalar.sh` e depois
`systemctl --user start crm-robo-avisos.timer`; sem isso nenhum aviso de robô é enviado.

A coleta da Justos (`crm-leitura-portais`) usa `JUSTOS_APOLICE_SEGREDO`, também no `crm-robo.env`:
valor novo com 32 caracteres ou mais. Sem ele a coleta roda, mas não confere cancelamentos e avisa.
**Guarde cópia e nunca troque:** com outro valor as apólices já guardadas deixam de ser reconhecidas
(spec 052).

Com a produção no ar, não use `pg-stop`: a `crm-postgres` sobe o mesmo cluster do `pg-start`.

## 5. Cloudflare: DNS, túnel e Access

### 5.1 Domínio (GoDaddy → Cloudflare)

1. Crie a conta Cloudflare (plano Free) e adicione o site `tschmid.com.br`. A Cloudflare importa
   os registros.
2. **Antes de trocar os nameservers**, confira registro a registro com o painel DNS da GoDaddy:
   - MX `smtp.secureserver.net` e `mailstore1.secureserver.net`;
   - TXT SPF `v=spf1 include:secureserver.net -all`;
   - `_dmarc` (TXT) e o DKIM do Titan (TXT ou CNAME);
   - `autodiscover` e os demais CNAMEs de e-mail;
   - `www` e o apex.
   Todo registro de e-mail fica **DNS only** (nuvem cinza). Crie à mão o que faltar.
3. Na GoDaddy, troque os nameservers para os dois que a Cloudflare indicar.
4. Quando a Cloudflare mostrar o site como ativo, envie e receba um e-mail de teste pelo Titan.

### 5.2 Access (antes de publicar o túnel)

No painel Zero Trust da Cloudflare:

1. **Settings > Authentication:** confirme o método **One-time PIN** (código por e-mail).
2. **Access > Applications > Add an application > Self-hosted:**
   - domínio `crm.tschmid.com.br` (o hostname inteiro, sem caminho);
   - **Session Duration: 24 hours**.
3. Política **Allow** com o seletor **Emails ending in** `@tschmid.com.br`.
4. Crie a aplicação **antes** do passo 5.3: assim o hostname já nasce protegido e o CRM nunca fica
   exposto só com o login.

### 5.3 Túnel (só depois do Access)

```bash
cd ~/.local/state/crm/deploy
mise x -- cloudflared tunnel login                         # abre o navegador; escolha tschmid.com.br
mise x -- cloudflared tunnel create crm                    # grava ~/.cloudflared/<id>.json
mise x -- cloudflared tunnel route dns crm crm.tschmid.com.br
```

O `route dns` cria o CNAME `crm` (proxied). Depois, ligue o serviço:

```bash
systemctl --user enable --now crm-cloudflared
journalctl --user -u crm-cloudflared -n 20     # procure "Registered tunnel connection"
```

Teste numa janela anônima: um e-mail de fora tem de ser barrado antes do CRM; um da equipe
recebe o código, entra e vê o login do CRM (senha + 2FA). Se o e-mail de fora passar, pare o
túnel (`systemctl --user stop crm-cloudflared`) e revise o Access.

### 5.4 API pública do portal (spec 017e), fora do Access

A landing fica no Cloudflare (`tschmid.com.br`; `www.` e o antigo `hero.` redirecionam com 301); só a API pública passa pelo notebook, num
host próprio **sem** Access. O Caddy atende esse host só em `/api/publico/*` (o resto é 404) e o
host do CRM não atende `/api/publico`.

1. Papel do banco (se ainda não existir; senha nova, só no cofre): `CREATE ROLE crm_publico LOGIN PASSWORD
   '...' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;` como superusuário do
   cluster, antes de migrar a 0017.
2. **Turnstile > Add widget:** hostnames `tschmid.com.br`, `www.tschmid.com.br` e `hero.tschmid.com.br` (transição); a site key vai para o portal, a
   secret key para `TURNSTILE_SECRET_KEY` (seção 2).
3. Hostname no túnel (o mesmo túnel `crm`; o Caddy separa pelo host):

   ```bash
   cd ~/.local/state/crm/deploy
   mise x -- cloudflared tunnel route dns crm hero-api.tschmid.com.br
   ```

4. **Não** crie aplicação do Access para `hero-api.tschmid.com.br`. Confira que o Access do CRM
   cobre só `crm.tschmid.com.br` (sem curinga `*.tschmid.com.br`).
5. Rode o `instalar.sh` (Caddyfile novo) e reinicie `crm-api` e `crm-caddy`.
6. Teste: `curl -i https://hero-api.tschmid.com.br/api/health` dá 404;
   `curl -i https://hero-api.tschmid.com.br/api/publico/requisitos` dá 200 (ou 503 sem
   `portal_inquilino`); `https://crm.tschmid.com.br/api/publico/requisitos` dá 404.

As origens aceitas pelo CORS, pelo `Origin` dos POSTs e pelo hostname do Turnstile são
`https://tschmid.com.br`, `https://www.tschmid.com.br` e `https://hero.tschmid.com.br` (transição);
a canônica, usada nos links enviados, é `https://tschmid.com.br`. `PORTAL_ORIGIN` troca, só em dev.

**Mudança para o domínio raiz (painel do Cloudflare):** apagar os registros A do domínio raiz
(página de estacionamento); em Workers > `crm-schmid` > Domains & Routes, adicionar os custom
domains `tschmid.com.br` e `www.tschmid.com.br`; em Rules > Redirect Rules, 301 de
`hero.tschmid.com.br/*` e de `www.tschmid.com.br/*` para `https://tschmid.com.br/${1}`.

## 6. Primeira subida e carga dos dados reais

**Pré-condição:** BitLocker ligado no disco C: (item 1 da seção 1). Sem BitLocker, não faça a carga.

1. Suba o código da `main` (SHA completo do último merge):
   ```bash
   cd ~/code/crm-schmid && git fetch origin && git rev-parse origin/main
   systemctl --user start crm-caddy
   ~/.local/state/crm/deploy/atualizar.sh <sha>
   ```
2. Carga da base de corretores (uma vez). Ela copia o banco inteiro e depois migra até a última
   revisão:
   ```bash
   systemctl --user stop crm-api
   # feche qualquer conexão com crm_base_corretores_dados (psql, app de dev, DBeaver)
   ~/.local/state/crm/deploy/carregar_dados.sh crm_base_corretores_dados
   systemctl --user start crm-api
   ```
   O script recusa a carga se `crm_producao` já tiver inquilinos ou usuários, ou se houver
   conexões abertas. Ele imprime só as contagens por tabela da origem e do destino; confira se
   batem.
3. Conferência da cópia (só leitura; contagem e hash das chaves primárias, sem dado pessoal).
   Rode nos dois bancos com o mesmo papel e compare:
   ```bash
   cd ~/code/crm-schmid-dados/scripts
   psql -h ~/.local/run/postgresql -X -d crm_base_corretores_dados -f conferir_copia.sql > /tmp/origem.txt
   psql -h ~/.local/run/postgresql -X -d crm_producao -f conferir_copia.sql > /tmp/copia.txt
   diff /tmp/origem.txt /tmp/copia.txt; rm -f /tmp/origem.txt /tmp/copia.txt
   ```
   O diff só pode mostrar `alembic_version` (hash diferente) e as tabelas criadas pelas
   migrações novas, com 0 linhas (por exemplo `auditoria_revisao` e `auth_*`). Qualquer outra
   diferença: não siga e apague `crm_producao`.
4. Entre no CRM com cada um dos 3 usuários copiados e cadastre o 2FA no primeiro login.
5. Validação na tela, antes de liberar para a equipe:
   - total de corretores e filtro por seguradora;
   - três fichas conhecidas: vínculos, tags e selo "Sem SUSEP";
   - fila de revisão: as abertas batem e os resolvidos não voltam;
   - contatos e interações;
   - próxima visita considerando os feriados de Vitória;
   - exportação Excel;
   - login do gestor com 2FA; usuários `@sistema.invalid` sem acesso;
   - as 6 solicitações de inativação;
   - auditoria registrada ao abrir uma ficha.
6. Depois de validar, `crm_base_corretores_dados` fica só leitura e depois é apagado
   (`dropdb -h ~/.local/run/postgresql crm_base_corretores_dados`).

## 7. Atualização (depois de cada merge na `main`)

```bash
~/.local/state/crm/deploy/atualizar.sh <sha-completo-da-main>
```

O script faz, nesta ordem:

1. recusa um SHA que não seja da `main`;
2. monta o release em `releases/<sha>` (backend com `uv sync --locked`, front com `pnpm build`);
3. grava o `pg_dump` cifrado em `backup/antes-<data>-<sha>.dump.age` (guarda os 5 últimos);
4. roda `alembic upgrade head`. Se falhar, para aqui e a versão anterior segue no ar;
5. troca o symlink `current`, reinicia a `crm-api` e confere `http://127.0.0.1:8080/api/health`;
6. se o health falhar, volta o symlink para o release anterior e reinicia.

O banco não desce (expand/contract). Para voltar o código, rode o `atualizar.sh` com o SHA
anterior; ele reaproveita o release, se ainda existir, e pula a migração com aviso quando o banco
está numa revisão que esse release não conhece. Se mudar algo em `deploy/local`, rode o
`instalar.sh` de novo e depois `systemctl --user restart crm-caddy crm-api`.

**Primeiro deploy com o pacote Zurich (spec 036):** rode o `instalar.sh` **antes** do
`atualizar.sh`. A cópia antiga do `atualizar.sh` não leva `bots/zurich` para o release e o
`uv sync --locked` falha (a versão no ar não é afetada).

## 8. Backup e restauração

- O `crm-backup.timer` roda o `backup.sh` todo dia às 12:30. Se o notebook estiver desligado
  nesse horário, ele roda no próximo boot. O backup vai para
  `~/.local/state/crm/backup/AAAA-MM-DD.dump.age` (guarda 7 cópias).
- Os documentos do cadastro (`~/.local/state/crm/uploads`, spec 017g) vão num backup cifrado
  próprio, com a mesma chave: `backup/AAAA-MM-DD.uploads.tar.age` (guarda 7). A cópia para o
  Google Drive leva só o dump; os uploads vão para o HD externo junto com a pasta `backup/`.
- As provas de coleta da Justos (`~/.local/state/crm/justos-prova`, spec 053) vão em outro, do mesmo
  jeito: `backup/AAAA-MM-DD.provas.tar.age` (guarda 7), também sem cópia no Google Drive.
  Se só elas falharem, o dump segue para o Google Drive e o serviço marca falha no fim.
- Rodar na hora: `systemctl --user start crm-backup.service`.
- Ver a última execução: `journalctl --user -u crm-backup -n 5`.
- Cópia fora do notebook: com o Google Drive para computador aberto, crie a pasta de destino e grave o caminho
  Windows em uma linha e o backup diário copia o arquivo cifrado para lá (guarda 30):
  `echo 'G:\Meu Drive\backups_schmid' > ~/.config/crm/backup-destino-windows`.
  Se o Drive estiver fechado, o backup local fica feito e o serviço marca falha no journal.
- Copie também para o HD externo com o `backup-hd.sh` de sempre.

O timer opcional `crm-teste-restauracao.timer` agenda o ensaio para domingo às 13h30,
com recuperação do horário perdido e limite de 30 minutos. O ensaio usa as travas
do backup e da atualização. Envia um dump novo diretamente ao banco descartável
`crm_restauro_teste`, com acesso fechado aos papéis da aplicação. Confere a revisão
Alembic e imprime apenas as contagens de inquilinos, usuários, corretores e provas da Justos.
Depois do dump, copia a pasta das provas e dá um resultado separado para elas. Reprova se alguma
mudou de conteúdo ou não pôde ser lida. Prova que o índice cita e não está no disco só é contada
em `provas_perdidas`, também no resumo da rodada: traga o arquivo de um backup anterior com
`restaurar.sh --provas`.

O banco é removido ao final. Se uma interrupção impedir a limpeza, o ensaio seguinte
recupera o destino pela marca no comentário. Um banco sem a marca exige inspeção
manual. Consulte a rodada “teste semanal de restauração” no histórico do Backup em
`/robos` ou o journal de `crm-teste-restauracao.service`. O ensaio verifica o dump
lógico recém-gerado. Para verificar a decifragem de um arquivo guardado, use o
procedimento manual abaixo.

Para restaurar, use sempre um banco **novo**, com a chave privada vinda do pendrive. Os papéis do banco
não vão no backup: confira antes que todos existem no cluster, inclusive o `crm_robo` (seção 2.1).

```bash
~/.local/state/crm/deploy/restaurar.sh ~/.local/state/crm/backup/AAAA-MM-DD.dump.age \
  /caminho/no/pendrive/crm-backup.key crm_restaurado_teste
```

O script imprime as contagens por tabela. Para o teste de restauração, confira e apague o banco
(`dropdb -h ~/.local/run/postgresql crm_restaurado_teste`).

O dump e o tar dos uploads são gerados em momentos diferentes. O tar exclui a quarentena
e segue se um arquivo desaparecer durante a leitura. Depois da restauração, rode novamente
o expurgo para remover arquivos órfãos. Documentos enviados ou removidos entre as duas
capturas podem ficar ausentes no tar mesmo quando o dump contém seu registro.

Os uploads voltam sempre num diretório **novo**:

```bash
~/.local/state/crm/deploy/restaurar.sh --uploads ~/.local/state/crm/backup/AAAA-MM-DD.uploads.tar.age \
  /caminho/no/pendrive/crm-backup.key /tmp/uploads-restaurados
```

Para usar na produção, pare a `crm-api`, troque `~/.local/state/crm/uploads` pelo
`uploads/` restaurado e rode `uv run python -m app.cadastros.expurgo` (a exclusão por retenção é
refeita depois de restaurar, regra 16 da spec 017). O teste automático está em
`backend/tests/test_backup_uploads.py`.

As provas da Justos voltam do mesmo jeito, com o SHA-256 de cada arquivo conferido:

```bash
~/.local/state/crm/deploy/restaurar.sh --provas ~/.local/state/crm/backup/AAAA-MM-DD.provas.tar.age \
  /caminho/no/pendrive/crm-backup.key /tmp/provas-restauradas
```

Copie os arquivos para `~/.local/state/crm/justos-prova` preservando a data (`cp -an`): o prazo de
5 anos de um arquivo fora do índice conta por ela.

Para trocar a produção por um backup, siga esta ordem:

1. `systemctl --user stop crm-api`;
2. restaure em `crm_restaurado`;
3. renomeie os bancos com `psql -h ~/.local/run/postgresql -d postgres`:
   `ALTER DATABASE crm_producao RENAME TO crm_producao_velho;` e depois
   `ALTER DATABASE crm_restaurado RENAME TO crm_producao;`;
4. `systemctl --user start crm-api` e valide no CRM;
5. só então apague o `crm_producao_velho`.

## 9. Operação

- Estado: `systemctl --user status crm-api crm-caddy crm-cloudflared crm-postgres`.
- Logs: `journalctl --user -u crm-api -u crm-caddy -u crm-cloudflared --since today`. O Caddy
  registra só o método, o caminho sem a query string, o status e o IP truncado. Ele não registra
  corpo nem cabeçalhos. Nunca ligue `--loglevel debug` no cloudflared.
- IP real: o Caddy só confia no `127.0.0.1` (o cloudflared) e repassa o `Cf-Connecting-IP` como
  o único valor do `X-Forwarded-For`. O backend o aceita porque `TRUSTED_PROXY=127.0.0.1`.
- Notebook desligado, suspenso ou sem internet deixa o CRM fora do ar. Esse risco foi aceito na
  Fase 1.

## 10. Coleta automática do Bradesco (spec 016)

- Uma vez: abra o Chrome do Bradesco com depuração (perfil `chrome-bradesco`, porta 9223), entre no portal e deixe o gerenciador de senhas do Chrome salvar o login. O coletor nunca lê nem digita senha; ele só clica para o Chrome preencher.
- Crie `~/.config/crm/bradesco.env` (fora do git, `chmod 600`) com `CRM_BRADESCO_EMPRESA=<código da empresa no Prêmio Aceito>` e `CRM_BRADESCO_VINCULO=<nome da corretora em "Lista de vínculos">` (o coletor clica em Acessar nela quando a sessão volta sem vínculo). Com mais de um inquilino, acrescente `CRM_TENANT=<uuid>`.
- O `instalar.sh` instala `bradesco.sh`, o coletor, o atalho `~/.local/bin/crm-bradesco-atualizar` e os timers:
  - `crm-bradesco.timer`: dias úteis às 09:00 e 14:00; do dia 28 ao dia 5, também no fim de semana (09:00 e 14:00) e todo dia às 18:30.
  - `crm-bradesco-pedidos.timer`: a cada 2 min atende o botão "Atualizar do Bradesco agora" e, se a sessão caiu, tenta de novo a cada 15 min até 18h.
  - `crm-bradesco-sessao.timer` (spec 022): a cada 10 min (minuto 5), 24h por dia, roda `bradesco.sh manter`. Ele abre a home da área logada no mesmo Chrome, não baixa nada e bate o batimento do robô `bradesco`.
- Robustez (spec 022):
  - erro de rede ou do portal (`net::ERR_*`, timeout, aba fechada, HTTP 5xx, elemento nulo) refaz a fonte até 3×, com esperas de 30 s e 120 s; o journal mostra `tentativas do coletor: mapa=N pa=N`;
  - abas: o coletor fecha toda aba que abre (inclusive popups), no sucesso, no erro e no SIGTERM; se não sobrar nenhuma, deixa uma `about:blank` para o Chrome não fechar. No início fecha toda aba da instância dedicada (porta 9223, perfil `chrome-bradesco`), de qualquer site; com `CRM_BRADESCO_CDP` em outra porta não faz faxina. Abas em URL de login (NetIQ/SSO) sempre ficam. Um segundo coletor rodando ao mesmo tempo sai com erro sem tocar em nada. Com a sessão caída (`--so-conferir`) as abas do portal ficam, para não atrapalhar o seu login. A tela de login/2FA não fica mais aberta: abra o portal numa aba nova para logar;
  - sessão caída: relogin pelo autofill do Chrome, até 2 tentativas com 2 min entre elas. Token, captcha ou troca de senha param na hora e o aviso traz o motivo (`token`/`captcha`/`senha`/`desconhecido`). Sessão "meio logada" (cabeçalho logado com "NOME NÃO ENCONTRADO"/"Nenhum conteúdo localizado") força a saída para abrir o login e segue o relogin; se não passar, o motivo é `sessao_meia`. Sem "Sair" no DOM (ou na página "Acesso Proibido"), o coletor abre `https://wwwn.bradescoseguros.com.br/AGLogout` e depois a home, que abre o login do NetIQ. O `manter` (10 min) relogina sozinho, no máximo 1 vez a cada 30 min enquanto a sessão estiver caída (carimbo de tempo na marca `sessao_caiu`); captcha, token ou troca de senha gravam o motivo na marca e só voltam a tentar depois que você logar (a marca some), com um único aviso no Telegram; sem motivo humano, a 3ª falha seguida de relogin (em qualquer modo) também para o relogin, com um aviso ("relogin automático parou depois de 3 tentativas"), até você logar;
  - login que falhou deixa um print em `~/.local/state/crm/robo-falhas/bradesco-<data>/` (pasta 0700, apagado depois de 30 dias);
  - os modos dividem a trava `~/.local/state/crm/bradesco/trava`: o segundo espera até 15 min e, sem ela, sai sem erro com "adiada" no journal.
- Mapa de Produção sem dados ("não há relatórios disponíveis") é pulado: o resto é importado e a coleta fica `concluida` com `"mapa": "sem_dados"` no resumo. Erro real no Mapa também importa o resto (`"mapa": "erro"`, com issue, aviso e diagnóstico); não há situação parcial. Sem o Mapa, o acumulado do Metas não é atualizado nessa coleta.
- Manual: `crm-bradesco-atualizar`. Log: `journalctl --user -u crm-bradesco -u crm-bradesco-pedidos -u crm-bradesco-sessao`.
- Os downloads ficam em `C:\Users\user\Downloads\crm-bradesco` e são apagados depois de 30 dias.

## 11. Robô Excelsior (spec 017i, F4a) — desabilitado por padrão

- O robô roda num processo próprio (`app.robos.excelsior`), com Chromium headless e sem sessão salva. Ele preenche as 3 etapas do cadastro e **para antes de "Finalizar"**; o clique só chega na F4b, depois do "Confirmar envio" do gestor.
- O `instalar.sh` **não** instala nem habilita `crm-robo-excelsior.service`. Não ligue antes da F4b e do canário.
- Navegador (uma vez, sem sudo): `cd ~/.local/state/crm/current/backend && uv run playwright install chromium`.
- Segredos em `~/.config/secrets/crm-robo.env` (`chmod 600`): `MIGRATION_DATABASE_URL` (papel `crm_owner`) e `EXCELSIOR_URL`. Fora de `APP_ENV=production` a URL só pode ser loopback (página falsa); qualquer requisição para fora do loopback é abortada. Para o site real, `APP_ENV=production` precisa estar no mesmo arquivo, e a URL precisa ser https.
- Quando for a hora (com ok do gestor):
  ```bash
  sed -e "s|@RAIZ@|${CRM_RAIZ:-$HOME/.local/state/crm}|g" deploy/local/crm-robo-excelsior.service > ~/.config/systemd/user/crm-robo-excelsior.service
  systemctl --user daemon-reload && systemctl --user start crm-robo-excelsior.service
  ```
  Desligar é imediato: `systemctl --user stop crm-robo-excelsior.service`. Log (só ids e situação): `journalctl --user -u crm-robo-excelsior`.
- Rodada única, para testar: `uv run python -m app.robos.excelsior --uma-vez`.

### 11.1 Finalizar e canário (spec 017j, F4b) — também desabilitados

- O mesmo worker processa as execuções `finalizar` criadas pelo "Confirmar envio" do gestor. Antes de abrir o navegador e de novo antes do clique ele recheca hash, status do par, envio real e canário; grava a intenção de clique e só então clica. Sem protocolo claro, o par vai para `envio_indeterminado` e só o gestor reconcilia. O robô nunca reenvia sozinho.
- `envio_real_ativo` começa desligado e só o gestor liga, em Cadastros → Configuração (versionado e auditado). Desligar vale na hora e cancela a fila que ainda não clicou.
- Canário: `crm-robo-canario.service` + `crm-robo-canario.timer` (dias úteis 08:00). Confere os seletores sem digitar nem clicar. Em falha, cancela a fila e bloqueia preparar e finalizar até um canário verde. Rodada manual: `uv run python -m app.robos.canario`. Para instalar (com ok do gestor), o mesmo `sed` acima com os dois arquivos e `systemctl --user enable --now crm-robo-canario.timer`.

## 12. Robô Suhai (spec 027) — desabilitado por padrão

- Processo próprio (`app.robos.suhai`), Chromium headless, sem sessão salva. Abre o formulário público da Suhai (Pipefy), confere o schema da página com o esperado, preenche e **para antes de "Enviar Cadastro"**. No preparo não anexa nada: escolher o arquivo já sobe para o Pipefy. A prévia lista os anexos (nome, tamanho, SHA-256); os bytes ficam em `$CRM_RAIZ/robo-anexos/<execução>/` por 24 h.
- O `instalar.sh` **não** instala nem habilita `crm-robo-suhai.service`.
- Segredos em `~/.config/secrets/crm-robo.env` (o mesmo dos outros robôs): `SUHAI_URL` (endereço do formulário público). Fora de `APP_ENV=production` a URL só pode ser loopback (página falsa).
- Antes de ligar: em Cadastros → Configuração → Suhai, preencha os valores fixos `como_conheceu` (`Assessoria`), `assessoria_nome` (exatamente como aparece na lista do site) e `assessoria_email`. Sem eles o preparo para com `config_incompleta`. O e-mail da assessoria fica só nessa config no banco.
- Envio: só depois do "Confirmar envio" do gestor, com `envio_real_ativo` ligado e canário verde. O robô anexa os bytes guardados, clica em "Enviar Cadastro" e só deixa a gravação (`submitPublicForm`) sair depois de comparar os campos com a prévia e gravar a intenção. Desafio de captcha ou nenhuma resposta em 30 s: execução `abortada`, nada enviado, e o envio manual pela prévia fica liberado (o robô nunca resolve captcha). Sem protocolo claro depois da gravação: `envio_indeterminado`, nunca reenvia.
- Canário: dentro do próprio worker, 1x por dia útil. Abre a página e compara o schema (campos, tipos, obrigatórios, "Assessoria" e o nome da assessoria da config); não digita nem clica.
- Quando for a hora (com ok do gestor):
  ```bash
  sed -e "s|@RAIZ@|${CRM_RAIZ:-$HOME/.local/state/crm}|g" deploy/local/crm-robo-suhai.service > ~/.config/systemd/user/crm-robo-suhai.service
  systemctl --user daemon-reload && systemctl --user start crm-robo-suhai.service
  ```
  Desligar: `systemctl --user stop crm-robo-suhai.service`. Log (só ids, situação e tempos): `journalctl --user -u crm-robo-suhai`.
- Rodada única, para testar: `uv run python -m app.robos.suhai --uma-vez`.

## 13. Robô Bradesco de cadastro (spec 028) — desabilitado por padrão

- Processo próprio (`app.robos.bradesco_cadastro`), Chromium headless **sem perfil salvo**. Não usa nem toca no robô de coleta (`chrome-bradesco`, `crm-bradesco*.service`, sessão logada). Abre o "Seja um corretor" público (`#/credenciamento` → `#/lista-sucursal` → `#/pessoa-juridica`), preenche empresa, contato, endereço, banco, proposta, Simples e cada sócio (e cancela o painel do sócio), marca a declaração e **para antes de "Validar"**.
- No preparo a trava de rede barra `save-file/`, `cadastro/pj/`, `cadastro/pf/`, `cancelar-wf/`, `cadastro/detalhar/` e `captcha-google/`: nada é anexado nem gravado no Bradesco. A prévia lista os anexos (tipo do Bradesco, nome, tamanho, SHA-256); os bytes ficam em `$CRM_RAIZ/robo-anexos/<execução>/` por 24 h.
- O `instalar.sh` **não** instala nem habilita `crm-robo-bradesco-cadastro.service`.
- Segredos em `~/.config/secrets/crm-robo.env` (o mesmo dos outros robôs): `BRADESCO_CADASTRO_URL` (endereço público do "Seja um corretor"). Fora de `APP_ENV=production` a URL só pode ser loopback (página falsa).
- Antes de ligar: em Cadastros → Configuração → Bradesco, preencha os valores fixos `sucursal_codigo` (`617`), `sucursal_nome`, `sucursal_segmento` (`CORPORATE_MERCADO`, resposta "Não" à agência), `sucursal_uf`, `sucursal_cidade` e a tabela `proposta_por_foco` (foco do pedido → produtos do Bradesco). Opcionais: `bancos_duplicados`, `sondagem_hora` (padrão `10:00`), `sondagem_max_dia` (padrão 30) e `sondagem_conclui_sozinha` (padrão `false`, fase assistida).
- Envio: só depois do "Confirmar envio" do gestor, com `envio_real_ativo` ligado e canário verde. O robô anexa os bytes guardados, salva os sócios, clica em "Validar", confere a tela de validação, grava a intenção e só então clica em "Salvar" (um único `cadastro/pj/`). O protocolo da tela (`PROTOCOLO - N.`) vai para o par. Sem confirmação: `envio_indeterminado`, nunca reenvia; o worker sonda o CNPJ aos 5 e aos 30 min para ajudar a reconciliação humana.
- Sondagem: 1x por dia útil, depois de `sondagem_hora`, até `sondagem_max_dia` consultas por tenant, para cada par `enviado`. Só o passo 2 (CNPJ → Avançar), nunca o acompanhamento com captcha. "Em andamento" fica só no selo do par; "já cadastrado" avisa o gestor (ou conclui sozinho, com `origem = robo`, se `sondagem_conclui_sozinha` estiver ligada); "livre" avisa. HTTP 429 para as sondagens do dia.
- Canário: dentro do próprio worker, 1x por dia útil. Abre `#/credenciamento`, confere a página, os JSONs (sucursais, bancos, Simples) e o contrato do bundle `main.<hash>.js` (ids, `formControlName`, tipos de documento, caminhos e textos); não digita nem clica.
- Quando for a hora (com ok do gestor):
  ```bash
  sed -e "s|@RAIZ@|${CRM_RAIZ:-$HOME/.local/state/crm}|g" deploy/local/crm-robo-bradesco-cadastro.service > ~/.config/systemd/user/crm-robo-bradesco-cadastro.service
  systemctl --user daemon-reload && systemctl --user start crm-robo-bradesco-cadastro.service
  ```
  Desligar: `systemctl --user stop crm-robo-bradesco-cadastro.service`. Log (só ids, situação, motivo e tempos): `journalctl --user -u crm-robo-bradesco-cadastro`.
- Rodada única, para testar: `uv run python -m app.robos.bradesco_cadastro --uma-vez`.

## 14. Robô Zurich (spec 036) — só preparação documental, desabilitado por padrão

- Processo próprio (`app.robos.zurich`). O preparo não usa navegador; o canário diário abre só a página pública da Zurich, com `APP_ENV=production`, sem preencher nada. Confere pedido e documentos com a IA e gera prévia documental ou pendências. O envio à Zurich é impossível até a homologação: trava no banco, na API e na tela.
- O `instalar.sh` **não** instala nem habilita `crm-robo-zurich.service`. Com o serviço parado, o disparo é recusado (`robo_parado`).
- Segredos em `~/.config/secrets/crm-robo.env` (o mesmo dos outros robôs): `MIGRATION_DATABASE_URL` e `ANTHROPIC_API_KEY`.
- Antes de ligar: em Cadastros → Configuração → Zurich, preencha `zurich.dados` com `solicitante_nome`, `solicitante_telefone` e `produto`. Só dados da assessoria; dado de corretora ali é ignorado.
- Rodada única: `uv run python -m app.robos.zurich --uma-vez --habilitar-ia`.

## 15. Robô Youse (spec 038) — desabilitado por padrão

- Processo próprio (`app.robos.youse`), usando uma aba própria no navegador já autenticado da vistoria (spec 030; nunca digita senha, nunca resolve captcha e só fecha a aba que abriu). Abre `/corretoras/cadastro`, consulta a disponibilidade do CNPJ, preenche os campos, lê os valores de volta, tira os prints e **para antes de "PRÓXIMO"** (com trava de rede que aborta qualquer `mutation`, upload e `PUT`). Se aparecer caixa de aceite (`term` ou `policy`), para com `termo_na_tela`. O envio real à Youse fica bloqueado no banco, na API e na tela até a homologação.
- O `instalar.sh` **não** instala nem habilita `crm-robo-youse.service`. Com o serviço parado, o disparo é recusado (`robo_parado`).
- Segredos em `~/.config/secrets/crm-robo.env` (o mesmo dos outros robôs): `MIGRATION_DATABASE_URL` (papel `crm_owner`) e, opcionalmente, `YOUSE_URL` (fora de `APP_ENV=production` a URL só pode ser loopback, para a página simulada).
- Canário: dentro do próprio worker, 1x por dia útil. Abre `/corretoras/cadastro` em modo somente leitura e confere sessão e campos, sem digitar nem clicar; sem login na Youse, avisa sem cancelar a fila.
- Quando for a hora (com ok do gestor):
  ```bash
  sed -e "s|@RAIZ@|${CRM_RAIZ:-$HOME/.local/state/crm}|g" deploy/local/crm-robo-youse.service > ~/.config/systemd/user/crm-robo-youse.service
  systemctl --user daemon-reload && systemctl --user start crm-robo-youse.service
  ```
  Desligar: `systemctl --user stop crm-robo-youse.service`. Log (só ids, situação, motivo e passo): `journalctl --user -u crm-robo-youse`.
- Rodada única, para testar: `uv run python -m app.robos.youse --uma-vez`.

### Resumo diário do gestor

O timer `crm-resumo-diario.timer` roda de segunda a sexta às 08:05 de São Paulo.
A CLI pula os feriados do calendário do CRM. Para conferir o texto localmente,
rode `python -m app.cli resumo-diario --tenant UUID --dry-run` com a configuração do CRM.

O serviço carrega `DATABASE_URL` (papel `crm_app`) e `MIGRATION_DATABASE_URL`
(papel `crm_owner`) dos arquivos da API e dos robôs, e usa o mesmo bot e chat dos
avisos dos robôs. Para mandar a outro chat, crie `~/.config/secrets/crm-resumo-diario.env`
(modo 0600) com `TELEGRAM_CHAT_ID`. O resumo usa uma sessão temporária de gestor ativo,
priorizando quem tem permissão de edição de Metas para ler os totais da equipe.

A marca por tenant e data fica no `StateDirectory` da unit. Na CLI avulsa,
usa `STATE_DIRECTORY` ou `XDG_RUNTIME_DIR`. Uma tentativa com erro no Telegram
mantém a marca do dia porque o destino pode ter aceitado a mensagem.
O `instalar.sh` instala as units sem habilitar. O texto traz o realizado do mês:
confira quem lê o chat e só então rode `systemctl --user enable --now crm-resumo-diario.timer`.

## Expurgo diário LGPD

Dados bancários dos pedidos: 5 anos depois do último par (pedido com par concluído e todos
finais); sem par concluído, 12 meses depois do último movimento.

O instalador copia as unidades sem habilitar o timer. Depois de atualizar o backend
e aplicar a migração 0081, rode a simulação como usuário do serviço.

```bash
~/.local/state/crm/deploy/expurgo.sh --dry-run
```

Confira as contagens com o responsável. A simulação desfaz a transação e preserva
o disco. Documentos contam linhas, arquivos contam os anexos presentes e órfãos
incluem a quarentena vencida. Prints e histórico contam pastas, MetLife conta pares.
`provas_justos` conta linhas do índice com mais de 5 anos e `arquivos_prova`, os arquivos delas.
Só depois da aprovação, habilite com `systemctl --user enable --now crm-expurgo.timer`.
O horário é 03h40 local. Uma execução perdida pode começar logo na ativação.

Consulte `journalctl --user -u crm-expurgo.service` e o batimento `expurgo`.
Se houver falhas de disco, o comando retorna 1 e algumas linhas já podem ter sido
apagadas. Confira permissões e espaço, corrija a causa e repita a simulação.
Arquivos sem linha entram na reconciliação após uma hora.

## Leitura dos portais (spec 043)

O `instalar.sh` copia `crm-leitura-portais.timer`, mas não habilita. Antes de ligar uma
seguradora, rode `leitura-portais --dry-run` nela e confira as contagens.

1. Em `~/.config/secrets/crm-robo.env`, liste as seguradoras ligadas:
   `CRM_LEITURA_PORTAIS=youse,suhai,justos,ezze,zurich`. Sem a linha, todas ficam desligadas.
2. `systemctl --user enable --now crm-leitura-portais.timer`

Roda em dias úteis às 07:30, com segunda chance às 10:30. O robô entra pelo login salvo no Chrome
dos portais; captcha, código ou senha vencida param a leitura e geram aviso. Para desligar uma
seguradora, tire-a da linha; para desligar tudo, `systemctl --user disable --now
crm-leitura-portais.timer`.

## Coleta da produção da Youse (spec 059)

O `instalar.sh` copia `crm-youse-coleta.timer`, mas não habilita. O `crm-robo.env` precisa de
`MIGRATION_DATABASE_URL`; o `CRM_TENANT` vem do `tenant.conf` abaixo.

O `crm-robo.env` não tem `CRM_TENANT`. Antes de ligar, crie o complemento de cada serviço que usa
`--tenant` (`crm-youse-coleta`, `crm-ezze-gravar` e `crm-receita-semanal`), com o mesmo valor da
leitura dos portais, e rode `systemctl --user daemon-reload`:

```ini
# ~/.config/systemd/user/<serviço>.service.d/tenant.conf
[Service]
Environment=CRM_TENANT=<uuid>
```

Nos ensaios à mão, defina antes `export CRM_TENANT=<uuid>` no mesmo terminal.

- Ensaiar (não grava número nem conta tentativa; se a sessão caiu, gasta o login do dia):
  ```bash
  systemd-run --user --wait --pipe -p KillMode=mixed -p TimeoutStopSec=2min \
    -p EnvironmentFile=$HOME/.config/secrets/crm-robo.env -E APP_ENV=production -E CRM_TENANT -E PATH="$PATH" \
    -p WorkingDirectory=$HOME/.local/state/crm/current/backend \
    /bin/sh -c 'exec .venv/bin/python -m app.cli youse-coleta --tenant "$CRM_TENANT" --dry-run'
  ```
- Ligar, só depois de conferir o ensaio mês a mês com o portal:
  `systemctl --user enable --now crm-youse-coleta.timer`
- Desligar: `systemctl --user disable --now crm-youse-coleta.timer`
- Rodar à mão (grava): `systemctl --user start crm-youse-coleta.service`
- Última execução: `journalctl --user -u crm-youse-coleta` (só códigos, meses e situações).

Roda em dias úteis às 11:45, com segunda chance às 15:45. Horário perdido com o notebook desligado
não é recuperado.

## Coleta da produção da Ezze (spec 060)

O `instalar.sh` copia as units e não habilita o timer. O gravador (`crm-ezze-gravar.service`) roda
sozinho depois do leitor e usa o `crm-robo.env` (`MIGRATION_DATABASE_URL`, Telegram) e o
`tenant.conf` com o `CRM_TENANT` (ver a coleta da Youse).

- Ensaiar (lê o portal e não grava nem avisa), com a sessão da Ezze aberta no Chrome dos robôs:
  ```bash
  cd ~/.local/state/crm/current/backend
  .venv/bin/python -m app.ezze.leitura --teto 60
  set -a; . ~/.config/secrets/crm-robo.env; set +a
  APP_ENV=production .venv/bin/python -m app.cli ezze-gravar --dry-run --tenant "$CRM_TENANT" \
    "$(ls -t ~/.local/state/crm/ezze-coleta/ezze_*.json | head -1)"
  ```
- Ligar, só depois de conferir o ensaio com o portal:
  `systemctl --user enable --now crm-ezze-coleta.timer`
- Desligar: `systemctl --user disable --now crm-ezze-coleta.timer`
- Rodar à mão (lê e grava): `systemctl --user start crm-ezze-coleta.service`. Conta como rodada
  agendada: avisa se falhar e, com o timer desligado, o /robos passa a mostrar atraso.
- Última execução: `journalctl --user -u crm-ezze-coleta -u crm-ezze-gravar` (só códigos e
  contagens).

Roda em dias úteis às 12:30. Horário perdido com o notebook desligado não é recuperado.

Carga histórica (leituras antigas, com período maior que o da rodada): um pacote por vez, **do mais
antigo ao mais novo pela data da coleta**, antes de haver no CRM coleta mais nova que eles. Ensaie
com `--dry-run` e depois repita sem ele:

```bash
cd ~/.local/state/crm/current/backend
set -a; . ~/.config/secrets/crm-robo.env; set +a
APP_ENV=production .venv/bin/python -m app.cli ezze-gravar --historico --dry-run \
  --tenant "$CRM_TENANT" <pacote.json>
```

Depois dela, a rodada diária confere de novo toda vigente carregada de leitura com mais de 7 dias;
se passar do teto de chamadas, sai "incompleta" e o resto fica para os dias seguintes.

## Conferência semanal na Receita

Toda segunda às 10h, `crm-receita-semanal` consulta de novo os CNPJs das corretoras PJ. Corretora
baixada, inapta, suspensa ou nula vira item na fila de revisão; o CRM não a inativa sozinho.
O `instalar.sh` copia as unidades, mas não habilita. O `crm-robo.env` precisa de
`MIGRATION_DATABASE_URL`, e o `CRM_TENANT` vem do `tenant.conf` (ver a coleta da Youse).

- Ligar: `systemctl --user enable --now crm-receita-semanal.timer`
- Desligar: `systemctl --user disable --now crm-receita-semanal.timer`
- Última execução: `systemctl --user status crm-receita-semanal.service` e
  `journalctl --user -u crm-receita-semanal` (só contagens).
- Posições do mapa (spec 049): com `CNEFE_ARQUIVO=<caminho do CSV do IBGE>` no `crm-robo.env`, a
  conferência recalcula no fim, se houver corretora do ES sem posição ou com endereço mudado. Sem
  a variável, não recalcula. Se o arquivo não existe no caminho, avisa e termina sem falha. Se existe
  mas é inválido ou está incompleto (outro formato, vazio, cortado, sem os 78 municípios), termina
  com falha: a consulta à Receita já foi gravada e as posições antigas ficam.

Se nenhuma consulta der certo, o serviço termina com falha e mantém as situações anteriores.
`nao_consultado` junto de `consultado` é falha parcial: essas ficam para a semana seguinte.
