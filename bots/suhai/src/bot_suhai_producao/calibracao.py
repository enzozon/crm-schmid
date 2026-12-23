"""Calibração com o portal real (design, seção 8): mede o que as regras ainda não fixaram.

A saída tem totais, nomes de status e contagens. Nome ou código de corretora e célula do
relatório nunca saem: das colunas, só saem palavras do vocabulário daqui. Nada é gravado em
disco, e o salvamento que a tela faria com o relatório é impedido.
"""

import calendar
import csv
import io
import json
import re
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import date, timedelta
from decimal import Decimal

from playwright.sync_api import Error as ErroPlaywright
from playwright.sync_api import Page, Request

from bot_suhai_producao.navegador import Guarda
from bot_suhai_producao.painel import (
    LIMITE_CONSULTA_MS,
    LIMITE_OPCAO_MS,
    Agrupamento,
    ErroPortal,
    Exibicao,
    Filtro,
    consultar,
    meia_noite,
)
from bot_suhai_producao.respostas import (
    FIM_MODO,
    Dia,
    ErroResposta,
    FimModo,
    Linha,
    Mapa,
    ler_mapa,
)
from bot_suhai_producao.sessao import (
    API_CONFORMIDADE,
    API_CONSULTA,
    ASSENTAR_MS,
    ESPERA_EXTRA_MS,
    PrecisaLogin,
    Respostas,
    aguardar,
    na_tela_de_login,
    parar_se_bloqueado,
)

API_RELATORIO = "/api/painelNegocios/getRelatorioPropostasCSV"
BOTAO_RELATORIO = 'a[ng-click="downloadReport()"]'
TOLERANCIA = Decimal("0.01")
_SEPARADORES = ";\t|,"  # no empate vale o primeiro: vírgula aparece dentro de nomes
# As únicas palavras que saem de um cabeçalho. Só termos genéricos de seguro e de relatório:
# nome de pessoa, empresa, cidade, marca de veículo ou valor de uma coluna não entra.
_PALAVRAS = """
    nº número proposta apólice endosso proponente segurado segurada cpf cnpj documento corretor
    corretora assessoria código cod nome razão social dia mês ano data hora emissão transmissão
    geração cotação cálculo início término fim inicial final vigência vencimento prêmio total
    líquido bruto valor iof comissão percentual parcela parcelas forma pagamento situação status
    produto plano cobertura veículo modelo marca fabricação placa chassi categoria grupo tipo
    seguro renovação origem venda franquia assistência frota parceiro cidade uf
    estado região cep endereço email telefone celular sexo idade condutor
    rastreador fipe importância quantidade referência
"""
_LIGACOES = "de da do das dos e em por a o"
_PREFIXOS = frozenset({"nr", "ds", "dt", "vl", "id", "cd", "nm", "qt", "in", "tp"})
_SO_NUMERO = re.compile(r"(?=.*\d)(R\$)?[\d\s.,/:%$+-]+")  # célula de dado, não de cabeçalho
_LINHAS_ANTES = 10  # até onde procurar o cabeçalho, se houver título antes
_PREENCHIVEIS = ("id_Assessoria", "id_Corretor")
# A tela salva o relatório clicando numa âncora com `download`, no documento ou solta.
_SEM_DOWNLOAD = """
() => {
  const salva = (alvo) => alvo instanceof HTMLAnchorElement && alvo.hasAttribute("download");
  const clicar = HTMLElement.prototype.click;
  HTMLAnchorElement.prototype.click = function () {
    if (!salva(this)) clicar.call(this);
  };
  const disparar = EventTarget.prototype.dispatchEvent;
  HTMLAnchorElement.prototype.dispatchEvent = function (evento) {
    if (evento.type === "click" && salva(this)) return false;
    return disparar.call(this, evento);
  };
  addEventListener("click", (evento) => {
    const ancora = evento.target.closest?.("a[download]");
    if (ancora) evento.preventDefault();
  }, true);
}
"""

Mes = tuple[date, date]  # primeiro e último dia pedidos
MAX_DIAS = 30  # a maior distância entre as duas datas que o portal aceita


