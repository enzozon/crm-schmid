# Plano: notebook-servidor 24/7 e portal no domínio raiz (#216)

Hoje o CRM roda no notebook de desenvolvimento (Windows + WSL2), com as units de
`deploy/local/` (veja `deploy/local/README-local.md`). Este plano move a produção para um
notebook dedicado, ligado 24/7, sem mudar a arquitetura: mesmo WSL, mesmas units, mesmo túnel e
mesmo DNS. Ele também leva o portal para `tschmid.com.br`.

Legenda: **[Enzo]** compra, Windows, segredos, painel da Cloudflare e dados reais.
**[Orq]** o orquestrador e os agentes: código, PR, conferência de logs e roteiro. O orquestrador
nunca lê os segredos, nunca copia dados reais e nunca roda `sudo`.

## 1. Hardware mínimo [Enzo]

1. x86_64 (não ARM), 16 GB de RAM, SSD de 256 GB ou mais, TPM 2.0 (BitLocker).
2. Rede por cabo no roteador. O Wi-Fi serve só de reserva.
3. Nobreak de 600 VA ou mais para o roteador/ONT. A bateria do notebook já segura o notebook.
4. Na BIOS/app do fabricante: limite de carga da bateria em 60–80% (ligado na tomada 24/7) e,
   se houver, "ligar ao voltar a energia" (AC power recovery).
5. Windows 11 Pro, se possível: adia atualizações e tem a Área de Trabalho Remota.

## 2. Windows para 24/7 [Enzo]

1. BitLocker ligado no C: antes de qualquer dado real (`manage-bde -status`).
2. Energia, na tomada: suspender **Nunca**, hibernar **Nunca**. A tela pode desligar.
   Ao fechar a tampa, na tomada: **Nada a fazer**. Desligue a "inicialização rápida".
3. Windows Update: horário ativo das 06:00 às 23:00 (reinício só fora dele). No Pro, adie as
   atualizações de recursos. Depois de cada reinício, a seção 2.5 sobe tudo sozinho.
4. Login automático, obrigatório: o Chrome do Bradesco precisa da sessão interativa do usuário.
   - Use o Sysinternals **Autologon**: ele guarda a senha cifrada (LSA), não em texto.
   - Na mesma tarefa de logon, bloqueie a tela logo depois (`rundll32 user32.dll,LockWorkStation`).
     O Chrome e o CDP seguem rodando com a tela bloqueada.
   - Risco: quem pegar o notebook ligado entra só até a tela bloqueada. Desligado, o BitLocker
     protege o disco.
5. Agendador de Tarefas, duas tarefas:
   - **"WSL CRM boot"**: disparador "Ao iniciar o sistema", "Executar estando o usuário conectado
     ou não", ação `wsl.exe -d Ubuntu-24.04 --exec /bin/sh -c "sleep infinity"`. Ela sobe o
     Postgres, a API e o túnel antes do logon, por exemplo depois de um reinício do Update.
   - **"WSL CRM logon"**: a mesma ação, disparador "Ao fazer logon", mais o bloqueio da tela.
   - Teste a tarefa de boot: reinicie sem logar e abra o CRM pelo celular. Se o WSL não subir
     fora da sessão, fique só com a de logon. O Autologon cobre o caso.
6. Dentro do WSL: `/etc/wsl.conf` com `systemd=true`, e `sudo loginctl enable-linger enzozon`.
   Copie o `%UserProfile%\.wslconfig` do notebook atual: rede `mirrored`, da qual o CDP
   em 127.0.0.1 nas portas 9223 e 9224 e o robô Excelsior dependem, e o limite de memória.
7. Desligue o "Gerenciamento de energia" da placa de rede: "permitir desligar para economizar
   energia" desmarcado.

## 3. Instalação [Enzo roda o que pede sudo; Orq confere]

1. [Enzo] Ubuntu 24.04 no WSL. Com `sudo`: `apt install postgresql-16 git curl`, e pare o
   cluster do apt (`systemctl disable --now postgresql`), porque a produção usa o cluster do
   usuário em `~/.local/share/postgresql/16/data`.
2. [Enzo] `mise` (instalador oficial), `gh auth login` e clone em `~/code/crm-schmid`.
3. [Enzo] Cluster do usuário: `initdb` no caminho acima e socket em `~/.local/run/postgresql`,
   igual ao notebook atual (copie o `postgresql.conf` e o `pg_hba.conf` dele).
