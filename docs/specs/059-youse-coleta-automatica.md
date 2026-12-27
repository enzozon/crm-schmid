# Spec 059 — Coleta automática da produção da Youse

- **Status:** rascunho
- **Issue:** #586 (complementa a [spec 055](055-producao-youse.md))
- **Tamanho (/maestro):** crítica (integração externa, números da produção, migração)
- **Autor / data:** Claude (executor) — 2026-12-25

## Objetivo
Trazer a produção da Youse para o CRM todo dia útil, sem importar pacote à mão. O portal devolve só cerca de seis meses, então dia sem coleta por muito tempo vira histórico perdido.

Leitor, conferência, pacote, tabelas e tela já existem (spec 055, `bots/youse`). Falta coletar no Chrome dos robôs, agendar e avisar.

## Regras de negócio
As regras da spec 055 continuam valendo: total da assessoria, número do indicador, pacote recusado inteiro, mês que não confere vira prévia, só gestor, guarda de 5 anos, fora de Metas e comissão.

### 1. Reaproveitamento do `bots/youse`

| Parte | Destino |
|---|---|
| `relatorios.py` (filtro, 9 indicadores, 2 CSVs, releitura) | fica; recebe a aba pronta |
| `csvs.py`, `conferencia.py`, `contrato_crm.py`, `pacote.py` | ficam sem mudança; o CRM já os importa |
| `rodada.py`: meses, tentativas por mês, `montar_mes`, `gravar_pacote` | fica |
| `sessao.py` | sai, porque digita a senha. A espera da tela "Carregando..." passa para o coletor |
| `config.py`: `YOUSE_USUARIO`, `YOUSE_SENHA`, perfil e executável próprios | saem |
| `navegador.py` (navegador próprio e guarda com exceção de login) | sai. Vale a guarda de leitura de `robos/youse.py`, na aba do coletor |
| `rodada.rodar`, `calibrar`, `ultimo.json`, CLI `coletar`, `sessao` e `calibrar` | saem. `empacotar` fica |

1. **Sessão.** O coletor abre uma aba própria no Chrome 9224, onde a Youse já está logada, e fecha só essa aba. Nunca lê nem digita senha ou código.
2. **Sessão caída.** Vale o que a spec 043, regra 4, já decidiu: um envio do formulário preenchido pelo próprio Chrome (`entrar_youse`), no máximo um por dia somando leitura, vistoria e coleta (`_reservar_login`). Captcha, código por e-mail, senha recusada ou campo vazio: avisa e para, sem nova tentativa de login no dia.
3. **Só leitura.** `mutation`, envio de arquivo e outros destinos ficam barrados pela guarda. Passa a renovação de sessão que a guarda do cadastro já libera.
4. **Downloads.** O Chrome 9224 roda no Windows. O CSV desce numa pasta própria do Windows, vista pelo WSL em `/mnt/c`, como no coletor do Bradesco. O portal pede o endereço do arquivo (`GET /v1/portal/reports/sales/download`, resposta `data.urlFile`) e o abre com `window.open(url, "_self")`: isso segue na própria aba, sob a guarda de leitura, que só deixa sair `GET` (visto no portal real em 26/12). Provado em 26/12: seis meses baixados e conferidos com uma leitura independente, sem diferença.

**Proteções do coletor:**
- Ao abrir, o portal consulta sozinho o mês corrente. Filtro clicado durante o "Carregando..." se perde: a tela mostra o período novo com os números do anterior (visto em 26/12). O coletor espera a carga terminar e, se a consulta do período não saiu, falha com `consulta_nao_saiu` e tenta de novo.
- Nada abre aba nova (a guarda da aba não vale para popup): `window.open` para outra aba e `target=_blank` são anulados; se um popup escapar, é fechado e a rodada para com `popup_bloqueado`.
- No login, envio (`POST`) só para `youse.com.br` e para o Cognito `sa-east-1`; `mutation` e arquivo continuam barrados. Service worker na tela para antes do envio.
- Portal fora no login: `site_fora`; tela lenta: `tela_lenta`.
- Prazo da rodada: 25 minutos. Vencido, nada mais é baixado: com os dois principais lidos, publica e os demais contam como perdidos; sem eles, `prazo_esgotado`.
- Falha de arquivo no download (`download_falhou`) perde só o mês. SIGTERM encerra com `interrompido`, fechando a aba; sobras de rodada morta são apagadas na seguinte. Quem chama manda SIGTERM antes de SIGKILL.

### 2. Disputa pela aba e horário

| Quem usa o Chrome 9224 | Hoje pega a trava `chrome-9224`? | Quando |
|---|---|---|
| Leitura dos portais (inclui Youse e a renda Justos) | sim | 07:30 e 10:30, até 70 min |
| Vistoria, listas, Drive | sim | comando manual |
| Robô de cadastro da Youse (preparo, envio, canário) | **não** (`aba_logada`) | a qualquer hora, sob disparo |

