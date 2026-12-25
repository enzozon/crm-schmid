# ruff: noqa: F811, E402
"""Arquivo de prova da coleta da Justos (spec 053): portal falso, só dados fictícios, PostgreSQL
com RLS e disco temporário (CRM_RAIZ do conftest)."""

import errno
import hashlib
import json
import os
import re
import stat
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import Engine, text

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.cadastros import expurgo, listas
from app.justos import coleta, prova
from app.justos.apolices import SEGREDO
from app.justos.coletor import FUSO, Extrato, Linha, extrato, meses_ate
from tests.conftest import criar_sessao, criar_usuario
from tests.test_carteira_db import contexto
from tests.test_justos_coleta_db import (
    CRUA,
    configurar,
    outro_dia,
    portal,  # noqa: F401
    posicoes,
)
from tests.test_justos_coletor import bruto
from tests.test_justos_coletor import linha as linha_portal
from tests.test_justos_db import ABERTA, FECHADA, sql
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401

APOLICE = "0f8fad5b-d9cb-469f-a165-70867728950e"
MENSAL = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
CNPJ = "11222333000181"
SENSIVEIS = {"nome": "Fulana Ficticia", "cpf": "52998224725", "placa": "ABC1D23",
             "email": "fulana@exemplo.test"}  # fmt: skip
# fora dos campos que são hash, nada pode parecer dado pessoal
PADROES = [
    r"\b\d{11}\b", r"\d{3}\.\d{3}\.\d{3}-\d{2}", r"\b\d{14}\b", r"\b[A-Z]{3}-?\d[A-Z0-9]\d{2}\b",
    r"@", r"[0-9a-f]{8}-[0-9a-f]{4}-",
]  # fmt: skip


def leitura(premio: str = "100.00", inverter: bool = False) -> list[Extrato]:
    """Uma anual e uma mensal no mês aberto e no fechado; as linhas chegam com campos a mais."""
    saida = []
    for mes in meses_ate(datetime.now(FUSO).date()):
        linhas: list[dict[str, Any]] = []
        if mes in (FECHADA, ABERTA):
            linhas = [
                linha_portal(MENSAL, "9.90", str(mes), None, "1.10"),
                linha_portal(APOLICE, premio, str(mes), (1 + (mes == ABERTA), 10), "7.77"),
            ]
            linhas = [li | SENSIVEIS | {"corretora": CNPJ} for li in linhas]
        if inverter:
            linhas.reverse()
        saida.append(extrato(mes, bruto(f"{mes:%Y-%m}", linhas, provisorio=mes == ABERTA)))
    return saida


def indice(engine: Engine) -> list[Any]:
    return sql(engine, "SELECT * FROM justos_provas ORDER BY lida_em,mes")


def arquivos() -> list[Path]:
    return sorted(p for p in prova.raiz_provas().rglob("*") if p.is_file())


def coletar(engine: Engine, time_: Time, portal: Any, lidos: list[Extrato]) -> None:
    outro_dia(engine)
    sql(engine, "UPDATE justos_renda_importacoes SET gerado_em=gerado_em-interval '2 days'")
    portal(lidos)
    assert coleta.rodar(engine, time_.tenant) is True


