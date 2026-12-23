# Bot Suhai Produção

Lê no portal da Suhai (Painel de Negócios) a produção de apólices emitidas, no total e por corretora, confere os números e gera um **pacote** (um arquivo ZIP) para o CRM Schmid importar.

Ele só lê: não grava nada no portal, não aceita termo, não atualiza cadastro, não abre proposta e não tenta burlar captcha.

> Situação: **em homologação** (veja [docs/homologacao.md](docs/homologacao.md)). Ainda não há agenda automática nem integração com o CRM: cada rodada é iniciada à mão.

## O que ele faz numa rodada

1. Abre um navegador próprio, separado do seu Chrome, e entra no portal se a sessão tiver acabado.
2. Lê cada mês pedido. Sem pedir nada, lê o mês anterior e o corrente (até hoje).
3. Confere o que leu: dias contra o total, corretoras contra o total e a resposta do portal contra a tabela na tela.
4. Grava o pacote e mostra **uma linha** com o resultado.

É tudo ou nada: se um mês não puder ser lido, nenhum pacote é gravado.

## Antes de começar

- **O computador precisa estar ligado e acordado** durante a rodada, com internet. Se ele suspender no meio, rode de novo. Uma carga de vários meses demora mais.
- Os comandos abaixo são do **Windows PowerShell**. Copie um bloco por vez, cole e aperte Enter.
- Todos são rodados dentro da pasta do bot:

```powershell
cd "$HOME\bot-suhai-producao"
```

## Instalação (uma vez)

Instale o `uv`, que cuida do Python. Depois feche e abra o PowerShell e volte à pasta do bot.

```powershell
winget install --id=astral-sh.uv -e
```

```powershell
uv venv --python 3.12
```

```powershell
uv pip install -e ".[dev]"
```

```powershell
.venv\Scripts\python -m playwright install chromium
```

## Usuário e senha

Ficam num arquivo na sua pasta pessoal, **fora** da pasta do bot. Só você o edita.

Crie a pasta:

```powershell
New-Item -ItemType Directory -Force "$HOME\.config\secrets"
```

Abra o arquivo no Bloco de Notas (responda **Sim** se ele perguntar se deve criar):

```powershell
notepad "$HOME\.config\secrets\suhai-producao.env"
```

Escreva estas duas linhas, com os seus dados depois do `=`, e salve (codificação UTF-8):

```text
SUHAI_PRODUCAO_USUARIO=seu-usuario
SUHAI_PRODUCAO_SENHA=sua-senha
```

Não ponha aspas nem espaço depois do `=`: tudo o que estiver ali faz parte do valor. Senha com `#`, `$`, aspas ou espaço é escrita exatamente como é.

Confira o nome do arquivo. Tem que ser `suhai-producao.env`, e **não** `suhai-producao.env.txt`:

```powershell
Get-ChildItem "$HOME\.config\secrets"
```

Se saiu com `.txt` no final, corrija:

```powershell
Rename-Item "$HOME\.config\secrets\suhai-producao.env.txt" "suhai-producao.env"
```

## Como rodar

**Só conferir o login** (entra se precisar, não lê produção):

```powershell
.venv\Scripts\python -m bot_suhai_producao sessao
```

**Coletar o mês anterior e o corrente** (o dia a dia):

```powershell
.venv\Scripts\python -m bot_suhai_producao coletar
```

**Coletar meses específicos** (separados por vírgula, sem espaço):

```powershell
.venv\Scripts\python -m bot_suhai_producao coletar --meses 2026-10,2026-11
```

**Carga inicial**, de um mês até hoje (no máximo 60 meses). Se forem muitos meses, prefira blocos de 3 com `--meses`: uma falha no meio perde só aquele bloco, e cada pacote fica longe do limite de tamanho.

```powershell
.venv\Scripts\python -m bot_suhai_producao coletar --desde 2026-06
```

O portal entregou todos os meses de 2026, desde janeiro. Meses anteriores não foram coletados.

**Calibrar**, só quando for preciso medir o portal de novo (`--meses` é obrigatório):

```powershell
.venv\Scripts\python -m bot_suhai_producao calibrar --meses 2026-10,2026-11
```

A linha do `calibrar` **tem valores de produção**: não publique nem guarde no repositório. Ele também lê o relatório do portal, que tem dados de segurados, só na memória; nada dele é gravado.

## A linha de resultado

Cada comando mostra uma linha em formato JSON. As de `sessao` e `coletar` não têm senha, usuário, nome de corretora, nome de cliente nem valores, e podem ser enviadas a quem for ajudar.

