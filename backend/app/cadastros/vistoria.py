"""Consulta passiva à Youse e fechamento dos pares verificados (spec 030)."""

import asyncio
import csv
import json
import sys
import time
from collections import Counter
from collections.abc import Callable, Coroutine, Iterator, Mapping
from contextlib import contextmanager, suppress
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Literal, NamedTuple, Protocol
from urllib.parse import urlsplit
from uuid import UUID

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page, Response
from playwright.async_api import TimeoutError as PlaywrightTimeout
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.base_corretores.adapters import youse_csv
from app.base_corretores.cruzamento import cruzar
from app.base_corretores.importador import inserir_revisao
from app.base_corretores.normalizacao import normalizar_documento
from app.cadastros.drive_legados import FalhaDrive, contexto_chrome
from app.cadastros.listas import (
    _CAPTCHA_VISIVEL,
    CAMPO_SENHA,
    FalhaLista,
    _reservar_login,
    entrar_youse,
    sem_login,
    trava_chrome,
)
from app.db import ROLE_CHECK_SQL
from app.robos.conexao import abrir_engine

_PORTAL = "https://parcerias.youse.com.br"
_GRAPHQL = "https://partner-gw-api.youse.com.br/v1/portal/graphql"
_TIMEOUT = 15000
# Mesmos estados aceitos por cadastro_fechar_vistoria (migração 0057).
_ABERTOS = "('solicitado', 'em_analise', 'pendente', 'pronto_para_envio')"
_Fechamento = Literal["fechado", "corretor_criado", "corretor_anonimizado"]


class FalhaVistoria(Exception):
    """Motivo fixo, seguro para a saída do comando."""


class CorretoraPortal(NamedTuple):
    codigo: str
    nome: str


class Adaptador(Protocol):
    @property
    def registros(self) -> Mapping[str, CorretoraPortal]: ...

    def nossas(self) -> set[str]: ...

    def consultar(self, cnpj: str) -> Literal["ja_existe", "livre"]: ...


def _cnpj(valor: object) -> str | None:
    documento = normalizar_documento(valor)
    return documento.digitos if documento.tipo == "pj" else None


def _operacao(resposta: Response, nome: str, pagina: int | None = None) -> bool:
    if resposta.url != _GRAPHQL or resposta.request.method != "POST":
        return False
    try:
        dados = resposta.request.post_data_json
    except (ValueError, PlaywrightError):
        return False
    if not isinstance(dados, dict) or dados.get("operationName") != nome:
        return False
    if pagina is None:
        return True
    variaveis = dados.get("variables")
    return isinstance(variaveis, dict) and variaveis.get("number") == pagina