def test_guarda_cada_mes_sem_dado_pessoal(
    time_a: Time, owner_engine: Engine, portal: Any, capsys: Any
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal, leitura())
    linhas = indice(owner_engine)
    assert [r.mes for r in linhas] == meses_ate(datetime.now(FUSO).date())
    [posicao] = posicoes(owner_engine, time_a.tenant)
    assert {(r.importacao_id, r.regra, r.versao) for r in linhas} == {
        (posicao.id, prova.REGRA, prova.VERSAO)
    }
    assert {r.lida_em for r in linhas} == {posicao.gerado_em}
    saida = capsys.readouterr().out
    assert "prova falha" not in saida and APOLICE not in saida
    for r in linhas:
        dados = prova.ler(time_a.tenant, r.sha256)
        assert dados is not None and len(dados) == r.tamanho
        cru = dados.decode()
        for proibido in (APOLICE, MENSAL, CNPJ, str(time_a.tenant), *SENSIVEIS.values()):
            assert proibido not in cru
        sem_hash = re.sub(r'"[0-9a-f]{64}"', '"hash"', cru)
        assert [p for p in PADROES if re.search(p, sem_hash)] == []
        doc = json.loads(cru)
        assert set(doc) == {
            "formato", "seguradora", "regra", "versao", "mes", "defeito", "resumo", "linhas",
            "lista_lida", "apolices",
        }  # fmt: skip
        assert set(doc["resumo"]) == {"linhas", "premio", "comissao", "provisorio", "emissoes"}
        assert doc["formato"] == 2 and doc["lista_lida"] is True
        assert {a["apolice"] for a in doc["apolices"]} == {li["apolice"] for li in doc["linhas"]}
        for a in doc["apolices"]:
            assert a == {
                "apolice": a["apolice"], "situacao": "inactive",
                "inicio": "2025-01-01T00:00:00-03:00", "fim": "2026-01-01T00:00:00-03:00",
            }  # fmt: skip
        for li in doc["linhas"]:
            assert set(li) == {
                "tipo", "apolice", "corretora", "parcela", "movido_em", "premio", "comissao",
            }  # fmt: skip
    do_mes = next(r for r in linhas if r.mes == FECHADA)
    doc = json.loads(prova.ler(time_a.tenant, do_mes.sha256) or b"")
    assert doc["resumo"]["linhas"] == 2 and doc["resumo"]["premio"] == "109.9"
    assert {(li["premio"], li["comissao"]) for li in doc["linhas"]} == {
        ("100", "7.77"), ("9.9", "1.1"),
    }  # fmt: skip
    # o código da apólice é o mesmo que a spec 052 guarda: dá para cruzar com os cancelamentos
    codigos = {r.codigo for r in sql(owner_engine, "SELECT codigo FROM justos_apolices")}
    assert {li["apolice"] for li in doc["linhas"]} >= codigos and codigos


def test_campo_novo_nao_entra_sozinho() -> None:
    @dataclass(frozen=True)
    class LinhaNova(Linha):
        segurado: str = SENSIVEIS["nome"]

    e = next(e for e in leitura() if e.mes == FECHADA)
    com_campo = replace(e, linhas=[LinhaNova(**vars(li)) for li in e.linhas])
    chave, tenant = b"segredo-ficticio" * 2, uuid4()
    assert prova.conteudo(com_campo, None, chave, tenant) == prova.conteudo(e, None, chave, tenant)


def test_situacao_so_das_apolices_do_mes_e_so_o_que_foi_lido() -> None:
    e = next(e for e in leitura() if e.mes == FECHADA)
    chave, tenant = b"segredo-ficticio" * 2, uuid4()

    def ler(situacoes: Any, extrato_: Extrato = e) -> Any:
        doc = json.loads(prova.conteudo(extrato_, None, chave, tenant, situacoes))
        return doc["lista_lida"], doc["apolices"], doc["resumo"]["emissoes"]

    assert ler(None) == (False, None, None)  # sem a lista, nunca uma lista vazia
    assert ler({"sem-linha": CRUA["ativa"]}) == (True, [], None)
    lista: prova.Situacoes = {
        MENSAL: CRUA["ativa"],
        APOLICE: ("suspended", "2026-02-03", SENSIVEIS["nome"]),
    }
    lida, apolices, _ = ler(lista)
    assert lida and [a["apolice"] for a in apolices] == sorted(a["apolice"] for a in apolices)
    [suspensa] = [a for a in apolices if a["situacao"] == "suspended"]
    # o que não é data não entra no arquivo
    assert (suspensa["inicio"], suspensa["fim"]) == ("2026-02-03T00:00:00", None)
    # a data que não cabe no calendário vira ausente e não derruba a prova
    ruim: prova.Situacoes = {
        APOLICE: ("active", "0001-01-01T00:00:00Z", "9999-12-31T23:59:59-03:00")
    }
    [ativa] = ler(ruim)[1]
    assert (ativa["situacao"], ativa["inicio"], ativa["fim"]) == ("active", None, None)
    ao_contrario = dict(reversed(lista.items()))
    assert prova.conteudo(e, None, chave, tenant, lista) == prova.conteudo(
        e, None, chave, tenant, ao_contrario
    )
    assert ler(lista, replace(e, emissoes=2))[2] == 2


