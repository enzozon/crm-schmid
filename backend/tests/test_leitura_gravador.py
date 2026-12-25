"""Arquivo de uma leitura e gravador sem navegador (spec 057, parte 17). Só dados fictícios."""

import json
import os
import subprocess
import sys
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.cadastros import leitura_arquivo as la
from app.cadastros import leitura_gravador as lg
from app.cadastros import leitura_portais as lt
from app.cadastros import listas
from tests.base_corretores.test_leitura_portal import CPF, NOVA, OUTRA, Falsas, sql
from tests.conftest import criar_inquilino
from tests.test_carteira_db import gerar_cnpj

LINHAS: list[la.Linha] = [
    ("E1", "Omicron Ficticia", NOVA, "Ativo"),
    ("pf-x", "Pessoa Inventada", CPF, "Ativo"),
    ("E3", "Tau Exemplo", "", "Ativo"),
]
BASE = (
    "corretores",
    "vinculos_seguradora",
    "aliases_seguradora",
    "fila_revisao",
    "ausencias_portal",
    "controle_leitura_portal",
)


@pytest.fixture
def pastas(tmp_path: Path) -> dict[str, Path]:
    return {"entregas": tmp_path / "entregas", "pasta": tmp_path / "listas"}


def _reservar(engine: Engine, tenant: uuid.UUID, pastas: dict[str, Path], seg: str = "ezze") -> int:
    leitura, motivo = lg.reservar(engine, tenant, seg, entregas=pastas["entregas"])
    assert leitura is not None and motivo is None
    return leitura


def _entregar(
    tenant: uuid.UUID,
    leitura: int,
    pastas: dict[str, Path],
    linhas: list[la.Linha] = LINHAS,
    total: int | None = None,
    seg: str = "ezze",
) -> Path:
    coleta = (linhas, len(linhas) if total is None else total)
    return la.escrever(tenant, seg, leitura, coleta, pasta=pastas["entregas"])


def _contar(engine: Engine) -> dict[str, int]:
    return {t: sql(engine, f"SELECT count(*) FROM {t}")[0][0] for t in BASE}  # noqa: S608


def _leituras(engine: Engine, tenant: uuid.UUID) -> list[tuple[Any, ...]]:
    consulta = (
        "SELECT situacao, motivo, total_portal, novos, revisao, saidas FROM leituras_portal"
        " WHERE tenant_id = :t ORDER BY id"
    )
    return [tuple(r) for r in sql(engine, consulta, t=tenant)]


def test_arquivo_privado_atomico_e_igual_na_volta(tmp_path: Path) -> None:
    tenant, pasta = uuid.uuid4(), tmp_path / "entregas"
    destino = la.escrever(tenant, "ezze", 7, (LINHAS, 3), pasta=pasta)
    assert list(pasta.iterdir()) == [destino]
    assert pasta.stat().st_mode & 0o777 == 0o700
    assert destino.stat().st_mode & 0o777 == 0o600
    lida = la.ler(destino)
    assert (lida.tenant, lida.seguradora, lida.leitura) == (tenant, "ezze", 7)
    assert (lida.linhas, lida.total) == (LINHAS, 3)


def test_queda_na_escrita_nao_deixa_arquivo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def cair(_: int) -> None:
        raise OSError

    monkeypatch.setattr(os, "fsync", cair)
    with pytest.raises(OSError):
        la.escrever(uuid.uuid4(), "ezze", 7, (LINHAS, 3), pasta=tmp_path)
    assert not list(tmp_path.iterdir())


def _mudar(**campos: Any) -> Callable[[Path], None]:
    def mudar(arquivo: Path) -> None:
        arquivo.write_text(json.dumps(json.loads(arquivo.read_text()) | campos))

    return mudar


def _sem(campo: str) -> Callable[[Path], None]:
    def mudar(arquivo: Path) -> None:
        dados = json.loads(arquivo.read_text())
        del dados[campo]
        arquivo.write_text(json.dumps(dados))

    return mudar


def _virar_link(arquivo: Path) -> None:
    real = arquivo.with_name("real")
    arquivo.rename(real)
    arquivo.symlink_to(real)


def _virar_fifo(arquivo: Path) -> None:
    arquivo.unlink()
    os.mkfifo(arquivo, 0o600)


