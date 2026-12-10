"""Spec 020 (T20-3): aba Funil no CRM — métricas contra a SQL de referência, leads, ficha,
mudança de status/responsável/observação e link "continuar". Só dados fictícios."""

import uuid
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import CNPJ, CNPJ_B, PORTAL
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_publico_rascunho import criar

D1, D2, FORA = date(2026, 11, 10), date(2026, 11, 11), date(2026, 9, 1)
# (dia, etapa, ação, campo, faixa, total, segundos): inclui a virada do dia na etapa 2
MASSA = [
    (D1, 1, "entrou", "", 0, 10, 0),
    (D1, 1, "concluiu", "", 1, 4, 80),
    (D1, 1, "concluiu", "", 3, 3, 900),
    (D1, 1, "saiu", "email", 0, 2, 0),
    (D1, 1, "saiu", "telefone", 0, 1, 0),
    (D1, 1, "saiu", "outro", 0, 1, 0),
    (D1, 2, "entrou", "", 0, 1, 0),
    (D2, 2, "concluiu", "", 2, 2, 150),
    (D2, 3, "entrou", "", 0, 5, 0),
    (D2, 3, "concluiu", "", 5, 1, 3600),
    (FORA, 1, "entrou", "", 0, 99, 0),
]
REFERENCIA = text(
    """
    SELECT etapa,
           coalesce(sum(total) FILTER (WHERE acao = 'entrou'), 0) AS entrou,
           coalesce(sum(total) FILTER (WHERE acao = 'concluiu'), 0) AS concluiu,
           sum(segundos_soma) FILTER (WHERE acao = 'concluiu')
               / nullif(sum(total) FILTER (WHERE acao = 'concluiu'), 0) AS medio
      FROM funil_etapas_dia WHERE tenant_id = :t AND dia BETWEEN :de AND :ate GROUP BY etapa
    """
)


def _massa(owner_engine: Engine, tenant: uuid.UUID, outro: uuid.UUID) -> None:
    with owner_engine.begin() as conn:
        for t, linhas in ((tenant, MASSA), (outro, [(D1, 1, "entrou", "", 0, 500, 0)])):
            for dia, etapa, acao, campo, faixa, total, segundos in linhas:
                conn.execute(
                    text(
                        "INSERT INTO funil_etapas_dia VALUES (:t, :d, :e, :a, :c, :f, :n, :s)"
                    ),
                    {"t": t, "d": dia, "e": etapa, "a": acao, "c": campo, "f": faixa,
                     "n": total, "s": segundos},
                )  # fmt: skip


def test_comercial_recebe_403(equipe: dict[str, Pessoa]) -> None:
    comercial = interno(equipe["comercial"])
    id_ = uuid.uuid4()
    assert comercial.get("/cadastros/funil").status_code == 403
    assert comercial.get("/cadastros/leads").status_code == 403
    assert comercial.get(f"/cadastros/leads/{id_}").status_code == 403
    assert comercial.patch(f"/cadastros/leads/{id_}", json={"status": "liguei"}).status_code == 403
    assert comercial.post(f"/cadastros/leads/{id_}/link").status_code == 403


