"""Autopreenchimento do portal (spec 017, regra 7): Receita + SUSEP em até 5 s, com cache.

Da Receita sai o cadastro público do CNPJ (razão, fantasia, situação, endereço, CNAEs, contato,
qualificação dos sócios, Simples/MEI) só para o formulário: nada disso vai a log nem a disco
(só o cache em memória). Da SUSEP, só código e situação (nome e documento devolvidos pela
SUSEP não saem).
O CNPJ nunca vai a log.
"""

import hashlib
import json
import logging
import math
import time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from threading import BoundedSemaphore, Lock, Timer
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from app.base_corretores import receita, susep
from app.base_corretores.rotas import _reservar_receitaws

ORCAMENTO = 5.0
TIMEOUT_HTTP = 2.0
PRAZO_VAGA = 3 * ORCAMENTO  # trabalho pendurado além disso perde a vaga (thread abandonado)
TTL = 24 * 60 * 60
TTL_SEM_SUSEP = 10 * 60  # resultado sem a SUSEP (disjuntor aberto): cache curto
TTL_SUSEP = 24 * 60 * 60  # cache em disco da SUSEP: situação muda (cancelada, suspensa)
TTL_SUSEP_AUSENTE = 6 * 60 * 60  # "sem registro" expira antes: o registro pode sair
LIMITE_CACHE = 1024
FALHAS_PARA_ABRIR = 3
PAUSA_SUSEP = 5 * 60
CACHE_SUSEP = Path.home() / ".cache" / "crm" / "publico-susep"

Situacao = Literal["ok", "ausente", "falha"]


class Endereco(BaseModel):
    cep: str | None
    logradouro: str | None
    numero: str | None
    complemento: str | None
    bairro: str | None
    municipio: str | None
    uf: str | None


class Cnae(BaseModel):
    codigo: str  # 0000-0/00
    descricao: str | None


class Socio(BaseModel):
    """Sem o nome (LGPD): a rota é pública; só a qualificação, para contar e resumir."""

    qualificacao: str | None


class CnpjSaida(BaseModel):
    receita: Situacao
    razao_social: str | None = None
    endereco: Endereco | None = None
    nome_fantasia: str | None = None
    situacao_cadastral: str | None = None  # ATIVA, BAIXADA... (maiúsculas, sem acento)
    data_situacao_cadastral: date | None = None
    data_abertura: date | None = None
    natureza_juridica: str | None = None
    porte: str | None = None
    capital_social: float | None = None
    cnae_principal: Cnae | None = None
    cnaes_secundarios: list[Cnae] = Field(default_factory=list)
    telefones: list[str] = Field(default_factory=list)  # só dígitos, com DDD
    email: str | None = None
    socios: list[Socio] = Field(default_factory=list)
    simples: bool | None = None
    mei: bool | None = None
    susep: Situacao
    susep_codigo: str | None = None
    susep_situacao: str | None = None


_MASCARAS = (
    (susep.URL, susep.URL + "?[mascarado]"),
    (receita.BRASILAPI.split("{")[0], receita.BRASILAPI.format("[mascarado]")),
    (receita.RECEITAWS.split("{")[0], receita.RECEITAWS.format("[mascarado]")),
)


def _ocultar_cnpj(registro: logging.LogRecord) -> bool:
    args = registro.args
    if isinstance(args, tuple) and len(args) > 1 and isinstance(args[1], httpx.URL):
        url = str(args[1])
        for prefixo, mascara in _MASCARAS:
            if url.startswith(prefixo):
                registro.args = (args[0], mascara, *args[2:])
                break
    return True


logging.getLogger("httpx").addFilter(_ocultar_cnpj)
_log = logging.getLogger(__name__)

