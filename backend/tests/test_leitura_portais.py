"""Comando leitura-portais (spec 043, entrega 1). Sem portal: o coletor é falso. Só dados
fictícios."""

import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.cadastros import leitura_navegador
from app.cadastros import leitura_portais as lt
from app.cadastros.leitura_arquivo import processar
from app.cadastros.leitura_gravador import aplicar_coleta
from app.cadastros.listas import FalhaLista, _reservar_login
from app.robos.avisos import montar
from tests.base_corretores.test_leitura_portal import NOVA, Falsas
from tests.test_producao_db import Pessoa, entrar
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno


def test_chave_desligada_por_padrao(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(lt.CHAVE, raising=False)
    assert lt.ligadas() == set()
    monkeypatch.setenv(lt.CHAVE, "ezze, suhai,bradesco,xyz")
    assert lt.ligadas() == {"ezze", "suhai"}  # Bradesco fica para a entrega 2


def test_recusa_seguradora_desligada_sem_dry_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(lt.CHAVE, raising=False)
    assert lt.leitura_portais_cli("postgresql://x", "t", ["ezze"], dry_run=False) == 2
    assert "desligada" in capsys.readouterr().err


def test_pular() -> None:
    assert lt.pular([]) is None
    assert lt.pular([("falha", "erro_portal")]) is None
    assert lt.pular([("falha", "erro_portal"), ("falha", "timeout")]) == "tentativas_esgotadas"
    assert lt.pular([("concluida", None)]) == "ja_lida_hoje"
    assert lt.pular([("precisa_login", "login_captcha")]) == "login_bloqueado"
    assert lt.pular([("precisa_login", "navegador_sem_login")]) is None


def test_aviso_so_com_contagens() -> None:
    texto = montar("leitura_portais", "leitura_cadastros", "Ezze 2, Suhai 1")
    assert "Leitura dos portais" in texto and "Ezze 2, Suhai 1" in texto


def test_escolha_de_usuario_pede_uma_pessoa_e_pode_repetir_no_dia() -> None:
    assert lt.situacao_da_falha("escolha_de_usuario") == "precisa_login"
    assert lt.pular([("precisa_login", "escolha_de_usuario")]) is None


def test_leitura_registrada_e_uma_rodando_por_vez(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    leitura = lt._iniciar(owner_engine, tenant, "ezze")
    assert leitura is not None
    assert lt._iniciar(owner_engine, tenant, "ezze") is None  # outra rodando
    linhas = [("E1", "Omicron Ficticia", NOVA, "Ativo")]
    resultado = aplicar_coleta(
        owner_engine, tenant, "ezze", Falsas(), False, lambda _: (linhas, 1),
        processar=partial(processar, pasta=tmp_path),
    )  # fmt: skip
    lt._concluir(owner_engine, tenant, leitura, *resultado)
    with owner_engine.begin() as conn:
        linha = conn.execute(
            text("SELECT situacao, total_portal, novos, revisao FROM leituras_portal")
        ).one()
    assert tuple(linha) == ("concluida", 1, 1, 0)
    assert lt.pular(lt._historico(owner_engine, tenant, "ezze")) == "ja_lida_hoje"


# --- GET /robos/leituras-portal e RLS de leituras_portal (spec 043) ---


def test_leituras_portal_rota_e_isolamento(
    owner_engine: Engine, app_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    a, b = equipe["gestor"], equipe["gestor_t2"]
    with owner_engine.begin() as conn:
        for tenant_id, seg, sit, motivo in (
            (a.tenant, "ezze", "falha", "erro_portal"),
            (a.tenant, "ezze", "concluida", None),
            (a.tenant, "suhai", "precisa_login", "login_captcha"),
            (b.tenant, "justos", "freio", None),
        ):
            conn.execute(
                text(
                    "INSERT INTO leituras_portal (tenant_id, seguradora, situacao, motivo,"
                    " concluida_em, novos) VALUES (:t, :s, :sit, :m, now(), 1)"
                ),
                {"t": tenant_id, "s": seg, "sit": sit, "m": motivo},
            )
    leituras = interno(a).get("/robos/leituras-portal").json()
    assert [(x["seguradora"], x["situacao"]) for x in leituras] == [
        ("ezze", "concluida"),
        ("suhai", "precisa_login"),
    ]
    assert interno(equipe["administrativo"]).get("/robos/leituras-portal").status_code == 200
    assert interno(equipe["comercial"]).get("/robos/leituras-portal").status_code == 403
    from tests.base_corretores.test_leitura_portal import corretor, sql

    for pessoa, seg in ((a, "suhai"), (b, "justos")):
        cid = corretor(owner_engine, pessoa.tenant, "Ficticia", NOVA)
        sql(
            owner_engine,
            "INSERT INTO ausencias_portal VALUES (:t,:c,:s,1,current_date)",
            t=pessoa.tenant,
            c=cid,
            s=seg,
        )
    for pessoa, esperado in ((a, {"ezze", "suhai"}), (b, {"justos"})):
        with app_engine.begin() as conn:  # a RLS isola sozinha
            entrar(conn, pessoa)
            vistas = set(conn.execute(text("SELECT seguradora FROM leituras_portal")).scalars())
            assert conn.execute(text("SELECT tenant_id FROM ausencias_portal")).scalars().all() == [
                pessoa.tenant
            ]
        assert vistas == esperado
    with app_engine.begin() as conn:
        entrar(conn, equipe["administrativo"])
        assert conn.execute(text("SELECT tenant_id FROM ausencias_portal")).scalars().all() == [
            a.tenant
        ]
    with app_engine.begin() as conn:  # comercial não lê nem pela RLS
        entrar(conn, equipe["comercial"])
        assert conn.execute(text("SELECT count(*) FROM leituras_portal")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM ausencias_portal")).scalar_one() == 0


def test_robo_nao_grava_cache_susep(tmp_path: Path) -> None:
    import httpx

    from tests.base_corretores.test_leitura_portal import CPF

    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"retorno": {"totalRegistros": 0, "registros": []}})
        )
    ) as http:
        assert lt.Consultas(http, tmp_path).susep(CPF) is None
    assert not list(tmp_path.rglob("*.json"))