class Youse:
    def __init__(
        self, pagina: Page, runner: asyncio.Runner, reservar_login: Callable[[], None] | None = None
    ):
        self.pagina = pagina
        self.runner = runner
        self.reservar_login = reservar_login
        self.registros: dict[str, CorretoraPortal] = {}

    async def _conferir_login(self) -> None:
        if await self.pagina.locator(_CAPTCHA_VISIVEL).count():
            raise FalhaVistoria("captcha_no_portal")
        if sem_login(self.pagina.url) or await self.pagina.locator(CAMPO_SENHA).count():
            raise FalhaVistoria("navegador_sem_login")

    async def _conferir_destino(self, caminho: str) -> None:
        await self._conferir_login()
        url = urlsplit(self.pagina.url)
        portal = urlsplit(_PORTAL)
        if url.scheme != portal.scheme or url.netloc != portal.netloc:
            raise FalhaVistoria("tela_inesperada")
        if url.path.rstrip("/") == caminho:
            return
        if url.path == "/":
            # A SPA pode chegar à raiz antes de montar o formulário de login.
            with suppress(PlaywrightTimeout):
                await self.pagina.locator(CAMPO_SENHA).first.wait_for(timeout=_TIMEOUT)
            await self._conferir_login()
        raise FalhaVistoria("tela_inesperada")

    async def _abrir(self, caminho: str) -> None:
        resposta = await self.pagina.goto(
            _PORTAL + caminho, wait_until="domcontentloaded", timeout=_TIMEOUT
        )
        if resposta and resposta.status == 401:
            await self._conferir_login()
            raise FalhaVistoria("navegador_sem_login")
        await self._conferir_destino(caminho.split("?")[0])
        if resposta and not resposta.ok:
            raise FalhaVistoria("tela_inesperada")

    async def _dados(self, resposta: Response, campo: str) -> dict[str, Any]:
        await self._conferir_login()
        if resposta.status == 401:
            raise FalhaVistoria("navegador_sem_login")
        if not resposta.ok:
            raise FalhaVistoria("erro_portal")
        try:
            carga = await asyncio.wait_for(resposta.json(), _TIMEOUT / 1000)
            dados = carga["data"][campo]
            if not isinstance(dados, dict) or carga.get("errors"):
                raise ValueError
            return dados
        except (KeyError, TypeError, ValueError):
            raise FalhaVistoria("resposta_inesperada") from None

    async def _pagina_nossas(self, numero: int) -> dict[str, Any]:
        async with self.pagina.expect_response(
            lambda resposta: _operacao(resposta, "queryBrokers", numero), timeout=_TIMEOUT
        ) as evento:
            if numero == 1:
                await self._abrir("/corretoras")
            else:
                link = self.pagina.locator(f"a:text-is('{numero:02d}')").first
                await link.click(timeout=_TIMEOUT)
                await self._conferir_destino("/corretoras")
        return await self._dados(await evento.value, "adminBrokers")

    async def _nossas(self) -> set[str]:
        registros: dict[str, CorretoraPortal] = {}
        pagina = await self._pagina_nossas(1)
        try:
            info = pagina["pageInfo"]
            total, paginas = info["totalCount"], info["totalPages"]
            if (
                type(total) is not int
                or total < 0
                or type(paginas) is not int
                or paginas < 0
                or (paginas == 0 and total != 0)
            ):
                raise ValueError
            ids: set[str] = set()
            for numero in range(1, max(1, paginas) + 1):
                if numero > 1:
                    pagina = await self._pagina_nossas(numero)
                itens = pagina["nodes"]
                info = pagina["pageInfo"]
                if (
                    info["totalCount"] != total
                    or info["totalPages"] != paginas
                    or not isinstance(itens, list)
                ):
                    raise ValueError
                for item in itens:
                    cnpj = _cnpj(item["documentNumber"])
                    codigo, nome = item["regulatoryCode"], item["name"]
                    if (
                        not cnpj
                        or not isinstance(codigo, (str, int))
                        or not str(codigo).strip()
                        or not isinstance(nome, str)
                        or not nome.strip()
                    ):
                        raise ValueError
                    if item["id"] in ids:  # a mesma página lida duas vezes
                        raise ValueError
                    ids.add(item["id"])
                    # o portal aceita dois pré-cadastros da mesma corretora: conta uma vez
                    novo = CorretoraPortal(str(codigo).strip(), nome.strip())
                    if registros.setdefault(cnpj, novo).codigo != novo.codigo:
                        raise ValueError
            if len(ids) != total:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise FalhaVistoria("lista_inesperada") from None
        self.registros = registros
        return set(registros)

    async def _consultar(self, cnpj: str) -> Literal["ja_existe", "livre"]:
        await self._abrir("/corretoras/cadastro")
        async with self.pagina.expect_response(
            lambda resposta: _operacao(resposta, "queryCnpjValidator"), timeout=_TIMEOUT
        ) as evento:
            await self.pagina.locator("input[name=documentNumber]").fill(cnpj, timeout=_TIMEOUT)
        dados = await self._dados(await evento.value, "partnerDocumentAvailability")
        if dados.get("reason") == "document_already_registered":
            return "ja_existe"
        if dados.get("reason") in (
            "document_not_found_or_invalid",
            "document_unavailable_on_susep",
        ):
            raise FalhaVistoria("cnpj_invalido_susep")
        if dados.get("available") is True:
            return "livre"
        raise FalhaVistoria("resposta_inesperada")

    async def _executar[T](self, operacao: Callable[[], Coroutine[Any, Any, T]]) -> T:
        for ultima in (False, True):
            try:
                try:
                    return await operacao()
                except (TimeoutError, PlaywrightTimeout):
                    await self._conferir_login()
                    raise FalhaVistoria("timeout") from None
                except PlaywrightError:
                    await self._conferir_login()
                    raise FalhaVistoria("erro_portal") from None
            except FalhaVistoria as falha:
                if ultima or str(falha) != "navegador_sem_login" or self.reservar_login is None:
                    raise
                if not (
                    sem_login(self.pagina.url) or await self.pagina.locator(CAMPO_SENHA).count()
                ):
                    raise
                try:
                    await entrar_youse(self.pagina, _PORTAL, self.reservar_login)
                except FalhaLista as login:
                    motivo = str(login)
                    if motivo == "login_bloqueado":
                        motivo = "navegador_sem_login"
                    raise FalhaVistoria(motivo) from None
                except PlaywrightError:
                    raise FalhaVistoria("login_recusado") from None
        raise AssertionError("inalcançável")

    def nossas(self) -> set[str]:
        return self.runner.run(self._executar(self._nossas))

    def consultar(self, cnpj: str) -> Literal["ja_existe", "livre"]:
        return self.runner.run(self._executar(lambda: self._consultar(cnpj)))