Exemplo (fictício):

```json
{"comando": "coletar", "situacao": "ok", "login_feito": false, "pacote": "suhai-20000101-090000.zip", "meses": [{"mes": "2000-01", "fim": "2000-01-01", "fechado": false, "conferencia": "ok", "regras_falhas": [], "avisos": [], "novidade": true}], "login_enviado": false, "caminhos_bloqueados": []}
```

| Campo | O que é |
|---|---|
| `comando` | `coletar`, `sessao` ou `calibrar` (`null` se o comando foi digitado errado) |
| `situacao` | `ok`, `sem_novidade`, `nao_confere`, `precisa_login` ou `erro` |
| `motivo` | por que parou; só em `erro` e `precisa_login` |
| `mensagem` | o que corrigir no arquivo de usuário e senha |
| `classe` | tipo técnico do erro, só em `inesperado` |
| `http` | número que o portal respondeu, quando foi a consulta que falhou |
| `tela` | em que tela o portal parou, em `precisa_login` |
| `login_feito` | `true` se o bot precisou entrar e conseguiu |
| `login_enviado` | `true` se a senha foi enviada ao portal nesta rodada |
| `caminhos_bloqueados` | pedidos que o bot impediu a página de fazer (é a proteção de só leitura; é normal haver alguns) |
| `conta_lida` | (`sessao`) o nome da conta apareceu na tela |
| `liberado` | (`sessao --liberar`) a trava de login foi retirada |
| `pacote` | (`coletar`) nome do arquivo gravado |
| `meses` | um item por mês lido |

Dentro de cada mês do `coletar`:

| Campo | O que é |
|---|---|
| `mes` | o mês (ano-mês) |
| `fim` | até que dia foi lido |
| `fechado` | `true` se o mês já acabou |
| `conferencia` | `ok` ou `nao_confere` |
| `regras_falhas` | quais conferências falharam (tabela abaixo) |
| `avisos` | observações que não barram o mês |
| `sem_corretora_pct` | só com o aviso `sem_corretora`: que parte do valor do mês está sem corretora, em % (da quantidade, se o valor total é zero) |
| `novidade` | `false` se nada mudou desde a última vez em que o mês conferiu. O período conta: num dia novo, o mês corrente sai `true` mesmo com os mesmos números |

No `calibrar` aparecem também `filtro_preenchido_consulta` e `filtro_preenchido_relatorio` (se a tela preenche corretor ou assessoria sozinha) e, em cada mês, os totais medidos, os nomes dos status, quantas corretoras há e as colunas do relatório. Um mês que falhou traz `erro`.

## Códigos de saída

Para ver o código da última rodada:

```powershell
$LASTEXITCODE
```

| Código | Situação | O que significa |
|---|---|---|
| 0 | `ok` | tudo conferiu e há número novo |
| 5 | `sem_novidade` | tudo conferiu, com os mesmos números e o mesmo período |
| 6 | `nao_confere` | algum mês não bateu: não use os números dele |
| 7 | `precisa_login` | o bot não entrou ou foi barrado por uma tela |
| 1 | `erro` | a rodada falhou |

Nos códigos 0, 5 e 6 o pacote é gravado.

## Conferência: avisos e regras

**Aviso `sem_corretora`:** o portal contou no total apólices que não mostra em nenhuma corretora. Elas saem separadas no pacote, e o mês continua `ok`. O campo `sem_corretora_pct` diz que parte do mês elas são. Se for pequena, não precisa fazer nada; se for grande, confira no portal antes de usar os números por corretora.

Se um mês vier `nao_confere`, rode de novo mais tarde. Se repetir, confira o mês no portal e envie a linha de resultado a quem cuida do bot.

| Em `regras_falhas` | O que não bateu |
|---|---|
| `status_inesperado` | há produção em status diferente de Emitida |
| `dias_x_total` | a soma dos dias ou dos status não dá o total, há valor sem apólice, ou o mês tem apólices mas nenhum valor |
| `corretoras_x_total` | a soma das corretoras não se explica pelo total |
| `corretora_repetida` | o mesmo código de corretora veio duas vezes |
| `tela_x_resposta` | a tabela na tela difere do que o portal respondeu |

## Quando aparece `precisa_login`

**Se a senha foi recusada, não tente de novo.** Repetir pode bloquear a conta, que a equipe usa. Por isso o bot cria uma trava e não envia mais a senha. A trava vale para `senha_recusada`, `senha_expirada`, `usuario_inativo`, `usuario_bloqueado` e `login_sem_resposta`.