class ErroMeses(ValueError):
    """`motivo` é só um código: "meses_invalidos", "mes_futuro" ou "meses_demais"."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


def mes_pedido(texto: str, hoje: date) -> Mes:
    """`2026-10` do primeiro ao último dia; o mês corrente vai até `hoje`."""
    achado = re.fullmatch(r"([1-9]\d{3})-(0[1-9]|1[0-2])", texto.strip())
    if achado is None:
        raise ErroMeses("meses_invalidos")
    ano, mes = int(achado[1]), int(achado[2])
    inicio = date(ano, mes, 1)
    if inicio > hoje:
        raise ErroMeses("mes_futuro")
    return inicio, min(hoje, date(ano, mes, calendar.monthrange(ano, mes)[1]))


def meses_pedidos(texto: str, hoje: date) -> list[Mes]:
    """`2026-10,2026-11` em ordem e sem repetição."""
    return sorted({mes_pedido(parte, hoje) for parte in texto.split(",")})


@contextmanager
def observar_preenchidos(page: Page) -> Iterator[dict[str, dict[str, bool | None]]]:
    """Se a tela manda corretor ou assessoria sozinha, na consulta e no relatório.

    `None` se nenhum pedido daquele tipo foi visto.
    """
    vistos: dict[str, dict[str, bool | None]] = {
        tipo: dict.fromkeys(_PREENCHIVEIS) for tipo in ("consulta", "relatorio")
    }
    caminhos = {"consulta": API_CONSULTA.lower(), "relatorio": API_RELATORIO.lower()}

    def ver(pedido: Request) -> None:
        url = pedido.url.lower()
        tipo = next((t for t, caminho in caminhos.items() if url.endswith(caminho)), None)
        if pedido.method != "POST" or tipo is None:
            return
        visto = vistos[tipo]
        try:
            corpo = json.loads(pedido.post_data or "")
        except ValueError:
            return
        if isinstance(corpo, dict):
            for nome in _PREENCHIVEIS:
                visto[nome] = bool(visto[nome]) or corpo.get(nome) is not None

    page.on("request", ver)
    try:
        yield vistos
    finally:
        page.remove_listener("request", ver)


def _byte_1252(letra: str) -> bytes:
    """O inverso do cp1252 do navegador, que também aceita os cinco bytes sem letra."""
    return bytes([ord(letra)]) if "\x80" <= letra <= "\x9f" else letra.encode("cp1252")


def _decodificar(corpo: bytes) -> str:
    """O corpo que o Playwright entrega de um tipo de texto já vem convertido pelo navegador:
    UTF-8 servido sem `charset` chega convertido duas vezes."""
    if corpo.startswith((b"\xff\xfe", b"\xfe\xff")):
        return corpo.decode("utf-16", errors="replace")
    try:
        texto = corpo.decode("utf-8-sig")
    except UnicodeDecodeError:
        return corpo.decode("cp1252", errors="replace")
    try:
        return b"".join(map(_byte_1252, texto)).decode("utf-8-sig")
    except UnicodeError:  # não foi convertido duas vezes
        return texto


def _normalizar(texto: str) -> list[str]:
    """Palavras sem acento e em minúsculas; separa também `camelCase` e `com_sublinhado`."""
    sem_acento = "".join(
        letra for letra in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(letra)
    )
    separado = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", sem_acento)
    return re.findall(r"[a-z0-9]+", separado.lower())


_VOCABULARIO = {_normalizar(p)[0]: p for p in f"{_PALAVRAS} {_LIGACOES}".split()}


def _reconhecer(celula: str) -> str | None:
    """O nome da coluna escrito com o vocabulário, ou `None` se sobrar alguma palavra."""
    palavras = _normalizar(celula)
    if len(palavras) > 1 and palavras[0] in _PREFIXOS:
        del palavras[0]
    if not all(p in _VOCABULARIO for p in palavras) or set(palavras) <= set(_LIGACOES.split()):
        return None
    return " ".join(_VOCABULARIO[p] for p in palavras)


def _cabecalho(registros: list[list[str]]) -> tuple[int, list[str | None]] | None:
    """A linha com mais colunas reconhecidas, entre as primeiras sem célula só de número."""
    melhor: tuple[int, list[str | None]] | None = None
    reconhecidas = 0
    for indice, linha in enumerate(registros[:_LINHAS_ANTES]):
        celulas = [celula.strip() for celula in linha]
        while celulas and not celulas[-1]:  # separador sobrando no fim da linha
            celulas.pop()
        if any(_SO_NUMERO.fullmatch(celula) for celula in celulas):
            continue
        nomes = [_reconhecer(celula) for celula in celulas]
        quantas = sum(nome is not None for nome in nomes)
        if quantas > reconhecidas:
            melhor, reconhecidas = (indice, nomes), quantas
    return melhor


def analisar_relatorio(corpo: bytes) -> dict[str, object]:
    """Só colunas do vocabulário e número de linhas; sem cabeçalho, só contagens."""
    texto = _decodificar(corpo)
    # zip (xlsx) e outros binários; página ou JSON no lugar do CSV
    if corpo.startswith(b"PK\x03\x04") or "\x00" in texto:
        return {"erro": "formato_inesperado"}
    if texto.lstrip().startswith(("<", "{", "[")):
        return {"erro": "formato_inesperado"}
    dica = re.match(r"sep=(.)\r?\n", texto)  # a linha que o Excel entende
    if dica:
        separador, texto = dica[1], texto[dica.end() :]
    else:
        primeira = next((linha for linha in texto.splitlines() if linha.strip()), "")
        separador = max(_SEPARADORES, key=primeira.count)
    try:
        leitor = csv.reader(io.StringIO(texto, newline=""), delimiter=separador)
        registros = [linha for linha in leitor if any(celula.strip() for celula in linha)]
    except csv.Error:
        return {"erro": "ilegivel"}
    if (achado := _cabecalho(registros)) is None:
        return {
            "sem_cabecalho": True,
            "numero_colunas": len(registros[0]) if registros else 0,
            "linhas": len(registros),
        }
    indice, nomes = achado
    return {
        "colunas": [nome for nome in nomes if nome is not None],
        "colunas_nao_reconhecidas": [i for i, nome in enumerate(nomes, 1) if nome is None],
        "linhas": len(registros) - indice - 1,
    }


def _baixar_relatorio(page: Page, guarda: Guarda) -> tuple[bytes, str | None]:
    """Clica no botão da tela e devolve o corpo da resposta e o do pedido."""
    botao = page.locator(BOTAO_RELATORIO).locator("visible=true")
    page.evaluate(_SEM_DOWNLOAD)
    # se a tela salvar de outro jeito, o navegador recusa gravar
    page.context.new_cdp_session(page).send("Page.setDownloadBehavior", {"behavior": "deny"})
    status, corpo, pedido = None, None, None
    with guarda.calibracao():
        try:
            with page.expect_response(
                lambda r: (
                    r.request.method == "POST" and r.url.lower().endswith(API_RELATORIO.lower())
                ),
                timeout=LIMITE_CONSULTA_MS,
            ) as esperada:
                botao.click(timeout=LIMITE_OPCAO_MS)
            resposta = esperada.value
            status, pedido = resposta.status, resposta.request.post_data
            corpo = resposta.body()
        except ErroPlaywright:  # o erro dele pode repetir texto da tela
            pass
        page.wait_for_timeout(ASSENTAR_MS)  # a tela ainda vai tentar salvar o que chegou
    if status == 403:  # só o relatório: se a sessão caiu, a próxima consulta diz
        raise ErroPortal("acesso_negado")
    parar_se_bloqueado(page)
    if status is None:
        raise ErroPortal("tempo_esgotado")
    if status != 200 or corpo is None:
        raise ErroPortal("consulta_erro")
    return corpo, pedido


def _periodo_confere(pedido: str | None, inicio: date, fim: date) -> bool:
    try:
        corpo = json.loads(pedido or "")
        return meia_noite(corpo.get("dt_Inicio"), inicio) and meia_noite(
            corpo.get("dt_Termino"), fim
        )
    except (ValueError, AttributeError):
        return False


def recarregar(page: Page, endereco: str) -> None:
    """Abre o Painel de novo e espera a tela; o que não abrir aparece na próxima consulta."""
    with suppress(ErroPlaywright), Respostas(page, API_CONFORMIDADE) as conformidade:
        page.goto(endereco, wait_until="load")
        aguardar(
            page,
            lambda: bool(conformidade.recebidas) or na_tela_de_login(page),
            ESPERA_EXTRA_MS,
        )
        page.wait_for_timeout(ASSENTAR_MS)  # tempo para o termo aparecer


def _relatorio(page: Page, guarda: Guarda, inicio: date, fim: date) -> dict[str, object]:
    """Com a tela nas datas do mês. Falha aqui fica no relatório; o mês já está medido."""
    endereco, clicou = page.url, False
    try:
        if page.locator(BOTAO_RELATORIO).locator("visible=true").count() == 0:
            return {"erro": "sem_permissao"}
        clicou = True
        corpo, pedido = _baixar_relatorio(page, guarda)
    except ErroPortal as erro:
        return {"erro": erro.codigo}
    except ErroPlaywright:  # o erro dele pode repetir texto da tela
        return {"erro": "navegador_erro"}
    finally:
        if clicou:  # o botão pode deixar a assessoria na tela, e ela filtraria as consultas
            recarregar(page, endereco)
    return analisar_relatorio(corpo) | {"periodo_confere": _periodo_confere(pedido, inicio, fim)}


def _numeros(valor: Decimal, quantidade: int) -> dict[str, object]:
    return {"valor": str(valor), "quantidade": quantidade}


def _dias(valores: Mapa, quantidades: Mapa) -> dict[date, tuple[Decimal, int]]:
    """Valor e quantidade do total geral de cada dia; cada consulta traz o seu."""
    valor = {dia.data: dia.valor for dia in valores.dias}
    quantidade = {dia.data: dia.quantidade for dia in quantidades.dias}
    return {
        data: (valor.get(data, Decimal(0)), quantidade.get(data, 0))
        for data in valor.keys() | quantidade.keys()
    }


Par = tuple[Mapa, Mapa]  # as respostas de Valores e de Quantidade do mesmo recorte
_ZERO = (Decimal(0), 0)


def _modo(par: Par, fim: date) -> dict[str, object]:
    """O total é o da resposta, com o dia extra se ela o trouxe."""
    dias = _dias(*par)
    extra = fim + timedelta(days=1)

    def dia(data: date) -> dict[str, object] | None:
        return _numeros(*dias[data]) if data in dias else None

    return {
        "total_da_resposta": _numeros(par[0].valor, par[1].quantidade),
        "ultimo_dia": dia(fim),
        "dia_extra": dia(extra),
    }


def _no_periodo(par: Par, fim: date) -> tuple[Decimal, int, dict[date, tuple[Decimal, int]]]:
    """Total geral e dias, sem o que passa do fim."""
    dias = _dias(*par)
    fora = [numeros for data, numeros in dias.items() if data > fim]
    return (
        par[0].valor - sum((valor for valor, _ in fora), Decimal(0)),
        par[1].quantidade - sum(quantidade for _, quantidade in fora),
        {data: numeros for data, numeros in dias.items() if data <= fim},
    )


def _iguais(um: Par, outro: Par, fim: date) -> bool:
    """Os dois modos dizem o mesmo do período; dia que só um traz é diferença."""
    (valor_a, quantidade_a, dias_a) = _no_periodo(um, fim)
    (valor_b, quantidade_b, dias_b) = _no_periodo(outro, fim)
    return (
        quantidade_a == quantidade_b
        and abs(valor_a - valor_b) <= TOLERANCIA
        and dias_a.keys() == dias_b.keys()
        and all(
            q == dias_b[data][1] and abs(v - dias_b[data][0]) <= TOLERANCIA
            for data, (v, q) in dias_a.items()
        )
    )


def _linha_no_periodo(linha: Linha, fim: date) -> tuple[Decimal, int]:
    dias = [dia for dia in linha.dias if dia.data <= fim]
    return sum((dia.valor for dia in dias), Decimal(0)), sum(dia.quantidade for dia in dias)


def _casas(mapas: list[Mapa]) -> int:
    valores: list[Decimal] = []
    for mapa in mapas:
        valores.append(mapa.valor)
        valores.extend(dia.valor for dia in mapa.dias)
        for linha in mapa.linhas:
            valores.append(linha.valor)
            valores.extend(dia.valor for dia in linha.dias)
    expoentes = (valor.normalize().as_tuple().exponent for valor in valores)
    return max(0, *(-e for e in expoentes if isinstance(e, int)))


def _quantidades(mapa: Mapa) -> object:
    """Todas as quantidades: total, dias e cada linha com os seus dias, por código."""

    def por_dia(dias: tuple[Dia, ...]) -> dict[date, int]:
        return {dia.data: dia.quantidade for dia in dias if dia.quantidade}

    linhas = {linha.codigo: (linha.quantidade, por_dia(linha.dias)) for linha in mapa.linhas}
    return mapa.quantidade, por_dia(mapa.dias), linhas


def _status(par: Par, corretor: Par, fim: date) -> list[dict[str, object]]:
    """Descrição que também é nome de corretora no mês não sai."""
    valores, quantidades = par
    corretoras = {linha.descricao.strip().casefold() for mapa in corretor for linha in mapa.linhas}
    nomes = {linha.codigo: linha.descricao for linha in (*valores.linhas, *quantidades.linhas)}
    valor = {linha.codigo: _linha_no_periodo(linha, fim)[0] for linha in valores.linhas}
    quantidade = {linha.codigo: _linha_no_periodo(linha, fim)[1] for linha in quantidades.linhas}
    return [
        (
            {"nome": None, "nome_ocultado": True}
            if nome.strip().casefold() in corretoras
            else {"nome": nome}
        )
        | _numeros(valor.get(c, Decimal(0)), quantidade.get(c, 0))
        for c, nome in nomes.items()
    ]


def _soma_por_dia(par: Par, fim: date) -> dict[date, tuple[Decimal, int]]:
    """O que as linhas somam em cada dia, sem usar o total que o portal informa."""
    valores, quantidades = par
    soma: dict[date, tuple[Decimal, int]] = {}
    for linha in valores.linhas:
        for dia in linha.dias:
            valor, quantidade = soma.get(dia.data, _ZERO)
            soma[dia.data] = (valor + dia.valor, quantidade)
    for linha in quantidades.linhas:
        for dia in linha.dias:
            valor, quantidade = soma.get(dia.data, _ZERO)
            soma[dia.data] = (valor, quantidade + dia.quantidade)
    return {data: numeros for data, numeros in soma.items() if data <= fim}


def _corretoras(par: Par, status: Par, fim: date, compara: bool) -> dict[str, object]:
    """Compara com o total por status. Se a soma não bate, diz quanto e em que dias."""
    total = _no_periodo(status, fim)
    valores, quantidades = par
    valor = [_linha_no_periodo(linha, fim)[0] for linha in valores.linhas]
    quantidade = [_linha_no_periodo(linha, fim)[1] for linha in quantidades.linhas]
    codigos = [[linha.codigo for linha in mapa.linhas] for mapa in par]
    com_producao = {
        linha.codigo
        for mapa in par
        for linha in mapa.linhas
        if _linha_no_periodo(linha, fim) != _ZERO
    }
    dias_status, dias_soma = total[2], _soma_por_dia(par, fim)
    diferencas = [
        {
            "dia": data.isoformat(),
            "status": _numeros(*dias_status.get(data, _ZERO)),
            "corretoras": _numeros(*dias_soma.get(data, _ZERO)),
        }
        for data in sorted(dias_status.keys() | dias_soma.keys())
        if dias_status.get(data, _ZERO) != dias_soma.get(data, _ZERO)
    ]
    return {
        "quantas": len(com_producao),
        "soma": _numeros(sum(valor, Decimal(0)), sum(quantidade)),
        "total_da_resposta": _numeros(*_no_periodo(par, fim)[:2]),
        "sem_nome": len({x.codigo for mapa in par for x in mapa.linhas if not x.descricao.strip()}),
        "dias_diferentes": diferencas if compara else None,
        "soma_quantidade_bate": sum(quantidade) == total[1] if compara else None,
        "soma_valor_bate": abs(sum(valor, Decimal(0)) - total[0]) <= TOLERANCIA
        if compara
        else None,
        "codigo_repetido": any(len(set(c)) != len(c) for c in codigos),
    }


def resumir(
    status: dict[FimModo, Par], corretor: Par, fim: date, mudou: bool | None
) -> dict[str, object]:
    """O que se diz de um mês. Comparação que não prova nada sai `None`, nunca verdadeira:
    mês sem produção, ou produção que mudou (`None`: não deu para saber) durante a leitura.
    O modo dia seguinte falta nos meses de 31 dias."""
    vazio = all(_no_periodo(par, fim)[:2] == _ZERO for par in status.values())
    compara = not vazio and mudou is False
    sem_ultimo_dia = all(_dias(*par).get(fim, _ZERO) == _ZERO for par in status.values())
    seguinte, hora_24 = status.get(FimModo.DIA_SEGUINTE), status[FimModo.HORA_24]
    return {
        "sem_producao": vazio,
        "mudou_durante": mudou,
        "dia_seguinte": None if seguinte is None else _modo(seguinte, fim),
        "hora_24": _modo(hora_24, fim),
        "modos_iguais": _iguais(seguinte, hora_24, fim)
        if seguinte is not None and compara and not sem_ultimo_dia
        else None,
        "ultimo_dia_sem_producao": sem_ultimo_dia,
        "casas_decimais": None
        if vazio
        else _casas([corretor[0], *(par[0] for par in status.values())]),
        "valores_traz_quantidade": all(
            _quantidades(valores) == _quantidades(quantidades)
            for valores, quantidades in (status[FIM_MODO], corretor)
        )
        if compara
        else None,
        "status": _status(status[FIM_MODO], corretor, fim),
        "corretoras": _corretoras(corretor, status[FIM_MODO], fim, compara),
    }


def _sem_ordem(par: Par) -> list[object]:
    """Para comparar duas leituras sem depender da ordem das linhas."""
    return [
        (mapa.quantidade, mapa.valor, mapa.dias, sorted(mapa.linhas, key=lambda x: x.codigo))
        for mapa in par
    ]


def _medir(page: Page, inicio: date, fim: date) -> tuple[dict[str, object], Exception | None]:
    """O resumo do mês e o erro da releitura, que não apaga o que já foi medido."""

    def mapas(agrupamento: Agrupamento, modo: FimModo) -> Par:
        """Valores e Quantidade; o de Valores por último, que é como a tela fica."""
        quantidades, valores = (
            ler_mapa(consultar(page, Filtro(inicio, fim, agrupamento, exibicao, modo)))
            for exibicao in (Exibicao.QUANTIDADE, Exibicao.VALORES)
        )
        return valores, quantidades

    def ler_status() -> dict[FimModo, Par]:
        # hora 24 por último: o relatório sai com a Data Final no último dia do mês
        modos = [FimModo.DIA_SEGUINTE, FimModo.HORA_24]
        if (fim - inicio).days >= MAX_DIAS:  # com o dia seguinte, o portal responde erro 500
            modos.remove(FimModo.DIA_SEGUINTE)
        return {modo: mapas(Agrupamento.STATUS, modo) for modo in modos}

    status = ler_status()
    corretor = mapas(Agrupamento.CORRETOR, FIM_MODO)
    mudou, falha = None, None
    try:
        releitura = ler_status()
    except (ErroPortal, ErroResposta, PrecisaLogin) as erro:
        falha = erro
    else:
        mudou = any(_sem_ordem(status[modo]) != _sem_ordem(par) for modo, par in releitura.items())
    return resumir(status, corretor, fim, mudou), falha


def calibrar(
    page: Page, guarda: Guarda, meses: list[Mes], feitos: list[dict[str, object]] | None = None
) -> list[dict[str, object]]:
    """Com o Painel aberto. Um mês que falha leva o código; `PrecisaLogin` interrompe tudo.

    Cada mês entra em `feitos` assim que é medido, antes do relatório: o que já foi lido não se
    perde se algo parar a rodada.
    """
    saida = [] if feitos is None else feitos
    for inicio, fim in meses:
        mes: dict[str, object] = {"mes": f"{inicio:%Y-%m}", "fim": fim.isoformat()}
        try:
            resumo, falha = _medir(page, inicio, fim)
        except ErroPortal as erro:
            saida.append(mes | {"erro": erro.codigo, "http": erro.http})
        except ErroResposta as erro:  # formato diferente num mês antigo não esconde os outros
            saida.append(mes | {"erro": f"resposta:{erro.motivo}"})
        else:
            mes |= resumo
            saida.append(mes)
            if isinstance(falha, PrecisaLogin):
                raise falha
            if isinstance(falha, ErroPortal):
                mes["erro_releitura"] = falha.codigo
            elif isinstance(falha, ErroResposta):
                mes["erro_releitura"] = f"resposta:{falha.motivo}"
            mes["relatorio"] = _relatorio(page, guarda, inicio, fim)
    return saida