5. A coleta segura a trava da abertura da aba ao fechamento, inclusive no login.
6. Ela espera até 10 minutos, como os demais. Chrome ocupado não conta como tentativa: registra, avisa uma vez por dia e fica para o horário seguinte.
7. O robô de cadastro passa a pegar a mesma trava em cada execução e no canário. Sem a trava, a execução continua na fila, sem gastar tentativa. A trava não garante ordem de chegada.
8. **Horário** (aprovado pelo Enzo em 25/12/2026; dias úteis, America/Sao_Paulo): canário às 08:45; coleta às 11:45, depois do limite da leitura das 10:30; segunda chance às 15:45, só se a primeira não concluiu. O Bradesco usa outro Chrome.
9. No máximo 2 tentativas por dia. Concluída, a segunda rodada é pulada.

### Meses coletados
10. Toda rodada lê o mês anterior e o corrente, sempre até ontem. No dia 1º o mês que acabou ainda entra como parcial completo; no dia 2 entra como fechado.
11. Mês mais antigo, dentro de cerca de seis meses e sem versão fechada ativa, é pedido depois dos dois principais. Falha nele não descarta os outros.

### 3. Conferência antes de gravar

Os indicadores são lidos, os CSVs baixados e os indicadores lidos de novo. Se mudaram, o mês é refeito (até 3 vezes). Depois o pacote é conferido pelo coletor e refeito pelo CRM.

| Indicador | Conferido contra |
|---|---|
| Vendas novas, Prêmio emitido, Prêmio líquido, Vendas realizadas | linhas `Venda nova` do CSV de vendas; só pode faltar venda cancelada no período, a mesma combinação nas quatro medidas |
| Renovações | linhas `Renovação`, contagem exata |
| Cancelamento (R$) e Cancelamentos (qtde) | CSV de cancelamentos; o indicador pode deixar linhas inteiras de fora |
| Apólices ativas, Cotações realizadas | **sem prova nos relatórios**: só a releitura do portal. O segundo cálculo mostra `sem_prova` |

12. **Diferença** que linhas inteiras não explicam: o mês entra como prévia, o ativo continua valendo, a tela mostra o motivo e sai um aviso por mês e motivo.
13. **Falha de leitura** (indicador ausente, coluna nova, releitura que não estabiliza): nada é gravado.
14. **Mês aberto:** cada coleta conferida substitui o ativo, se for tão longe ou mais.
15. **Mês fechado:** um parcial nunca substitui um fechado. Outro fechado, mais novo e conferido, substitui.
16. **Rastro:** a versão anterior vira `substituido` e os relatórios ficam guardados. Nada é apagado nem editado no lugar.
17. **Sem novidade:** se período, fechamento, 9 valores e resultado da conferência de todos os meses são iguais ao que o CRM já tem (ativo ou última prévia), nada é importado e a coleta conta como boa. A comparação é com o banco, não com arquivo do coletor: assim uma importação que falhou é refeita na rodada seguinte.

### 4. Quem grava

18. Dois processos, como no Bradesco e como propõe a spec 057, item 2.4:
    - **coletor:** com navegador e **sem** nenhuma credencial de banco; grava o ZIP (pacote da spec 055) em `~/.local/state/crm/youse-coleta` (pasta 0700, arquivo 0600) e devolve só um código;
    - **gravador** (`app.cli youse-coleta`): sem navegador, papel `crm_owner`, pega a trava, chama o coletor com o ambiente limpo, confere e importa por `importar_pacote`, em nome de um gestor ativo (como o `importar-youse`).
19. Login: o coletor roda primeiro sem poder entrar. Se precisar, devolve `login_necessario`; o gravador reserva o dia e roda o coletor mais uma vez, com um único envio permitido.
20. **Reserva:** a importação pela tela (`POST /producao/youse/coletas`) e o `importar-youse` continuam iguais. O mesmo lote não grava duas vezes.

### 5. Avisos e saúde

Telegram, pelo canal dos robôs (`avisar`, robô `youse`), só com código, mês e contagem.

| Situação | Motivo | Frequência |
|---|---|---|
| Captcha, código, senha, sessão que não voltou | `youse_coleta_login`: "Entre no portal da Youse no Chrome dos robôs" | 1 por dia |
| Card, filtro, botão ou coluna de CSV diferente | `youse_coleta_portal_mudou` | 1 por dia |
| Outra falha (rede, portal fora, Chrome ocupado, banco, assessoria diferente) | `youse_coleta_falha` | 1 por dia |
| Mês em prévia | `youse_coleta_nao_confere` | 1 por mês e motivo |
| Mês fechado mudou no portal | `youse_coleta_mes_mudou` | 1 por mudança |
| Mês antigo pedido e não entregue pela coleta | `youse_coleta_mes_perdido` | 1 por dia e mês |
| Mês sem versão fechada que saiu da janela do portal | `youse_coleta_mes_fora` | 1 por mês |
| Primeira boa depois de um aviso de falha | `voltou` | 1 por queda |