4. [Enzo] Papéis: `pg_dumpall --roles-only` no notebook atual, aplicado no novo. Os hashes de
   senha são segredo: o arquivo vai por pendrive e é apagado depois.
5. [Enzo] Segredos copiados do notebook atual, com `chmod 600`, sem passar por agente:
   `~/.config/secrets/crm-producao.env`, `crm-producao-migracao.env` e `crm-robo.env`, mais
   `~/.config/crm/` (`backup.age.pub`, `bradesco.env`, `backup-destino-windows`) e
   `~/.cloudflared/` (`cert.pem` e `<id>.json` do túnel `crm`).
6. [Enzo] `bash ~/code/crm-schmid/deploy/local/instalar.sh`. Ele instala caddy, cloudflared,
   age, uv, node e pnpm pelo `mise`, grava as units e cria o `crm_producao` vazio.
   **Não** habilite o `crm-cloudflared` ainda. O `instalar.sh` habilita os timers do Bradesco
   e do backup: desligue-os até o passo 4.6, senão o Bradesco roda em paralelo ao antigo:
   `systemctl --user disable --now crm-bradesco.timer crm-bradesco-pedidos.timer crm-bradesco-sessao.timer crm-backup.timer`.
7. [Enzo] Google Drive para computador logado (cópia diária do backup) e Chrome instalado.
8. [Enzo] Chrome do Bradesco: abra o perfil `chrome-bradesco` com `--remote-debugging-port=9223`
   (ou rode `crm-bradesco-atualizar`, que o abre pelo `garantir_chrome`). Entre no portal e salve
   o login no gerenciador de senhas. Se o Bradesco pedir token para o aparelho novo, resolva
   agora, não na janela de corte. Em `~/.config/crm/bradesco.env`, configure os dois caminhos
   para a pasta de downloads da conta do Windows no servidor, por exemplo:
   `CRM_BRADESCO_DL=/mnt/c/Users/Usuario/Downloads/crm-bradesco` e
   `CRM_BRADESCO_DL_WIN='C:\Users\Usuario\Downloads\crm-bradesco'`.
   Abra também o perfil dedicado `chrome-drive` com `--remote-debugging-port=9224` e autentique
   as sessões usadas pelos documentos legados e pela vistoria. Confira os dois perfis pelo WSL
   em `http://127.0.0.1:9223/json/version` e `http://127.0.0.1:9224/json/version`.
9. [Orq] Roteiro de conferência sem dados: `systemctl --user list-timers` e `pg_isready`.
   O `curl http://127.0.0.1:8080/api/health` só depois do passo 4.4: a API sobe no `atualizar.sh`.

## 4. Corte (janela de ~30 min, fora do expediente)

Ensaio antes [Enzo]: só `restaurar.sh` de um `.age` já existente (o backup diário) em
`crm_ensaio`, no notebook novo. Confira as contagens e apague o `crm_ensaio`. Não ensaie os passos
4.2 a 4.4: o 4.2 para a produção, e o `atualizar.sh` grava sempre no `crm_producao`.

1. [Orq] Anote o SHA da `main` em produção (`basename "$(readlink -f ~/.local/state/crm/current)"`) e avise a
   equipe do horário.
2. [Enzo] No notebook **antigo**, nesta ordem:
   - `systemctl --user stop crm-bradesco.timer crm-bradesco-pedidos.timer crm-bradesco-sessao.timer crm-robo-canario.timer`;
   - anote quais workers estavam habilitados e confirme com a equipe que os trabalhos em curso
     terminaram. Pare e desabilite os seis workers e o timer do canário:
     ```bash
     robos=(crm-robo-{bradesco-cadastro,excelsior,mapfre,suhai,youse,zurich}.service)
     systemctl --user disable --now "${robos[@]}" crm-robo-canario.timer
     systemctl --user stop crm-robo-canario.service
     systemctl --user show -p Id -p ActiveState "${robos[@]}" crm-robo-canario.service crm-robo-canario.timer
     ```
     Só siga se todos os seis workers, o serviço e o timer do canário estiverem em
     `ActiveState=inactive`;
   - pare também os oneshot que estiverem rodando:
     `systemctl --user stop crm-bradesco.service crm-bradesco-pedidos.service crm-bradesco-sessao.service`;
   - `systemctl --user stop crm-api`, para que nada mais escreva;
   - `systemctl --user is-active crm-api crm-bradesco crm-bradesco-pedidos crm-bradesco-sessao`
     precisa mostrar só `inactive` (ou `failed`); senão, não siga;
   - `systemctl --user start crm-backup.service`, que gera o `AAAA-MM-DD.dump.age` e o
     `AAAA-MM-DD.uploads.tar.age` em `~/.local/state/crm/backup/`.
