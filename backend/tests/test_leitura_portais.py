"""Comando leitura-portais (spec 043, entrega 1). Sem portal: o coletor é falso. Só dados
fictícios."""

import csv
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.cadastros import leitura_portais as lt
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


def _processar_falso(
    linhas: list[tuple[str, str, str, str]] | None = None, falha: str | None = None
) -> Callable[..., int]:
    def processar(
        seguradora: str,
        tenant: uuid.UUID,
        dry_run: bool,
        cruzar_arquivo: Callable[[str, Path, uuid.UUID], int],
        *,
        coletor: Any,
        ensaio: Callable[[list[Any]], None],
        pasta: Path | None = None,
    ) -> int:
        if falha:
            raise FalhaLista(falha)
        assert linhas is not None
        if dry_run:
            ensaio(linhas)
            return 0
        arquivo = Path(pasta or ".") / f"{seguradora}_x.csv"
        with arquivo.open("w", encoding="utf-8", newline="") as saida:
            escritor = csv.writer(saida, delimiter=";")
            escritor.writerow(("codigo", "nome", "cnpj", "status_no_portal"))
            escritor.writerows(linhas)
        try:
            return cruzar_arquivo(seguradora, arquivo, tenant)
        finally:
            arquivo.unlink()

    return processar


def test_escolha_de_usuario_pede_uma_pessoa_e_pode_repetir_no_dia() -> None:
    assert lt.situacao_da_falha("escolha_de_usuario") == "precisa_login"
    assert lt.pular([("precisa_login", "escolha_de_usuario")]) is None


def test_captcha_vira_precisa_login(owner_engine: Engine, tenant: uuid.UUID) -> None:
    sit, motivo, total, contagem = lt.ler_uma(
        owner_engine,
        tenant,
        "ezze",
        Falsas(),
        False,
        processar=_processar_falso(falha="login_captcha"),
    )
    assert (sit, motivo, total) == ("precisa_login", "login_captcha", None)
    assert lt.pular([(sit, motivo)]) == "login_bloqueado"


def test_ensaio_conta_sem_gravar(owner_engine: Engine, tenant: uuid.UUID) -> None:
    linhas = [("E1", "Omicron Ficticia", NOVA, "Ativo")]
    sit, _, total, contagem = lt.ler_uma(
        owner_engine, tenant, "ezze", Falsas(), True, processar=_processar_falso(linhas)
    )
    assert (sit, total, contagem["novos"]) == ("concluida", 1, 1)
    with owner_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM corretores")).scalar_one() == 0


def test_leitura_registrada_e_uma_rodando_por_vez(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    leitura = lt._iniciar(owner_engine, tenant, "ezze")
    assert leitura is not None
    assert lt._iniciar(owner_engine, tenant, "ezze") is None  # outra rodando
    linhas = [("E1", "Omicron Ficticia", NOVA, "Ativo")]
    sit, motivo, total, contagem = lt.ler_uma(
        owner_engine, tenant, "ezze", Falsas(), False, processar=_processar_falso(linhas)
    )
    lt._concluir(owner_engine, tenant, leitura, sit, motivo, total, contagem)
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


def test_reserva_login_uma_vez_inclusive_dry_run_e_recupera_abandono(
    owner_engine: Engine, tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.cadastros import listas

    assert lt._iniciar(owner_engine, tenant, "ezze") is not None
    lt._interromper_abandonadas(owner_engine, tenant)
    assert lt._historico(owner_engine, tenant, "ezze") == [("falha", "interrompida")]

    def processar_com_login(
        seguradora: str,
        _t: uuid.UUID,
        _dry: bool,
        _cruzar: Any,
        *,
        coletor: Callable[[str], Any],
        ensaio: Any,
    ) -> int:
        coletor(seguradora)
        return 0

    def simular_recusa(_seg: str, *, reservar_login: Callable[[], None] | None = None) -> Any:
        assert reservar_login is not None
        reservar_login()
        raise FalhaLista("login_recusado")

    monkeypatch.setattr(listas, "coletar", simular_recusa)
    sit1, mot1, _, _ = lt.ler_uma(
        owner_engine, tenant, "ezze", Falsas(), True, processar=processar_com_login
    )
    sit2, mot2, _, _ = lt.ler_uma(
        owner_engine, tenant, "ezze", Falsas(), True, processar=processar_com_login
    )
    assert (sit1, mot1) == ("precisa_login", "login_recusado")
    assert (sit2, mot2) == ("precisa_login", "login_bloqueado")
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

    monkeypatch.setattr(lt, "cliente_youse", cliente)
    coletar = lt.coletor("youse", lambda: _reservar_login(owner_engine, tenant, "youse"))
    assert coletar("youse") == ([], 0)
    assert len(reservas) == 1
    with pytest.raises(FalhaLista, match="login_bloqueado"):
        _reservar_login(owner_engine, outro, "youse")
