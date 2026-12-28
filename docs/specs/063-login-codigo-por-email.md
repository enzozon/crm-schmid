# Spec 063 — Login automático com código por e-mail (Justos e Youse)

- **Status:** rascunho
- **Tarefa:** tarefa 138 da fila
- **Tamanho (/maestro):** média
- **Autor / data:** agy — 2026-12-28

## Objetivo
Permitir que o robô leia automaticamente o código de acesso enviado por e-mail pela Justos e pela Youse para a caixa da empresa no Titan e o digite no portal, evitando que a coleta diária pare quando o Enzo não está disponível.

## Estado atual no código
- **Justos:** entra na tela `https://assessorias.justos.com.br/login` (`backend/app/cadastros/listas.py:44-48`) via `ler_na_aba` → `_ler` (`listas.py:583-628,636-667`) e `entrar(pagina)` (`listas.py:114-141`), usando apenas o preenchimento salvo do Chrome (`:-webkit-autofill`). Antes e depois do envio (`Enter`), `_conferir_desafio_login` (`listas.py:103-106`) e `motivo_login` (`listas.py:95-100`, usando `_CODIGO` em `listas.py:85-87`) detectam pedido de código e levantam `login_codigo`. Na coleta de produção (`backend/app/justos/coleta.py:35,141-148`), `"login_codigo"` está em `_RESOLVE_NA_TELA` e o processo roda navegador e banco juntos (`backend/app/cadastros/leitura_portais.py:290-300`, `coleta.py:141-144`), avisando duas vezes quando falha (`backend/app/cadastros/leitura_gravador.py:286`, `coleta.py:578`).
- **Youse:** entra via `entrar_youse` (`backend/app/cadastros/listas.py:144-185`), usada na leitura de listas/vistoria (`backend/app/cadastros/vistoria.py:224-251`, `backend/app/cadastros/leitura_navegador.py:44-46`) e na coleta de produção (`backend/app/producao/youse_coleta.py:111-123,155-159`, `backend/app/producao/youse_coletor.py:165-198,332`). O gravador dispara o coletor filho com `stdin=DEVNULL` e `stderr=DEVNULL` (`youse_coleta.py:111-123`), reserva o login (`youse_coleta.py:158`) e reexecuta com `--pode-entrar`. Se surgir tela de código (`youse_coletor.py:181-185`), `motivo_login` levanta `login_codigo`. No robô de cadastro, o login automático segue bloqueado (`backend/app/robos/youse.py:625-633`).
- **Trava do Chrome:** `trava_chrome` (`backend/app/cadastros/listas.py:34,188-201`) usa `flock` exclusivo em `~/.local/state/crm/chrome-9224.trava` (espera padrão 600 s; falha `chrome_ocupado`), compartilhada por `leitura_portais_cli`, `_renda_justos`, `justos/coletor.py`, `youse_coleta`, `vistoria`, `drive_legados`, `ezze` e robô de cadastro Youse.
- **Filhos e reserva diária:** `leitura_portais.py:148-167` (`_passada`) já roda o navegador em processo filho com `stdin=DEVNULL` e `stderr=DEVNULL`, sem credencial de banco. `_reservar_login` (`leitura_gravador.py:139-165`) grava `controle_leitura_portal.dia_login` (na Youse, global via `pg_advisory_xact_lock`). Falhas de `_BLOQUEIA_DIA` bloqueiam o dia via `pular()` (`leitura_gravador.py:39-42,102-110`, `leitura_portais.py:186`, `leitura_navegador.py:59-72`, `justos/coleta.py:143,167-171`). Já `youse_coleta.py:158` apenas reserva `dia_login` e **não** usa `_BLOQUEIA_DIA` (usa `_pular`/`TENTATIVAS_DIA` em `youse_coleta.py:179-195`).