3. [Enzo] Copie os dois `.age` para o notebook novo (pendrive ou `scp` na rede local). Os
   arquivos são cifrados; a chave privada vem do pendrive só para o passo 4.
4. [Enzo] No notebook **novo**:
   ```bash
   D=~/.local/state/crm/deploy; K=/caminho/no/pendrive/crm-backup.key
   $D/restaurar.sh <data>.dump.age $K crm_restaurado
   (. $D/comum.sh; contagens crm_producao)   # tem de vir tudo 0: o crm_producao novo está vazio
   psql -h ~/.local/run/postgresql -d postgres -v ON_ERROR_STOP=1 -c 'DROP DATABASE crm_producao' \
     -c 'ALTER DATABASE crm_restaurado RENAME TO crm_producao'
   R=~/.local/state/crm; $D/restaurar.sh --uploads <data>.uploads.tar.age $K $R/uploads-novos
   mv $R/uploads-novos/uploads $R/uploads && rmdir $R/uploads-novos   # uploads ainda não existe no novo
   $D/atualizar.sh <mesmo-sha-do-passo-1>     # monta o release; a migração não muda nada
   ```
   Confira as contagens que o `restaurar.sh` imprime contra as do banco antigo. Rode o expurgo (README-local.md, seção 8).
5. [Enzo] Túnel, o **mesmo** túnel `crm`, sem mudar o DNS:
   - no antigo: `systemctl --user disable --now crm-cloudflared`;
   - só então, no novo: `systemctl --user enable --now crm-cloudflared`.
   - Nunca deixe os dois conectados ao mesmo tempo. A Cloudflare dividiria o tráfego entre dois
     bancos diferentes.
   - Alternativa (túnel novo): `cloudflared tunnel create crm2` e
     `cloudflared tunnel route dns -f crm2 crm.tschmid.com.br` (e o `hero-api`). Ela regrava o
     CNAME. Só vale a pena se o `<id>.json` antigo tiver se perdido.
6. [Enzo] No novo, ligue os timers desligados no passo 3.6:
   `systemctl --user enable --now crm-bradesco.timer crm-bradesco-pedidos.timer crm-bradesco-sessao.timer crm-backup.timer`.
   Instale as units dos workers habilitados no antigo que ainda faltarem (veja as seções dos
   robôs no README-local.md). Habilite e inicie apenas os workers e o timer do canário
   anotados no passo 4.2.
7. [Orq + Enzo] Rode o checklist da seção 5. Se estiver verde, o corte terminou.

**Rollback** (até a primeira escrita relevante no novo, de preferência na mesma janela):
1. no novo: `systemctl --user disable --now crm-cloudflared` e `stop crm-api`;
2. no antigo: `systemctl --user enable --now crm-cloudflared`, depois
   `start crm-api`, reabilite os timers e restaure os workers anotados no passo 4.2.
   Antes de ligá-los no antigo, pare e desabilite os workers e o timer do canário no novo.
O banco antigo ficou intacto (API parada antes do backup). O que foi gravado no novo depois do
corte se perde. Se o rollback vier depois de horas de uso, faça o caminho inverso (backup do
novo, restauração no antigo) em vez de só trocar o túnel.

O notebook antigo fica com tudo parado (`disable`) por 2 semanas e só então perde o
`crm_producao` e os segredos de produção. Antes disso, apague-os com `dropdb` e `rm` [Enzo].

## 5. Checklist pós-corte [Orq confere logs; Enzo confere telas]

1. `curl -s http://127.0.0.1:8080/api/health` e `https://crm.tschmid.com.br` pelo celular, fora
   da rede: Access, login e 2FA.
2. `curl -i https://hero-api.tschmid.com.br/api/publico/requisitos` dá 200, e um formulário do
   portal enviado de ponta a ponta.
3. `systemctl --user list-timers` com bradesco, pedidos, sessão e backup (e o canário, se instalado), todos com
   próxima execução.
4. Bradesco: `crm-bradesco-atualizar` termina sem erro (`journalctl --user -u crm-bradesco`), e o
   botão "Atualizar do Bradesco agora" é atendido em até 2 min.
