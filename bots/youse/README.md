# Bot Youse Renda

Coletor automático dos relatórios de produção do **portal de parcerias da Youse**, construído para alimentar os dashboards do **CRM Schmid**. O bot entra sozinho no portal, lê os números do mês, baixa os relatórios detalhados, confere uma coisa contra a outra e entrega um lote tipado que o CRM importa sem intervenção humana.

> **A cópia do CRM divergiu da origem.** As correções da revisão da PR #433 foram feitas aqui, sobre a revisão citada em `origem.json`. Os arquivos alterados estão em `divergentes_da_origem` (os hashes já são os da cópia do CRM). Leve essas mudanças ao repositório canônico **antes** de exportar de novo; exportar sem isso desfaz as correções. Depois da exportação, a lista deve sumir.

> Status: **em homologação**. A coleta, a conferência e o contrato estão prontos e testados contra um portal simulado, e as regras foram calibradas com o portal real (seção [Calibração](#calibração)). Faltam os dias de homologação e a migração para o CRM.

## O problema

Os comerciais e a gestão acompanham a produção pelo CRM, mas os números da Youse (prêmio emitido, prêmio líquido, cancelamentos…) só existiam no portal da seguradora. Alguém precisava entrar, filtrar o período e copiar os valores. Isso atrasava a análise e abria espaço para erro de digitação.

## O que o bot entrega

Para cada mês, os 9 indicadores do portal:

| Bloco | Indicadores |
|---|---|
| Vendas | Vendas novas (R$), Prêmio emitido (R$), Prêmio líquido (R$), Apólices ativas, Vendas realizadas, Cotações realizadas, Renovações |
| Cancelamentos | Cancelamento (R$), Cancelamentos (qtde) |

Junto com os indicadores, entrega o resultado da conferência e o hash dos arquivos que a sustentam. O CRM calcula o acumulado do ano a partir dos meses.

## Arquitetura

```mermaid
flowchart LR
    T[Agenda / botão no CRM] --> R[rodada]
    R --> N[navegador<br/>perfil próprio + guarda de rede]
    N --> S[sessao<br/>login automático]
    S --> P[(Portal Youse<br/>/relatorios)]
    R --> REL[relatorios<br/>filtro, cards, CSVs]
    REL --> P
    REL --> CSV[csvs<br/>leitura e validação]
    CSV --> C[conferencia<br/>cards × CSVs]
    C --> L[contrato_crm<br/>LoteYouse JSON]
    L --> CRM[(CRM Schmid<br/>importar-youse)]
```

| Módulo | Responsabilidade |
|---|---|
| `config.py` | Variáveis `YOUSE_*`; a senha é `SecretStr` e não aparece em `repr` nem em erro; o usuário também sai mascarado das mensagens |
| `navegador.py` | Chromium com perfil persistente; **guarda de rede** que aborta `mutation` GraphQL e PUT/PATCH/DELETE |
| `sessao.py` | Confere a sessão e entra sozinho; captcha, código por e-mail, senha recusada ou tela desconhecida → `PrecisaLogin` |
| `relatorios.py` | Aplica o período, espera o portal confirmar o filtro, lê os 9 cards, baixa os 2 CSVs e relê os cards |
| `csvs.py` | Lê os CSVs (formato BR); erros só com motivo, linha e coluna, nunca com o conteúdo |
| `conferencia.py` | Regras de estrutura, sanidade e as fixadas na calibração; agregados para calibrar |
| `pacote.py` | ZIP com o lote e os CSVs, o arquivo que o CRM importa; quem lê refaz a conferência e recusa relatório fora do formato, que poderia trazer dado pessoal |
| `contrato_crm.py` | `LoteYouse` / `MesYouse`, versionados, com `conteudo_sha256` para detectar "sem novidade" |
| `rodada.py` | Trava, tentativas, decisão do código de saída |
| `tools/exportar_crm.py` | Copia o pacote para `crm-schmid/bots/youse` com `origem.json` (SHA-256 por arquivo) |

## Como uma rodada funciona

1. Pega a trava (uma rodada por vez).
2. Abre o navegador próprio do bot e garante a sessão, entrando sozinho se precisar.
3. Para cada mês (por padrão, o anterior e o corrente):
   1. filtra o período e **só lê depois que a tela mostra "Filtros adicionados" com as datas pedidas**, para nunca ler o resultado do filtro anterior;
   2. lê os 9 cards e baixa os CSVs de vendas e de cancelamentos;
   3. relê os cards; se mudaram durante os downloads, refaz o mês (até 3 tentativas).
4. Confere cada mês, grava o lote em JSON e o pacote do CRM em `pacotes/youse-AAAAMMDD-HHMMSS.zip`.
5. Imprime **uma linha JSON** e sai com o código:

| Código | Situação | O que o CRM faz |
|---|---|---|
| 0 | `ok` | publica |
| 5 | `sem_novidade` | nada (mesmos números do último lote) |
| 6 | `nao_confere` | guarda como prévia e avisa |
| 7 | `precisa_login` | avisa "Entre no portal da Youse" |
| 1 | `erro` | tenta na próxima agenda; abre issue |

## Segurança e LGPD

- **Só leitura.** A guarda de rede aborta qualquer `mutation` e qualquer escrita. O login é a única janela em que uma `mutation` passa.
- **Senha fora do código.** Usuário e senha vêm de variáveis de ambiente, carregadas do arquivo de segredos da máquina. A senha não aparece em `repr`, erro de validação, log, JSON de saída nem mensagem de exceção (`sessao.saneado`). Há testes para cada um desses casos.
- **Sem dado real no repositório.** Os testes usam um portal falso e CSVs fictícios. `.gitignore` bloqueia `*.csv` fora de `tests/fixtures`, as pastas `dados/` e `perfil/` e qualquer `.env`.
- **Mensagens sem conteúdo.** Os erros de leitura dizem o motivo, a linha e a coluna, nunca o número da apólice ou o valor.
- **Guarda de 5 anos.** O portal só devolve cerca de 6 meses, então os CSVs e os lotes são o histórico. A cópia na máquina do coletor segue os 5 anos a partir da coleta, como a do CRM: antes disso não se apaga e precisa de backup. O bot não apaga nada sozinho.

## Como rodar

Requisitos: Python 3.12 e um Chrome/Chromium.

```bash
uv venv --python 3.12 && uv pip install -e '.[dev]'
.venv/bin/python -m playwright install chromium   # ou use o Chrome instalado (YOUSE_NAVEGADOR)
```

Variáveis (na máquina do coletor, fora do Git):

| Variável | Exemplo |
|---|---|
| `YOUSE_USUARIO` | e-mail do usuário do portal |
| `YOUSE_SENHA` | senha (só no arquivo de segredos) |
| `YOUSE_PASTA_DADOS` | `~/.local/share/bot-youse/dados` |
| `YOUSE_PERFIL` | `~/.local/share/bot-youse/perfil` |
| `YOUSE_NAVEGADOR` | opcional: `/usr/bin/google-chrome` |
| `YOUSE_HEADLESS` | `true` (padrão) |

Comandos:

```bash
python -m bot_youse_renda coletar                     # mês anterior + corrente
python -m bot_youse_renda coletar --desde 2025-01     # carga histórica
python -m bot_youse_renda coletar --meses 2026-11     # meses específicos
python -m bot_youse_renda empacotar LOTE.json         # pacote de uma coleta já guardada
python -m bot_youse_renda sessao                      # canário: só confere a sessão
python -m bot_youse_renda calibrar --meses 2026-09,2026-10,2026-11,2026-12
```

## Calibração

Os cards do portal e as somas dos CSVs não coincidem de forma óbvia. Numa amostra, o cancelamento de apólices vendidas no próprio período explicou só parte da diferença. Por isso, o valor publicado é sempre o do card, e as regras que amarram card e CSV só ficam fixas depois de medir.

`calibrar` captura cards e CSVs no mesmo instante e imprime, para cada card, quais agregados têm o mesmo valor (números fictícios):

```
2026-11-01 cancelamentos_qtd = 2 :: cancelamentos.linhas
2026-11-01 premio_emitido = 3000.50 :: vendas.menos_cancelados_no_periodo.valor_total
```

Na saída só há números: nenhuma linha de apólice. Cada relação confirmada em vários meses vira uma regra em `conferencia.REGRAS_CALIBRADAS`, com teste. As relações abaixo vieram de seis meses do portal real (julho a dezembro de 2026):

| Card | Igual a |
|---|---|
| Vendas Novas | soma de `Valor da parcela` das vendas novas |
| Prêmio Emitido | soma de `Valor total` das vendas novas |
| Prêmio Líquido | soma de `Prêmio líquido` das vendas novas |
| Vendas Realizadas | linhas `Tipo = Venda nova` |
| Renovações | linhas `Tipo = Renovação` |
| Cancelamento (R$) | soma de `Valor total` dos cancelamentos |
| Cancelamentos (qtde) | linhas do CSV de cancelamentos |

O card às vezes deixa de contar algumas linhas do CSV. O mês confere quando tirar linhas inteiras explica a diferença exata, em quantidade e em valor:

- **Vendas:** só pode sair venda cancelada no mesmo período, e a mesma combinação tem que explicar os quatro cards.
- **Cancelamentos:** pode sair qualquer linha, porque o critério do portal não é conhecido.
- **Renovações:** têm que ser iguais.

As linhas desconsideradas viram um aviso no lote (`linhas_fora_do_card:vendas:1`), só com a contagem. Qualquer outra diferença é `nao_confere`, e também quando há mais de 10 mil combinações possíveis, porque aí uma coincidência deixa de ser improvável. Apólices Ativas e Cotações Realizadas ficam sem conferência por CSV.

## Testes

```bash
.venv/bin/pytest -q          # unidade + ponta a ponta no Chrome contra o portal falso
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy src
```

O portal falso (`tests/portal_falso/`) simula login, captcha, código por e-mail, senha recusada, filtro lento, cards que mudam durante a coleta e os downloads. Também prova que a guarda de rede derruba uma `mutation`.

## Integração com o CRM Schmid

Depois da homologação, o pacote vai para `crm-schmid/bots/youse` pelo exportador:

```bash
python tools/exportar_crm.py --destino <checkout-crm>/bots/youse --revisao <sha-completo>
```

O exportador lê os arquivos do commit informado, não da cópia local: faça o commit e o push antes.

O lado do CRM (tabela mensal com RLS, `importar-youse`, timer, botão, issue automática e tela) está descrito em [`docs/crm/040-producao-youse.md`](docs/crm/040-producao-youse.md). Design completo: [`docs/superpowers/specs/2026-12-21-bot-youse-renda-design.md`](docs/superpowers/specs/2026-12-21-bot-youse-renda-design.md).

## Stack

Python 3.12 · Playwright · Pydantic 2 · pytest · ruff · mypy (strict) · hatchling
