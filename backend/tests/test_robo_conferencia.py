"""Spec 047: conferência local e permissões da leitura auditada."""

from collections.abc import Callable
from copy import deepcopy
from typing import Any
from uuid import UUID

import pytest
from bot_zurich.crm import TIPOS as TIPOS_ZURICH
from sqlalchemy import Engine, text

from app.robos import bradesco_cadastro, conferencia, excelsior, mapfre, mapfre_email, suhai, youse
from app.robos.canario_zurich import pedido_ficticio
from tests import test_robo_bradesco_cadastro as bradesco_test
from tests import test_robo_excelsior as excelsior_test
from tests import test_robo_suhai as suhai_test
from tests import test_robo_youse as youse_test
from tests.test_producao_db import Pessoa, entrar, erro_sql
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import par as par

PRONTO = "pronto_para_envio"


def documento(tipo: str, socio_id: str | None = None) -> dict[str, Any]:
    return {"tipo": tipo, "socio_id": socio_id, "mime": "application/pdf", "tamanho": 300}


def _snap(seguradora: str) -> dict[str, Any]:
    snap: dict[str, Any]
    if seguradora == "excelsior":
        snap = {"pedido": pedido(), "config": {"valores_fixos": excelsior_test.FIXOS}}
        docs = []
    elif seguradora == "suhai":
        snap = suhai_test._snap()
        docs = [documento("socio_rg", snap["socios"][0]["id"]), documento("contrato_social")]
    elif seguradora == "bradesco":
        snap = bradesco_test._snap()
        docs = [documento(t.crm) for t in bradesco_cadastro.ANEXOS_EMPRESA]
        for n, socio in enumerate(snap["socios"], 1):
            socio["id"] = str(UUID(int=n))
            docs.extend(documento(t.crm, socio["id"]) for t in bradesco_cadastro.ANEXOS_SOCIO)
    elif seguradora == "mapfre":
        snap = deepcopy(mapfre.FICTICIO)
        docs = [documento(tipo) for tipo in mapfre_email.DOCUMENTOS]
    elif seguradora == "youse":
        snap = youse_test._snap()
        docs = [documento(tipo) for tipo in youse.DOCUMENTOS]
    else:
        snap = pedido_ficticio()
        snap["pedido"]["tenant_id"] = str(UUID(int=1))
        docs = [documento(tipo) for tipo in TIPOS_ZURICH]
    snap.setdefault("par", {})["seguradora"] = seguradora
    snap["aceite"] = {"ciencia": True}
    snap["documentos"] = docs
    return snap


@pytest.mark.parametrize(
    ("seguradora", "ausente", "formato", "valor", "codigo", "validar"),
    [
        (
            "excelsior",
            "simples",
            "cnpj",
            "inválido",
            "formato_invalido",
            lambda s: excelsior.conferir_antes(s, PRONTO),
        ),
        ("suhai", "razao_social", "numero", "s/n", "numero_nao_numerico", suhai.montar_valores),
        (
            "bradesco",
            "razao_social",
            "cep",
            "inválido",
            "formato_invalido",
            bradesco_cadastro.montar_valores,
        ),
        (
            "mapfre",
            "razao_social",
            "susep",
            "linha\na mais",
            "ficha_campo_ausente",
            mapfre_email.dados_corretora,
        ),
        (
            "youse",
            "razao_social",
            "aliquota_iss",
            1,
            "aliquota_fora_da_faixa",
            youse.montar_valores,
        ),
        ("zurich", "razao_social", "producao_ano", -1, "financeiro_invalido", None),
    ],
)
def test_conferencia_por_seguradora(
    seguradora: str,
    ausente: str,
    formato: str,
    valor: Any,
    codigo: str,
    validar: Callable[[dict[str, Any]], Any] | None,
) -> None:
    snap = _snap(seguradora)
    assert conferencia.conferir_snapshot(seguradora, snap, PRONTO).model_dump() == {
        "pronto": True,
        "faltas": [],
    }
    if validar:
        validar(snap)

    snap["pedido"].pop(ausente)
    snap["pedido"][formato] = valor
    snap["documentos"] = []
    resultado = conferencia.conferir_snapshot(seguradora, snap, PRONTO)
    assert not resultado.pronto
    assert any(f.onde == f"pedido.{ausente}" for f in resultado.faltas)
    assert any(f.codigo == codigo for f in resultado.faltas)
    if seguradora != "excelsior":  # o portal não tem anexos no preparo
        assert any(f.codigo == "documento_ausente" for f in resultado.faltas)