RECUSAS: dict[str, tuple[Callable[[Path], object], str]] = {
    "campo_a_mais": (_mudar(extra=1), "arquivo_formato"),
    **{f"sem_{c}": (_sem(c), "arquivo_formato") for c in la.Entrega.model_fields},
    "versao_nova": (_mudar(versao=2), "arquivo_formato"),
    "versao_booleana": (_mudar(versao=True), "arquivo_formato"),
    "leitura_texto": (_mudar(leitura="1"), "arquivo_formato"),
    "total_texto": (_mudar(total="3"), "arquivo_formato"),
    "total_booleano": (_mudar(total=True), "arquivo_formato"),
    "total_negativo": (_mudar(total=-1), "arquivo_formato"),
    "hora_numerica": (_mudar(coletada_em=1), "arquivo_formato"),
    "hora_sem_fuso": (_mudar(coletada_em="2026-12-01T10:00:00"), "arquivo_formato"),
    "linha_curta": (_mudar(linhas=[["E1", "Nome", ""]]), "arquivo_formato"),
    "linha_longa": (_mudar(linhas=[["E1", "Nome", "", "", ""]]), "arquivo_formato"),
    "linha_nula": (_mudar(linhas=[["E1", "Nome", None, ""]]), "arquivo_formato"),
    "linha_numero": (_mudar(linhas=[[1, "Nome", "", ""]]), "arquivo_formato"),
    "linha_nul": (_mudar(linhas=[["E1", "No\x00me", "", ""]]), "arquivo_formato"),
    "campo_enorme": (_mudar(linhas=[["E1", "N" * 501, "", ""]]), "arquivo_formato"),
    "linhas_demais": (
        _mudar(linhas=[["E1", "N", "", ""]] * (la.MAX_LINHAS + 1)),
        "arquivo_formato",
    ),
    "nao_json": (lambda a: a.write_text("codigo;nome"), "arquivo_formato"),
    "nao_utf8": (lambda a: a.write_bytes(b"\xff\xfe"), "arquivo_formato"),
    "cortado": (lambda a: a.write_bytes(a.read_bytes()[:-5]), "arquivo_formato"),
    "aninhado": (lambda a: a.write_text("[" * 100_000), "arquivo_formato"),
    "grande": (lambda a: a.write_bytes(b" " * (la.MAX_BYTES + 1)), "arquivo_grande"),
    "ausente": (lambda a: a.unlink(), "arquivo_ausente"),
    "link": (_virar_link, "arquivo_inseguro"),
    "fifo": (_virar_fifo, "arquivo_inseguro"),
    "aberto_a_outros": (lambda a: a.chmod(0o640), "arquivo_inseguro"),
    "outro_inquilino": (_mudar(tenant=str(uuid.uuid4())), "arquivo_outro_inquilino"),
    "outra_seguradora": (_mudar(seguradora="suhai"), "arquivo_outra_seguradora"),
    "outra_leitura": (_mudar(leitura=999_999_999), "arquivo_outra_leitura"),
    "hora_antes_da_reserva": (
        _mudar(coletada_em=(datetime.now(UTC) - timedelta(days=1)).isoformat()),
        "arquivo_fora_da_hora",
    ),
    "hora_no_futuro": (
        _mudar(coletada_em=(datetime.now(UTC) + timedelta(days=1)).isoformat()),
        "arquivo_fora_da_hora",
    ),
    "total_diferente": (_mudar(total=4), "total_incompleto"),
    "vazia": (_mudar(total=0, linhas=[]), "lista_vazia"),
    "documento_invalido": (
        _mudar(total=1, linhas=[["E1", "Nome", "123", "Ativo"]]),
        "falha_na_coleta_ou_no_arquivo",
    ),
}


@pytest.mark.parametrize("caso", RECUSAS)
def test_recusa_nao_grava_nada(
    owner_engine: Engine, tenant: uuid.UUID, pastas: dict[str, Path], caso: str
) -> None:
    mudar, motivo = RECUSAS[caso]
    antes = _contar(owner_engine)
    leitura = _reservar(owner_engine, tenant, pastas)
    arquivo = _entregar(tenant, leitura, pastas)
    mudar(arquivo)
    consultas = Falsas()
    assert lg.gravar(owner_engine, tenant, "ezze", leitura, consultas, **pastas)[:2] == (
        "falha",
        motivo,
    )
    assert _contar(owner_engine) == antes
    assert _leituras(owner_engine, tenant) == [("falha", motivo, None, 0, 0, 0)]
    assert consultas.chamadas == 0
    assert not os.path.lexists(arquivo)
    assert not list(pastas["pasta"].glob("*"))