## Regras de negócio
1. **Isolamento e canal do código:** mover o login da coleta de renda da Justos (`leitura_portais.py:290-300`, `justos/coleta.py:141-144`) para o processo filho, sem acesso ao banco nem à credencial de e-mail. Quando o portal pede código, o filho avisa ao pai `"preciso do código"`; o pai lê a caixa IMAP e envia o código ao filho **somente via `stdin`** (trocando `DEVNULL` por pipe), nunca por argumento, variável de ambiente ou arquivo.
2. **Teto único e avisos:** teto único de **180 s**, **incluindo a conexão IMAP** (conferindo antes o prazo restante da rodada). Preenche o código uma única vez; se falhar ou expirar, para com `login_codigo`, bloqueia novo login no dia e emite **um só aviso por portal por dia** (corrigindo o aviso duplo da Justos em `leitura_gravador.py:286` e `justos/coleta.py:578`).
3. **Modo só leitura do robô:** apenas IMAP (`SSL/TLS`, porta `993`, sem SMTP), abrindo somente `INBOX` com `EXAMINE` sem marcar `\Seen`, mover, responder ou apagar.
4. **Janela, remetente e ordem de leitura:** antes do envio do formulário (`t0`), guardar `UIDNEXT`. Cada portal aceita **apenas o próprio remetente** exato. Ordem obrigatória no IMAP (sem reaproveitar `backend/app/robos/transporte.py:237-251`):
   1) `EXAMINE INBOX` e `SEARCH` (`UID >= UIDNEXT`, `SINCE` do dia e remetente do portal); se `SEARCH` falhar, **parar** (`login_codigo`).
   2) Baixar cabeçalhos com `BODY.PEEK[HEADER.FIELDS (...)]` e `INTERNALDATE` (conferência complementar após `t0`).
   3) Conferir remetente e autenticidade, **descartando todo não autêntico antes de contar candidatos**; com **dois ou mais autênticos**, recusar e parar (`login_codigo`).
   4) Baixar o corpo (`BODY.PEEK[...]`) **só para o único candidato autêntico**.
5. **Autenticidade:** aceitar apenas o `Authentication-Results` do servidor receptor (authserv-id conhecido, o **do topo**), exigindo **`dmarc=pass` ou DKIM alinhado** ao domínio esperado. **Sem esse cabeçalho no Titan: parar e rever.**
6. **Tela, sigilo e falha ao preencher:** antes de digitar, exigir **campo de código único** e **origem do portal conferida**; depois de enviar, **reconferir captcha e sessão** (`listas.py:85-87,138-139,180-182`; `motivo_login` em `listas.py:95-100`). Em falha ao preencher: trocar o erro do Playwright pelo motivo (`login_codigo`), **limpar o campo** e **nenhum print na tela de código**. Código usado em memória uma única vez, nunca em log, banco, exceção ou aviso.
7. **Credencial no WSL e revogação:** senha gravada pelo Enzo em arquivo próprio em `~/.config/secrets/` (`0700`/`0600`), **fora do `crm-robo.env`**, lida só pelo processo pai. **`0600` não protege contra outro processo do mesmo usuário.** **Revogação no Titan:** Webmail → Segurança e Acesso → 2FA → Gerenciar → Senha de Aplicativo → *Revogar acesso* (ou trocar senha e desativar *Habilitar o Titan em outros apps*) e apagar o arquivo no WSL.
8. **Documentação oficial do Titan (`https://support.titan.email`):**
   - **Confirmado:** IMAP (`imap.titan.email`, `993`, SSL/TLS, com *Enable Titan on Other Apps*); **Application Password** separada com 2FA; **Regras de encaminhamento** em planos pagos com verificação.
   - **Não confirmado:** links diretos dos artigos; se o plano inclui Regras; servidor regional numerado; se 2FA já está ligada; se emite `Authentication-Results` com `authserv-id` conhecido; se respeita `EXAMINE` + `BODY.PEEK[]` sem efeito colateral.