21. **/robos.** "Coleta de produção · Youse" passa a mostrar última boa, última tentativa, atraso por dia útil e erro, no lugar de `sem_prazo`. Importação manual também conta como boa. Só gestor, como hoje.
22. **Canário diário** dos relatórios: abre `/relatorios`, confere sessão, campos de data, botões e os 9 rótulos. Não filtra, não baixa e não faz login. Falhou: avisa antes da coleta, a tempo de alguém entrar. É separado do canário do cadastro, e um não bloqueia o outro.
23. O timer nasce desligado. Liga depois de um ensaio (`--dry-run`) conferido com o portal.

## Modelo de dados
| Tabela | Campo | Tipo | Nulo? | Observação |
|---|---|---|---|---|
| producao_youse_coleta_estado | tenant_id | uuid | não | PK; `ENABLE` e `FORCE` RLS; leitura só gestor; escrita só `crm_owner` |
| | ultima_tentativa_em, ultima_coleta_em, canario_em | timestamptz | sim | |
| | tentativas_dia | int | não | padrão 0 |
| | falha, canario_falha | text | sim | código fixo, sem dado |

Migração: tabela nova, com o próximo número livre na implementação; reversível (drop, não há dado a preservar). As três tabelas da spec 055 não mudam. A reserva de login já existe (`controle_leitura_portal`).

## Contrato da API
Sem rota nova. `GET` das rotinas e das fontes de `/robos` passa a ler o estado da coleta.

## Telas
- **/robos:** situação da coleta, motivo da falha e o que fazer.
- **Produção → Youse:** sem mudança; o envio de pacote continua lá como reserva.

## Casos de borda
- Sessão cai no meio da rodada → o mês em curso é descartado; um login, se o do dia estiver livre; senão avisa.
- Servidor desligado no horário → roda quando o timer disparar (`Persistent=true`).
- Mais de seis meses sem coleta → os meses fora do portal ficam sem dado; só pacote guardado ou relatório da Youse resolve.
- Mês sem venda → publica zeros.
- Queda entre gerar o pacote e importar → a rodada seguinte coleta de novo e importa.
- Pacote recusado pelo CRM → nada gravado; o ZIP fica na pasta para diagnóstico.
- Conta sem acesso aos relatórios → `youse_coleta_portal_mudou`; a coleta não tenta outra conta.

## Permissões
- Ver estado e números: gestor. Gravar: `crm_owner` (coleta) e gestor (pacote pela tela). Comercial e administrativo não veem.

## Dados pessoais envolvidos
- Os CSVs têm número de apólice, sem nome nem documento de segurado. Ficam na pasta privada e no banco, por 5 anos. Nada do conteúdo vai para log, aviso ou print. Testes só com dado fictício.

## Fonte de dados
- Portal de parcerias da Youse, tela de relatórios, dias úteis. Portal simulado nos testes do `bots/youse`; fixtures fictícias em `backend/tests/youse_ficticio.py`.

## Partes
Cada uma cabe em um dia. Só a 3 tem migração.

### Parte 1 — Sonda no portal real (só leitura, com o ok do Enzo)
Prova, na sessão do 9224: a conta vê os relatórios; os seletores de `relatorios.py` valem; o CSV chega ao WSL (`save_as` pela conexão CDP ou, se não, pasta do Windows como no coletor do Bradesco); a guarda de leitura não bloqueia a tela.
- **Aceite:** resultado registrado nesta spec, sem número real, com o caminho de download escolhido. Sem acesso aos relatórios, as partes 2 a 6 param.
- **Arquivos:** `docs/specs/059-youse-coleta-automatica.md`; script descartável fora do repositório.

**Resultado da sonda (25/12/2026, só leitura: nenhum login, filtro, clique ou download):**
- A conta do Chrome 9224 vê os relatórios. Cada seletor de `relatorios.py` acha um elemento só, e os 9 indicadores foram lidos.
- Os campos de data têm `min` e `max`: de cerca de seis meses atrás até ontem. A janela anda um dia por dia. A partir de 02/01/2027, julho de 2026 deixa de caber inteiro.
- A sessão é renovada por `POST` em `cognito-idp.sa-east-1.amazonaws.com` (`InitiateAuth`, `REFRESH_TOKEN_AUTH`). A guarda de leitura barrava essa chamada e, com o token vencido, a tela caía no login com a sessão ainda boa. Liberando só ela, a página abriu. A correção é em `robos/youse.py`, fora da parte 2, e precisa entrar antes do ensaio.
- O que a guarda barra além disso (telemetria e afins) não atrapalha a tela.
- **Não provado:** como o CSV baixado chega ao WSL. Fica para o ensaio.