def test_documento_com_mime_e_tamanho_incorretos() -> None:
    snap = _snap("youse")
    snap["documentos"][0].update(mime="text/plain", tamanho=0)
    resultado = conferencia.conferir_snapshot("youse", snap, PRONTO)
    assert {f.codigo for f in resultado.faltas} == {"arquivo_invalido", "anexo_grande"}


@pytest.mark.parametrize("seguradora", ["excelsior", "suhai", "bradesco", "mapfre", "youse"])
@pytest.mark.parametrize(
    ("trava", "rotulo"),
    [
        ("divergencia_bloqueia", "Divergência de CNPJ ou situação na Receita"),
        ("enviado_por_fora", "Enviado por fora do CRM"),
    ],
)
def test_outra_trava_nao_acusa_sem_aceite(seguradora: str, trava: str, rotulo: str) -> None:
    snap = _snap(seguradora)
    snap["aceite"] = {"ciencia": False}  # o retrato zera a ciência sob trava
    faltas = conferencia.conferir_snapshot(seguradora, snap, PRONTO, trava).faltas
    assert [(f.codigo, f.rotulo) for f in faltas] == [(trava, rotulo)]
    faltas = conferencia.conferir_snapshot(seguradora, snap, PRONTO, "sem_aceite").faltas
    assert "sem_aceite" in {f.codigo for f in faltas}