@pytest.mark.parametrize("folga", [-1.0, 0.5])
def test_receita_e_susep_param_no_prazo(tmp_path: Path, folga: float) -> None:
    import httpx

    from tests.base_corretores.test_leitura_portal import CPF

    pedidos: list[str] = []

    def fora_do_ar(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(pedido.url.host)
        return httpx.Response(503)

    with httpx.Client(transport=httpx.MockTransport(fora_do_ar)) as http:
        inicio = time.monotonic()
        consultas = lt.Consultas(http, tmp_path, prazo=inicio + folga)
        assert consultas.receita(NOVA) is None
        assert consultas.susep(CPF) == "falha"
        assert time.monotonic() - inicio < 1
    # com folga, cada fonte só chega ao primeiro pedido: a espera até o próximo passaria do prazo
    assert len(pedidos) <= 2 and bool(pedidos) == (folga > 0)


@pytest.mark.navegador
def test_prazo_corta_o_playwright_travado() -> None:
    from playwright.sync_api import Error, sync_playwright

    inicio = time.monotonic()
    with pytest.raises(lt._FimDoPrazo), sync_playwright() as pw:
        try:
            navegador = pw.chromium.launch(headless=True)
        except Error:
            pytest.skip("chromium indisponível")
        pagina = navegador.new_page()
        with lt._cortar_em(1):
            pagina.evaluate("() => new Promise(() => {})")
    assert time.monotonic() - inicio < 30


def test_reserva_login_uma_vez_e_recupera_abandono(owner_engine: Engine, tenant: uuid.UUID) -> None:
    assert lt._iniciar(owner_engine, tenant, "ezze") is not None
    lt._interromper_abandonadas(owner_engine, tenant)
    assert lt._historico(owner_engine, tenant, "ezze") == [("falha", "interrompida")]
    _reservar_login(owner_engine, tenant, "ezze")
    with pytest.raises(FalhaLista, match="login_bloqueado"):
        _reservar_login(owner_engine, tenant, "ezze")
    assert lt.pular([("precisa_login", "login_recusado")]) == "login_bloqueado"


def test_reserva_youse_da_leitura_bloqueia_outro_tenant(
    owner_engine: Engine, tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.conftest import criar_inquilino

    outro = criar_inquilino(owner_engine, "Outro inquilino fictício")
    reservas: list[Callable[[], None]] = []

    @contextmanager
    def cliente(reservar: Callable[[], None]) -> Iterator[Any]:
        reservas.append(reservar)
        yield SimpleNamespace(nossas=reservar, registros={})

    monkeypatch.setattr(leitura_navegador, "cliente_youse", cliente)
    reservar = partial(_reservar_login, owner_engine, tenant, "youse")
    assert leitura_navegador.coletar("youse", reservar) == ([], 0)
    assert len(reservas) == 1
    with pytest.raises(FalhaLista, match="login_bloqueado"):
        _reservar_login(owner_engine, outro, "youse")
