# Spec 063 — Login automático com código por e-mail (Justos e Youse)

- **Status:** rascunho
- **Issue:** #138
- **Tamanho (/maestro):** média
- **Autor / data:** agy — 2026-12-28

## Objetivo
Permitir que o robô leia automaticamente o código de acesso enviado por e-mail pela Justos e pela Youse para a caixa da empresa no Titan e o digite no portal, evitando que a coleta diária pare quando o Enzo não está disponível.

## Estado atual no código
- **Justos:** entra na tela `https://assessorias.justos.com.br/login` (`backend/app/cadastros/listas.py:44-48`) via `ler_na_aba` → `_ler` (`listas.py:583-628,636-667`) e `entrar(pagina)` (`listas.py:114-141`), usando apenas o preenchimento salvo do Chrome (`:-webkit-autofill`). Antes e depois do envio (`Enter`), `_conferir_desafio_login` (`listas.py:104-107`) e `motivo_login` (`listas.py:87-101`) detectam pedido de token/código/2FA e levantam `login_codigo`. Na coleta de produção (`backend/app/justos/coleta.py:35,141-148`), `"login_codigo"` está em `_RESOLVE_NA_TELA` e apenas avisa para resolver manualmente (`backend/app/justos/configuracao.py:32`, `backend/app/robos/fontes.py:34`).
- **Youse:** entra via `entrar_youse` (`backend/app/cadastros/listas.py:144-185`), usada na leitura de listas/vistoria (`backend/app/cadastros/vistoria.py:224-251`, `backend/app/cadastros/leitura_navegador.py:44-46`) e na coleta de produção (`backend/app/producao/youse_coleta.py:155-159`, `backend/app/producao/youse_coletor.py:165-198,332`). O coletor dispara com `pode_entrar=False`; ao receber `login_necessario`, o gravador reserva o login do dia e reexecuta com `--pode-entrar`. Se o portal exibir tela de código (com ou sem senha, `youse_coletor.py:181-185`), `motivo_login` levanta `login_codigo` e para. No robô de cadastro, o login automático segue bloqueado (`backend/app/robos/youse.py:625-633`).
- **Trava do Chrome:** `trava_chrome` (`backend/app/cadastros/listas.py:34,188-201`) usa `flock` exclusivo em `~/.local/state/crm/chrome-9224.trava` (espera padrão 600 s; falha `chrome_ocupado`). Compartilhada por `leitura_portais_cli` e `_renda_justos` (`backend/app/cadastros/leitura_portais.py:352,381`), `coletor.py` (`backend/app/justos/coletor.py:598`), `youse_coleta` (`backend/app/producao/youse_coleta.py:412`), `vistoria` (`backend/app/cadastros/vistoria.py:510`), `drive_legados` (`backend/app/cadastros/drive_legados.py:189`), `ezze` (`backend/app/ezze/leitura.py:743`) e robô de cadastro Youse (`backend/app/robos/youse.py:1634`, `espera=0`).
- **Reserva de um login por dia:** `_reservar_login` (`backend/app/cadastros/leitura_gravador.py:139-165`, reexportada em `listas.py:29`) grava `controle_leitura_portal.dia_login` no fuso `America/Sao_Paulo` e falha com `login_bloqueado` se já houve tentativa no dia. Na Youse, o bloqueio vale para todos os tenants via `pg_advisory_xact_lock(hashtext('crm.login.youse'))` (`leitura_gravador.py:141-151`). Falhas de `_BLOQUEIA_DIA` — incluindo `login_codigo` e `login_captcha` — bloqueiam novas tentativas no resto do dia via `pular()` (`leitura_gravador.py:39-42,102-110`, `leitura_portais.py:186`, `leitura_navegador.py:59-72`, `coleta.py:143,167-171`, `youse_coleta.py:158`).

## Regras de negócio
1. **Fluxo:** após reservar o login do dia e enviar usuário/senha via autofill (`t0` = instante do envio do formulário), se o portal pedir código (`login_codigo`), o robô aguarda a mensagem chegar por até **180 s** (polling a cada 5–10 s, respeitando o prazo restante da rodada antes de iniciar o login), preenche o código na tela uma única vez e segue a leitura/coleta. Se não chegar no prazo, para com `login_codigo`, avisa uma vez no Telegram e **não pede outro código nem tenta novo login no mesmo dia**.
2. **Modo só leitura estrito:** conexão apenas via IMAP (sem SMTP). Abrir somente `INBOX` com `EXAMINE` (somente leitura) e baixar cabeçalhos/corpo com `BODY.PEEK[]`. Nunca marcar como lida (`\Seen`), nunca mover, responder ou apagar.
3. **Filtro mínimo e autenticidade:** buscar somente mensagens com `SINCE` do dia e `INTERNALDATE`/`Date` posterior a `t0 - 1 min` (janela dos últimos minutos após o pedido), filtrando remetente exato/domínio oficial da Justos ou da Youse. Nunca listar nem baixar o restante da caixa. Conferir `From` e `Authentication-Results` (`spf=pass` e `dkim=pass` alinhados ao domínio esperado, ou ARC equivalente no encaminhamento). Em ambiguidade (>1 candidato), falha de autenticidade ou código fora do padrão numérico esperado: recusar e parar (`login_codigo`).
4. **Uso único e sigilo:** o código é usado uma única vez em memória e descartado após o envio; nunca aparece em log, banco de dados, print de tela, exceção ou aviso do Telegram.
5. **Credencial no WSL e revogação:** o Enzo digita a senha uma única vez em arquivo protegido no WSL fora do git (`~/.config/crm/email-codigos`, pasta `0700`, arquivo `0600`), lido apenas por um leitor/gravador isolado (nunca repassado ao processo do navegador). **Revogação no Titan:** Webmail → Configurações → Preferências → Segurança e Acesso → Autenticação em Dois Fatores → Gerenciar → Senha de Aplicativo → *Revogar acesso* (ou trocar senha da conta e desativar *Habilitar o Titan em outros apps*), além de apagar o arquivo no WSL.
6. **Documentação oficial do Titan (`https://support.titan.email`):**
   - **Confirmado:** há suporte a IMAP (`imap.titan.email`, porta `993`, SSL/TLS, exigindo ativar *Enable Titan on Other Apps* no Webmail); há **Application Password** separada quando a conta usa 2FA (exibida uma vez e revogável individualmente); há **Regras de encaminhamento** (*Rules → Forward to*) em planos pagos com verificação por código.
   - **Não confirmado:** links diretos dos artigos (`support.titan.email/hc/en-us/articles/...`, pois a consulta retornou apenas links de redirecionamento); se o plano atual da caixa da empresa inclui Regras condicionais; se a conta usa servidor regional numerado (`imap0101.titan.email` etc.); se a 2FA já está ativa na caixa da empresa; se o servidor IMAP do Titan respeita `EXAMINE` + `BODY.PEEK[]` sem nenhum efeito colateral de leitura.