def test_funil_bate_com_a_sql_de_referencia(
    owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    tenant = equipe["gestor"].tenant
    _massa(owner_engine, tenant, equipe["gestor_t2"].tenant)
    r = interno(equipe["administrativo"]).get(
        "/cadastros/funil", params={"de": D1.isoformat(), "ate": D2.isoformat()}
    )
    assert r.status_code == 200, r.text
    etapas = {e["etapa"]: e for e in r.json()["etapas"]}
    assert sorted(etapas) == [1, 2, 3, 4, 5]
    with owner_engine.connect() as conn:
        ref = {x.etapa: x for x in conn.execute(REFERENCIA, {"t": tenant, "de": D1, "ate": D2})}
    for n, x in ref.items():
        e = etapas[n]
        assert (e["entrou"], e["concluiu"]) == (x.entrou, x.concluiu)
        assert e["saiu"] == max(0, x.entrou - x.concluiu) >= 0
        assert e["segundos_medio"] == (round(float(x.medio), 1) if x.medio else None)
        assert e["taxa_conclusao"] is None or e["taxa_conclusao"] <= 100
    assert etapas[1]["entrou"] == 10  # sem o outro tenant e sem o dia fora do período
    assert etapas[1]["taxa_conclusao"] == 70.0 and etapas[1]["faixas"] == [4, 0, 3, 0, 0]
    assert etapas[1]["ultimos_campos"] == [
        {"campo": "email", "total": 2},
        {"campo": "outro", "total": 1},
        {"campo": "telefone", "total": 1},
    ]
    assert etapas[2]["saiu"] == 0 and etapas[2]["taxa_conclusao"] == 100.0  # virada do dia
    assert etapas[4] | {"etapa": 0} == {
        "etapa": 0, "entrou": 0, "concluiu": 0, "saiu": 0, "taxa_conclusao": None,
        "segundos_medio": None, "faixas": [0] * 5, "ultimos_campos": [],
    }  # fmt: skip
    outro = interno(equipe["gestor_t2"]).get(
        "/cadastros/funil", params={"de": D1.isoformat(), "ate": D2.isoformat()}
    )
    assert outro.json()["etapas"][0]["entrou"] == 500


def test_periodo_invalido(equipe: dict[str, Pessoa]) -> None:
    gestor = interno(equipe["gestor"])
    for params in ({"de": "2026-13-01"}, {"de": "2025-01-01", "ate": "2026-12-01"}):
        r = gestor.get("/cadastros/funil", params=params)
        assert (r.status_code, r.json()) == (422, {"detail": {"campo": "periodo"}})


def _leads(gestor: TestClient, **params: Any) -> dict[str, Any]:
    r = gestor.get("/cadastros/leads", params=params)
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


def test_leads_ficha_mudancas_e_link(
    portal: TestClient, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    criar(portal)
    criar(portal, contato_nome="Segunda Tentativa")
    criar(portal, cnpj=CNPJ_B, razao_social="Outra Corretora Ficticia")
    gestor = interno(equipe["gestor"])
    lista = _leads(gestor)
    assert lista["total"] == 3
    por_cnpj = {i["cnpj"]: i["tentativas"] for i in lista["itens"]}
    assert por_cnpj == {CNPJ: 2, CNPJ_B: 1}
    assert all(i["expira_em_dias"] == 90 and not i["convertido"] for i in lista["itens"])
    assert [i["cnpj"] for i in _leads(gestor, q="outra corretora")["itens"]] == [CNPJ_B]
    assert _leads(gestor, q=CNPJ[:8])["total"] == 2
    assert _leads(gestor, q="100%")["total"] == 0
    id_ = next(i["id"] for i in lista["itens"] if i["cnpj"] == CNPJ_B)

    adm = equipe["administrativo"]
    r = gestor.patch(
        f"/cadastros/leads/{id_}",
        json={"status": "liguei", "responsavel_id": str(adm.id), "observacao": "Retornar"},
    )
    assert r.status_code == 200, r.text
    ficha = r.json()
    assert ficha["status"] == "liguei" and ficha["responsavel"]["id"] == str(adm.id)
    assert ficha["observacao"] == "Retornar" and ficha["dados"] == {}
    assert [(h["tipo"], h["autor"]["id"]) for h in ficha["historico"]] == [
        ("status", str(equipe["gestor"].id)),
        ("responsavel", str(equipe["gestor"].id)),
        ("observacao", str(equipe["gestor"].id)),
    ]
    assert _leads(gestor, status="liguei", responsavel_id=str(adm.id))["total"] == 1
    r = gestor.patch(f"/cadastros/leads/{id_}", json={"responsavel_id": None})
    assert r.status_code == 200 and r.json()["responsavel"] is None
    assert gestor.patch(f"/cadastros/leads/{id_}", json={}).status_code == 422
    r = gestor.patch(
        f"/cadastros/leads/{id_}", json={"responsavel_id": str(equipe["comercial"].id)}
    )
    assert (r.status_code, r.json()) == (422, {"detail": {"campo": "responsavel_id"}})

    link = gestor.post(f"/cadastros/leads/{id_}/link")
    assert link.status_code == 201, link.text
    url = link.json()["link"]
    assert url.startswith(f"{PORTAL}/cadastro/continuar#")
    token = url.split("#", 1)[1]
    lido = portal.post("/publico/rascunhos/ler", json={"token": token})
    assert lido.status_code == 200 and lido.json()["contato"]["cnpj"] == CNPJ_B
    assert token not in gestor.get(f"/cadastros/leads/{id_}").text

    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE cadastro_leads SET retomado_em = now() - interval '91 days' WHERE id = :i"
            ),
            {"i": id_},
        )
    assert gestor.post(f"/cadastros/leads/{id_}/link").status_code == 422
    vencido = next(i for i in _leads(gestor)["itens"] if i["id"] == id_)
    assert vencido["expira_em_dias"] == 0

    funil = gestor.get("/cadastros/funil").json()["leads"]
    assert funil == {"total": 3, "por_status": {"a_ligar": 2, "liguei": 1}}


def test_isolamento_entre_tenants(portal: TestClient, equipe: dict[str, Pessoa]) -> None:
    criar(portal)
    gestor = interno(equipe["gestor"])
    id_ = _leads(gestor)["itens"][0]["id"]
    outro = interno(equipe["gestor_t2"])
    assert _leads(outro) == {"itens": [], "total": 0}
    assert outro.get(f"/cadastros/leads/{id_}").status_code == 404
    assert outro.patch(f"/cadastros/leads/{id_}", json={"status": "liguei"}).status_code == 404
    assert outro.post(f"/cadastros/leads/{id_}/link").status_code == 404
    assert outro.get("/cadastros/funil").json()["leads"] == {"total": 0, "por_status": {}}
    assert _leads(gestor)["itens"][0]["status"] == "a_ligar"


@pytest.mark.parametrize("rota", ["/cadastros/funil", "/cadastros/leads"])
def test_sem_sessao_401(rota: str, equipe: dict[str, Pessoa]) -> None:
    from tests.conftest import novo_cliente

    assert novo_cliente().get(rota).status_code == 401