# shortcut: folga para 2 pares de threads abandonados (PRAZO_VAGA); se houver mais, a fila cresce
# e as consultas dão "falha" até eles terminarem. Se acontecer, contar os abandonados.
_pool = ThreadPoolExecutor(max_workers=2 * 2 + 4, thread_name_prefix="publico-cnpj")
_vagas = BoundedSemaphore(2)  # consultas em andamento (até o fim real); cheio -> 503
_lock = Lock()
_cache: OrderedDict[str, tuple[float, CnpjSaida, bool]] = (
    OrderedDict()
)  # (validade, saída, sem_susep)
# Disjuntor da SUSEP (sob _lock). Depois da pausa a consulta volta (meio-aberto): uma falha
# reabre, um sucesso zera. No meio-aberto só uma consulta sonda a SUSEP (_susep_sonda).
_susep_falhas = 0
_susep_aberto_ate = 0.0
_susep_sonda = False


def _susep_aberta_sem_lock() -> bool:
    return _susep_falhas >= FALHAS_PARA_ABRIR and time.monotonic() < _susep_aberto_ate


def _susep_aberta() -> bool:
    with _lock:
        return _susep_aberta_sem_lock()


def _susep_pode_consultar() -> bool:
    """Fechado: sim. Aberto: não. Meio-aberto: só a primeira consulta (a sonda)."""
    global _susep_sonda
    with _lock:
        if _susep_falhas < FALHAS_PARA_ABRIR:
            return True
        if time.monotonic() < _susep_aberto_ate or _susep_sonda:
            return False
        _susep_sonda = True
        return True


def _susep_registrar(ok: bool) -> None:
    global _susep_falhas, _susep_aberto_ate, _susep_sonda
    with _lock:
        _susep_sonda = False
        _susep_falhas = 0 if ok else _susep_falhas + 1
        if _susep_falhas >= FALHAS_PARA_ABRIR:
            _susep_aberto_ate = time.monotonic() + PAUSA_SUSEP


def _texto(valor: object) -> str | None:
    return (str(valor).strip() or None) if valor is not None else None


def _digitos(valor: object) -> str | None:
    if valor is None:
        return None
    return "".join(c for c in str(valor) if c.isdigit()) or None


def _data(valor: object) -> date | None:
    """BrasilAPI manda AAAA-MM-DD; ReceitaWS, DD/MM/AAAA."""
    t = _texto(valor)
    for formato in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(t or "", formato).date()
        except ValueError:
            pass
    return None


def _cnae(codigo: object, descricao: object) -> Cnae | None:
    """6622300 (BrasilAPI) ou 66.22-3-00 (ReceitaWS) -> 6622-3/00; zerado = não informado."""
    # int perde o zero à esquerda (0111301 -> 111301)
    d = str(codigo).zfill(7) if isinstance(codigo, int) else _digitos(codigo)
    if d is None or len(d) != 7 or not int(d):
        return None
    return Cnae(codigo=f"{d[:4]}-{d[4]}/{d[5:]}", descricao=_texto(descricao))


def _capital(valor: object) -> float | None:
    try:
        v = float(str(valor)) if valor not in (None, "") else None
    except ValueError:
        return None
    return v if v is not None and math.isfinite(v) else None  # NaN/inf quebram o JSON


def _opcao(valor: object) -> bool | None:
    """BrasilAPI: booleano; ReceitaWS: {"optante": booleano}."""
    if isinstance(valor, dict):
        valor = valor.get("optante")
    return valor if isinstance(valor, bool) else None


def _lista(valor: object) -> list[dict[str, Any]]:
    return [i for i in valor if isinstance(i, dict)] if isinstance(valor, list) else []