@contextmanager
def cliente_youse(reservar_login: Callable[[], None] | None = None) -> Iterator[Youse]:
    try:
        with contexto_chrome() as (contexto, runner):
            pagina = runner.run(contexto.new_page())
            try:
                yield Youse(pagina, runner, reservar_login)
            finally:
                runner.run(pagina.close())
    except (FalhaDrive, PlaywrightError):
        raise FalhaVistoria("navegador_indisponivel") from None


def _tenant(conn: Connection, nome_ou_id: str) -> UUID:
    papel, superusuario, bypass, dono = conn.execute(text(ROLE_CHECK_SQL)).one()
    if papel != "crm_owner" or superusuario or bypass or not dono:
        raise FalhaVistoria("papel_invalido")
    tenant: UUID | None
    try:
        valor = UUID(nome_ou_id)
    except ValueError:
        tenant = conn.execute(
            text("SELECT id FROM inquilinos WHERE nome = :v"), {"v": nome_ou_id}
        ).scalar_one_or_none()
    else:
        tenant = conn.execute(
            text("SELECT id FROM inquilinos WHERE id = :v"), {"v": valor}
        ).scalar_one_or_none()
    if not isinstance(tenant, UUID):
        raise FalhaVistoria("tenant_inexistente")
    return tenant


def _fixar(conn: Connection, tenant: UUID) -> None:
    conn.execute(text("SELECT set_config('app.tenant', :t, true)"), {"t": str(tenant)})


def _carregar_portal(
    engine: Engine, tenant: UUID, registros: Mapping[str, CorretoraPortal]
) -> None:
    if not registros:
        return
    with NamedTemporaryFile(mode="w+", encoding="utf-8", newline="", dir="/tmp") as arquivo:
        csv_saida = csv.writer(arquivo, delimiter=";")
        csv_saida.writerow(("codigo", "nome", "cnpj", "status_no_portal"))
        for cnpj, (codigo, nome) in registros.items():
            csv_saida.writerow((codigo, nome, cnpj, "Cadastrado"))
        arquivo.flush()
        dados = youse_csv.ler(Path(arquivo.name))
    with engine.begin() as conn:
        cruzar(conn, tenant, "youse", dados, parcial=False)


