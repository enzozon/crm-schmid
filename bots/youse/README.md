# Bot Youse Renda

Leitura, conferência e pacote dos relatórios de produção do **portal de parcerias da Youse**, para o **CRM Schmid**. Quem abre o navegador é o coletor do CRM, `backend/app/producao/youse_coletor.py` (spec 059), no Chrome dos robôs, onde a Youse já está logada. Este pacote recebe a aba pronta: não abre navegador, não faz login e não conhece senha.

> **Esta cópia é a única mantida.** Por decisão do Enzo (25/12/2026), o código do robô passa a viver só no CRM. O repositório citado em `origem.json` fica como histórico, e o exportador de lá não deve mais ser usado.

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
    COL[youse_coletor do CRM<br/>aba, guarda, login, download] --> R[rodada<br/>meses e tentativas]
    R --> REL[relatorios<br/>filtro, cards, CSVs]
    REL --> P[(Portal Youse<br/>/relatorios)]
    REL --> CSV[csvs<br/>leitura e validação]
    CSV --> C[conferencia<br/>cards × CSVs]
    C --> L[contrato_crm<br/>LoteYouse]
    L --> PAC[pacote<br/>ZIP]
    PAC --> CRM[(CRM Schmid)]
```

| Módulo | Responsabilidade |
|---|---|
| `config.py` | `YOUSE_PASTA_DADOS`, usada só por `empacotar` |
| `relatorios.py` | Aplica o período, espera o portal confirmar o filtro, lê os 9 cards, baixa os 2 CSVs com a função recebida do coletor e relê os cards |
| `csvs.py` | Lê os CSVs (formato BR); erros só com motivo, linha e coluna, nunca com o conteúdo |
| `conferencia.py` | Regras de estrutura, sanidade e as fixadas na calibração; agregados para calibrar |
| `pacote.py` | ZIP com o lote e os CSVs, o arquivo que o CRM importa; quem lê refaz a conferência e recusa relatório fora do formato, que poderia trazer dado pessoal |
| `contrato_crm.py` | `LoteYouse` / `MesYouse`, versionados, com `conteudo_sha256` para detectar "sem novidade" |
| `rodada.py` | Meses da rodada, tentativas de cada mês, montagem do mês e gravação do pacote |

## Como um mês é coletado

1. Filtra o período e **só lê depois que a tela mostra "Filtros adicionados" com as datas pedidas**, para nunca ler o resultado do filtro anterior.
2. Lê os 9 cards e baixa os CSVs de vendas e de cancelamentos.
3. Relê os cards; se mudaram durante os downloads, refaz o mês (até 3 vezes).
4. Confere o mês. O que não confere vai no pacote como `nao_confere` e entra no CRM como prévia.

## Segurança e LGPD

- **Só leitura.** A guarda de rede do coletor do CRM aborta qualquer `mutation`, envio de arquivo e outra escrita.
- **Sem senha.** O pacote não lê, não digita e não recebe credencial.
- **Sem dado real no repositório.** Os testes usam um portal falso e CSVs fictícios.
- **Mensagens sem conteúdo.** Os erros de leitura dizem o motivo, a linha e a coluna, nunca o número da apólice ou o valor.
- **Guarda de 5 anos.** O portal só devolve cerca de 6 meses, então os pacotes são o histórico. A cópia na máquina do coletor segue os 5 anos a partir da coleta, como a do CRM: antes disso não se apaga e precisa de backup. O bot não apaga nada sozinho.

## Como rodar

A coleta roda pelo backend do CRM:

```bash
uv run python -m app.producao.youse_coletor --meses 2026-11,2026-12
```

O pacote de uma coleta antiga, já guardada em `YOUSE_PASTA_DADOS`, pode ser refeito:

```bash
python -m bot_youse_renda empacotar LOTE.json
```

## Calibração

Os cards do portal e as somas dos CSVs não coincidem de forma óbvia. Numa amostra, o cancelamento de apólices vendidas no próprio período explicou só parte da diferença. Por isso, o valor publicado é sempre o do card, e as regras que amarram card e CSV só ficam fixas depois de medir.

Cada relação confirmada em vários meses virou uma regra em `conferencia.REGRAS_CALIBRADAS`, com teste. As relações abaixo vieram de seis meses do portal real (julho a dezembro de 2026):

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

Ficam no backend: `tests/test_youse_coletor.py` (ponta a ponta contra o portal falso de `tests/youse_ficticio.py`) e `tests/test_producao_youse_db.py` (pacote e importação).

## Stack

Python 3.12 · Playwright · Pydantic 2 · hatchling
