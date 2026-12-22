"""Spec 020 (T20-4): expurgo dos leads do funil (regra 11) na transação do expurgo manual.
Só dados fictícios."""

import os
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.cadastros import expurgo
from tests.test_publico_pedido import CNPJ_B, pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_publico_rascunho import criar


def test_expurgo_de_leads(
    portal: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("CRM_RAIZ", str(tmp_path))  # sem tocar nos uploads da máquina
    velho = criar(portal, contato_nome="Velho")
    recente = criar(portal, contato_nome="Recente")
    com_link = criar(portal, contato_nome="Com Link")
    convertido = criar(portal, cnpj=CNPJ_B, contato_nome="Convertido")
    r = portal.post("/publico/pedidos", json=pedido(cnpj=CNPJ_B, rascunho_token=convertido))
    assert r.status_code == 201, r.text
    portal.post("/publico/funil", json={"etapa": 1, "acao": "entrou"})
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE cadastro_leads SET token_expira_em = now() - interval '89 days',"
                " retomado_em = now() - CASE contato_nome WHEN 'Recente'"
                " THEN interval '89 days' ELSE interval '91 days' END"
                " WHERE pedido_id IS NULL"
            )
        )
        conn.execute(
            text(
                "UPDATE cadastro_leads SET token_expira_em = now() + interval '1 day'"
                " WHERE contato_nome = 'Com Link'"
            )
        )
        conn.execute(
            text(
                "UPDATE cadastro_leads SET retomado_em = now() - interval '91 days',"
                " observacao = 'Ligar depois' WHERE pedido_id IS NOT NULL"
            )
        )
        conn.execute(
            text(
                "INSERT INTO cadastro_lead_historico (tenant_id, lead_id, tipo, para)"
                " SELECT tenant_id, id, 'observacao', 'Ligar depois' FROM cadastro_leads"
            )
        )
        funil_antes = conn.execute(text("SELECT * FROM funil_etapas_dia")).all()
    assert velho and recente and com_link

    arquivos = [
        tmp_path / pasta / "item" for pasta in ("robo-prints/p", "robo-historico/r/p", "uploads/t")
    ]
    for arquivo in arquivos:
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_bytes(b"teste")
        os.utime(arquivo, (1, 1))
        os.utime(arquivo.parent, (1, 1))
    consulta = text("SELECT * FROM cadastro_leads ORDER BY id")
    with owner_engine.connect() as conn:
        antes = conn.execute(consulta).all()
    capsys.readouterr()
    assert expurgo.main(["--dry-run"]) == 0
    previa = capsys.readouterr().out
    with owner_engine.connect() as conn:
        assert conn.execute(consulta).all() == antes
    assert all(a.read_bytes() == b"teste" for a in arquivos)
    assert expurgo.main([]) == 0
    assert capsys.readouterr().out == previa
    assert "leads=2" in previa and "pastas_historico=1" in previa
    assert all(not a.exists() for a in arquivos)
    assert expurgo.executar(owner_engine) == expurgo.Contagens()

    with owner_engine.connect() as conn:
        leads = {
            r.contato_nome: r for r in conn.execute(text("SELECT * FROM cadastro_leads")).mappings()
        }
        observacoes = (
            conn.execute(
                text(
                    "SELECT l.contato_nome FROM cadastro_lead_historico h"
                    " JOIN cadastro_leads l ON l.id = h.lead_id WHERE h.tipo = 'observacao'"
                )
            )
            .scalars()
            .all()
        )
        orfaos = conn.execute(
            text(
                "SELECT count(*) FROM cadastro_lead_historico h WHERE NOT EXISTS"
                " (SELECT 1 FROM cadastro_leads l WHERE l.id = h.lead_id)"
            )
        ).scalar_one()
        assert conn.execute(text("SELECT * FROM funil_etapas_dia")).all() == funil_antes
    assert set(leads) == {"Recente", "Com Link", None}  # convertido: contato já nulo
    anonimo = leads[None]
    assert anonimo["pedido_id"] is not None and anonimo["observacao"] is None
    assert sorted(observacoes) == ["Com Link", "Recente"] and orfaos == 0
    assert expurgo.expurgar_tudo(owner_engine)[2] == 0  # idempotente


def test_batimento_expurgo(owner_engine: Engine) -> None:
    from app.robos.batimento import bater

    bater(owner_engine, "expurgo", "ok")
    with owner_engine.begin() as conn:
        assert (
            conn.scalar(
                text("DELETE FROM robo_batimentos WHERE robo='expurgo' RETURNING resultado")
            )
            == "ok"
        )