7. **Alternativa mais fechada (comparação):**
   - **Opção A — IMAP direto na caixa da empresa (só leitura):** não cria segunda conta, não depende de plano com Regras e não tem atraso de repasse; *contra:* a credencial tem acesso de leitura a toda a caixa da empresa (exige 2FA + Application Password + disciplina no leitor).
   - **Opção B — Regra no Titan encaminhando só Justos e Youse para caixa dedicada exclusiva de códigos:** menor privilégio real (a credencial no WSL enxerga apenas códigos encaminhados, nunca outros e-mails da empresa); *contra:* depende de plano Titan com Regras (não confirmado), exige manter segunda caixa e pode exigir checagem de ARC/remetente no repasse.
   - **Recomendação:** **Opção B** (regra no Titan para caixa exclusiva de códigos) pela isolação de menor privilégio, caso o plano já inclua Regras; senão, **Opção A** obrigatoriamente com 2FA + Application Password + `EXAMINE` + `BODY.PEEK[]`. A decisão final é do Enzo.
8. **Captcha e limite diário:** qualquer captcha (`login_captcha` / `captcha_no_portal`) para imediatamente, avisa uma vez e nunca tenta contornar. Mantido o limite rígido de no máximo **1 login por portal por dia** (`controle_leitura_portal.dia_login`).
9. **Validação simulada antes de ligar:** testar ponta a ponta contra servidor IMAP falso (mensagens fictícias, teste de `EXAMINE`/`BODY.PEEK[]`, filtro `> t0`, falha de SPF/DKIM, timeout e ausência de código em logs/avisos) e portal falso (tela de código e tela de captcha). Só habilitar para Justos/Youse reais após "sim" explícito do Enzo.

## Modelo de dados
Sem mudança de schema nesta entrega; reutiliza `controle_leitura_portal`, `leituras_portal`, `justos_coleta_config` e `producao_youse_coleta_estado`.

## Contrato da API
N/A (fluxo executado nos comandos CLI existentes).

## Telas
Sem alteração de telas; `/robos` e a tela de coleta Justos continuam exibindo o motivo `login_codigo` quando o código não chega ou falha, sem jamais exibir o código.

## Casos de borda
- Captcha na tela após enviar login ou após código → para (`login_captcha`), avisa e bloqueia o dia.
- Código não chega em 180 s ou prazo da rodada insuficiente → para (`login_codigo`), avisa e bloqueia o dia.
- Dois códigos recentes ou falha de `Authentication-Results` → recusa ambos, para (`login_codigo`).
- Caixa inacessível / credencial ausente ou revogada → falha segura sem expor senha, para (`login_codigo`).

## Permissões
Acesso ao arquivo de credencial restrito ao usuário do serviço no WSL (`0600`). Processo do navegador continua sem acesso a segredos de banco; leitor de e-mail isolado devolve apenas o código único em memória ao fluxo autorizado.

## Dados pessoais envolvidos
Remetente, data e código temporário de autenticação em memória transitória; não são gravados no banco nem em logs. Fixtures de teste usarão apenas domínios e códigos fictícios.

## Fonte de dados
Mensagens de código de acesso da Justos e da Youse na caixa da empresa (ou caixa dedicada por regra), via IMAP `SSL/TLS` (porta `993`).

## Critérios de aceite
- **Dado** caixa IMAP falsa com e-mails antigos, de terceiros e um novo válido posterior a `t0` **quando** o leitor busca o código **então** usa apenas `EXAMINE` + `BODY.PEEK[]`, ignora os demais sem alterar `\Seen`, retorna o código único e não registra o código em logs/avisos.
- **Dado** portal falso pedindo código após autofill **quando** o código válido chega **então** o robô preenche uma vez e conclui a leitura; **quando** expira 180 s ou surge captcha **então** para, avisa e bloqueia novo login no mesmo dia.

## Fora do escopo
Implementação do cliente IMAP, alterações nos coletores reais, quebra de captcha ou uso em outros portais além de Justos e Youse.

## Perguntas para o Enzo
1. Você prefere configurar a regra no Titan encaminhando só Justos e Youse para uma caixa exclusiva (se o seu plano tiver Regras), ou usar a caixa da empresa direto com senha de aplicativo?
2. Qual é o endereço remetente exato dos códigos da Justos e da Youse (enviar em privado, fora do git) e a caixa da empresa já usa verificação em 2 etapas (2FA)?
3. O limite de espera de 3 minutos para o código chegar está bom para você?