5. Sessão: depois de 10 min, `crm-bradesco-sessao` bate o batimento.
6. Canário, só se foi instalado à mão no 4.6: `uv run python -m app.robos.canario` verde.
7. Backup: `systemctl --user start crm-backup.service` grava o `.dump.age` e o `.uploads.tar.age`,
   e a cópia aparece no Google Drive.
8. Tela **Saúde dos robôs**: todos os robôs com batimento recente e nenhum aviso aberto.
9. Aviso no Telegram (spec 022): force um motivo de teste e confira se a mensagem chega.
10. Reinicie o Windows sem tocar em nada. Em até 5 min o CRM volta e o Chrome do Bradesco abre na
    próxima rodada.

## 6. Monitoramento: servidor fora do ar

O aviso da spec 022 sai **do próprio servidor**. Se o notebook cair, ninguém avisa. Por isso é
preciso um vigia externo e gratuito:

1. [Enzo] Monitor HTTP externo (UptimeRobot ou Healthchecks.io; confira o plano gratuito atual)
   em `https://hero-api.tschmid.com.br/api/publico/requisitos`, a cada 5 min. É a única rota
   pública sem Access. Ela passa por túnel, Caddy, API e banco, então cobre o servidor inteiro.
   Configure o alerta no mesmo bot/chat do Telegram.
2. [Orq, tarefa separada] Batimento ativo, opcional: um timer de 5 min que faz `curl` num check
   do Healthchecks.io ("dead man's switch"). Ele avisa também quando a rota pública está de pé,
   mas os timers pararam. A URL do check é segredo e vai para o `~/.config/crm/`.
3. Defina quem atende o alerta fora do horário: reiniciar o notebook resolve a maior parte.

## 7. Portal no domínio raiz (`tschmid.com.br`)

O portal já é servido pela Cloudflare como Worker (`portal/wrangler.jsonc`). As páginas no
domínio raiz **não dependem do notebook**. Só os formulários (API em `hero-api`, pelo túnel)
dependem. Este passo pode ser feito antes, depois ou independente do corte.

1. [Enzo] DNS: no painel da Cloudflare, remova o A/CNAME de estacionamento da GoDaddy no apex e
   no `www`. **Não** toque em MX, SPF, DKIM, `_dmarc` e `autodiscover` do e-mail.
2. [Enzo] Worker `crm-schmid` > Settings > Domains & Routes > Custom Domain: adicione
   `tschmid.com.br` e `www.tschmid.com.br`. A Cloudflare cria o DNS e o certificado.
3. [Enzo] Redirect 301 (Rules > Redirect Rules), preservando caminho e query string:
   `www.tschmid.com.br/*` e `hero.tschmid.com.br/*` para `https://tschmid.com.br/${1}`.
   O `hero` continua com DNS, para o redirect funcionar.
4. [Enzo] Turnstile: no widget atual, acrescente os hostnames `tschmid.com.br` e
   `www.tschmid.com.br`. A site key não muda.
5. [Orq] Mesclar a PR #210 só depois de o passo 2 responder. Ela troca o canonical, o sitemap e
   o OG e aceita as origens tschmid, www e hero no CORS e no Turnstile. Depois, rodar o
   `atualizar.sh` com o SHA novo (o backend fica no notebook).
6. [Orq] Conferir: `curl -I https://www.tschmid.com.br/x` e `https://hero.tschmid.com.br/x`
   dão 301 para `https://tschmid.com.br/x`, um formulário enviado da raiz chega ao CRM, e o
   e-mail do Titan ainda entra e sai.
7. [Enzo] Search Console: propriedade de **domínio** `tschmid.com.br` (TXT pela Cloudflare),
   enviar `https://tschmid.com.br/sitemap.xml` e pedir indexação da home e de
   `/assessoria-de-seguros-vitoria-es`. Mantenha a propriedade do `hero` para ver a queda.
8. [Orq, depois de umas semanas] Remover a origem `hero` do backend, numa PR pequena.

## 8. Decisões que dependem do Enzo

1. Modelo do notebook, compra do nobreak e se vale o Windows 11 Pro.
2. Autologon + bloqueio de tela, aceitando o risco físico, ou manter o login manual depois de
   cada reinício (o Bradesco fica parado até alguém logar).
3. Mesmo túnel (recomendado) ou túnel novo.
4. Data da janela de corte e quem fica de plantão no rollback.
5. Serviço do monitor externo e quem recebe o alerta.
6. Quando apontar o domínio raiz e mesclar a PR #210.