def _prever_fechamento(
    conn: Connection, tenant: UUID, par_id: UUID, cnpj: str
) -> _Fechamento | None:
    _fixar(conn, tenant)
    par = conn.execute(
        text(f"""
            SELECT c.id AS corretor_id, c.anonimizado_em IS NOT NULL AS anonimizado
              FROM pedido_seguradoras s
              LEFT JOIN corretores c ON c.tenant_id = s.tenant_id AND c.documento = s.cnpj
             WHERE s.tenant_id = :t AND s.id = :par AND s.cnpj = :cnpj
               AND s.seguradora = 'youse' AND s.status IN {_ABERTOS}
        """),
        {"t": tenant, "par": par_id, "cnpj": cnpj},
    ).one_or_none()
    if par is None:
        return None
    if par.anonimizado:
        return "corretor_anonimizado"
    return "corretor_criado" if par.corretor_id is None else "fechado"


def _fechar(
    conn: Connection,
    tenant: UUID,
    par_id: UUID,
    cnpj: str,
    resultado: Literal["concluido", "outra_assessoria"],
    codigo: str | None,
) -> _Fechamento | None:
    _fixar(conn, tenant)
    par = conn.execute(
        text("SELECT * FROM cadastro_fechar_vistoria(:t, :par, :cnpj, :resultado)"),
        {"t": tenant, "par": par_id, "cnpj": cnpj, "resultado": resultado},
    ).one_or_none()
    if par is None:
        return None
    concluir = resultado == "concluido"
    corretor = par.corretor_id
    if corretor is None:
        return "corretor_anonimizado"

    params = {
        "t": tenant,
        "corretor": corretor,
        "status": "cadastrado" if concluir else "outra_assessoria",
        "codigo": codigo,
    }
    atualizado = conn.execute(
        text("""
            INSERT INTO vinculos_seguradora
                (tenant_id, corretor_id, seguradora, status_verificado,
                 codigo_na_seguradora, fonte, verificado_em)
            VALUES (:t, :corretor, 'youse', CAST(:status AS status_vinculo),
                    :codigo, 'portal', now())
            ON CONFLICT (tenant_id, corretor_id, seguradora) DO UPDATE
               SET status_verificado = EXCLUDED.status_verificado,
                   codigo_na_seguradora = coalesce(EXCLUDED.codigo_na_seguradora,
                                                   vinculos_seguradora.codigo_na_seguradora),
                   fonte = EXCLUDED.fonte, verificado_em = EXCLUDED.verificado_em,
                   verificado_por = NULL
             WHERE vinculos_seguradora.fonte <> 'manual'
            RETURNING status_planilha
        """),
        params,
    ).scalar_one_or_none()
    if atualizado is None:
        manual = conn.execute(
            text("""
                SELECT s.nome, v.status_planilha, v.status_verificado
                  FROM vinculos_seguradora v
                  JOIN seguradoras s ON s.codigo = v.seguradora
                 WHERE v.tenant_id = :t AND v.corretor_id = :corretor AND v.seguradora = 'youse'
            """),
            params,
        ).one()
        if manual.status_verificado != params["status"]:
            inserir_revisao(
                conn,
                tenant,
                "divergencia_status",
                corretor,
                {
                    "seguradora": manual.nome,
                    "motivo": "manual_diverge",
                    "codigo": codigo,
                    "status_planilha": manual.status_planilha,
                    "status_manual": manual.status_verificado,
                    "status_verificado": params["status"],
                },
            )
    return "corretor_criado" if par.corretor_criado else "fechado"