def test_mesmo_resultado_do_caminho_atual(
    owner_engine: Engine, tenant: uuid.UUID, pastas: dict[str, Path], tmp_path: Path
) -> None:
    outro = criar_inquilino(owner_engine, "Outro inquilino fictício")

    def processar_atual(*args: Any, coletor: Any, **kw: Any) -> int:
        return listas.processar(
            *args, pasta=tmp_path / "atual", coletor=lambda _: (LINHAS, len(LINHAS)), **kw
        )

    atual = lt.ler_uma(owner_engine, outro, "ezze", Falsas(), False, processar=processar_atual)
    leitura = _reservar(owner_engine, tenant, pastas)
    arquivo = _entregar(tenant, leitura, pastas)
    novo = lg.gravar(owner_engine, tenant, "ezze", leitura, Falsas(), **pastas)
    assert novo == atual
    assert novo[0] == "concluida" and novo[3]["novos"] == 2

    def base(t: uuid.UUID) -> list[Any]:
        return [
            sql(owner_engine, consulta, t=t)
            for consulta in (
                "SELECT tipo::text, nome, documento, susep, origem::text, etapa::text"
                " FROM corretores WHERE tenant_id = :t ORDER BY nome",
                "SELECT c.nome, v.seguradora, v.status_verificado::text, v.codigo_na_seguradora,"
                " v.fonte::text FROM vinculos_seguradora v JOIN corretores c"
                " ON c.tenant_id = v.tenant_id AND c.id = v.corretor_id"
                " WHERE v.tenant_id = :t ORDER BY 1",
                "SELECT codigo, nome_na_seguradora, confianca, status_revisao::text"
                " FROM aliases_seguradora WHERE tenant_id = :t ORDER BY 1",
                "SELECT tipo::text, payload FROM fila_revisao WHERE tenant_id = :t ORDER BY id",
            )
        ]

    assert base(tenant) == base(outro)
    assert _leituras(owner_engine, tenant) == [
        ("concluida", None, 3, novo[3]["novos"], novo[3]["revisao"], 0)
    ]
    (csv_novo,) = pastas["pasta"].glob("*.csv")
    (csv_atual,) = (tmp_path / "atual").glob("*.csv")
    assert csv_novo.read_bytes() == csv_atual.read_bytes()
    assert not arquivo.exists()


def test_repetido_nao_aplica_duas_vezes(
    owner_engine: Engine, tenant: uuid.UUID, pastas: dict[str, Path]
) -> None:
    leitura = _reservar(owner_engine, tenant, pastas)
    arquivo = _entregar(tenant, leitura, pastas)
    copia = arquivo.read_bytes()

    def repor() -> None:
        arquivo.write_bytes(copia)
        arquivo.chmod(0o600)

    assert lg.gravar(owner_engine, tenant, "ezze", leitura, Falsas(), **pastas)[0] == "concluida"
    depois, registro = _contar(owner_engine), _leituras(owner_engine, tenant)
    repor()
    repetida = lg.gravar(owner_engine, tenant, "ezze", leitura, Falsas(), **pastas)
    assert repetida[:2] == ("falha", "leitura_nao_aberta")
    assert (_contar(owner_engine), _leituras(owner_engine, tenant)) == (depois, registro)
    assert not arquivo.exists()
    # queda entre aplicar e encerrar: a leitura ficou aberta
    sql(owner_engine, "UPDATE leituras_portal SET situacao = 'rodando', concluida_em = NULL")
    repor()
    repetida = lg.gravar(owner_engine, tenant, "ezze", leitura, Falsas(), **pastas)
    assert repetida[:2] == ("falha", "arquivo_repetido")
    assert _contar(owner_engine) == depois