def _projetar(d: dict[str, Any]) -> dict[str, Any]:
    """Campos da CnpjSaida. BrasilAPI (razao_social, descricao_tipo_de_logradouro) ou
    ReceitaWS (nome, fantasia, atividade_principal)."""
    basico = receita._interpretar(d)
    brasilapi = "razao_social" in d
    logradouro = _texto(d.get("logradouro"))
    tipo = _texto(d.get("descricao_tipo_de_logradouro"))
    if tipo and logradouro and not logradouro.upper().startswith(tipo.upper()):
        logradouro = f"{tipo} {logradouro}"
    cep = _digitos(d.get("cep"))
    if brasilapi:
        principal = _cnae(d.get("cnae_fiscal"), d.get("cnae_fiscal_descricao"))
        secundarios = [
            (c.get("codigo"), c.get("descricao")) for c in _lista(d.get("cnaes_secundarios"))
        ]
        brutos: list[object] = [d.get("ddd_telefone_1"), d.get("ddd_telefone_2")]
        socios = [s.get("qualificacao_socio") for s in _lista(d.get("qsa"))]
        datas = (d.get("data_situacao_cadastral"), d.get("data_inicio_atividade"))
        opcoes = (d.get("opcao_pelo_simples"), d.get("opcao_pelo_mei"))
    else:
        [p, *_] = _lista(d.get("atividade_principal")) or [{}]
        principal = _cnae(p.get("code"), p.get("text"))
        secundarios = [
            (c.get("code"), c.get("text")) for c in _lista(d.get("atividades_secundarias"))
        ]
        brutos = list(str(d.get("telefone") or "").split("/"))
        socios = [s.get("qual") for s in _lista(d.get("qsa"))]
        datas = (d.get("data_situacao"), d.get("abertura"))
        opcoes = (d.get("simples"), d.get("simei"))
    telefones = [t for t in map(_digitos, brutos) if t and 10 <= len(t) <= 11]
    email = _texto(d.get("email"))
    return {
        "razao_social": basico.razao_social,
        "endereco": Endereco(
            cep=cep if cep and len(cep) == 8 else None,
            logradouro=logradouro,
            numero=_texto(d.get("numero")),
            complemento=_texto(d.get("complemento")),
            bairro=_texto(d.get("bairro")),
            municipio=_texto(d.get("municipio")),
            uf=_texto(d.get("uf")),
        ),
        "nome_fantasia": basico.nome_fantasia,
        "situacao_cadastral": basico.situacao,
        "data_situacao_cadastral": _data(datas[0]),
        "data_abertura": _data(datas[1]),
        "natureza_juridica": _texto(d.get("natureza_juridica")),
        "porte": _texto(d.get("porte") or d.get("descricao_porte")),
        "capital_social": _capital(d.get("capital_social")),
        "cnae_principal": principal,
        "cnaes_secundarios": [c for c in (_cnae(*s) for s in secundarios) if c],
        "telefones": list(dict.fromkeys(telefones)),
        "email": email.lower() if email and "@" in email else None,
        "socios": [Socio(qualificacao=_texto(q)) for q in socios],
        "simples": _opcao(opcoes[0]),
        "mei": _opcao(opcoes[1]),
    }


class _Estourou(Exception):
    pass


def _cliente(limite: float) -> httpx.Client:
    """IPv4 (o servidor não tem rota IPv6) e timeout de cada pedido = min(TIMEOUT_HTTP, o que
    resta do orçamento): o prazo vale para o total, não só por operação."""

    def prazo(pedido: httpx.Request) -> None:
        resta = limite - time.monotonic()
        if resta <= 0:
            raise _Estourou
        pedido.extensions["timeout"] = httpx.Timeout(min(TIMEOUT_HTTP, resta)).as_dict()

    return httpx.Client(
        transport=httpx.HTTPTransport(local_address="0.0.0.0"),  # sem retries: não passa pelo prazo
        headers={"User-Agent": receita.USER_AGENT},
        event_hooks={"request": [prazo]},
    )


def _buscar(cliente: httpx.Client, url: str) -> tuple[dict[str, Any] | None, bool]:
    """(dados, ausente): 404 da BrasilAPI ou 'não encontrado' da ReceitaWS = ausente."""
    try:
        r = cliente.get(url)
        if r.status_code == 404:
            return None, True
        if r.status_code != 200:
            return None, False
        d = r.json()
    except (httpx.HTTPError, ValueError):
        return None, False
    if receita._valido(d):
        return d, False
    ausente = isinstance(d, dict) and "não encontrad" in str(d.get("message", "")).lower()
    return None, ausente