9. **Comparação das opções:**
   - **Opção A — IMAP direto na caixa da empresa:** sem segunda conta nem plano com Regras. *Contra:* **senha de aplicativo NÃO é só leitura** — vazando, permite **ler, apagar e enviar** em toda a caixa (`EXAMINE` limita o robô, não a senha).
   - **Opção B — Regra no Titan para caixa exclusiva no mesmo domínio:** filtra **remetente e assunto** (Justos/Youse) para caixa dedicada no **mesmo domínio**. *Contra:* **muda a configuração da caixa de trabalho**, depende de plano com Regras (não confirmado) e exige segunda caixa; **cópia na origem, remetente preservado e ARC no encaminhamento são não confirmados**.
   - **Recomendação:** **Opção B** pelo menor privilégio, se confirmada; senão, **Opção A** com 2FA, senha de aplicativo e todas as travas. Decisão final do Enzo.
10. **Captcha e validação simulada:** qualquer captcha para (`login_captcha` / `captcha_no_portal`), avisa uma vez e bloqueia o dia. Testar ponta a ponta contra servidor IMAP falso (`UIDNEXT`, `INTERNALDATE`, falha de `SEARCH`, `Authentication-Results` falso/ausente/válido, descarte de não autêntico, dois autênticos, teto de 180 s com conexão) e portal falso antes de habilitar nos portais reais.

## Modelo de dados
Sem mudança de schema; reutiliza `controle_leitura_portal`, `leituras_portal`, `justos_coleta_config` e `producao_youse_coleta_estado`.

## Contrato da API
N/A (fluxo nos comandos CLI existentes).

## Telas
Sem alteração; `/robos` e a coleta Justos seguem exibindo `login_codigo`, sem expor o código nem tirar print da tela de código.

## Casos de borda
- Captcha antes ou depois do código → para (`login_captcha`), 1 aviso no dia e bloqueio.
- Estouro do teto único de 180 s (com conexão), falha de `SEARCH` ou ausência de `Authentication-Results` do topo → para (`login_codigo`), 1 aviso no dia e bloqueio.
- Não autênticos descartados antes da contagem; 2+ autênticos → recusa (`login_codigo`).
- Erro do Playwright ao preencher → limpa o campo, sem print, retorna `login_codigo`.

## Permissões
Arquivo próprio em `~/.config/secrets/` (`0600`, fora de `crm-robo.env`), ciente de que `0600` não protege contra outro processo do mesmo usuário; filho do navegador sem credenciais recebe apenas o código via `stdin`.

## Dados pessoais envolvidos
Remetente, data e código temporário só em memória transitória; nunca em banco, logs ou prints. Fixtures usam apenas domínios e códigos fictícios.

## Fonte de dados
Mensagens de código da Justos e da Youse na caixa da empresa (Opção A) ou caixa exclusiva no mesmo domínio (Opção B), via IMAP `SSL/TLS` (porta `993`).

## Critérios de aceite
- **Dado** caixa IMAP falsa com mensagens anteriores a `UIDNEXT`, falsificadas e uma única autêntica `>= UIDNEXT` **quando** o pai busca no teto de 180 s (incluindo conexão) **então** executa `EXAMINE` + `SEARCH` + `BODY.PEEK[HEADER.FIELDS]` + `BODY.PEEK[]` uma vez, descarta não autênticos antes de contar e entrega o código ao filho só por `stdin`.
- **Dado** portal falso na tela de código **quando** origem e campo único conferem **então** preenche uma vez, reconferindo captcha e sessão; **quando** há erro do Playwright, captcha, dois autênticos ou estouro de 180 s **então** limpa o campo sem print, emite no máximo 1 aviso por portal no dia e bloqueia o dia.

## Fora do escopo
Implementação do cliente IMAP, alterações nos coletores reais, quebra de captcha ou uso em outros portais.

## Perguntas para o Enzo
1. O plano atual da caixa da empresa no Titan inclui **Regras** condicionais (para avaliar a Opção B)?
2. A **verificação em duas etapas (2FA)** já está ligada na caixa da empresa no Titan?
3. Quais são os **remetentes exatos** (e assuntos, se aplicável) dos códigos da Justos e da Youse — enviados em privado, fora do git?