def test_sem_a_lista_o_arquivo_diz_que_ela_nao_foi_lida(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    portal(leitura(), None)
    assert coleta.rodar(owner_engine, time_a.tenant) is True
    docs = [json.loads(a.read_bytes()) for a in arquivos()]
    assert docs and all((d["lista_lida"], d["apolices"]) == (False, None) for d in docs)


def test_mesma_leitura_mesmo_sha_e_sem_arquivo_repetido(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal, leitura())
    antes = arquivos()
    coletar(owner_engine, time_a, portal, leitura(inverter=True))
    assert arquivos() == antes
    linhas = indice(owner_engine)
    meses = len(meses_ate(datetime.now(FUSO).date()))
    assert len(linhas) == 2 * meses
    assert [r.sha256 for r in linhas[:meses]] == [r.sha256 for r in linhas[meses:]]
    coletar(owner_engine, time_a, portal, leitura("101.00"))
    assert len(arquivos()) == len(antes) + 2  # só os dois meses que mudaram


def test_mes_com_defeito_fica_marcado() -> None:
    e = next(e for e in leitura() if e.mes == FECHADA)
    chave, tenant = b"segredo-ficticio" * 2, uuid4()
    motivo = f"premio_diverge_do_resumo {FECHADA:%Y-%m}"
    lido = json.loads(prova.conteudo(e, motivo, chave, tenant))
    assert lido["defeito"] == motivo and lido["resumo"] is not None
    pela_metade = replace(e, defeito="paginacao_incompleta")
    lido = json.loads(prova.conteudo(pela_metade, None, chave, tenant))
    assert lido["defeito"] == "paginacao_incompleta" and lido["resumo"] is None


def test_permissoes_do_disco(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    configurar(time_a)
    antiga = os.umask(0)
    try:
        coletar(owner_engine, time_a, portal, leitura())
    finally:
        os.umask(antiga)
    raiz = prova.raiz_provas()
    for pasta in (raiz, raiz / str(time_a.tenant)):
        assert stat.S_IMODE(pasta.stat().st_mode) == 0o700
    assert arquivos() and {stat.S_IMODE(a.stat().st_mode) for a in arquivos()} == {0o600}


def test_disco_cheio_nao_derruba_nem_muda_valor(
    time_a: Time, time_b: Time, owner_engine: Engine, portal: Any, monkeypatch: Any
) -> None:
    for t in (time_a, time_b):
        configurar(t)
    coletar(owner_engine, time_a, portal, leitura())
    certo = posicoes(owner_engine, time_a.tenant)[0].payload
    trocar = os.replace

    def cheio(origem: Any, destino: Any) -> None:
        if "2025-04" in Path(origem).read_text():
            raise OSError(errno.ENOSPC, "sem espaço")
        trocar(origem, destino)

    monkeypatch.setattr(os, "replace", cheio)
    coletar(owner_engine, time_b, portal, leitura())
    [p] = posicoes(owner_engine, time_b.tenant)
    for campo in ("days", "months"):
        assert p.payload[campo] == certo[campo]
    meses = [r.mes for r in indice(owner_engine) if r.tenant_id == time_b.tenant]
    assert date(2025, 4, 1) not in meses
    assert len(meses) == len(meses_ate(datetime.now(FUSO).date())) - 1
    assert not list(prova.raiz_provas().rglob("*.parcial"))
    assert portal.avisos == [
        ("justos_prova", "O arquivo de prova não pôde ser gravado no disco em 2025-04.")
    ]


def test_sem_indice_a_coleta_segue(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any, capsys: Any
) -> None:
    configurar(time_a)
    monkeypatch.setattr(prova, "REGRA", "Regra Inválida")  # o banco recusa o índice
    coletar(owner_engine, time_a, portal, leitura())
    assert indice(owner_engine) == [] and len(posicoes(owner_engine, time_a.tenant)) == 1
    assert "prova falha prova_sem_indice" in capsys.readouterr().out


def test_sem_segredo_nao_guarda_nada(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any, capsys: Any
) -> None:
    configurar(time_a)
    monkeypatch.delenv(SEGREDO)
    coletar(owner_engine, time_a, portal, leitura())
    assert indice(owner_engine) == [] and arquivos() == []
    assert "prova falha prova_sem_segredo" in capsys.readouterr().out


def test_segredo_trocado_nao_guarda_prova_com_outro_hmac(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal, leitura())
    antes, no_disco = indice(owner_engine), arquivos()
    monkeypatch.setenv(SEGREDO, "outro-segredo-ficticio-bem-comprido-123")
    coletar(owner_engine, time_a, portal, leitura("101.00"))
    assert len(posicoes(owner_engine, time_a.tenant)) == 2  # a coleta seguiu
    assert indice(owner_engine) == antes and arquivos() == no_disco
    [aviso] = [texto for motivo, texto in portal.avisos if motivo == "justos_prova"]
    assert "segredo" in aviso and "mudou" in aviso


def test_so_a_conferencia_falhou_nao_diz_que_ficou_sem_prova(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any, capsys: Any
) -> None:
    configurar(time_a)

    def quebrar(db: Any, *_: Any) -> None:
        db.execute(text("SELECT 1 FROM tabela_que_nao_existe"))

    monkeypatch.setattr(prova, "_perdidas", quebrar)
    coletar(owner_engine, time_a, portal, leitura())
    assert len(indice(owner_engine)) == len(meses_ate(datetime.now(FUSO).date()))
    saida = capsys.readouterr().out
    assert "prova falha prova_nao_conferida" in saida and "prova_sem_indice" not in saida
    [(motivo, aviso)] = portal.avisos
    assert motivo == "justos_prova" and "foi guardada" in aviso


def test_duas_coletas_ao_mesmo_tempo(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any
) -> None:
    """As duas leem o portal juntas e disputam a trava: toda linha do índice tem o seu arquivo."""
    configurar(time_a)
    lidos = leitura()
    lista = {li.apolice: "vigente" for e in lidos for li in e.linhas}
    juntas = threading.Barrier(2, timeout=30)

    def ler(*_: Any, **__: Any) -> Any:
        juntas.wait()
        return lidos, lista, {a: CRUA[s] for a, s in lista.items()}

    monkeypatch.setattr(listas, "ler_na_aba", ler)
    with ThreadPoolExecutor(2) as fila:
        rodadas = [fila.submit(coleta.rodar, owner_engine, time_a.tenant) for _ in range(2)]
        resultados = [r.result(timeout=60) for r in rodadas]
    linhas, meses = indice(owner_engine), len(meses_ate(datetime.now(FUSO).date()))
    # a que chega à trava com a leitura mais antiga pode ser recusada, e aí não deixa índice
    assert any(resultados) and len(linhas) == meses * sum(resultados)
    assert {f"{r.sha256}.json" for r in linhas} == {a.name for a in arquivos()}
    assert all(prova.ler(time_a.tenant, r.sha256) is not None for r in linhas)


def test_pasta_sem_permissao_nao_derruba_a_coleta(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    estado = prova.raiz_provas().parent
    estado.mkdir(parents=True, exist_ok=True)
    modo = stat.S_IMODE(estado.stat().st_mode)
    estado.chmod(0o500)
    try:
        coletar(owner_engine, time_a, portal, leitura())
    finally:
        estado.chmod(modo)
    assert len(posicoes(owner_engine, time_a.tenant)) == 1 and indice(owner_engine) == []
    [(motivo, aviso)] = portal.avisos
    assert motivo == "justos_prova" and "não pôde ser gravado no disco" in aviso


def test_coleta_recusada_nao_deixa_indice(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any
) -> None:
    configurar(time_a)
    monkeypatch.setattr(
        prova, "_perdidas", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt)
    )  # cai depois de gravar os arquivos e o índice, antes do COMMIT
    portal(leitura())
    with pytest.raises(KeyboardInterrupt):
        coleta.rodar(owner_engine, time_a.tenant)
    assert indice(owner_engine) == [] and posicoes(owner_engine, time_a.tenant) == []
    assert arquivos()  # sobra arquivo sem índice, nunca o contrário


def test_arquivo_sumido_ou_alterado_avisa_e_volta_na_mesma_leitura(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal, leitura())
    velho = next(r for r in indice(owner_engine) if r.mes == FECHADA)
    caminho = prova.raiz_provas() / str(time_a.tenant) / f"{velho.sha256}.json"
    intacto = caminho.read_bytes()
    caminho.write_bytes(b"x" * len(intacto))
    assert prova.ler(time_a.tenant, velho.sha256) is None
    caminho.unlink()
    assert prova.ler(time_a.tenant, velho.sha256) is None
    coletar(owner_engine, time_a, portal, leitura("101.00"))
    assert portal.avisos == [
        (
            "justos_prova",
            "O arquivo de prova de uma coleta anterior sumiu ou mudou no disco"
            f" em {FECHADA:%Y-%m}.",
        )
    ]
    caminho.write_bytes(b"alterado")
    coletar(owner_engine, time_a, portal, leitura())
    assert caminho.read_bytes() == intacto
    assert len(portal.avisos) == 1


def test_rls_entre_inquilinos_e_papeis(
    time_a: Time, time_b: Time, app_engine: Engine, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal, leitura())
    total = len(indice(owner_engine))
    for t in (time_a, time_b):
        t.ids["adm"] = criar_usuario(
            owner_engine, t.tenant, f"adm-{t.tenant}@exemplo.test", "administrativo"
        )
    for time_, quem, esperado in (
        (time_a, "gestor", total), (time_a, "adm", total), (time_a, "davi", 0),
        (time_b, "gestor", 0), (time_b, "adm", 0),
    ):  # fmt: skip
        token = criar_sessao(owner_engine, time_.tenant, time_.ids[quem])
        with app_engine.begin() as conn:
            contexto(conn, time_.tenant, token)
            assert conn.scalar(text("SELECT count(*) FROM justos_provas")) == esperado
    configurar(time_b)
    coletar(owner_engine, time_b, portal, leitura())
    token = criar_sessao(owner_engine, time_b.tenant, time_b.ids["gestor"])
    with app_engine.begin() as conn:
        contexto(conn, time_b.tenant, token)
        vistos = conn.execute(text("SELECT DISTINCT tenant_id FROM justos_provas")).scalars().all()
    assert vistos == [time_b.tenant]
    # a mesma apólice tem código diferente em cada inquilino
    shas = {
        t.tenant: {r.sha256 for r in indice(owner_engine) if r.tenant_id == t.tenant
                   and r.mes == FECHADA}
        for t in (time_a, time_b)
    }  # fmt: skip
    assert not shas[time_a.tenant] & shas[time_b.tenant]
    grants = sql(
        owner_engine,
        """SELECT p FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) p
        WHERE has_table_privilege('crm_app','justos_provas',p)""",
    )
    assert [g.p for g in grants] == ["SELECT"]


def test_limpeza_so_apaga_o_que_passou_de_5_anos(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal, leitura())
    coletar(owner_engine, time_a, portal, leitura("101.00"))
    pasta = prova.raiz_provas() / str(time_a.tenant)
    primeira = min(r.lida_em for r in indice(owner_engine))
    so_velhas = {r.sha256 for r in indice(owner_engine) if r.lida_em == primeira}
    so_velhas -= {r.sha256 for r in indice(owner_engine) if r.lida_em != primeira}
    assert len(so_velhas) == 2
    # tudo é antigo no disco, mas só a primeira coleta passou do prazo
    ha_6_anos = time.time() - 6 * 366 * 86400
    for a in arquivos():
        os.utime(a, (ha_6_anos, ha_6_anos))
    dados = b"sem indice"
    recente = pasta / f"{hashlib.sha256(dados).hexdigest()}.json"
    recente.write_bytes(dados)
    parcial = pasta / ".sobra.parcial"
    parcial.write_bytes(b"x")
    os.utime(parcial, (time.time() - 7200,) * 2)
    sql(
        owner_engine,
        "UPDATE justos_provas SET lida_em=lida_em-interval '5 years 1 day' WHERE lida_em=:l",
        l=primeira,
    )
    antes, no_disco = indice(owner_engine), arquivos()
    meses = len(meses_ate(datetime.now(FUSO).date()))
    simulada = prova.expurgar(owner_engine, dry_run=True)
    assert simulada == prova.Limpeza(provas=meses, arquivos=3)
    assert indice(owner_engine) == antes and arquivos() == no_disco
    assert prova.expurgar(owner_engine) == simulada
    assert len(indice(owner_engine)) == meses
    apagados = {pasta / f"{s}.json" for s in so_velhas} | {parcial}
    assert set(no_disco) - set(arquivos()) == apagados
    assert recente.exists()  # fora do índice, mas ainda dentro dos 5 anos
    assert prova.expurgar(owner_engine) == prova.Limpeza()


def test_expurgo_geral_limpa_as_provas_da_justos(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal, leitura())
    velhas = {r.sha256 for r in indice(owner_engine)}
    sql(owner_engine, "UPDATE justos_provas SET lida_em=lida_em-interval '5 years 1 day'")
    coletar(owner_engine, time_a, portal, leitura("101.00"))
    # a segunda coleta fica a um mês do prazo
    sql(
        owner_engine,
        "UPDATE justos_provas SET lida_em=lida_em-interval '4 years 11 months'"
        " WHERE lida_em>now()-interval '1 year'",
    )
    meses = len(meses_ate(datetime.now(FUSO).date()))
    novas = {r.sha256 for r in indice(owner_engine)[meses:]}
    assert len(indice(owner_engine)) == 2 * meses and velhas - novas
    for a in arquivos():
        os.utime(a, (1, 1))
    r = expurgo.executar(owner_engine)
    assert (r.provas_justos, r.arquivos_prova) == (meses, len(velhas - novas))
    assert len(indice(owner_engine)) == meses
    assert {r.sha256 for r in indice(owner_engine)} == novas
    assert {a.stem for a in arquivos()} == novas


def antigo(caminho: Path) -> Path:
    caminho.write_bytes(b"x")
    os.utime(caminho, (1, 1))
    return caminho


def test_limpeza_so_mexe_no_que_a_coleta_grava(
    time_a: Time, owner_engine: Engine, tmp_path: Path
) -> None:
    raiz, sha = prova.raiz_provas(), "a" * 64
    pasta, fora = raiz / str(time_a.tenant), tmp_path / "fora"
    outra = raiz / "nao-e-uuid"
    for p in (pasta, pasta / f"{'b' * 64}.json", fora, outra):
        p.mkdir(parents=True)
    (raiz / str(uuid4())).symlink_to(fora, target_is_directory=True)
    (pasta / f"{'c' * 64}.json").symlink_to(antigo(fora / "alvo.json"))
    ficam = [
        antigo(fora / "documento.pdf"), antigo(fora / f"{sha}.json"), antigo(fora / ".x.parcial"),
        antigo(outra / f"{sha}.json"), antigo(raiz / "solto.txt"), antigo(pasta / "leia-me.txt"),
        antigo(pasta / f"{'A' * 64}.json"), antigo(pasta / "x.parcial"), fora / "alvo.json",
        pasta / f"{'b' * 64}.json", pasta / f"{'c' * 64}.json",
    ]  # fmt: skip
    os.utime(pasta / f"{'b' * 64}.json", (1, 1))
    saem = [antigo(pasta / f"{sha}.json"), antigo(pasta / ".x.parcial")]
    simulada = prova.expurgar(owner_engine, dry_run=True)
    assert simulada == prova.Limpeza(arquivos=2) and all(a.exists() for a in saem)
    assert prova.expurgar(owner_engine) == simulada
    assert all(a.exists() for a in ficam) and not any(a.exists() for a in saem)


@pytest.mark.parametrize("modo", [0o000, 0o500])
@pytest.mark.parametrize("nivel", ["raiz", "tenant"])
def test_limpeza_em_pasta_sem_permissao(
    time_a: Time, owner_engine: Engine, modo: int, nivel: str
) -> None:
    pasta = prova.raiz_provas() / str(time_a.tenant)
    pasta.mkdir(parents=True)
    velho = antigo(pasta / f"{'a' * 64}.json")
    fechada = pasta if nivel == "tenant" else pasta.parent
    fechada.chmod(modo)
    try:
        simulada = prova.expurgar(owner_engine, dry_run=True)
        real = prova.expurgar(owner_engine)
    finally:
        fechada.chmod(0o700)
    # raiz só de leitura não impede apagar dentro da pasta do inquilino
    apaga = (nivel, modo) == ("raiz", 0o500)
    esperado = prova.Limpeza(arquivos=1) if apaga else prova.Limpeza(falhas=1)
    assert simulada == real == esperado and velho.exists() is not apaga


def test_limpeza_conta_a_falha_de_disco(
    time_a: Time, owner_engine: Engine, monkeypatch: Any
) -> None:
    pasta = prova.raiz_provas() / str(time_a.tenant)
    pasta.mkdir(parents=True)
    antigo(pasta / f"{'a' * 64}.json")

    def negar(*_: Any, **__: Any) -> None:
        raise PermissionError

    monkeypatch.setattr(Path, "unlink", negar)
    assert prova.expurgar(owner_engine) == prova.Limpeza(falhas=1)


def test_migracao_desce_e_sobe(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any
) -> None:
    def alembic(*args: str) -> subprocess.CompletedProcess[str]:
        raiz = Path(__file__).resolve().parents[1]
        return subprocess.run(["alembic", *args], cwd=raiz, capture_output=True, text=True)

    configurar(time_a)
    coletar(owner_engine, time_a, portal, leitura())
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    recusa = alembic("downgrade", "0093")
    assert recusa.returncode != 0 and "0102 recusado" in recusa.stderr
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    try:
        assert alembic("downgrade", "0093").returncode == 0
        assert sql(owner_engine, "SELECT to_regclass('justos_provas')")[0][0] is None
    finally:
        assert alembic("upgrade", "head").returncode == 0
    assert indice(owner_engine) == [] and arquivos()
