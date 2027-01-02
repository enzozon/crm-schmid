# bot-ezze-producao

Leitor, **só leitura**, da produção mensal da EZZE para o CRM Schmid. Entra no portal, lê
Gestão → Mapa de Produção, abre cada proposta para saber a corretora, confere e grava um pacote
ZIP com o total do ano, de cada mês e de cada corretora. Python 3.12 e Playwright.

**Situação (2026-12-28):** funcionando no portal real. Nos 12 meses de 2026, as propostas abertas
somam o mesmo que o Mapa em cada dia, emitidas e canceladas. O total de janeiro foi comparado à
mão com a linha Emitida do site; os valores por corretora ainda não foram comparados à mão.

## De onde vem o número
A EZZE tem dois sites, e eles não são a mesma coisa:

| Site | O que tem | Quem lê |
|---|---|---|
| Cotador Auto (`auto.ezzeseguros.com.br`) | total pronto do mês e as propostas, só do Auto | **este bot** |
| Portal do Corretor (`portal.ezzeseguros.com.br`) | cada apólice, com corretora, endossos e parcelas | a coleta que já existe no CRM (spec 060) |

Os dois podem cobrir as mesmas apólices de Auto: **não some um com o outro**. O total daqui serve
para conferir a coleta do CRM, que não tem um total do portal com que comparar.

## O que o número significa
- Prêmio e quantidade das apólices com situação **Emitida**, pela **Data Emissão**.
- Emitida e depois cancelada fica **fora** do total. Por isso um mês já fechado pode diminuir:
  colete de novo os meses anteriores para acompanhar.
- A **corretora** vem de cada proposta, porque o agrupamento Corretor do Mapa vem vazio neste
  acesso. Com mais de uma, o valor todo vai para a **líder**; sem uma líder clara, a apólice fica
  à parte, em `sem_corretora`, e o total continua fechando.
- As propostas abertas têm que somar o mesmo que o Mapa em cada dia, emitidas e canceladas.
  Faltou uma ou o valor é outro: o mês sai como `nao_confere`.
- O valor é o **prêmio líquido**: conferido abrindo uma apólice no portal em 2026-12-28, que
  mostra o total e o líquido, e o mapa soma o líquido.

## Instalar
```powershell
uv sync --all-extras
uv run playwright install chromium
```

Login e senha ficam em `~/.config/secrets/ezze-producao.env`, fora do repositório:

```text
EZZE_PRODUCAO_USUARIO=
EZZE_PRODUCAO_SENHA=
```

## Usar
```powershell
uv run python -m bot_ezze_producao sessao                      # só confere o login
uv run python -m bot_ezze_producao coletar                     # de janeiro até hoje
uv run python -m bot_ezze_producao coletar --desde 2026-01     # daí até o mês corrente
uv run python -m bot_ezze_producao coletar --meses 2026-10,2026-11
uv run python -m bot_ezze_producao calibrar --meses 2026-10    # mede o portal, sem valores
```

Para comparar com o site, veja os valores do último pacote:

```powershell
uv run python -m bot_ezze_producao ver                 # cada mês, o ano e cada corretora no ano
uv run python -m bot_ezze_producao ver --mes 2026-10   # dia a dia, e as corretoras do mês
uv run python -m bot_ezze_producao planilha            # uma linha por apólice, para abrir no Excel
```

No site, use Data Emissão, Apólice e a linha **Emitida** (a linha Total soma as canceladas).
O `ver` mostra produção real: não cole em conversas.

A planilha fica em `~/.local/share/bot-ezze/dados/planilhas/ezze-apolices.csv`, com apólice,
corretora, emissão, situação (inclusive canceladas) e prêmio líquido. Só neste computador.

A primeira leitura do ano abre todas as propostas e demora. Elas ficam anotadas em
`dados/propostas.json`, sem dado de cliente, e as próximas rodadas abrem só as novas. Se parar no
meio, rode de novo: continua de onde estava. Para abrir todas outra vez, apague esse arquivo.

Os outros comandos imprimem uma linha JSON sem senha, valores nem nomes. Os pacotes ficam em
`~/.local/share/bot-ezze/dados/pacotes/` e têm produção real: **nunca vão para o GitHub**.

| Código | Situação |
|---|---|
| 0 | ok |
| 5 | sem novidade desde a última coleta |
| 6 | algum mês não confere: veja `regras_falhas` |
| 7 | parou no login ou na abertura do Mapa: veja `motivo`. `tela_desconhecida` costuma ser problema do portal, não da senha |
| 1 | erro: veja `motivo` |

| Aviso | Significa |
|---|---|
| `sem_producao` | o portal não trouxe nada no mês. Pode ser zero mesmo ou dado escondido: confira no site, e o CRM **não deve trocar** um valor já gravado por esse zero |
| `canceladas_fora` | há apólices canceladas, que não entraram no total |
| `sem_corretora` | em alguma apólice a proposta não diz com clareza qual é a corretora |

## Deixar tudo atualizado
No começo de cada mês, ou quando precisar mandar os números:

```powershell
uv run python -m bot_ezze_producao coletar
uv run python -m bot_ezze_producao ver
```

O ano todo é conferido de novo de propósito: uma apólice cancelada depois diminui um mês já fechado.
`ok` quer dizer que algo mudou; `sem_novidade`, que os números são os mesmos da última vez. Nos
dois casos sai um pacote novo.

## Se o login falhar
O bot tenta **uma vez**. Se o portal recusar, ou se não der para saber o desfecho
(`login_sem_resposta`), ele trava, para não bloquear a conta. Entre no site
à mão, corrija a senha no arquivo se for o caso, e só então libere:

```powershell
uv run python -m bot_ezze_producao sessao --liberar
```

## Para o CRM
O pacote leva os **nomes das corretoras**. Nome de cliente e número de apólice não vão, e a conta
do portal vai como um código (`conta-…`), sempre o mesmo.

O contrato é a **versão 2**: além de `meses`, o lote traz `anos`, com o total e as corretoras de
cada ano (`meses` diz quais entraram na soma). Pacote da versão 1 não é mais aceito. O contrato está em `contrato_crm.py`
(`LoteEzze`, `MesEzze`), e `pacote.ler_pacote` valida o ZIP e refaz os números.
Em `bots/ezze`, no CRM, fica só uma cópia: este manual, o `pyproject.toml` e `src/`, com o hash
de cada arquivo em `origem.json`. Corrija sempre no repositório do bot, que tem também o
exportador (`tools/exportar_crm.py`), os testes e o desenho (`docs/superpowers/`).

## Desenvolver
No repositório do bot:

```powershell
uv run ruff check .; uv run mypy src; uv run pytest -q
```
Os testes usam só dados fictícios e um portal falso local.