def test_post_com_outra_trava_responde_falta_dado(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    with owner_engine.begin() as db:
        db.execute(text("UPDATE pedidos_cadastro SET origem='equipe'"))
        db.execute(
            text(
                "UPDATE pedido_seguradoras SET enviado_por_fora_em=current_date,"
                " protocolo_seguradora='FICTICIO-1'"
            )
        )
    resposta = interno(equipe["gestor"]).post(f"/cadastros/pares/{par}/robo")
    assert resposta.status_code == 409
    assert resposta.json()["detail"] == "falta_dado"
    assert [f["codigo"] for f in resposta.json()["faltas"]] == ["enviado_por_fora"]


def test_equipe_usa_estado_de_leitura_gravado() -> None:
    snap = _snap("youse")
    snap["pedido"]["origem"] = "equipe"
    for doc in snap["documentos"]:
        doc["leitura"] = "lido"
    snap["documentos"][0]["leitura"] = None
    resultado = conferencia.conferir_snapshot("youse", snap, PRONTO)
    assert [f.codigo for f in resultado.faltas] == ["documento_pendente_leitura"]


def test_lote_misto_e_disparo_individual(
    par: str,
    portal: Any,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
) -> None:
    assert (
        portal.post(
            "/publico/pedidos",
            json=pedido(cnpj="11444777000161", seguradoras=("excelsior",)),
        ).status_code
        == 201
    )
    with owner_engine.begin() as db:
        incompleto = str(
            db.execute(
                text("SELECT id FROM pedido_seguradoras WHERE id <> :p"), {"p": par}
            ).scalar_one()
        )
        db.execute(text("UPDATE pedido_seguradoras SET status=:s"), {"s": PRONTO})
        db.execute(
            text("""
            UPDATE pedidos_cadastro SET telefone=NULL, whatsapp=NULL
             WHERE id=(SELECT pedido_id FROM pedido_seguradoras WHERE id=:p)
        """),
            {"p": incompleto},
        )
    gestor = interno(equipe["gestor"])
    url = f"/cadastros/pares/{incompleto}/robo"
    checagem = gestor.get(url + "/conferencia")
    assert checagem.status_code == 200, checagem.text
    faltas = checagem.json()["faltas"]
    assert any(f["codigo"] == "telefone_ausente" for f in faltas)
    assert gestor.post(url).json() == {"detail": "falta_dado", "faltas": faltas}
    resposta = gestor.post("/robos/excelsior/disparar", json={"par_ids": [par, incompleto]})
    assert resposta.json() == {
        "disparados": 1,
        "ignorados": [{"par_id": incompleto, "motivo": "falta_dado", "faltas": faltas}],
    }
    with owner_engine.connect() as db:
        assert [str(p) for p in db.scalars(text("SELECT par_id FROM robo_execucoes"))] == [par]
        auditoria = db.execute(
            text("""
            SELECT par_id, campos FROM auditoria_cadastro WHERE acao='conferir_disparo'
        """)
        ).all()
        assert sorted(str(r.par_id) for r in auditoria) == sorted([par, *([incompleto] * 3)])
        assert all(not r.campos for r in auditoria)


def test_isolamento(
    par: str,
    equipe: dict[str, Pessoa],
    app_engine: Engine,
    owner_engine: Engine,
) -> None:
    sql = "SELECT cadastro_ler_conferencia_robo(:tenant, :par)"
    tenant = equipe["gestor"].tenant
    with owner_engine.begin() as db:
        db.execute(
            text("UPDATE pedidos_cadastro SET responsavel_id=:u"), {"u": equipe["comercial"].id}
        )
    with app_engine.begin() as db:
        assert db.scalar(text("SELECT current_user")) == "crm_app"
        entrar(db, equipe["gestor"])
        assert db.scalar(text(sql), {"tenant": tenant, "par": par})["status"] == PRONTO
        assert (
            erro_sql(
                db,
                "SELECT robo_snapshot(:tenant, :par)",
                {
                    "tenant": tenant,
                    "par": par,
                },
            )
            == "42501"
        )
        assert erro_sql(db, sql, {"tenant": equipe["gestor_t2"].tenant, "par": par}) == "P0002"

    for papel, estado, status in (
        ("gestor_t2", "P0002", 404),
        ("comercial_b", "42501", 403),
        ("comercial", "42501", 403),
    ):
        pessoa = equipe[papel]
        with app_engine.begin() as db:
            entrar(db, pessoa)
            assert erro_sql(db, sql, {"tenant": pessoa.tenant, "par": par}) == estado
        cliente = interno(pessoa)
        url = f"/cadastros/pares/{par}/robo"
        assert cliente.get(url + "/conferencia").status_code == status
        assert cliente.post(url).status_code == status


def test_erro_interno_recusa_sem_expor_valores(
    par: str,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    valor = "fantasia-ficticia-que-nao-deve-vazar"

    def falhar(*args: Any, **kwargs: Any) -> conferencia.Conferencia:
        raise ValueError(valor)

    monkeypatch.setattr(conferencia, "conferir_snapshot", falhar)
    gestor = interno(equipe["gestor"])
    url = f"/cadastros/pares/{par}/robo"
    for resposta in (gestor.get(url + "/conferencia"), gestor.post(url)):
        assert resposta.status_code == 503
        assert resposta.json() == {"detail": "conferencia_indisponivel"}
    lote = gestor.post("/robos/excelsior/disparar", json={"par_ids": [par]})
    assert lote.json() == {
        "disparados": 0,
        "ignorados": [{"par_id": par, "motivo": "conferencia_indisponivel"}],
    }
    with owner_engine.connect() as db:
        assert not db.scalar(text("SELECT count(*) FROM robo_execucoes"))
    registros = [r for r in caplog.records if r.name == conferencia.__name__]
    assert [r.getMessage() for r in registros] == [
        f"conferencia_indisponivel tipo=ValueError robo=excelsior par_id={par}"
    ] * 3
    assert all(r.exc_info is None for r in registros)
    assert valor not in caplog.text


def test_cadastro_ja_conhecido_nao_foi_para_a_fila(
    par: str,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
) -> None:
    with owner_engine.begin() as db:
        db.execute(
            text("""
            UPDATE pedido_seguradoras SET sondagem_resultado='ja_cadastrado', sondagem_em=now()
             WHERE id=:p
        """),
            {"p": par},
        )
    gestor = interno(equipe["gestor"])
    url = f"/cadastros/pares/{par}/robo"
    assert [f["codigo"] for f in gestor.get(url + "/conferencia").json()["faltas"]] == [
        "ja_cadastrado",
    ]
    assert gestor.get(url + "/conferencia").json()["faltas"][0]["rotulo"] == "Já cadastrado"
    assert gestor.post(url).json()["detail"] == "falta_dado"
    with owner_engine.connect() as db:
        assert not db.scalar(text("SELECT count(*) FROM robo_execucoes"))


@pytest.mark.parametrize(
    "campo",
    [
        "agencia_cadastro",
        "assessoria_nome",
        "assessoria_documento",
        "descricao_solicitacao",
        "deseja_email_contato",
    ],
)
def test_mapfre_falta_da_configuracao_sai_uma_vez(campo: str) -> None:
    snap = _snap("mapfre")
    snap["config"]["valores_fixos"].pop(campo)
    resultado = conferencia.conferir_snapshot("mapfre", snap, PRONTO)
    assert not resultado.pronto
    assert [(f.codigo, f.onde) for f in resultado.faltas] == [
        ("config_incompleta", f"configuracao.{campo}")
    ]