def vistoriar(
    engine: Engine,
    adaptador: Adaptador,
    tenant: UUID,
    *,
    dry_run: bool = False,
    limite: int | None = None,
    pausa: float = 2,
) -> dict[str, object]:
    with engine.begin() as conn:
        tenant = _tenant(conn, str(tenant))
        _fixar(conn, tenant)
        pares = conn.execute(
            text(f"""
                SELECT s.id, p.cnpj FROM pedido_seguradoras s
                  JOIN pedidos_cadastro p ON p.tenant_id = s.tenant_id AND p.id = s.pedido_id
                 WHERE s.tenant_id = :t AND s.seguradora = 'youse' AND s.status IN {_ABERTOS}
                   AND cadastro_trava_equipe(s.tenant_id, s.pedido_id, s.seguradora,
                                             s.enviado_por_fora_em) IS NULL
                 ORDER BY s.criado_em, s.id LIMIT :limite
            """),
            {"t": tenant, "limite": limite},
        ).all()

    nossas = adaptador.nossas()
    contagem = dict(
        nossas_no_portal=len(nossas),
        consultados=0,
        concluido=0,
        outra_assessoria=0,
        sem_cadastro=0,
        corretor_criado=0,
        corretor_anonimizado=0,
        divergente=0,
    )
    falhas: Counter[str] = Counter()
    fechamentos: list[tuple[UUID, str, Literal["concluido", "outra_assessoria"]]] = []
    for par_id, documento in pares:
        cnpj = _cnpj(documento)
        if cnpj is None:
            falhas["sem_cnpj"] += 1
            continue
        if contagem["consultados"]:
            time.sleep(pausa)
        contagem["consultados"] += 1
        try:
            consulta = adaptador.consultar(cnpj)
        except FalhaVistoria as falha:
            if str(falha).startswith("login_") or str(falha) in {
                "navegador_sem_login",
                "captcha_no_portal",
            }:
                raise
            falhas[str(falha)] += 1
            continue
        if cnpj in nossas:
            contagem["divergente"] += int(consulta == "livre")
            fechamentos.append((par_id, cnpj, "concluido"))
        elif consulta == "ja_existe":
            fechamentos.append((par_id, cnpj, "outra_assessoria"))
        elif consulta == "livre":
            contagem["sem_cadastro"] += 1

    # Completa as consultas antes de gravar: expiração da sessão cancela o lote inteiro.
    cnpjs_previstos: set[str] = set()
    for par_id, cnpj, resultado in fechamentos:
        with engine.begin() as conn:
            if dry_run:
                fechamento = _prever_fechamento(conn, tenant, par_id, cnpj)
                if fechamento == "corretor_criado":
                    if cnpj in cnpjs_previstos:
                        fechamento = "fechado"
                    cnpjs_previstos.add(cnpj)
            else:
                codigo = adaptador.registros[cnpj].codigo if cnpj in nossas else None
                fechamento = _fechar(conn, tenant, par_id, cnpj, resultado, codigo)
        if fechamento is not None:
            contagem[resultado] += 1
            if fechamento == "corretor_anonimizado" or (
                fechamento == "corretor_criado" and resultado == "outra_assessoria"
            ):
                contagem[fechamento] += 1
    if not dry_run:
        _carregar_portal(engine, tenant, adaptador.registros)
    return {**contagem, "falha": dict(sorted(falhas.items()))}


def vistoria_cli(
    url: str | None, seguradora: str, tenant: str, dry_run: bool, limite: int | None, pausa: float
) -> int:
    if seguradora != "youse":
        print("configuracao_invalida", file=sys.stderr)
        return 2
    engine = None
    try:
        engine = abrir_engine(url)
        if engine is None:
            print("configuracao_invalida", file=sys.stderr)
            return 2
        with engine.connect() as conn:
            tenant_id = _tenant(conn, tenant)

        try:
            with (
                trava_chrome(),
                cliente_youse(partial(_reservar_login, engine, tenant_id, "youse")) as adaptador,
            ):
                resultado = vistoriar(
                    engine, adaptador, tenant_id, dry_run=dry_run, limite=limite, pausa=pausa
                )
        except FalhaLista as falha:  # chrome_ocupado
            raise FalhaVistoria(str(falha)) from None
    except FalhaVistoria as falha:
        print(str(falha), file=sys.stderr)
        return 2
    except SQLAlchemyError:
        print("falha_banco", file=sys.stderr)
        return 2
    except (OSError, ValueError):
        print("falha_carga_portal", file=sys.stderr)
        return 2
    except Exception:
        print("erro_inesperado", file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            engine.dispose()
    print(json.dumps(resultado))
    return int(bool(resultado["falha"]))