Para liberar, **primeiro** entre no portal pelo seu navegador normal e confirme que a conta funciona com a senha que está no arquivo. **Só depois** rode:

```powershell
.venv\Scripts\python -m bot_suhai_producao sessao --liberar
```

Ele só retira a trava, sem abrir o portal. Em seguida confira o login:

```powershell
.venv\Scripts\python -m bot_suhai_producao sessao
```

| `motivo` | O que fazer |
|---|---|
| `senha_recusada` | Não repita. Entre pelo site normal, corrija a senha no arquivo e use `sessao --liberar`. |
| `senha_expirada` | Troque a senha no site normal, atualize o arquivo e use `sessao --liberar`. |
| `usuario_inativo` | Peça a reativação à Suhai ou a quem administra o acesso. Depois que entrar pelo site, `sessao --liberar`. |
| `usuario_bloqueado` | Peça o desbloqueio. Depois que entrar pelo site, `sessao --liberar`. |
| `login_sem_resposta` | A senha foi enviada e o bot não teve prova de que entrou (portal lento, fora do ar ou com uma resposta que ele não conhece). A trava fica. Entre pelo site normal; se funcionar, `sessao --liberar`. |
| `captcha` | O portal pediu "não sou um robô". O bot não resolve. Entre pelo site normal e tente mais tarde. Se continuar, avise quem cuida do bot. |
| `codigo` | O portal pediu um código de confirmação. O bot não digita código. Avise quem cuida do bot. |
| `sessao_caiu` | A sessão acabou no meio, talvez por outra pessoa entrando na mesma conta. Espere e rode de novo. |
| `termo_pendente` | Há um termo para aceitar. Leia e aceite você, no site normal, e rode de novo. |
| `cadastro_pendente` | O portal pede atualização de cadastro. Faça no site normal e rode de novo. |
| `tela_desconhecida` | Apareceu algo que o bot não reconhece. Veja no site normal se há aviso ou se o portal está fora do ar. Se a linha tem `login_enviado: true`, só rode de novo depois de conseguir entrar pelo site normal; se tem `false`, a senha não foi enviada: confira se há espaço em disco e tente mais tarde. Se continuar, envie a linha de resultado. |

Depois de `captcha` ou `codigo`, se a rodada seguinte mostrar `login_sem_resposta`, a trava ficou: siga a instrução desse motivo.

## Quando aparece `erro`

Alguns motivos terminam com o mês, como `tempo_esgotado:2000-01`: vale o que vem antes dos dois-pontos. O bot já tenta cada mês até 3 vezes antes de desistir (menos `producao_mudando`).

| `motivo` | O que fazer |
|---|---|
| `argumentos` | O comando foi digitado errado. Copie um dos blocos acima. |
| `configuracao` | Siga a `mensagem`: falta usuário ou senha, ou algum ajuste está errado. Confira se o arquivo não é `.env.txt`. |
| `segredos_nao_utf8` | Abra o arquivo no Bloco de Notas, "Salvar como", codificação UTF-8. |
| `meses_invalidos` | Escreva os meses como `2026-10,2026-11`. |
| `mes_futuro` | Pediu um mês que ainda não começou. |
| `meses_demais` | Mais de 60 meses. Peça menos. |
| `ja_rodando` | Já há uma rodada aberta. Espere terminar. |
| `interrompido` | A rodada foi cancelada (Ctrl+C). Rode de novo. |
| `conta_ausente` | O bot não leu o nome da conta no topo da tela. Tente de novo; se continuar, avise quem cuida do bot. |
| `navegador_erro:abrir` | O navegador do bot não abriu. Feche o que ele tiver deixado aberto, confira a instalação (o passo do `playwright install`) e, se você os mudou, os ajustes `NAVEGADOR` e `PERFIL`. |
| `navegador_erro` (outros) | O navegador falhou. Feche o que o bot tiver deixado aberto e rode de novo; se continuar, reinicie o computador. |
| `consulta_erro` | O portal respondeu com erro (veja `http`). Tente mais tarde. Se só um mês continuar com erro, tire-o de `--meses` para guardar os outros e envie a linha de resultado: não conclua que o portal não tem aquele mês. |
| `tempo_esgotado` | O portal demorou demais. Confira a internet e tente mais tarde. |
| `producao_mudando` | Saiu apólice enquanto o bot lia. Espere alguns minutos e rode de novo. |
| `filtro_ausente`, `opcao_ausente`, `filtro_nao_confere`, `tabela_ilegivel` | A tela não está como o bot espera. Tente uma vez mais tarde; se continuar, o portal mudou: envie a linha de resultado. |
| `resposta:...` | A resposta do portal veio em formato diferente. Tente uma vez mais tarde; se continuar, envie a linha de resultado. |
| `pacote_ja_existe` | Duas rodadas no mesmo segundo. Rode de novo. |
| `pacote:pacote_grande` | O pacote passaria do limite, e o bot parou sem ler o resto. Colete menos meses por vez. |
| `pacote:...` (outros) | O pacote não passou na própria conferência e não foi gravado. Envie a linha de resultado. |
| `mes_com_erro` | (`calibrar`) Algum mês falhou: veja o `erro` dentro dele. |
| `sem_permissao`, `acesso_negado` | (`calibrar`, dentro de `relatorio`) A conta não pode baixar o relatório. A coleta não usa o relatório. |
| `formato_inesperado`, `ilegivel` | (`calibrar`, dentro de `relatorio`) O relatório veio em formato que o bot não lê. A coleta não usa o relatório. |
| `erro_releitura` | (`calibrar`, dentro do mês) A segunda leitura do mês falhou; os totais da primeira valem. Rode de novo se precisar comparar. |
| `inesperado` | Se a linha tem `pacote`, o pacote **foi gravado inteiro**; só falhou anotar o último resultado (`ultimo.json`), por exemplo por disco cheio. Libere espaço e rode de novo, porque a linha não chegou a dizer se os meses conferiram. Sem `pacote`, veja `classe` e rode de novo; se continuar, envie a linha de resultado. |