### Parte 2 — Coletor sem banco
Comando que recebe a lista de meses, usa a aba no 9224 e grava o pacote; remove o que sai na tabela 1.
- **Aceite:** com o portal simulado, gera um pacote que `ler_pacote` aceita; sessão caída devolve `login_necessario` sem clicar; com permissão de login, há um envio só; captcha e código devolvem o motivo; `mutation` é barrada; falha num mês antigo mantém os principais; o processo roda sem `MIGRATION_DATABASE_URL`.
- **Arquivos:** `bots/youse/src/bot_youse_renda/` (`__main__.py`, `rodada.py`, `relatorios.py`, `config.py`; apaga `sessao.py`, `navegador.py`), `bots/youse/tests`, `README.md`, `origem.json`, `pyproject.toml`; `backend/app/producao/youse_coletor.py` (novo, aba, guarda e login).

### Parte 3 — Estado e gravador
Migração, comando `youse-coleta [--dry-run]`, trava, meses a pedir, sem novidade, login em duas passadas e importação.
- **Aceite:** pacote conferido publica; repetido sem mudança não cria coleta; mês que não confere vira prévia; falha não grava número e registra o código; importação que falhou é refeita; terceira tentativa no dia é pulada; outro tenant e comercial não leem o estado; `--dry-run` não grava; migração sobe, desce e sobe.
- **Arquivos:** `backend/alembic/versions/NNNN_youse_coleta_estado.py`, `backend/app/producao/youse_coleta.py` (novo), `backend/app/cli.py`, testes.

### Parte 4 — Trava no cadastro e agenda
- **Aceite:** com a trava ocupada, o preparo da Youse fica na fila sem gastar tentativa e o canário não registra falha; a coleta registra `chrome_ocupado` sem gastar tentativa; o timer é instalado desligado, com os horários da regra 8.
- **Arquivos:** `backend/app/robos/youse.py`, `deploy/local/crm-youse-coleta.{service,timer}`, `deploy/local/instalar.sh`, `deploy/local/README-local.md`, testes.

### Parte 5 — Avisos e /robos
- **Aceite:** um teste por linha da tabela de avisos, sem dado do portal no texto; `voltou` sai uma vez; a rotina fica `atrasada` depois de um dia útil sem coleta e `com_erro` após falha; fim de semana e feriado não contam.
- **Arquivos:** `backend/app/robos/avisos.py`, `rotinas.py`, `fontes.py`, `backend/app/producao/youse_coleta.py`, `frontend/src/pages/robos/` e testes.

### Parte 6 — Canário e homologação
- **Aceite:** canário não clica nem baixa, e rótulo removido no portal simulado vira falha com aviso; às 08:45 e sem sessão, avisa sem gastar o login do dia; um `--dry-run` real é conferido pelo Enzo mês a mês antes de ligar o timer.
- **Arquivos:** `backend/app/producao/youse_coletor.py`, `youse_coleta.py`, `deploy/local/crm-youse-coleta.{service,timer}`, testes, esta spec e a 055.

## Critérios de aceite
- **Dado** a sessão aberta **quando** o timer dispara **então** o mês anterior e o corrente aparecem na tela sem ninguém importar pacote.
- **Dado** portal pedindo código ou captcha **então** nada é gravado, sai um aviso e não há outra tentativa de login no dia.
- **Dado** um mês que não confere **então** o ativo continua e o motivo aparece.
- **Dado** um mês fechado que mudou no portal **então** a versão anterior continua no catálogo.
- **Dado** o timer desligado **então** a importação do pacote funciona como hoje.
- **Dado** comercial ou administrativo **então** não vê números nem estado da coleta.

## Fora do escopo
- Quebra por corretora, metas e qualquer escrita no portal; botão "Atualizar agora"; issue automática no GitHub; papel `crm_robo` (spec 057); levar de volta a mudança ao repositório de origem do bot.

## Respostas do Enzo (25/12/2026)
1. **A conta do Chrome 9224 vê os relatórios?** Ele liberou a conferência em `/relatorios`, só olhando. A sonda confirmou que vê.
2. **Horários.** Coleta às 11:45 e às 15:45; canário às 08:45.
3. **Mês fechado que mudou no portal.** Avisar uma vez. A versão nova passa a valer e a antiga fica no catálogo.
4. **Relatórios que faltam de janeiro a junho de 2026.** O Enzo pede à Youse em 28/12/2026. Não trava esta entrega.
5. **Indicador que conta menos linhas que o relatório.** Continua valendo o total que a Youse mostra.
6. **Código do bot.** Só no CRM. A cópia em `bots/youse` passa a ser a única mantida, e o exportador do repositório de origem é encerrado.