def test_dois_gravadores_ao_mesmo_tempo_aplicam_um(
    owner_engine: Engine, tenant: uuid.UUID, pastas: dict[str, Path]
) -> None:
    leitura = _reservar(owner_engine, tenant, pastas)
    _entregar(tenant, leitura, pastas)
    resultados: list[str | None] = []

    def rodar() -> None:
        resultados.append(lg.gravar(owner_engine, tenant, "ezze", leitura, Falsas(), **pastas)[1])

    fios = [threading.Thread(target=rodar) for _ in range(2)]
    for fio in fios:
        fio.start()
    for fio in fios:
        fio.join(30)
    assert sorted(resultados, key=str) == [None, "leitura_nao_aberta"]
    assert _leituras(owner_engine, tenant)[0][0] == "concluida"


def test_leitura_de_outro_inquilino_ou_seguradora_nao_abre(
    owner_engine: Engine, tenant: uuid.UUID, pastas: dict[str, Path]
) -> None:
    outro = criar_inquilino(owner_engine, "Outro inquilino fictício")
    leitura = _reservar(owner_engine, tenant, pastas)
    antes = _contar(owner_engine)
    for t, seg in ((outro, "ezze"), (tenant, "suhai")):
        _entregar(t, leitura, pastas, seg=seg)
        resultado = lg.gravar(owner_engine, t, seg, leitura, Falsas(), **pastas)
        assert resultado[:2] == ("falha", "leitura_nao_aberta")
    assert _contar(owner_engine) == antes
    assert _leituras(owner_engine, tenant)[0][0] == "rodando"


def test_queda_de_volume_recusa(
    owner_engine: Engine, tenant: uuid.UUID, pastas: dict[str, Path]
) -> None:
    pastas["pasta"].mkdir()
    marcador = pastas["pasta"] / f"ezze_{tenant}_total"
    marcador.write_text("100\n")
    antes = _contar(owner_engine)
    muitas: list[la.Linha] = [(f"E{i}", f"Nome{i} Ficticio", "", "Ativo") for i in range(79)]
    leitura = _reservar(owner_engine, tenant, pastas)
    _entregar(tenant, leitura, pastas, muitas)
    resultado = lg.gravar(owner_engine, tenant, "ezze", leitura, Falsas(), **pastas)
    assert resultado[:2] == ("falha", "total_abaixo_de_80_por_cento")
    assert _contar(owner_engine) == antes
    assert marcador.read_text() == "100\n"


def test_novos_demais_freiam_e_vao_a_revisao(
    owner_engine: Engine, tenant: uuid.UUID, pastas: dict[str, Path]
) -> None:
    palavras = "alfa beta gama delta sigma kappa lambda theta zeta iota rho".split()
    linhas: list[la.Linha] = [
        (f"E{i}", f"{p} Ficticia", gerar_cnpj(f"{10000000 + i}0001"), "Ativo")
        for i, p in enumerate(palavras)
    ]
    leitura = _reservar(owner_engine, tenant, pastas)
    _entregar(tenant, leitura, pastas, linhas)
    assert lg.gravar(owner_engine, tenant, "ezze", leitura, Falsas(), **pastas)[0] == "freio"
    assert _leituras(owner_engine, tenant) == [("freio", None, 11, 0, 11, 0)]
    assert _contar(owner_engine)["corretores"] == 0


def test_duas_recusas_no_dia_avisam(
    owner_engine: Engine,
    tenant: uuid.UUID,
    pastas: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    avisos: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "app.robos.avisos.avisar",
        lambda _e, _t, _r, motivo, codigo: avisos.append((motivo, codigo)),
    )
    for esperado in ([], [("leitura_falha", "Ezze")]):
        leitura = _reservar(owner_engine, tenant, pastas)
        _mudar(extra=1)(_entregar(tenant, leitura, pastas))
        sit, _, _, contagem = lg.gravar(owner_engine, tenant, "ezze", leitura, Falsas(), **pastas)
        lg._avisar(owner_engine, tenant, {"ezze": (sit, contagem)})
        assert avisos == esperado
    assert lg.reservar(owner_engine, tenant, "ezze", entregas=pastas["entregas"]) == (
        None,
        "tentativas_esgotadas",
    )


def test_reserva_uma_por_vez_e_descarta_sobras(
    owner_engine: Engine, tenant: uuid.UUID, pastas: dict[str, Path]
) -> None:
    sobra = _entregar(tenant, 1, pastas)
    rascunho = sobra.with_name(f"{sobra.name}.abc")
    rascunho.touch()
    alheia = _entregar(tenant, 1, pastas, seg="suhai")
    _reservar(owner_engine, tenant, pastas)
    assert list(pastas["entregas"].iterdir()) == [alheia]
    assert lg.reservar(owner_engine, tenant, "ezze", entregas=pastas["entregas"]) == (
        None,
        "em_andamento",
    )