## Onde ficam os pacotes

Em `.local\share\bot-suhai\dados\pacotes`, dentro da sua pasta pessoal, com nomes `suhai-AAAAMMDD-HHMMSS.zip`. Para abrir a pasta:

```powershell
explorer "$HOME\.local\share\bot-suhai\dados\pacotes"
```

Cada ZIP tem o `lote.json` (os números conferidos) e as respostas do portal que o sustentam.

**Os pacotes têm nomes de corretoras e valores de produção.** Não envie, não publique e não copie para dentro do repositório. O bot **nunca apaga** pacotes: eles se acumulam ali.

A pasta `dados` guarda também o último resultado conferido e a trava de login; a pasta `perfil`, ao lado, guarda a sessão do navegador. Trate as duas como sigilosas.

## Ajustes (raramente necessários)

Podem ir no mesmo arquivo do usuário e senha:

| Nome | Para quê |
|---|---|
| `SUHAI_PRODUCAO_HEADLESS` | `false` mostra a janela do navegador |
| `SUHAI_PRODUCAO_NAVEGADOR` | caminho de outro Chrome/Chromium |
| `SUHAI_PRODUCAO_TIMEOUT_MS` | espera máxima da tela, em milissegundos (padrão 60000) |
| `SUHAI_PRODUCAO_PASTA_DADOS` | outra pasta de dados |
| `SUHAI_PRODUCAO_PERFIL` | outra pasta de perfil |
| `SUHAI_PRODUCAO_URL_BASE` | endereço do portal (só para testes) |

`PASTA_DADOS` e `PERFIL` **andam juntos**: se mudar um, mude o outro. A trava que impede duas rodadas ao mesmo tempo fica na pasta de dados, e duas pastas de dados com o mesmo perfil usariam o mesmo navegador de uma vez.

**Não mude nem apague a pasta `dados` depois de uma senha recusada.** A trava de login fica nela: sem a trava, o bot enviaria a mesma senha outra vez.

## Para quem desenvolve

```powershell
uv run pytest -q -m "not browser"
```

```powershell
uv run pytest -q
```

```powershell
uv run ruff check .
```

```powershell
uv run ruff format --check .
```

```powershell
uv run mypy src
```

O segundo comando inclui os testes no navegador, contra um portal falso local. Os testes só usam dados fictícios.

Para levar o pacote ao CRM (só quando o Lucas mandar), a partir de um commit já publicado:

```powershell
.venv\Scripts\python tools\exportar_crm.py --destino <checkout-do-crm>\bots\suhai --revisao <sha-completo>
```

Ele copia `pyproject.toml`, `README.md` e `src/` como estão no commit e grava `origem.json`. Desenho: [docs/superpowers/specs/2026-12-22-bot-suhai-producao-design.md](docs/superpowers/specs/2026-12-22-bot-suhai-producao-design.md). Rascunho do lado do CRM: [docs/crm/producao-suhai.md](docs/crm/producao-suhai.md).