def _receita(cnpj: str, limite: float) -> tuple[Situacao, dict[str, Any] | None]:
    with _cliente(limite) as cliente:
        try:
            d, ausente = _buscar(cliente, receita.BRASILAPI.format(cnpj))
            if d is None and _reservar_receitaws():
                d, ausente_reserva = _buscar(cliente, receita.RECEITAWS.format(cnpj))
                ausente = ausente or ausente_reserva
        except _Estourou:
            return "falha", None
    if d is not None:
        return "ok", d
    return ("ausente" if ausente else "falha"), None


SusepMinimo = tuple[str | None, str] | None  # (número SUSEP, situação) ou ausente


def _arquivo_cache(cnpj: str) -> Path:
    # nome sem o CNPJ em claro
    return CACHE_SUSEP / (hashlib.sha256(cnpj.encode()).hexdigest() + ".json")


def _ler_cache(cnpj: str) -> SusepMinimo | Literal["falha"]:
    """Só a projeção mínima; arquivo ausente, ilegível, fora do formato, sem `ts` ou vencido =
    "falha" (consulta de novo)."""
    try:
        d = json.loads(_arquivo_cache(cnpj).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "falha"
    if not isinstance(d, dict) or not isinstance(d.get("ts"), int | float):
        return "falha"
    idade = time.time() - d["ts"]  # relógio de parede: o arquivo sobrevive ao processo
    if d.keys() == {"ausente", "ts"} and d["ausente"] is True:
        return None if 0 <= idade <= TTL_SUSEP_AUSENTE else "falha"
    # formato antigo ({"codigo": UUID interno}) cai aqui como miss
    if d.keys() == {"numero", "situacao", "ts"} and 0 <= idade <= TTL_SUSEP:
        if isinstance(d["numero"], str | None) and isinstance(d["situacao"], str):
            return d["numero"], d["situacao"]
    return "falha"


def _gravar_cache(cnpj: str, valor: SusepMinimo) -> None:
    """Falha de disco não derruba a consulta e não vai a log (o caminho deriva do CNPJ)."""
    dados: dict[str, object] = (
        {"ausente": True} if valor is None else {"numero": valor[0], "situacao": valor[1]}
    )
    dados["ts"] = time.time()
    try:
        CACHE_SUSEP.mkdir(parents=True, exist_ok=True)
        _arquivo_cache(cnpj).write_text(json.dumps(dados), encoding="utf-8")
    except OSError:
        pass


def _susep(cnpj: str, limite: float) -> SusepMinimo | Literal["falha", "indisponivel"]:
    """Cache próprio só com código e situação (nome e documento da SUSEP nunca são gravados)."""
    em_cache = _ler_cache(cnpj)
    if em_cache != "falha":
        return em_cache
    if not _susep_pode_consultar():
        return "indisponivel"
    ok = False  # exceção inesperada conta como falha e segue subindo
    try:
        resultado = _consultar_susep(cnpj, limite)
        ok = resultado != "falha"
        return resultado
    finally:
        _susep_registrar(ok)


def situacao_susep(cnpj: str) -> SusepMinimo | Literal["indisponivel"]:
    """Envio do pedido: o mesmo cache e o mesmo disjuntor da busca, no mesmo orçamento.
    Falha, estouro ou disjuntor aberto = "indisponivel" (o pedido segue, marcado para conferir)."""
    try:
        r = _susep(cnpj, time.monotonic() + ORCAMENTO)
    except Exception:  # sem log: a exceção pode trazer o CNPJ
        return "indisponivel"
    return "indisponivel" if r == "falha" else r


def _consultar_susep(cnpj: str, limite: float) -> SusepMinimo | Literal["falha"]:

    def dormir(segundos: float) -> None:
        if time.monotonic() + segundos > limite:
            raise _Estourou
        time.sleep(segundos)

    with _cliente(limite) as c:
        try:
            dados = susep._buscar(cnpj, c, dormir)
        except _Estourou:
            return "falha"
    reg = susep._interpretar(dados, cnpj) if dados is not None else "falha"
    if reg == "falha":
        return "falha"
    valor = None if reg is None else (reg.numero, reg.situacao)
    _gravar_cache(cnpj, valor)
    return valor


def _devolver_vaga_ao_fim(*futuros: Future[Any]) -> None:
    """A vaga só volta quando o trabalho termina de fato, não no fim do orçamento: o trabalho
    pendente fica limitado às vagas, mesmo com a resposta já enviada. Passado PRAZO_VAGA, a vaga
    volta mesmo assim e o thread fica abandonado: uma consulta pendurada não prende a vaga."""
    restantes = [len(futuros)]
    trava = Lock()

    def devolver() -> bool:
        with trava:
            if restantes[0] <= 0:
                return False
            restantes[0] = 0
        _vagas.release()
        return True

    def estourou() -> None:
        if devolver():  # sem o CNPJ no log
            _log.warning("consulta de CNPJ passou do prazo; vaga liberada, thread abandonado")

    relogio = Timer(PRAZO_VAGA, estourou)
    relogio.daemon = True
    relogio.start()

    def terminou(_f: Future[Any]) -> None:
        with trava:
            restantes[0] -= 1
            fim = restantes[0] == 0
        if fim:
            relogio.cancel()
            _vagas.release()

    for f in futuros:
        f.add_done_callback(terminou)


def _resultado(futuro: Future[Any], limite: float) -> Any:
    """Estouro do orçamento ou erro inesperado = "falha" daquela fonte; a outra segue."""
    try:
        return futuro.result(timeout=max(0.0, limite - time.monotonic()))
    except Exception:  # inclui o TimeoutError do futuro; sem log: a exceção pode trazer o CNPJ
        return "falha"


def consultar(cnpj: str) -> CnpjSaida | None:
    """None = sem vaga (503). Falha de uma fonte não derruba a outra."""
    with _lock:
        entrada = _cache.get(cnpj)
        # entrada sem SUSEP só vale com o disjuntor aberto; fechado, consulta de novo
        if (
            entrada is not None
            and entrada[0] > time.monotonic()
            and not (entrada[2] and not _susep_aberta_sem_lock())
        ):
            _cache.move_to_end(cnpj)
            return entrada[1]
    if not _vagas.acquire(blocking=False):
        return None
    limite = time.monotonic() + ORCAMENTO
    try:
        f_receita = _pool.submit(_receita, cnpj, limite)
    except BaseException:
        _vagas.release()
        raise
    try:
        f_susep = _pool.submit(_susep, cnpj, limite)
    except BaseException:
        _devolver_vaga_ao_fim(f_receita)
        raise
    _devolver_vaga_ao_fim(f_receita, f_susep)
    r_receita = _resultado(f_receita, limite)
    sit_receita: Situacao
    dados: dict[str, Any] | None
    sit_receita, dados = ("falha", None) if r_receita == "falha" else r_receita
    reg = _resultado(f_susep, limite)
    saida = CnpjSaida(
        receita=sit_receita, susep="falha", **(_projetar(dados) if dados is not None else {})
    )
    if reg is None:
        saida.susep = "ausente"
    elif reg not in ("falha", "indisponivel"):  # indisponivel = disjuntor aberto: sai como falha
        saida.susep, saida.susep_codigo, saida.susep_situacao = "ok", reg[0], reg[1]
    sem_susep = reg == "indisponivel"
    if saida.receita != "falha" and (
        saida.susep != "falha" or sem_susep
    ):  # falha não entra no cache
        ttl = TTL_SEM_SUSEP if sem_susep else TTL
        with _lock:
            _cache[cnpj] = (time.monotonic() + ttl, saida, sem_susep)
            _cache.move_to_end(cnpj)
            if len(_cache) > LIMITE_CACHE:
                _cache.popitem(last=False)
    return saida


def receita_do_pedido(cnpj: str) -> CnpjSaida | None:
    """Spec 026: data de abertura, capital e fantasia do pedido, da mesma consulta do portal
    (o cache de 24 h da etapa 1). Falha, sem vaga ou sem dado = None (o pedido segue)."""
    try:
        saida = consultar(cnpj)
    except Exception:  # sem log: a exceção pode trazer o CNPJ
        return None
    return saida if saida is not None and saida.receita == "ok" else None