def test_so_o_dono_grava(
    app_engine: Engine, owner_engine: Engine, tenant: uuid.UUID, pastas: dict[str, Path]
) -> None:
    leitura = _reservar(owner_engine, tenant, pastas)
    with pytest.raises(la.FalhaLista, match="papel_invalido"):
        lg.gravar(app_engine, tenant, "ezze", leitura, Falsas(), **pastas)
    with pytest.raises(la.FalhaLista, match="papel_invalido"):
        lg.reservar(app_engine, tenant, "ezze", entregas=pastas["entregas"])


def test_trava_do_gravador_e_solta(
    owner_engine: Engine, tenant: uuid.UUID, pastas: dict[str, Path]
) -> None:
    leitura = _reservar(owner_engine, tenant, pastas)
    _entregar(tenant, leitura, pastas, [("E1", "Sigma Exemplo", OUTRA, "Ativo")])
    lg.gravar(owner_engine, tenant, "ezze", leitura, Falsas(), **pastas)
    assert _travas(owner_engine) == 0


def test_gravador_nao_importa_navegador() -> None:
    """Processo novo: nesta suíte o Playwright já está carregado. Inclui os imports tardios."""
    codigo = (
        "import sys, app.cadastros.leitura_gravador, app.robos.avisos, app.robos.batimento;"
        "sys.exit(any(m.split('.')[0] == 'playwright' for m in sys.modules))"
    )
    assert subprocess.run([sys.executable, "-c", codigo], check=False).returncode == 0


def test_escrita_do_arquivo_nao_carrega_banco() -> None:
    codigo = (
        "import sys, app.cadastros.leitura_arquivo;"
        "sys.exit(any(m.split('.')[0] in ('sqlalchemy', 'psycopg', 'playwright')"
        " for m in sys.modules))"
    )
    assert subprocess.run([sys.executable, "-c", codigo], check=False).returncode == 0


def _travas(engine: Engine) -> int:
    with engine.connect() as conn:
        presas: int = conn.execute(
            text(
                "SELECT count(*) FROM pg_locks l JOIN pg_database d ON d.oid = l.database"
                " WHERE l.locktype = 'advisory' AND d.datname = current_database()"
            )
        ).scalar_one()
    return presas


@pytest.mark.parametrize("encerramento_falha", [False, True])
def test_erro_nao_previsto_encerra_e_relanca(
    owner_engine: Engine,
    tenant: uuid.UUID,
    pastas: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    encerramento_falha: bool,
) -> None:
    def quebrar(*_: object, **__: object) -> None:
        raise RuntimeError("conteudo do erro original")

    def quebrar_encerramento(*_: object) -> None:
        raise OSError("outro erro")

    monkeypatch.setattr(lg, "aplicar_coleta", quebrar)
    if encerramento_falha:
        monkeypatch.setattr(lg, "_concluir", quebrar_encerramento)
    leitura = _reservar(owner_engine, tenant, pastas)
    arquivo = _entregar(tenant, leitura, pastas)
    with pytest.raises(RuntimeError, match="conteudo do erro original"):
        lg.gravar(owner_engine, tenant, "ezze", leitura, Falsas(), **pastas)
    esperado = ("rodando", None) if encerramento_falha else ("falha", "erro_inesperado")
    assert _leituras(owner_engine, tenant) == [(*esperado, None, 0, 0, 0)]
    assert not arquivo.exists()
    assert _travas(owner_engine) == 0


def test_falha_ao_apagar_nao_prende_a_trava(
    owner_engine: Engine, tenant: uuid.UUID, pastas: dict[str, Path]
) -> None:
    leitura = _reservar(owner_engine, tenant, pastas)
    la.caminho(pastas["entregas"], tenant, "ezze", leitura).mkdir(parents=True)
    resultado = lg.gravar(owner_engine, tenant, "ezze", leitura, Falsas(), **pastas)
    assert resultado[:2] == ("falha", "arquivo_inseguro")
    assert _leituras(owner_engine, tenant) == [("falha", "arquivo_inseguro", None, 0, 0, 0)]
    assert _travas(owner_engine) == 0
